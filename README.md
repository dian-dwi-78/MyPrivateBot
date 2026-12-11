# MyPrivateBot

Personal, privacy-first AI assistant with a self-hosted **Web Control Plane**, installable **PWA Focus Chat (`/chat`)**, **Multi-Persona Editor**, **Long-Term Memory (SQLite + FTS5)**, **Natural-Language Schedules**, **Google Workspace (Gmail & Calendar)**, **MQTT IoT Control**, and an optional **Discord Bot** adapter.

Designed to run natively on **Windows 10/11**, **Linux**, and **Raspberry Pi** with zero personal data baked into the repository.

---

## Features

- **Web Control Plane (`/`) & PWA Focus Chat (`/chat`)**:
  - Full admin dashboard with session cookies, CSRF protection, and RFC 6238 6-digit TOTP step-up auth for sensitive actions.
  - Install `/chat` as a standalone desktop app in Windows Edge/Chrome (`Install app`) and bind a global hotkey via PowerToys/AutoHotkey as a lightweight sidebar replacement.
- **Multi-Persona & Stranger Guard**:
  - Edit built-in personas (`assistant`, `coach`, `engineer`), create new characters, or import/export persona JSON files.
  - Toggleable **Stranger Mode (Canned vs Context-Aware LLM)** in **Status & Kontrol** — keeps unknown users strictly isolated from owner memory and tools.
- **Memory & Tool Execution**:
  - Local SQLite + FTS5 semantic/episodic/procedural memory with background extraction and candidate approval.
  - Risk-tiered tool policy (`R0`–`R3`) covering schedules/reminders, todo backlog, Google Calendar/Gmail, and MQTT IoT devices.
- **Cross-Platform Ready**:
  - Automatic `WindowsSelectorEventLoopPolicy` for `aiomqtt` on Windows, dual `msvcrt`/`fcntl` instance locking, configurable IANA timezones (`tzdata`), and configurable network policy (`lan`, `localhost`, `tailscale`, `any`).

---

## Quick Start (Windows 10/11)

1. **Clone the repository**:
   ```powershell
   git clone <your-repo-url> MyPrivateBot
   cd MyPrivateBot
   ```
2. **Run setup**:
   ```powershell
   .\setup_windows.ps1
   ```
   The wizard creates `.venv`, installs dependencies, generates strong random encryption/HMAC/TOTP secrets, asks for your Gemini API key & optional Discord token, and initializes the SQLite database.
3. **Start MyPrivateBot**:
   Double-click `start_windows.bat` or run:
   ```powershell
   .\.venv\Scripts\python.exe run.py
   ```
4. Open `http://127.0.0.1:8000/` for the Web Control Plane, or `http://127.0.0.1:8000/chat` for Focus Chat.

### Tip: Windows App-Window Hotkey (Sidebar Alternative)
1. Open `http://127.0.0.1:8000/chat` in Microsoft Edge or Chrome.
2. Click **Apps -> Install this site as an app**.
3. Optionally map a shortcut (e.g. `Win + Alt + A`) using Windows PowerToys Shortcut/App launcher or AutoHotkey to open/focus the installed window anytime.

---

## Quick Start (Linux / Raspberry Pi)

```bash
git clone <your-repo-url> MyPrivateBot
cd MyPrivateBot
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python scripts/setup.py
.venv/bin/python run.py
```

For headless systemd services on Linux/Pi:
```bash
chmod +x deploy/setup_linux.sh
./deploy/setup_linux.sh
```

---

## Customization

- **Branding & Owner Identity**: Configure `BOT_NAME`, `OWNER_NAME`, `COMMAND_PREFIX`, and `BOT_TIMEZONE` in `.env` (or re-run `python scripts/setup.py`).
- **Personas**: Edit prompts, reminders, busy replies, and stranger replies directly in **Web Control Plane -> Personas**, or export/import `.json` files.
- **Network Access**: Set `DASHBOARD_NETWORK_POLICY` in `.env`:
  - `lan` *(default)*: Allows localhost, private LAN (`192.168.x.x`, `10.x.x.x`), and Tailscale.
  - `localhost`: Restricts Web UI to `127.0.0.1` only.
  - `tailscale`: Restricts Web UI to localhost + Tailscale VPN.
  - `any`: Allows all IPs (use behind HTTPS reverse proxy; auth + TOTP still enforced).

---

## Running Tests

```bash
python scripts/test_core.py
```
