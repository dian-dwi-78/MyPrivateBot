import os
import subprocess
import sys
import threading
import time
from typing import Dict, Optional

from dotenv import dotenv_values

from core.config import BASE_DIR, ENV_PATH, MPB_MANAGED_ADAPTERS


ADAPTER_SPECS: Dict[str, dict] = {
    "discord": {
        "label": "Discord Bot",
        "script": os.path.join(BASE_DIR, "adapters", "discord_bot", "bot.py"),
        "token_key": "DISCORD_TOKEN",
        "owner_key": "DISCORD_OWNER_ID",
        "placeholder_hint": "your_discord",
    },
    "telegram": {
        "label": "Telegram Bot",
        "script": os.path.join(BASE_DIR, "adapters", "telegram_bot", "bot.py"),
        "token_key": "TELEGRAM_BOT_TOKEN",
        "owner_key": "TELEGRAM_OWNER_ID",
        "placeholder_hint": "your_telegram",
    },
}


def _is_token_configured(value: str, placeholder_hint: str) -> bool:
    clean = (value or "").strip()
    if not clean:
        return False
    if placeholder_hint and placeholder_hint in clean.lower():
        return False
    return True


def _read_live_env() -> Dict[str, str]:
    merged = dict(os.environ)
    if os.path.isfile(ENV_PATH):
        for k, v in dotenv_values(ENV_PATH).items():
            if v is not None:
                merged[k] = str(v)
    return merged


class AdapterProcessManager:
    """Supervises optional Discord and Telegram adapter child processes when MPB_MANAGED_ADAPTERS=1."""

    def __init__(self):
        self._lock = threading.Lock()
        self._procs: Dict[str, Optional[subprocess.Popen]] = {"discord": None, "telegram": None}
        self._started_at: Dict[str, Optional[float]] = {"discord": None, "telegram": None}
        self._last_error: Dict[str, str] = {"discord": "", "telegram": ""}
        self._stop_requested: Dict[str, bool] = {"discord": False, "telegram": False}

    def is_managed(self) -> bool:
        return bool(MPB_MANAGED_ADAPTERS)

    def _pump_output(self, platform: str, proc: subprocess.Popen) -> None:
        tag = platform.upper()
        last_line = ""
        try:
            if proc.stdout is not None:
                for raw in proc.stdout:
                    line = raw.rstrip("\r\n")
                    if line:
                        last_line = line
                        print(f"[{tag}] {line}", flush=True)
        except Exception as exc:
            print(f"[{tag}] stream error: {exc}", flush=True)
        finally:
            rc = proc.poll()
            with self._lock:
                stopped_intentionally = self._stop_requested.get(platform, False)
                if rc is not None and rc != 0 and not stopped_intentionally:
                    self._last_error[platform] = f"Exited (code {rc}): {last_line[:160]}" if last_line else f"Exited (code {rc})"

    def _stop_proc_locked(self, platform: str) -> None:
        self._stop_requested[platform] = True
        proc = self._procs.get(platform)
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=4.0)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        self._procs[platform] = None
        self._started_at[platform] = None

    def start(self, platform: str) -> dict:
        if platform not in ADAPTER_SPECS:
            return {"ok": False, "error": f"Unknown adapter '{platform}'."}
        if not self.is_managed():
            return {"ok": False, "error": "Adapters are externally supervised (MPB_MANAGED_ADAPTERS=0)."}

        spec = ADAPTER_SPECS[platform]
        if not os.path.isfile(spec["script"]):
            return {"ok": False, "error": f"Adapter script missing: {spec['script']}"}

        env = _read_live_env()
        token_val = env.get(spec["token_key"], "")
        if not _is_token_configured(token_val, spec["placeholder_hint"]):
            return {"ok": False, "error": f"{spec['token_key']} is not configured in .env."}

        env["PYTHONUNBUFFERED"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONPATH"] = BASE_DIR + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")

        popen_kwargs: dict = {
            "cwd": BASE_DIR,
            "env": env,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.STDOUT,
            "text": True,
            "encoding": "utf-8",
            "errors": "replace",
            "bufsize": 1,
        }
        if sys.platform == "win32":
            popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)

        with self._lock:
            existing = self._procs.get(platform)
            if existing is not None and existing.poll() is None:
                return {"ok": True, "already_running": True, "pid": existing.pid}

            self._stop_requested[platform] = False
            self._last_error[platform] = ""
            py = sys.executable
            if sys.platform == "win32" and py.lower().endswith("pythonw.exe"):
                candidate = py[:-11] + "python.exe"
                if os.path.isfile(candidate):
                    py = candidate

            proc = subprocess.Popen([py, spec["script"]], **popen_kwargs)
            self._procs[platform] = proc
            self._started_at[platform] = time.time()
            threading.Thread(target=self._pump_output, args=(platform, proc), daemon=True).start()
            return {"ok": True, "pid": proc.pid}

    def stop(self, platform: str) -> dict:
        if platform not in ADAPTER_SPECS:
            return {"ok": False, "error": f"Unknown adapter '{platform}'."}
        if not self.is_managed():
            return {"ok": False, "error": "Adapters are externally supervised (MPB_MANAGED_ADAPTERS=0)."}
        with self._lock:
            self._stop_proc_locked(platform)
        return {"ok": True}

    def restart(self, platform: str) -> dict:
        if platform not in ADAPTER_SPECS:
            return {"ok": False, "error": f"Unknown adapter '{platform}'."}
        if not self.is_managed():
            return {"ok": False, "error": "Adapters are externally supervised (MPB_MANAGED_ADAPTERS=0)."}
        with self._lock:
            self._stop_proc_locked(platform)
        return self.start(platform)

    def start_enabled(self) -> None:
        if not self.is_managed():
            return
        env = _read_live_env()
        for platform, spec in ADAPTER_SPECS.items():
            if _is_token_configured(env.get(spec["token_key"], ""), spec["placeholder_hint"]):
                res = self.start(platform)
                if res.get("ok"):
                    print(f"[ADAPTER MANAGER] Started {spec['label']} (pid={res.get('pid')}).")
                else:
                    print(f"[ADAPTER MANAGER] {spec['label']} failed to start: {res.get('error')}")
            else:
                print(f"[ADAPTER MANAGER] {spec['label']} skipped ({spec['token_key']} not set).")

    def sync_from_env(self) -> None:
        """Stop adapters whose token was cleared; restart or start configured adapters."""
        if not self.is_managed():
            return
        env = _read_live_env()
        for platform, spec in ADAPTER_SPECS.items():
            configured = _is_token_configured(env.get(spec["token_key"], ""), spec["placeholder_hint"])
            if configured:
                self.restart(platform)
            else:
                self.stop(platform)

    def stop_all(self) -> None:
        with self._lock:
            for platform in list(self._procs.keys()):
                self._stop_proc_locked(platform)

    def status(self) -> dict:
        env = _read_live_env()
        out: dict = {
            "managed": self.is_managed(),
            "adapters": {},
        }
        with self._lock:
            for platform, spec in ADAPTER_SPECS.items():
                configured = _is_token_configured(env.get(spec["token_key"], ""), spec["placeholder_hint"])
                proc = self._procs.get(platform)
                running = proc is not None and proc.poll() is None
                pid = proc.pid if running and proc is not None else None
                started_at = self._started_at.get(platform) if running else None
                uptime_sec = int(max(0, time.time() - started_at)) if started_at else 0
                if not self.is_managed():
                    state = "external" if configured else "unconfigured"
                elif running:
                    state = "running"
                elif self._last_error.get(platform):
                    state = "error"
                elif configured:
                    state = "stopped"
                else:
                    state = "unconfigured"
                out["adapters"][platform] = {
                    "label": spec["label"],
                    "configured": configured,
                    "running": running,
                    "pid": pid,
                    "uptime_sec": uptime_sec,
                    "state": state,
                    "last_error": self._last_error.get(platform, ""),
                }
        return out


adapter_manager = AdapterProcessManager()
