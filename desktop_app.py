#!/usr/bin/env python3
"""
Cross-platform Desktop Launcher for MyPrivateBot.
Runs the FastAPI Core (+ optional Discord adapter) in the background with:
- System Tray menu (Windows/desktop with pystray + pillow)
- Live Log & Error viewer window (Tkinter, color-coded INFO / WARN / ERROR)
- Auto-launch browser to the Web Control Plane or PWA Focus Chat
"""

import argparse
import collections
import datetime
import hashlib
import hmac
import json
import os
import re
import secrets
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from typing import Deque, List, Optional, Tuple

from dotenv import load_dotenv

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
LOG_DIR = os.path.join(BASE_DIR, "logs")
LOG_FILE = os.path.join(LOG_DIR, "myprivatebot.log")
ICON_PATH = os.path.join(BASE_DIR, "assets", "myprivatebot.ico")


def _load_runtime_env() -> Tuple[str, str, int, str]:
    load_dotenv(os.path.join(BASE_DIR, ".env"), override=True)
    bot_name = os.getenv("BOT_NAME", "MyPrivateBot").strip() or "MyPrivateBot"
    host = os.getenv("CORE_HOST", "127.0.0.1").strip() or "127.0.0.1"
    port = int(os.getenv("CORE_PORT", "8000"))
    discord_token = os.getenv("DISCORD_TOKEN", "").strip()
    return bot_name, host, port, discord_token


def _display_host(host: str) -> str:
    return "127.0.0.1" if host in ("0.0.0.0", "") else host


def _is_core_healthy(url: str, timeout: float = 1.2) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return resp.status == 200
    except Exception:
        return False


def _classify_line(line: str) -> str:
    low = line.lower()
    if (
        "traceback" in low
        or "error" in low
        or "exception" in low
        or "critical:" in low
        or "clienterror" in low
        or "permission_denied" in low
        or " 500 " in low
        or " 403 " in low
    ):
        return "ERROR"
    if "warn" in low or "fallback" in low or " 429 " in low or " 404 " in low or " 401 " in low:
        return "WARN"
    return "INFO"


def _build_tray_pil_image(size: int = 64):
    from PIL import Image, ImageDraw

    if os.path.isfile(ICON_PATH):
        try:
            return Image.open(ICON_PATH).convert("RGBA")
        except Exception:
            pass

    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    pad = max(2, size // 16)
    draw.ellipse([pad, pad, size - pad, size - pad], fill=(6, 182, 212, 255))
    cx, cy = size / 2, size / 2
    r_outer = size * 0.28
    r_inner = size * 0.11
    import math
    pts = []
    for i in range(10):
        ang = math.radians(-90 + i * 36)
        r = r_outer if i % 2 == 0 else r_inner
        pts.append((cx + r * math.cos(ang), cy + r * math.sin(ang)))
    draw.polygon(pts, fill=(255, 255, 255, 255))
    return img


class ManagedServerRunner:
    """Manages core.main and optional Discord adapter subprocesses with live log capture."""

    def __init__(self, max_lines: int = 2500):
        self._lock = threading.Lock()
        self._lines: Deque[Tuple[str, str]] = collections.deque(maxlen=max_lines)
        self._core_proc: Optional[subprocess.Popen] = None
        self._discord_proc: Optional[subprocess.Popen] = None
        self._stopping = False
        self._seq = 0
        self.on_early_crash = None

        os.makedirs(LOG_DIR, exist_ok=True)
        if os.path.isfile(LOG_FILE) and os.path.getsize(LOG_FILE) > 2 * 1024 * 1024:
            try:
                os.replace(LOG_FILE, LOG_FILE + ".old")
            except OSError:
                pass

    def append(self, text: str, force_level: Optional[str] = None) -> None:
        clean = (text or "").rstrip("\r\n")
        if not clean:
            return
        lvl = force_level or _classify_line(clean)
        ts = datetime.datetime.now().strftime("%H:%M:%S")
        formatted = f"[{ts}] [{lvl}] {clean}"
        with self._lock:
            self._seq += 1
            self._lines.append((lvl, formatted))
        try:
            with open(LOG_FILE, "a", encoding="utf-8", errors="replace") as f:
                f.write(formatted + "\n")
        except Exception:
            pass

    def snapshot(self, only_errors: bool = False) -> Tuple[int, List[Tuple[str, str]]]:
        with self._lock:
            seq = self._seq
            items = list(self._lines)
        if only_errors:
            items = [it for it in items if it[0] in ("ERROR", "WARN")]
        return seq, items

    def _popen_kwargs(self) -> dict:
        env = os.environ.copy()
        env.setdefault("MPB_MANAGED_ADAPTERS", "1")
        env["PYTHONUNBUFFERED"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONPATH"] = BASE_DIR + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
        kwargs = {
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
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        return kwargs

    def _python_exec(self) -> str:
        # Prefer python.exe inside same venv instead of pythonw.exe for child workers
        exe = sys.executable
        if sys.platform == "win32" and exe.lower().endswith("pythonw.exe"):
            candidate = exe[:-11] + "python.exe"
            if os.path.isfile(candidate):
                return candidate
        return exe

    def _pump_stream(self, proc: subprocess.Popen, tag: str) -> None:
        try:
            assert proc.stdout is not None
            for raw_line in proc.stdout:
                self.append(f"[{tag}] {raw_line.rstrip()}")
        except Exception as e:
            self.append(f"[{tag}] Log stream ended: {e}", force_level="WARN")

    def start(self, open_browser_on_ready: bool = True, start_route: str = "/") -> None:
        self._stopping = False
        bot_name, host, port, _discord_token = _load_runtime_env()
        disp_host = _display_host(host)
        health_url = f"http://{disp_host}:{port}/v1/health"
        target_url = f"http://{disp_host}:{port}{start_route}"

        if _is_core_healthy(health_url):
            self.append(f"{bot_name} already running at {target_url}; opening browser.", force_level="INFO")
            if open_browser_on_ready:
                webbrowser.open(target_url)
            return

        py = self._python_exec()
        self.append(f"Starting {bot_name} Core ({py} -m core.main)...", force_level="INFO")
        self._core_proc = subprocess.Popen([py, "-m", "core.main"], **self._popen_kwargs())
        threading.Thread(target=self._pump_stream, args=(self._core_proc, "CORE"), daemon=True).start()

        def _wait_and_launch():
            deadline = time.monotonic() + 25.0
            ready = False
            while time.monotonic() < deadline and not self._stopping:
                if self._core_proc and self._core_proc.poll() is not None:
                    self.append(f"Core exited prematurely with code {self._core_proc.returncode}.", force_level="ERROR")
                    if self.on_early_crash:
                        self.on_early_crash()
                    return
                if _is_core_healthy(health_url):
                    ready = True
                    break
                time.sleep(0.4)

            if not ready:
                self.append("Core did not pass /v1/health within 25s.", force_level="ERROR")
                if self.on_early_crash:
                    self.on_early_crash()
                return

            self.append(f"Core online: http://{disp_host}:{port}/", force_level="INFO")
            if open_browser_on_ready:
                webbrowser.open(target_url)

        threading.Thread(target=_wait_and_launch, daemon=True).start()

    def stop(self) -> None:
        self._stopping = True
        for proc in (self._discord_proc, self._core_proc):
            if proc is not None and proc.poll() is None:
                try:
                    proc.terminate()
                    proc.wait(timeout=4)
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass
        self._discord_proc = None
        self._core_proc = None

    def restart(self) -> None:
        self.append("Restarting server...", force_level="WARN")
        self.stop()
        time.sleep(0.6)
        self.start(open_browser_on_ready=False)


class DesktopLogGUI:
    """Tkinter Live Log & Control Window paired with optional System Tray icon."""

    def __init__(self, runner: ManagedServerRunner, bot_name: str, base_url: str, start_hidden: bool = True):
        import tkinter as tk
        from tkinter import scrolledtext

        self.tk = tk
        self.runner = runner
        self.bot_name = bot_name
        self.base_url = base_url
        self._last_seq = -1
        self._only_errors = False
        self._tray_icon = None
        self._popup_win = None
        self._popup_stop = threading.Event()

        self.root = tk.Tk()
        self.root.title(f"{bot_name} — Live Logs & Server Control")
        self.root.geometry("920x560")
        self.root.configure(bg="#0F172A")
        if os.path.isfile(ICON_PATH) and sys.platform == "win32":
            try:
                self.root.iconbitmap(ICON_PATH)
            except Exception:
                pass

        # Toolbar
        bar = tk.Frame(self.root, bg="#1E293B", padx=10, pady=8)
        bar.pack(fill=tk.X)

        tk.Button(bar, text="Open Web Dashboard", command=self.open_dashboard, bg="#06B6D4", fg="#FFFFFF", relief=tk.FLAT, padx=10, pady=4).pack(side=tk.LEFT, padx=(0, 6))
        tk.Button(bar, text="Open Focus Chat (/chat)", command=self.open_chat, bg="#0891B2", fg="#FFFFFF", relief=tk.FLAT, padx=10, pady=4).pack(side=tk.LEFT, padx=(0, 6))
        tk.Button(bar, text="Restart Server", command=self.runner.restart, bg="#334155", fg="#E2E8F0", relief=tk.FLAT, padx=10, pady=4).pack(side=tk.LEFT, padx=(0, 6))

        self.btn_filter = tk.Button(bar, text="Filter: ALL", command=self.toggle_filter, bg="#334155", fg="#E2E8F0", relief=tk.FLAT, padx=10, pady=4)
        self.btn_filter.pack(side=tk.LEFT, padx=(0, 6))

        tk.Button(bar, text="Copy Errors", command=self.copy_errors, bg="#334155", fg="#FCA5A5", relief=tk.FLAT, padx=10, pady=4).pack(side=tk.LEFT)
        tk.Button(bar, text="Quit Server", command=self.quit_app, bg="#DC2626", fg="#FFFFFF", relief=tk.FLAT, padx=10, pady=4).pack(side=tk.RIGHT)

        self.text = scrolledtext.ScrolledText(
            self.root,
            bg="#0B1120",
            fg="#E2E8F0",
            insertbackground="#E2E8F0",
            font=("Consolas" if sys.platform == "win32" else "Monospace", 10),
            wrap=tk.WORD,
            borderwidth=0,
            padx=10,
            pady=8,
        )
        self.text.pack(fill=tk.BOTH, expand=True)
        self.text.tag_config("ERROR", foreground="#F87171")
        self.text.tag_config("WARN", foreground="#FBBF24")
        self.text.tag_config("INFO", foreground="#CBD5E1")
        self.text.configure(state=tk.DISABLED)

        self.root.protocol("WM_DELETE_WINDOW", self._on_close_window)
        if start_hidden:
            self.root.withdraw()

        self.runner.on_early_crash = lambda: self.root.after(0, self.show_window)
        self.root.after(250, self._poll_logs)
        threading.Thread(target=self._desktop_popup_loop, daemon=True).start()

    def _signed_service_post(self, path: str, body_dict: Optional[dict] = None, timeout: float = 4.0) -> Optional[dict]:
        tok = os.getenv("ADAPTER_SERVICE_TOKEN", "").strip()
        sec = os.getenv("ADAPTER_SHARED_SECRET", "").strip()
        if not tok or not sec:
            return None
        raw = json.dumps(body_dict or {}).encode("utf-8")
        ts = str(time.time())
        nonce = secrets.token_hex(12)
        msg = f"{ts}.{nonce}.".encode("utf-8") + raw
        sig = hmac.new(sec.encode("utf-8"), msg, hashlib.sha256).hexdigest()
        req = urllib.request.Request(
            f"{self.base_url}{path}",
            data=raw,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "X-Service-Token": tok,
                "X-Timestamp": ts,
                "X-Nonce": nonce,
                "X-Signature": sig,
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                txt = resp.read().decode("utf-8", errors="replace")
                return json.loads(txt) if txt else {}
        except Exception:
            return None

    def _desktop_popup_loop(self) -> None:
        while not self._popup_stop.wait(10.0):
            try:
                data = self._signed_service_post("/v1/outbox/desktop-poll?limit=5", {})
                if not data:
                    continue
                for n in (data.get("notifications") or []):
                    if n.get("popup") or n.get("reminder_id") is not None or n.get("kind") in ("reminder", "proactive_ai"):
                        self.root.after(0, lambda item=n: self._show_popup_card(item))
            except Exception:
                pass

    def _close_popup_card(self) -> None:
        if self._popup_win is not None:
            try:
                self._popup_win.destroy()
            except Exception:
                pass
            self._popup_win = None

    def _show_popup_card(self, notif: dict) -> None:
        tk = self.tk
        self._close_popup_card()
        title = str(notif.get("title") or self.bot_name).strip() or self.bot_name
        raw_body = str(notif.get("content") or "")
        body = re.sub(r"\*\*([^*]+)\*\*", r"\1", raw_body).replace("`", "").strip() or "Ada pengingat baru."
        rid = notif.get("reminder_id")
        kind = str(notif.get("kind") or "")

        win = tk.Toplevel(self.root)
        self._popup_win = win
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.configure(bg="#06B6D4")

        w, h = 440, 250
        sw = win.winfo_screenwidth()
        sh = win.winfo_screenheight()
        win.geometry(f"{w}x{h}+{(sw - w) // 2}+{(sh - h) // 3}")

        inner = tk.Frame(win, bg="#0F172A", padx=16, pady=14)
        inner.pack(fill=tk.BOTH, expand=True, padx=2, pady=2)

        hdr = tk.Frame(inner, bg="#0F172A")
        hdr.pack(fill=tk.X)
        tk.Label(hdr, text=title, bg="#0F172A", fg="#F1F5F9", font=("Segoe UI" if sys.platform == "win32" else "Sans", 11, "bold")).pack(side=tk.LEFT)
        tk.Button(hdr, text="✕", command=self._close_popup_card, bg="#1E293B", fg="#94A3B8", relief=tk.FLAT, padx=6).pack(side=tk.RIGHT)

        if rid is not None:
            sub = f"Pengingat #{rid}"
        elif kind == "system_health":
            sub = "Peringatan Kesehatan Sistem"
        else:
            sub = ""
        if sub:
            tk.Label(inner, text=sub, bg="#0F172A", fg="#22D3EE", font=("Segoe UI" if sys.platform == "win32" else "Sans", 9)).pack(anchor="w", pady=(2, 8))
        else:
            tk.Frame(inner, bg="#0F172A", height=8).pack(fill=tk.X)

        txt = tk.Text(inner, bg="#1E293B", fg="#E2E8F0", relief=tk.FLAT, wrap=tk.WORD, height=6, padx=10, pady=8)
        txt.insert("1.0", body)
        txt.configure(state=tk.DISABLED)
        txt.pack(fill=tk.BOTH, expand=True, pady=(0, 10))

        btns = tk.Frame(inner, bg="#0F172A")
        btns.pack(fill=tk.X)
        if rid is not None:
            def _act_done():
                threading.Thread(target=self._signed_service_post, args=(f"/v1/outbox/desktop-reminders/{int(rid)}/done", {}), daemon=True).start()
                self._close_popup_card()

            def _act_snz():
                threading.Thread(target=self._signed_service_post, args=(f"/v1/outbox/desktop-reminders/{int(rid)}/snooze?duration=10m", {"duration": "10m"}), daemon=True).start()
                self._close_popup_card()

            tk.Button(btns, text="Selesai", command=_act_done, bg="#06B6D4", fg="#FFFFFF", relief=tk.FLAT, padx=12, pady=4).pack(side=tk.LEFT, padx=(0, 6))
            tk.Button(btns, text="Tunda 10m", command=_act_snz, bg="#1E293B", fg="#E2E8F0", relief=tk.FLAT, padx=12, pady=4).pack(side=tk.LEFT, padx=(0, 6))
        else:
            tk.Button(btns, text="Buka Chat", command=lambda: (self.open_chat(), self._close_popup_card()), bg="#06B6D4", fg="#FFFFFF", relief=tk.FLAT, padx=12, pady=4).pack(side=tk.LEFT, padx=(0, 6))

        tk.Button(btns, text="Tutup", command=self._close_popup_card, bg="#334155", fg="#E2E8F0", relief=tk.FLAT, padx=12, pady=4).pack(side=tk.RIGHT)

    def _on_close_window(self) -> None:
        if self._tray_icon is not None:
            self.root.withdraw()
        else:
            self.quit_app()

    def show_window(self) -> None:
        self.root.deiconify()
        self.root.lift()
        try:
            self.root.focus_force()
        except Exception:
            pass

    def open_dashboard(self) -> None:
        webbrowser.open(self.base_url + "/")

    def open_chat(self) -> None:
        webbrowser.open(self.base_url + "/chat")

    def toggle_filter(self) -> None:
        self._only_errors = not self._only_errors
        self.btn_filter.configure(
            text="Filter: ERRORS/WARN" if self._only_errors else "Filter: ALL",
            bg="#991B1B" if self._only_errors else "#334155",
        )
        self._last_seq = -1

    def copy_errors(self) -> None:
        _, err_items = self.runner.snapshot(only_errors=True)
        payload = "\n".join(line for _, line in err_items) or "(No errors recorded)"
        self.root.clipboard_clear()
        self.root.clipboard_append(payload)

    def _poll_logs(self) -> None:
        seq, items = self.runner.snapshot(only_errors=self._only_errors)
        if seq != self._last_seq:
            self._last_seq = seq
            self.text.configure(state=self.tk.NORMAL)
            self.text.delete("1.0", self.tk.END)
            for lvl, line in items:
                self.text.insert(self.tk.END, line + "\n", lvl)
            self.text.see(self.tk.END)
            self.text.configure(state=self.tk.DISABLED)
        self.root.after(300, self._poll_logs)

    def start_tray(self) -> bool:
        try:
            import pystray
            from pystray import MenuItem as Item

            img = _build_tray_pil_image(64)
            menu = pystray.Menu(
                Item(f"Open {self.bot_name} Dashboard", lambda _icon, _item: self.open_dashboard(), default=True),
                Item("Open Focus Chat (/chat)", lambda _icon, _item: self.open_chat()),
                Item("Live Logs & Errors", lambda _icon, _item: self.root.after(0, self.show_window)),
                pystray.Menu.SEPARATOR,
                Item("Restart Server", lambda _icon, _item: threading.Thread(target=self.runner.restart, daemon=True).start()),
                Item("Quit Server", lambda _icon, _item: self.root.after(0, self.quit_app)),
            )
            self._tray_icon = pystray.Icon(self.bot_name, img, f"{self.bot_name} Running", menu)
            self._tray_icon.run_detached()
            return True
        except Exception as e:
            self.runner.append(f"Tray icon unavailable ({e}); showing desktop log window instead.", force_level="WARN")
            self.show_window()
            return False

    def quit_app(self) -> None:
        self._popup_stop.set()
        self._close_popup_card()
        if self._tray_icon is not None:
            try:
                self._tray_icon.stop()
            except Exception:
                pass
            self._tray_icon = None
        self.runner.stop()
        self.root.destroy()

    def run(self) -> None:
        self.root.mainloop()


def main() -> int:
    parser = argparse.ArgumentParser(description="MyPrivateBot Desktop App Launcher")
    parser.add_argument("--no-browser", action="store_true", help="Do not auto-open browser on startup")
    parser.add_argument("--chat", action="store_true", help="Open /chat Focus window instead of / Dashboard")
    parser.add_argument("--show-logs", action="store_true", help="Show the Live Logs GUI window immediately")
    parser.add_argument("--headless", action="store_true", help="Run without GUI/tray (delegates to run.py)")
    args = parser.parse_args()

    if args.headless:
        import run as console_runner
        return console_runner.main()

    bot_name, host, port, _ = _load_runtime_env()
    disp_host = _display_host(host)
    base_url = f"http://{disp_host}:{port}"
    health_url = f"{base_url}/v1/health"
    route = "/chat" if args.chat else "/"

    # If already running, just open the requested route and exit cleanly
    if _is_core_healthy(health_url):
        if not args.no_browser:
            webbrowser.open(base_url + route)
        return 0

    runner = ManagedServerRunner()
    try:
        gui = DesktopLogGUI(
            runner=runner,
            bot_name=bot_name,
            base_url=base_url,
            start_hidden=(not args.show_logs),
        )
    except Exception as tk_err:
        # Fallback cleanly to console runner if no display/Tk available
        print(f"[Desktop GUI unavailable: {tk_err}] Falling back to run.py...")
        import run as console_runner
        return console_runner.main()

    tray_ok = gui.start_tray()
    if not tray_ok:
        gui.show_window()
    runner.start(open_browser_on_ready=(not args.no_browser), start_route=route)
    gui.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
