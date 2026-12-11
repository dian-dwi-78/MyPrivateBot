#!/usr/bin/env python3
"""
Generates a clean application icon (assets/myprivatebot.ico) and creates
a Windows Desktop shortcut (<BOT_NAME>.lnk) so users can double-click to start.
"""

import math
import os
import subprocess
import sys

from dotenv import load_dotenv

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSETS_DIR = os.path.join(BASE_DIR, "assets")
ICON_PATH = os.path.join(ASSETS_DIR, "myprivatebot.ico")


def ensure_icon_file() -> str:
    os.makedirs(ASSETS_DIR, exist_ok=True)
    try:
        from PIL import Image, ImageDraw

        size = 256
        img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        draw.ellipse([12, 12, size - 12, size - 12], fill=(6, 182, 212, 255))

        cx, cy = size / 2, size / 2
        r_outer = size * 0.28
        r_inner = size * 0.11
        pts = []
        for i in range(10):
            ang = math.radians(-90 + i * 36)
            r = r_outer if i % 2 == 0 else r_inner
            pts.append((cx + r * math.cos(ang), cy + r * math.sin(ang)))
        draw.polygon(pts, fill=(255, 255, 255, 255))
        img.save(ICON_PATH, format="ICO", sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    except Exception as e:
        print(f"[INFO] Could not generate .ico ({e}); continuing without custom icon.")
    return ICON_PATH


def create_windows_desktop_shortcut() -> bool:
    load_dotenv(os.path.join(BASE_DIR, ".env"), override=True)
    bot_name = os.getenv("BOT_NAME", "MyPrivateBot").strip() or "MyPrivateBot"
    safe_name = "".join(c for c in bot_name if c.isalnum() or c in (" ", "-", "_")).strip() or "MyPrivateBot"

    icon_file = ensure_icon_file()
    if sys.platform != "win32":
        print(f"[INFO] Non-Windows OS detected; skipped .lnk creation (icon prepared at {icon_file}).")
        return False

    pythonw_exe = os.path.join(BASE_DIR, ".venv", "Scripts", "pythonw.exe")
    if not os.path.isfile(pythonw_exe):
        pythonw_exe = sys.executable

    desktop_dir = os.path.join(os.path.expanduser("~"), "Desktop")
    shortcut_path = os.path.join(desktop_dir, f"{safe_name}.lnk")

    ps_script = f"""
$WshShell = New-Object -ComObject WScript.Shell
$Desktop = [Environment]::GetFolderPath('Desktop')
$Shortcut = $WshShell.CreateShortcut((Join-Path $Desktop '{safe_name}.lnk'))
$Shortcut.TargetPath = '{pythonw_exe}'
$Shortcut.Arguments = '"{os.path.join(BASE_DIR, "desktop_app.py")}"'
$Shortcut.WorkingDirectory = '{BASE_DIR}'
$Shortcut.Description = 'Launch {safe_name} Server & Web Control Plane'
if (Test-Path '{icon_file}') {{ $Shortcut.IconLocation = '{icon_file}' }}
$Shortcut.Save()
"""
    res = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_script],
        capture_output=True,
        text=True,
    )
    if res.returncode == 0:
        print(f"[SHORTCUT] Desktop shortcut created: {shortcut_path}")
        return True
    print(f"[WARN] Failed creating Desktop shortcut: {res.stderr.strip()}")
    return False


if __name__ == "__main__":
    create_windows_desktop_shortcut()
