#!/usr/bin/env python3
"""
MyPrivateBot Core Verification Suite:
Tests security/auth, cross-platform instance locking, network policies, FTS5 memory,
memory worker, multi-persona CRUD, Web/PWA routes, Stranger LLM toggle, Schedules v2, and MQTT !send.
"""

import asyncio
import base64
import datetime
import hashlib
import hmac
import json
import os
import re
import secrets
import sys
import tempfile
import time

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

# Provide deterministic test secrets before importing core modules
os.environ.setdefault("BOT_NAME", "MyPrivateBot")
os.environ.setdefault("OWNER_NAME", "TestOwner")
os.environ.setdefault("COMMAND_PREFIX", "!")
os.environ.setdefault("GLOBAL_OWNER_ID", "owner_test_01")
os.environ.setdefault("DISCORD_OWNER_ID", "111222333444555666")
os.environ.setdefault("TELEGRAM_OWNER_ID", "777888999")
os.environ.setdefault("GEMINI_API_KEY", "test_dummy_gemini_key")
os.environ.setdefault("ADAPTER_SERVICE_TOKEN", "test_adapter_token_" + secrets.token_hex(8))
os.environ.setdefault("ADAPTER_SHARED_SECRET", secrets.token_hex(32))
os.environ.setdefault("DASHBOARD_TOTP_SECRET", base64.b32encode(b"12345678901234567890").decode("ascii"))
os.environ.setdefault("TOKEN_ENCRYPTION_KEY", secrets.token_hex(32))
os.environ.setdefault("DASHBOARD_USERNAME", "admin")
os.environ.setdefault("DASHBOARD_PASSWORD", "test_dash_pw_123")
os.environ.setdefault("DASHBOARD_NETWORK_POLICY", "lan")

import httpx

import core.database as db
from core.main import app, acquire_instance_lock, release_instance_lock
from core.config import (
    ADAPTER_SERVICE_TOKEN,
    ADAPTER_SHARED_SECRET,
    DASHBOARD_TOTP_SECRET,
    DISCORD_OWNER_ID,
    GLOBAL_OWNER_ID,
    PREFIX,
)
from core.security import generate_totp_code, is_allowed_dashboard_ip
from core.tools import registry
from core.llm import extract_code_attachment, get_system_metrics
from core.api.routes import ChatResponse


def sign_hmac(body_bytes: bytes = b"") -> dict:
    ts = str(time.time())
    nonce = hashlib.sha256(os.urandom(16)).hexdigest()
    msg = f"{ts}.{nonce}.".encode("utf-8") + body_bytes
    sig = hmac.new(ADAPTER_SHARED_SECRET.encode("utf-8"), msg, hashlib.sha256).hexdigest()
    return {
        "X-Service-Token": ADAPTER_SERVICE_TOKEN,
        "X-Timestamp": ts,
        "X-Nonce": nonce,
        "X-Signature": sig,
        "Content-Type": "application/json",
    }


async def run_core_tests():
    print("=====================================================================")
    print("   MYPRIVATEBOT CORE, SECURITY, WINDOWS PORTABILITY & PWA SUITE      ")
    print("=====================================================================")

    old_db_path = db.DB_PATH

    with tempfile.TemporaryDirectory() as tmp_dir:
        db.DB_PATH = os.path.join(tmp_dir, "test_mpb.db")
        try:
            await db.init_db()
            await db.set_kill_switch(False, actor="test_core")
            await db.set_state("sleep_active", "0")
            await db.set_state("last_active_platform", "discord")
            await db.set_state("last_active_external_id", str(DISCORD_OWNER_ID))

            # 1. Cross-platform lock, hardware metrics, and network policy checks
            acquire_instance_lock()
            release_instance_lock()
            hw = get_system_metrics()
            assert "cpu_percent" in hw and "ram_percent" in hw
            os.environ["DASHBOARD_NETWORK_POLICY"] = "lan"
            assert is_allowed_dashboard_ip("127.0.0.1") is True
            assert is_allowed_dashboard_ip("192.168.1.50") is True
            assert is_allowed_dashboard_ip("100.64.10.5") is True
            assert is_allowed_dashboard_ip("8.8.8.8") is False
            os.environ["DASHBOARD_NETWORK_POLICY"] = "localhost"
            assert is_allowed_dashboard_ip("192.168.1.50") is False
            os.environ["DASHBOARD_NETWORK_POLICY"] = "lan"
            print("[PASS] 01. Cross-platform Lock, Hardware Metrics & Network Policy Verified")

            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(
                transport=transport, base_url="http://127.0.0.1:8000", timeout=20.0
            ) as client:
                # 2. Legacy Desktop route removed, /v1/finance/summary auth-protected & PWA routes live
                assert (await client.post("/v1/desktop/pair", json={})).status_code == 404
                assert (await client.get("/v1/finance/summary")).status_code == 401
                assert (await client.post("/v1/%20outbox/poll")).status_code == 404

                r_meta = await client.get("/v1/dashboard/meta")
                assert r_meta.status_code == 200 and r_meta.json()["bot_name"] == "MyPrivateBot"
                assert (await client.get("/")).status_code == 200
                assert (await client.get("/chat")).status_code == 200
                r_man = await client.get("/manifest.json")
                assert r_man.status_code == 200 and r_man.json()["start_url"] == "/chat"
                assert (await client.get("/icon.svg")).status_code == 200
                print("[PASS] 02. Legacy Routes Removed & Web/PWA Routes Verified")

                # 3. Identity resolve, !pair, stranger rejection, !claim, replay, !stats, principals CRUD
                sec_discord_id = "777888999000111222"
                b_res = json.dumps({"platform": "discord", "external_id": sec_discord_id}).encode("utf-8")
                r_res = await client.post("/v1/identity/resolve", content=b_res, headers=sign_hmac(b_res))
                assert r_res.status_code == 200 and r_res.json()["trust_level"] == "stranger"

                b_spair = json.dumps({
                    "platform": "discord",
                    "external_id": "999999999999999999",
                    "channel_id": "dm",
                    "message_id": f"spair_{time.time()}",
                    "text": f"{PREFIX}pair",
                    "is_dm": True,
                    "is_mentioned": True,
                }).encode("utf-8")
                r_spair = await client.post("/v1/chat", content=b_spair, headers=sign_hmac(b_spair))
                assert "ditolak" in r_spair.json()["text"].lower()

                b_opair = json.dumps({
                    "platform": "discord",
                    "external_id": str(DISCORD_OWNER_ID),
                    "channel_id": "dm",
                    "message_id": f"opair_{time.time()}",
                    "text": f"{PREFIX}pair",
                    "is_dm": True,
                    "is_mentioned": True,
                }).encode("utf-8")
                r_opair = await client.post("/v1/chat", content=b_opair, headers=sign_hmac(b_opair))
                m_code = re.search(r"Kode:\s*`([A-Z0-9]{6})`", r_opair.json()["text"])
                assert m_code, f"Pairing code missing: {r_opair.text}"
                pair_code = m_code.group(1)

                b_claim = json.dumps({
                    "platform": "discord",
                    "external_id": sec_discord_id,
                    "channel_id": "dm",
                    "message_id": f"claim_{time.time()}",
                    "text": f"{PREFIX}claim {pair_code}",
                    "is_dm": True,
                    "is_mentioned": True,
                }).encode("utf-8")
                r_claim = await client.post("/v1/chat", content=b_claim, headers=sign_hmac(b_claim))
                assert r_claim.status_code == 200 and "Berhasil" in r_claim.json()["text"]

                b_stats = json.dumps({
                    "platform": "discord",
                    "external_id": sec_discord_id,
                    "channel_id": "dm",
                    "message_id": f"stats_{time.time()}",
                    "text": f"{PREFIX}stats",
                    "is_dm": True,
                    "is_mentioned": True,
                }).encode("utf-8")
                r_stats = await client.post("/v1/chat", content=b_stats, headers=sign_hmac(b_stats))
                assert "STATISTIK SISTEM" in r_stats.json()["text"]

                r_plist = await client.get("/v1/identity/principals", headers=sign_hmac(b""))
                matched = [p for p in r_plist.json()["principals"] if p["external_id"] == sec_discord_id]
                assert len(matched) == 1
                pid_to_revoke = matched[0]["principal_id"]
                assert (await client.delete(f"/v1/identity/principals/{pid_to_revoke}", headers=sign_hmac(b""))).status_code == 200
                print("[PASS] 03. Identity Resolve, Pair/Claim, Stats & Principals CRUD Verified")

                # 4. Todo commands + reminders_delete R2 gate
                b_tadd = json.dumps({
                    "platform": "discord",
                    "external_id": str(DISCORD_OWNER_ID),
                    "channel_id": "dm",
                    "message_id": f"tadd_{time.time()}",
                    "text": f"{PREFIX}todo add HIGH Refactor Windows runner",
                    "is_dm": True,
                    "is_mentioned": True,
                }).encode("utf-8")
                assert (await client.post("/v1/chat", content=b_tadd, headers=sign_hmac(b_tadd))).status_code == 200
                todos_db = await db.list_todos(include_done=False)
                assert len(todos_db) >= 1 and todos_db[0]["priority"] == "HIGH"

                r_del_all = await db.add_reminder(
                    user_id=str(DISCORD_OWNER_ID),
                    remind_at_utc_str="2026-12-31 09:00:00",
                    message="Recurring check",
                    global_owner_id=GLOBAL_OWNER_ID,
                    delivery_platform="discord",
                )
                task_id = await db.create_agent_task("Delete recurring", "discord", str(DISCORD_OWNER_ID))
                _, c_dict, p_hash, _ = registry.validate_and_canonicalize("reminders_delete", {"reminder_id": str(r_del_all)})
                _, apr_id = await db.create_tool_call_and_approval(
                    task_id=task_id, tool_name="reminders_delete", risk_level="R2",
                    args_dict=c_dict, payload_hash=p_hash, code_summary="Hapus reminder",
                    requested_via="discord", requires_approval=True
                )
                b_dec = json.dumps({
                    "decision": "approved",
                    "payload_hash": p_hash,
                    "decided_by_external_id": str(DISCORD_OWNER_ID),
                    "platform": "discord",
                }).encode("utf-8")
                r_dec = await client.post(f"/v1/approvals/{apr_id}/decision", content=b_dec, headers=sign_hmac(b_dec))
                assert r_dec.status_code == 200
                print("[PASS] 04. Todo Commands & Approval Decision Flow Verified")

                # 5. Web Dashboard Login, CSRF, /chat/history, Google Revoke TOTP Guard
                r_login = await client.post("/v1/dashboard/login", json={
                    "username": os.environ["DASHBOARD_USERNAME"],
                    "password": os.environ["DASHBOARD_PASSWORD"],
                })
                assert r_login.status_code == 200
                csrf_headers = {"X-CSRF-Token": r_login.json()["csrf_token"]}
                r_hist = await client.get("/v1/dashboard/chat/history?limit=10", headers=csrf_headers)
                assert r_hist.status_code == 200 and r_hist.json()["active_persona"]["slug"] == "assistant"

                r_rev_no = await client.delete("/v1/dashboard/integrations/google", headers=csrf_headers)
                assert r_rev_no.status_code == 403
                totp_ok = generate_totp_code(DASHBOARD_TOTP_SECRET)
                r_rev_ok = await client.delete(
                    "/v1/dashboard/integrations/google",
                    headers={**csrf_headers, "X-TOTP-Code": totp_ok},
                )
                assert r_rev_ok.status_code == 200
                print("[PASS] 05. Web Login, PWA History & TOTP Guard Verified")

                # 6. FTS5 Memory & Code Extraction
                disp, atts = extract_code_attachment("Ini kode:\n```python\n" + "\n".join(f"x{i}={i}" for i in range(12)) + "\n```")
                assert len(atts) == 1 and atts[0]["filename"] == "output.py"
                mid = await db.add_memory("Mosquitto MQTT broker running on port 1883", kind="semantic")
                res_fts = await db.search_relevant_memories("Mosquitto broker", GLOBAL_OWNER_ID, limit=5)
                assert any(r["memory_id"] == mid for r in res_fts)
                print("[PASS] 06. FTS5 Memory & Code Attachment Verified")

                # 7. Built-in Personas (assistant, coach, engineer), CRUD & !persona Switch
                r_plist = await client.get("/v1/dashboard/personas", headers=csrf_headers)
                slugs = {p["slug"] for p in r_plist.json()["personas"]}
                assert {"assistant", "coach", "engineer"}.issubset(slugs)
                assert r_plist.json()["active_slug"] == "assistant"

                r_pcreate = await client.post("/v1/dashboard/personas", headers=csrf_headers, json={
                    "slug": "mentor",
                    "display_name": "Tech Mentor",
                    "description": "Sharp mentor",
                    "owner_prompt": "Reply calmly and sharply.",
                    "stranger_canned": ["Access denied."],
                    "busy_canned": ["Busy ({reason})."],
                    "fallback_reply": "Ready.",
                })
                assert r_pcreate.status_code == 200
                assert (await client.delete("/v1/dashboard/personas/assistant", headers=csrf_headers)).status_code == 400
                assert (await client.delete("/v1/dashboard/personas/mentor", headers=csrf_headers)).status_code == 200

                b_pswitch = json.dumps({
                    "platform": "discord",
                    "external_id": str(DISCORD_OWNER_ID),
                    "channel_id": "dm",
                    "message_id": f"pswitch_{time.time()}",
                    "text": f"{PREFIX}persona engineer",
                    "is_dm": True,
                    "is_mentioned": True,
                }).encode("utf-8")
                r_sw = await client.post("/v1/chat", content=b_pswitch, headers=sign_hmac(b_pswitch))
                assert r_sw.status_code == 200 and "Technical Engineer" in r_sw.json()["text"]
                print("[PASS] 07. Built-in Personas CRUD & !persona Switch Verified")

                # 8. Stranger Canned vs Context-Aware LLM Toggle & Isolation
                import core.llm as core_llm
                import core.api.routes as api_routes
                api_routes._stranger_last_llm_ts.clear()

                await client.post("/v1/dashboard/control", headers=csrf_headers, json={"action": "stranger_llm_on"})
                orig_gen = core_llm.llm_provider.generate
                captured = {}

                async def _mock_stranger(**kwargs):
                    captured.update(kwargs)
                    return "(ignore) Mau minta tolong gratisan? Tidak tahu diri, pergi sana.", False

                core_llm.llm_provider.generate = _mock_stranger
                try:
                    b_str = json.dumps({
                        "platform": "discord",
                        "external_id": "888888888888888888",
                        "channel_id": "dm",
                        "message_id": f"str_{time.time()}",
                        "text": "tolong kerjakan PR aku dong",
                        "is_dm": True,
                        "is_mentioned": True,
                    }).encode("utf-8")
                    r_str = await client.post("/v1/chat", content=b_str, headers=sign_hmac(b_str))
                    assert r_str.status_code == 200 and r_str.json()["mode"] == "STRANGER_LLM"
                    assert "ignore" not in r_str.json()["text"]
                    assert "<pesan_orang_asing>" in captured.get("user_prompt", "")
                finally:
                    core_llm.llm_provider.generate = orig_gen
                await client.post("/v1/dashboard/control", headers=csrf_headers, json={"action": "stranger_llm_off"})
                print("[PASS] 08. Stranger Canned/LLM Toggle & Isolation Verified")

                # 9. Schedules Parse/Create/Pause/Resume & MQTT !send
                r_parse = await client.post("/v1/reminders/parse", headers=csrf_headers, json={"text": "setiap hari jam 08:00 cek server"})
                assert r_parse.status_code == 200
                r_cr = await client.post("/v1/reminders", headers=csrf_headers, json={"rule": r_parse.json()["rule"], "confirmed": True})
                assert r_cr.status_code == 200

                tid_pub = await db.create_mqtt_topic({
                    "name": "Desk Lamp",
                    "topic_path": "home/lamp/cmd",
                    "direction": "publish_actuator",
                    "risk_level": "R0",
                    "allowed_commands": "ON,OFF",
                    "enabled": True,
                })
                from core.mqtt_service import mqtt_manager
                orig_pub = mqtt_manager.publish_actuator_command
                async def _mock_pub(t, p, actor="test"):
                    return True, f"Sent '{p}' ({actor})"
                mqtt_manager.publish_actuator_command = _mock_pub
                try:
                    b_send = json.dumps({
                        "platform": "discord",
                        "external_id": str(DISCORD_OWNER_ID),
                        "channel_id": "dm",
                        "message_id": f"send_{time.time()}",
                        "text": f"{PREFIX}send Desk Lamp ON",
                        "is_dm": True,
                        "is_mentioned": True,
                    }).encode("utf-8")
                    r_send = await client.post("/v1/chat", content=b_send, headers=sign_hmac(b_send))
                    assert r_send.status_code == 200 and "home/lamp/cmd" in r_send.json()["text"]
                finally:
                    mqtt_manager.publish_actuator_command = orig_pub
                    await db.delete_mqtt_topic(tid_pub)
                print("[PASS] 09. Schedules v2 & MQTT !send Verified")

                # 10. Multi-Model Gemini Switcher, Fallback & Live Logs API
                r_mod_get = await client.get("/v1/dashboard/models", headers=csrf_headers)
                assert r_mod_get.status_code == 200 and r_mod_get.json()["active_model"]
                r_mod_set = await client.post("/v1/dashboard/models", headers=csrf_headers, json={
                    "active_model": "gemini-3.5-flash-lite",
                    "fallback_models": ["gemini-2.5-flash-lite", "gemini-2.5-flash"],
                    "auto_fallback": True,
                })
                assert r_mod_set.status_code == 200 and r_mod_set.json()["active_model"] == "gemini-3.5-flash-lite"

                b_mod_cmd = json.dumps({
                    "platform": "discord",
                    "external_id": str(DISCORD_OWNER_ID),
                    "channel_id": "dm",
                    "message_id": f"mod_{time.time()}",
                    "text": f"{PREFIX}model gemini-2.5-flash-lite",
                    "is_dm": True,
                    "is_mentioned": True,
                }).encode("utf-8")
                r_mod_cmd = await client.post("/v1/chat", content=b_mod_cmd, headers=sign_hmac(b_mod_cmd))
                assert r_mod_cmd.status_code == 200 and "gemini-2.5-flash-lite" in r_mod_cmd.json()["text"]

                # Simulate primary model 404/429 and verify automatic fallback to next candidate
                from google.genai.errors import APIError
                called_models = []
                orig_client = core_llm.llm_provider._client
                class _FakeModels:
                    def generate_content(self, *, model, contents, config):
                        called_models.append(model)
                        if model == "gemini-2.5-flash-lite":
                            raise APIError(429, {"error": {"message": "429 RESOURCE_EXHAUSTED quota"}})
                        return type("_Resp", (), {"text": "Fallback OK", "candidates": []})()
                core_llm.llm_provider._client = type("_FakeClient", (), {"models": _FakeModels()})()
                try:
                    fb_res, fb_used = await core_llm.llm_provider.generate_content_with_fallback(
                        contents=[],
                        config=core_llm.types.GenerateContentConfig(max_output_tokens=32),
                    )
                    assert fb_res.text == "Fallback OK" and fb_used == "gemini-2.5-flash"
                    assert called_models == ["gemini-2.5-flash-lite", "gemini-2.5-flash"]
                finally:
                    core_llm.llm_provider._client = orig_client

                from core.log_buffer import append_log
                append_log("Simulated error check 403", level="ERROR", source="test")
                r_logs = await client.get("/v1/dashboard/logs?level=errors&limit=50", headers=csrf_headers)
                assert r_logs.status_code == 200 and any("Simulated error check 403" in l["message"] for l in r_logs.json()["logs"])
                print("[PASS] 10. Multi-Model Gemini Fallback & Live Logs API Verified")

                # 11. Safe Non-Destructive Updater (.env sync + Desktop module)
                from scripts.update import sync_env_preserving_existing
                import desktop_app
                env_ex = os.path.join(tmp_dir, ".env.example")
                env_cur = os.path.join(tmp_dir, ".env")
                with open(env_ex, "w", encoding="utf-8") as f:
                    f.write("BOT_NAME=MyPrivateBot\nGEMINI_API_KEY=\nNEW_FEATURE_FLAG=1\n")
                with open(env_cur, "w", encoding="utf-8") as f:
                    f.write("BOT_NAME=CustomUserBot\nGEMINI_API_KEY=real_secret_keep_me\n")
                added = sync_env_preserving_existing(env_path=env_cur, example_path=env_ex)
                assert added == ["NEW_FEATURE_FLAG"]
                merged = open(env_cur, "r", encoding="utf-8").read()
                assert "BOT_NAME=CustomUserBot" in merged and "GEMINI_API_KEY=real_secret_keep_me" in merged
                assert desktop_app._classify_line("ClientError: 403 PERMISSION_DENIED") == "ERROR"
                print("[PASS] 11. Safe .env Sync & Desktop Runner Helpers Verified")

                # 12. Telegram Owner Principal & Deterministic Commands
                b_tg_help = json.dumps({
                    "platform": "telegram",
                    "external_id": "777888999",
                    "channel_id": "777888999",
                    "message_id": f"tg_help_{time.time()}",
                    "text": f"{PREFIX}help",
                    "is_dm": True,
                    "is_mentioned": True,
                }).encode("utf-8")
                r_tg_help = await client.post("/v1/chat", content=b_tg_help, headers=sign_hmac(b_tg_help))
                assert r_tg_help.status_code == 200 and f"{PREFIX}money" in r_tg_help.json()["text"]
                print("[PASS] 12. Telegram Owner Principal & Command Routing Verified")

                # 13. Web Bot Settings API (TOTP Guard + Temp .env Upsert) & /user-custom.css
                import core.api.dashboard_routes as dash_routes
                import core.config as core_cfg
                orig_env_path = dash_routes.ENV_PATH
                tmp_bot_env = os.path.join(tmp_dir, "bot_settings.env")
                with open(tmp_bot_env, "w", encoding="utf-8") as f:
                    f.write("BOT_NAME=MyPrivateBot\nPREFIX=!\n")
                dash_routes.ENV_PATH = tmp_bot_env
                core_cfg.ENV_PATH = tmp_bot_env
                try:
                    r_bget = await client.get("/v1/dashboard/settings/bots", headers=csrf_headers)
                    assert r_bget.status_code == 200 and "runtime" in r_bget.json()

                    r_bad_totp = await client.post("/v1/dashboard/settings/bots", headers=csrf_headers, json={
                        "totp_code": "000000",
                        "telegram_bot_token": "999999:dummy-tg-token",
                        "restart_adapters": False,
                    })
                    assert r_bad_totp.status_code == 403

                    r_good_totp = await client.post("/v1/dashboard/settings/bots", headers=csrf_headers, json={
                        "totp_code": generate_totp_code(DASHBOARD_TOTP_SECRET),
                        "telegram_bot_token": "999999:dummy-tg-token-abc123",
                        "telegram_owner_id": "555666777",
                        "restart_adapters": False,
                    })
                    assert r_good_totp.status_code == 200
                    assert "TELEGRAM_BOT_TOKEN" in r_good_totp.json()["changed_keys"]
                    env_written = open(tmp_bot_env, "r", encoding="utf-8").read()
                    assert "TELEGRAM_BOT_TOKEN=999999:dummy-tg-token-abc123" in env_written
                finally:
                    dash_routes.ENV_PATH = orig_env_path
                    core_cfg.ENV_PATH = orig_env_path

                r_css = await client.get("/user-custom.css")
                assert r_css.status_code == 200 and "text/css" in r_css.headers.get("content-type", "")
                print("[PASS] 13. Web Bot Settings TOTP API & /user-custom.css Verified")

                # 14. Email Preview Edit & Approval Flow
                t_em = await db.create_agent_task("Send email draft", "web", "owner_dashboard", status="awaiting_approval")
                em_args = {
                    "to_email": "alice@example.com",
                    "subject": "Initial Subject",
                    "body_text": "Initial email body content.",
                }
                _, c_em, h_em, sum_em = registry.validate_and_canonicalize("gmail_send_email", em_args)
                _, apr_em = await db.create_tool_call_and_approval(
                    task_id=t_em, tool_name="gmail_send_email", risk_level="R2",
                    args_dict=c_em, payload_hash=h_em, code_summary=sum_em,
                    requested_via="web_dashboard", requires_approval=True,
                )
                r_edit = await client.post(f"/v1/dashboard/approvals/{apr_em}/edit", headers=csrf_headers, json={
                    "subject": "Updated Subject",
                    "body_text": "Corrected email body before sending.",
                })
                assert r_edit.status_code == 200 and r_edit.json()["args"]["subject"] == "Updated Subject"
                new_hash = r_edit.json()["payload_hash"]
                assert new_hash != h_em
                await client.post(f"/v1/dashboard/approvals/{apr_em}/decision", headers=csrf_headers, json={
                    "decision": "reject",
                    "payload_hash": new_hash,
                })
                print("[PASS] 14. Email Draft Preview & Edit Revision Verified")

                # 15. Pro Finance API & SI-16 Guard
                r_si16 = await client.get("/v1/finance/summary", headers={**csrf_headers, **sign_hmac(b"")})
                assert r_si16.status_code == 403

                r_facc = await client.post("/v1/finance/accounts", headers=csrf_headers, json={
                    "action": "save", "name": "TestBank", "type": "bank", "opening_balance_raw": "1000000"
                })
                assert r_facc.status_code == 200
                acc_id = r_facc.json()["account"]["account_id"]

                r_fsum0 = await client.get("/v1/finance/summary", headers=csrf_headers)
                assert r_fsum0.status_code == 200
                exp_cat = next(c for c in r_fsum0.json()["categories"] if c["kind"] in ("expense", "both"))

                r_ftx = await client.post("/v1/finance/transactions", headers=csrf_headers, json={
                    "kind": "expense", "amount_raw": "50000", "account_id": acc_id,
                    "category_id": exp_cat["category_id"], "note": "Lunch test"
                })
                assert r_ftx.status_code == 200

                r_fbud = await client.post("/v1/finance/budgets", headers=csrf_headers, json={
                    "category_id": exp_cat["category_id"], "monthly_limit_raw": "500000"
                })
                assert r_fbud.status_code == 200

                r_frec = await client.post("/v1/finance/recurring", headers=csrf_headers, json={
                    "title": "Internet", "kind": "expense", "amount_raw": "300000",
                    "account_id": acc_id, "category_id": exp_cat["category_id"], "day_of_month": 5
                })
                assert r_frec.status_code == 200

                r_fgoal = await client.post("/v1/finance/goals", headers=csrf_headers, json={
                    "name": "Emergency Fund", "target_raw": "5000000", "current_raw": "1000000"
                })
                assert r_fgoal.status_code == 200

                r_flist = await client.get("/v1/finance/transactions?q=Lunch", headers=csrf_headers)
                assert r_flist.status_code == 200 and len(r_flist.json()["transactions"]) >= 1

                r_csv_no = await client.get("/v1/finance/export.csv", headers=csrf_headers)
                assert r_csv_no.status_code == 403
                r_csv_ok = await client.get(
                    "/v1/finance/export.csv",
                    headers={**csrf_headers, "X-TOTP-Code": generate_totp_code(DASHBOARD_TOTP_SECRET)},
                )
                assert r_csv_ok.status_code == 200 and "Lunch test" in r_csv_ok.text
                print("[PASS] 15. Pro Finance API, SI-16 Guard, Budgets/Goals/CSV Verified")

                # 16. Editable Agenda Templates, Web Schedule Edit, Grounded Briefing, Persona System Copy & Desktop Test Popup
                r_ag_tpl = await client.post("/v1/agenda/template", headers=csrf_headers, json={
                    "empty_template": "Agenda {label}: tidak ada agenda tercatat.",
                    "header_template": "Ringkasan Terjadwal ({label}):",
                })
                assert r_ag_tpl.status_code == 200 and "Ringkasan Terjadwal" in r_ag_tpl.json()["header_template"]
                r_ag_txt = await client.get("/v1/agenda?range_spec=hari%20ini", headers=csrf_headers)
                assert r_ag_txt.status_code == 200 and ("tidak ada agenda tercatat" in r_ag_txt.json()["agenda_text"] or "Ringkasan Terjadwal" in r_ag_txt.json()["agenda_text"])
                await client.post("/v1/agenda/template", headers=csrf_headers, json={"reset_default": True})

                # Web PATCH /v1/reminders/{id}
                r_rem_cre = await client.post("/v1/reminders", headers=csrf_headers, json={
                    "confirmed": True,
                    "rule": {"kind": "reminder", "title": "Rapat Awal", "freq": "daily", "start_time": "08:00"},
                })
                assert r_rem_cre.status_code == 200
                web_rid = r_rem_cre.json()["reminder_id"]
                r_rem_ed = await client.patch(f"/v1/reminders/{web_rid}", headers=csrf_headers, json={
                    "message": "Rapat Revisi",
                    "start_time": "08:45",
                })
                assert r_rem_ed.status_code == 200 and "Rapat Revisi" in r_rem_ed.json()["summary"]
                await client.delete(f"/v1/reminders/{web_rid}", headers=csrf_headers)

                # Grounded Morning Briefing + persona-aware busy expiry copy
                import core.scheduler as core_sched
                await db.add_todo(title="Cek backup harian server", project="Ops", priority="high")
                captured_brief = {}
                orig_b_gen = core_sched.llm_provider.generate

                async def _mock_brief_gen(**kwargs):
                    captured_brief.update(kwargs)
                    return ("Fokus utama hari ini: Cek backup harian server.", False)

                core_sched.llm_provider.generate = _mock_brief_gen
                try:
                    res_b = await core_sched.execute_proactive_rule_dict(
                        {
                            "rule_id": None,
                            "name": "Briefing Pagi",
                            "trigger_type": "schedule",
                            "context_prompt": "Sapa singkat lalu beri ringkasan.",
                            "include_briefing_card": True,
                        },
                        force_test=True,
                    )
                finally:
                    core_sched.llm_provider.generate = orig_b_gen
                assert "<data_asli_hari_ini>" in captured_brief.get("user_prompt", "")
                assert "Cek backup harian server" in captured_brief.get("user_prompt", "")
                assert "DILARANG KERAS mengarang" in captured_brief.get("user_prompt", "")
                assert "Cek backup harian server" in (res_b.get("message") or "")

                await db.set_active_persona("coach")
                await db.fetch_and_mark_desktop_outbox(limit=50)
                await core_sched.expire_busy_mode()
                coach_out = await db.fetch_and_mark_desktop_outbox(limit=10)
                assert any("prioritas" in (row.get("content") or "").lower() for row in coach_out)
                await db.set_active_persona("assistant")

                # Desktop test-popup button backend
                r_dtp = await client.post("/v1/dashboard/desktop/test-popup", headers=csrf_headers)
                assert r_dtp.status_code == 200 and r_dtp.json().get("status") == "queued"
                dtp_out = await db.fetch_and_mark_desktop_outbox(limit=10)
                assert any((row.get("meta") or {}).get("popup") is True and "pop-up" in (row.get("content") or "").lower() for row in dtp_out)
                print("[PASS] 16. Editable Agenda Templates, Web Schedule Edit, Grounded Briefing & Desktop Test Popup Verified")

                # 17. Deterministic Command Persistence & Sensitive Command Exclusion (SI-12)
                from core.api.routes import PREFIX as _cmd_prefix
                r_cmd_help = await client.post(
                    "/v1/dashboard/chat",
                    headers=csrf_headers,
                    json={"text": f"{_cmd_prefix}help"},
                )
                assert r_cmd_help.status_code == 200 and r_cmd_help.json().get("mode") == "COMMAND"
                r_cmd_status = await client.post(
                    "/v1/dashboard/chat",
                    headers=csrf_headers,
                    json={"text": f"{_cmd_prefix}status"},
                )
                assert r_cmd_status.status_code == 200 and r_cmd_status.json().get("mode") == "COMMAND"

                r_hist_cmd = await client.get("/v1/dashboard/chat/history?limit=20", headers=csrf_headers)
                assert r_hist_cmd.status_code == 200
                hist_contents = [m.get("content", "") for m in r_hist_cmd.json().get("messages", [])]
                assert f"{_cmd_prefix}help" in hist_contents
                assert f"{_cmd_prefix}status" in hist_contents
                assert any("Daftar Perintah" in c for c in hist_contents)

                r_cmd_fin = await client.post(
                    "/v1/dashboard/chat",
                    headers=csrf_headers,
                    json={"text": f"{_cmd_prefix}income 887766 cmd_leak_guard cash"},
                )
                assert r_cmd_fin.status_code == 200 and r_cmd_fin.json().get("mode") == "FINANCE_REDACTED"
                r_cmd_pair = await client.post(
                    "/v1/dashboard/chat",
                    headers=csrf_headers,
                    json={"text": f"{_cmd_prefix}pair"},
                )
                assert r_cmd_pair.status_code == 200 and r_cmd_pair.json().get("mode") == "COMMAND"

                import sqlite3
                with sqlite3.connect(db.DB_PATH) as conn_chk:
                    all_msgs = "\n".join(r[0] for r in conn_chk.execute("SELECT content FROM messages").fetchall() if r[0])
                assert "887766" not in all_msgs and "cmd_leak_guard" not in all_msgs
                assert "Kode Pairing Satu-Kali" not in all_msgs
                print("[PASS] 17. Deterministic Command Persistence & Sensitive Command Exclusion Verified")

                # 18. schedule_create LLM Cron / Alias Coercion & Strict Pre-Validation
                from core.tools import registry as _tool_reg
                llm_rule_payload = json.dumps({
                    "title": "Mengisi absen di Monev MagangHub",
                    "cron_expr": "50 4 * * 1-5",
                    "target": "reminder",
                    "mode": "nag",
                    "payload": "Mengisi absen di Monev MagangHub",
                })
                _, c_sched, p_hash_sched, s_sched = _tool_reg.validate_and_canonicalize(
                    "schedule_create", {"rule_json": llm_rule_payload}
                )
                canon_obj = json.loads(c_sched["rule_json"])
                assert canon_obj["kind"] == "nag"
                assert canon_obj["freq"] == "weekly"
                assert canon_obj["by_weekday"] == [0, 1, 2, 3, 4]
                assert canon_obj["start_time"] == "04:50"
                assert "Senin" in s_sched and "04:50" in s_sched

                bad_rejected = False
                try:
                    _tool_reg.validate_and_canonicalize("schedule_create", {"rule_json": '{"unknown_bad": 1}'})
                except Exception:
                    bad_rejected = True
                assert bad_rejected

                tid_s = await db.create_agent_task("Buat jadwal cron LLM", "web", "owner_dashboard")
                _, apr_sched = await db.create_tool_call_and_approval(
                    task_id=tid_s,
                    tool_name="schedule_create",
                    risk_level="R2",
                    args_dict=c_sched,
                    payload_hash=p_hash_sched,
                    code_summary=s_sched,
                    requested_via="web",
                    requires_approval=True,
                )
                r_apr_sched = await client.post(
                    f"/v1/dashboard/approvals/{apr_sched}/decision",
                    headers=csrf_headers,
                    json={"decision": "approve", "payload_hash": p_hash_sched},
                )
                assert r_apr_sched.status_code == 200
                print("[PASS] 18. schedule_create Cron/Alias Coercion & Pre-Validation Verified")

                # 19. Social Platform Plain Natural Formatting (Telegram / Discord)
                from core.llm import sanitize_social_chat_text
                sample_raw = (
                    "### Ringkasan\n"
                    "**Penting:** Pukul 16.50 WIB, *kawan*—ingat _satu_ hal. "
                    "Jadwal Senin–Jumat, don’t forget c'est `my_var` & 2 * 3 "
                    "https://example.com/path_one?a=1.\n\n"
                    "```python\nx = 2 * 3  # _keep_\n```"
                )
                sample_clean = sanitize_social_chat_text(sample_raw)
                assert "**" not in sample_clean and "*kawan*" not in sample_clean
                assert "_satu_" not in sample_clean and "###" not in sample_clean
                assert "—" not in sample_clean and "–" not in sample_clean
                assert "kawan, ingat satu hal" in sample_clean
                assert "Senin-Jumat" in sample_clean
                assert "don't forget c'est `my_var` & 2 * 3" in sample_clean
                assert "https://example.com/path_one?a=1" in sample_clean
                assert "x = 2 * 3  # _keep_" in sample_clean

                import core.api.routes as core_routes
                orig_turn_19 = core_routes.run_owner_agent_turn
                captured_sys_19 = {}

                async def _mock_social_turn(**kwargs):
                    captured_sys_19["sys"] = kwargs.get("system_instruction", "")
                    return ("**Santai aja**, *mon cher*—aku udah beresin. Don’t worry, c'est bon.", False, [], None)

                core_routes.run_owner_agent_turn = _mock_social_turn
                try:
                    b_dc = json.dumps({
                        "platform": "discord",
                        "external_id": str(DISCORD_OWNER_ID),
                        "channel_id": "dc_chan_19",
                        "message_id": "msg_dc_19",
                        "text": "gimana kabar hari ini?",
                        "is_dm": True,
                        "is_mentioned": True,
                    }).encode("utf-8")
                    r_dc_19 = await client.post("/v1/chat", content=b_dc, headers=sign_hmac(b_dc))
                    assert r_dc_19.status_code == 200
                    dc_txt = r_dc_19.json()["text"]
                    assert "**" not in dc_txt and "*mon cher*" not in dc_txt and "—" not in dc_txt
                    assert "Santai aja, mon cher, aku udah beresin. Don't worry, c'est bon." == dc_txt
                    assert "[FORMAT PLATFORM SOSIAL" in captured_sys_19.get("sys", "")
                finally:
                    core_routes.run_owner_agent_turn = orig_turn_19

                await db.enqueue_outbox("telegram", "777888999", "Pengingat: **Minum air** — Senin–Jumat")
                r_ob_tg = await client.get("/v1/outbox/poll?platform=telegram", headers=sign_hmac(b""))
                assert r_ob_tg.status_code == 200
                tg_msgs = [m["content"] for m in r_ob_tg.json()["messages"]]
                assert any("**" not in m and "—" not in m and "Minum air, Senin-Jumat" in m for m in tg_msgs)
                print("[PASS] 19. Social Platform Natural Formatting & Anti-Markdown Sanitizer Verified")

            print("=====================================================================")
            print("   ALL 19 MYPRIVATEBOT CORE VERIFICATION CHECKS PASSED!              ")
            print("=====================================================================")
        finally:
            db.DB_PATH = old_db_path


if __name__ == "__main__":
    asyncio.run(run_core_tests())
