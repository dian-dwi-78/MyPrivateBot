#!/usr/bin/env python3
"""
Cross-platform launcher for MyPrivateBot (Windows & Linux/macOS).
Starts the FastAPI Core (+ Web Control Plane / PWA) and optionally the Discord Adapter.
"""

import asyncio
import os
import signal
import subprocess
import sys
import time
import urllib.request

from dotenv import load_dotenv

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(BASE_DIR, ".env"))

if sys.platform == "win32" and hasattr(asyncio, "WindowsSelectorEventLoopPolicy"):
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())


def _wait_for_core_ready(url: str, timeout_sec: float = 20.0) -> bool:
    deadline = time.monotonic() + timeout_sec
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=1.5) as resp:
                if resp.status == 200:
                    return True
        except Exception:
            time.sleep(0.4)
    return False


def main() -> int:
    bot_name = os.getenv("BOT_NAME", "MyPrivateBot").strip() or "MyPrivateBot"
    host = os.getenv("CORE_HOST", "127.0.0.1").strip() or "127.0.0.1"
    port = int(os.getenv("CORE_PORT", "8000"))

    if not os.path.isfile(os.path.join(BASE_DIR, ".env")):
        print("[WARN] .env not found. Run `python scripts/setup.py` first to generate secrets and configure keys.")

    env = os.environ.copy()
    env.setdefault("MPB_MANAGED_ADAPTERS", "1")
    env["PYTHONPATH"] = BASE_DIR + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")

    core_proc = subprocess.Popen([sys.executable, "-m", "core.main"], cwd=BASE_DIR, env=env)

    def _shutdown(*_args):
        if core_proc is not None and core_proc.poll() is None:
            core_proc.terminate()

    signal.signal(signal.SIGINT, _shutdown)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _shutdown)

    try:
        health_url = f"http://{'127.0.0.1' if host == '0.0.0.0' else host}:{port}/v1/health"
        if _wait_for_core_ready(health_url, timeout_sec=20.0):
            print(f"[{bot_name}] Web Control Plane : http://{'127.0.0.1' if host == '0.0.0.0' else host}:{port}/")
            print(f"[{bot_name}] PWA Focus Chat    : http://{'127.0.0.1' if host == '0.0.0.0' else host}:{port}/chat")

        while core_proc.poll() is None:
            time.sleep(0.5)
        return core_proc.returncode or 0
    except KeyboardInterrupt:
        _shutdown()
        return 0
    finally:
        if core_proc is not None and core_proc.poll() is None:
            core_proc.terminate()
            try:
                core_proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                core_proc.kill()


if __name__ == "__main__":
    raise SystemExit(main())
