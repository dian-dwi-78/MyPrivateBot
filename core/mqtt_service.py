import time
import asyncio
import datetime
from typing import Dict, Any, Optional, Tuple
import aiomqtt

import core.database as db
from core.security import sanitize_external_content

class MQTTServiceManager:
    def __init__(self):
        self._worker_task: Optional[asyncio.Task] = None
        self._active_client: Optional[aiomqtt.Client] = None
        self._reload_event = asyncio.Event()
        self._stop_requested = False
        self._failsafe_tasks: Dict[str, asyncio.Task] = {}

        self.status: str = "disconnected"
        self.last_error: str = ""
        self.connected_since: Optional[str] = None
        self.rx_count: int = 0
        self.tx_count: int = 0
        self.subscribed_count: int = 0

    async def start(self):
        self._stop_requested = False
        if self._worker_task is None or self._worker_task.done():
            self._worker_task = asyncio.create_task(self._connection_loop())
            print("-> MQTT Service Manager (Dynamic IoT Worker) Berjalan.")

    async def stop(self):
        self._stop_requested = True
        self._reload_event.set()
        for t in self._failsafe_tasks.values():
            t.cancel()
        if self._worker_task and not self._worker_task.done():
            self._worker_task.cancel()
            try:
                await self._worker_task
            except asyncio.CancelledError:
                pass
        self._active_client = None
        self.status = "disconnected"

    async def trigger_reload(self):
        """Triggers immediate hot-reload of broker connection and topic subscriptions."""
        self._reload_event.set()

    def get_runtime_status(self) -> Dict[str, Any]:
        return {
            "status": self.status,
            "last_error": self.last_error,
            "connected_since": self.connected_since,
            "rx_count": self.rx_count,
            "tx_count": self.tx_count,
            "subscribed_count": self.subscribed_count,
            "active_failsafes": list(self._failsafe_tasks.keys())
        }

    @staticmethod
    def _clean_cred(val: Optional[str]) -> Optional[str]:
        if not val or str(val).strip() in ("", "0"):
            return None
        return str(val).strip()

    async def _connection_loop(self):
        while not self._stop_requested:
            self._reload_event.clear()
            self._active_client = None

            cfg = await db.get_mqtt_config(include_decrypted_password=True)
            host = (cfg.get("broker_host") or "0").strip()
            port = int(cfg.get("broker_port") or 0)

            if not cfg or not cfg.get("enabled", 0) or host in ("", "0") or port <= 0:
                self.status = "disabled"
                self.last_error = ""
                self.connected_since = None
                self.subscribed_count = 0
                await self._reload_event.wait()
                continue

            username = self._clean_cred(cfg.get("username"))
            password = self._clean_cred(cfg.get("password")) if username else None
            raw_cid = (cfg.get("client_id") or "").strip()
            client_id = raw_cid if raw_cid not in ("", "0") else f"mpb_core_{int(time.time())%100000}"
            raw_ka = int(cfg.get("keepalive") or 0)
            keepalive = raw_ka if raw_ka >= 10 else 60

            self.status = "connecting"
            try:
                async with aiomqtt.Client(
                    hostname=host,
                    port=port,
                    username=username,
                    password=password,
                    identifier=client_id,
                    keepalive=keepalive,
                    timeout=10.0
                ) as client:
                    self._active_client = client
                    self.status = "connected"
                    self.last_error = ""
                    self.connected_since = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
                    print(f"[MQTT] Terhubung ke broker {host}:{port} sebagai '{client_id}'")

                    topics = await db.list_mqtt_topics(enabled_only=True)
                    sub_topics = [
                        t for t in topics
                        if t["direction"] == "subscribe_sensor" and t["topic_path"].strip() not in ("", "0")
                    ]
                    self.subscribed_count = len(sub_topics)

                    for t in sub_topics:
                        await client.subscribe(t["topic_path"].strip(), qos=int(t.get("qos", 0)))
                        print(f"[MQTT] Subscribed -> {t['topic_path']} (QoS {t.get('qos', 0)})")

                    msg_task = asyncio.create_task(self._consume_messages(client))
                    reload_task = asyncio.create_task(self._reload_event.wait())

                    done, pending = await asyncio.wait(
                        [msg_task, reload_task],
                        return_when=asyncio.FIRST_COMPLETED
                    )
                    for p in pending:
                        p.cancel()

                    # If msg_task finished due to an exception (e.g. broker disconnect), raise it
                    if msg_task in done and not msg_task.cancelled():
                        exc = msg_task.exception()
                        if exc:
                            raise exc

            except asyncio.CancelledError:
                break
            except Exception as e:
                self._active_client = None
                self.status = "error"
                self.connected_since = None
                self.subscribed_count = 0
                self.last_error = f"{type(e).__name__}: {str(e)}"
                print(f"[MQTT ERROR] Koneksi ke {host}:{port} gagal/terputus: {self.last_error}")
                try:
                    await asyncio.wait_for(self._reload_event.wait(), timeout=6.0)
                except asyncio.TimeoutError:
                    pass

    async def _consume_messages(self, client: aiomqtt.Client):
        async for message in client.messages:
            topic_str = str(message.topic)
            try:
                raw_payload = message.payload.decode("utf-8", errors="ignore")
            except Exception:
                raw_payload = str(message.payload)

            clean_payload = sanitize_external_content(raw_payload, max_chars=400)
            self.rx_count += 1
            await db.record_iot_telemetry(topic_str, clean_payload)
            print(f"[MQTT RX] {topic_str} -> {clean_payload}")

    def validate_actuator_command(self, topic_rec: Dict[str, Any], payload_str: str) -> Tuple[bool, str]:
        if topic_rec["direction"] != "publish_actuator":
            return False, f"Topik '{topic_rec['topic_path']}' adalah sensor baca-saja, bukan aktuator!"
        if not topic_rec.get("enabled", 0):
            return False, f"Topik '{topic_rec['topic_path']}' sedang dinonaktifkan (ubah status topik ke Aktif terlebih dahulu)."

        cmd_clean = payload_str.strip()

        allow_csv = (topic_rec.get("allowed_commands") or "").strip()
        if allow_csv and allow_csv != "0":
            allowed_set = {x.strip().upper() for x in allow_csv.split(",") if x.strip()}
            if "*" not in allowed_set and cmd_clean.upper() not in allowed_set:
                return False, f"Payload '{cmd_clean}' ditolak! Hanya perintah dalam allowlist yang diizinkan: {sorted(allowed_set)} (FR-H3)."

        min_v = topic_rec.get("min_val")
        max_v = topic_rec.get("max_val")
        has_bounds = (min_v is not None or max_v is not None) and not (float(min_v or 0) == 0.0 and float(max_v or 0) == 0.0)
        if has_bounds:
            try:
                val_num = float(cmd_clean)
                if min_v is not None and val_num < float(min_v):
                    return False, f"Nilai {val_num} di bawah batas minimum aman ({min_v})!"
                if max_v is not None and val_num > float(max_v):
                    return False, f"Nilai {val_num} melampaui batas maksimum aman ({max_v})!"
            except ValueError:
                if not allow_csv or allow_csv == "0":
                    return False, f"Topik ini mewajibkan nilai numerik antara {min_v} s/d {max_v}."

        return True, "Valid"

    async def publish_actuator_command(self, topic_rec: Dict[str, Any], payload_str: str, actor: str = "owner") -> Tuple[bool, str]:
        ok, reason = self.validate_actuator_command(topic_rec, payload_str)
        if not ok:
            return False, reason

        topic_path = topic_rec["topic_path"].strip()
        qos = int(topic_rec.get("qos", 0))
        cmd_clean = payload_str.strip()

        # 1. Try publishing via the currently active persistent connection first
        if self._active_client is not None and self.status == "connected":
            try:
                await self._active_client.publish(topic_path, payload=cmd_clean.encode("utf-8"), qos=qos)
                self.tx_count += 1
                await db.record_iot_telemetry(topic_path, f"[CMD:{actor}] {cmd_clean}")
                self._schedule_failsafe_if_needed(topic_rec, topic_path, cmd_clean, qos)
                return True, f"Perintah `{cmd_clean}` berhasil dikirim secara live ke `{topic_path}`!"
            except Exception as e:
                print(f"[MQTT PUBLISH WARN] Gagal publish lewat active client: {e}")

        # 2. Fallback: Try one-off connection if broker is configured & enabled
        cfg = await db.get_mqtt_config(include_decrypted_password=True)
        host = (cfg.get("broker_host") or "0").strip()
        port = int(cfg.get("broker_port") or 0)
        username = self._clean_cred(cfg.get("username"))
        password = self._clean_cred(cfg.get("password")) if username else None

        if cfg and cfg.get("enabled", 0) and host not in ("", "0") and port > 0:
            try:
                async with aiomqtt.Client(
                    hostname=host,
                    port=port,
                    username=username,
                    password=password,
                    identifier=f"mpb_pub_{int(time.time()*1000)%100000}",
                    keepalive=15,
                    timeout=8.0
                ) as client:
                    await client.publish(topic_path, payload=cmd_clean.encode("utf-8"), qos=qos)
                self.tx_count += 1
                await db.record_iot_telemetry(topic_path, f"[CMD:{actor}] {cmd_clean}")
                self._schedule_failsafe_if_needed(topic_rec, topic_path, cmd_clean, qos)
                return True, f"Perintah `{cmd_clean}` berhasil dikirim ke `{topic_path}`."
            except Exception as e:
                await db.record_iot_telemetry(topic_path, f"[SIMULATED_CMD:{actor}] {cmd_clean}")
                await db.write_audit_log(actor, "iot_publish_broker_offline", topic_path, {"payload": cmd_clean, "error": str(e)})
                return True, f"(Mode Simulasi — Broker Offline: {e}) Perintah '{cmd_clean}' ke `{topic_path}` dicatat."

        await db.record_iot_telemetry(topic_path, f"[SIMULATED_CMD:{actor}] {cmd_clean}")
        return True, f"(Mode Simulasi — Broker Nonaktif) Perintah `{cmd_clean}` ke `{topic_path}` berhasil divalidasi & dicatat."

    def _schedule_failsafe_if_needed(self, topic_rec: Dict[str, Any], topic_path: str, cmd_clean: str, qos: int):
        fs_timeout = int(topic_rec.get("failsafe_timeout") or 0)
        fs_payload = (topic_rec.get("failsafe_payload") or "0").strip()
        if fs_timeout > 0 and fs_payload not in ("", "0") and cmd_clean.upper() != fs_payload.upper():
            if topic_path in self._failsafe_tasks:
                self._failsafe_tasks[topic_path].cancel()
            self._failsafe_tasks[topic_path] = asyncio.create_task(
                self._run_failsafe_revert(topic_path, fs_timeout, fs_payload, qos)
            )

    async def _run_failsafe_revert(self, topic_path: str, timeout_sec: int, safe_payload: str, qos: int):
        try:
            await asyncio.sleep(timeout_sec)
            if self._active_client is not None and self.status == "connected":
                try:
                    await self._active_client.publish(topic_path, payload=safe_payload.encode("utf-8"), qos=qos)
                    self.tx_count += 1
                except Exception:
                    pass
            await db.record_iot_telemetry(topic_path, f"[FAILSAFE_AUTO_REVERT] {safe_payload}")
            await db.write_audit_log("iot_failsafe", "failsafe_reverted", topic_path, {"safe_payload": safe_payload})
        except asyncio.CancelledError:
            pass
        finally:
            self._failsafe_tasks.pop(topic_path, None)

mqtt_manager = MQTTServiceManager()