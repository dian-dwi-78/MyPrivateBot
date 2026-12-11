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
2. **Run setup** (double-click **`setup_windows.bat`** in File Explorer, or run from PowerShell):
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\setup_windows.ps1
   ```
   The wizard creates `.venv`, installs dependencies (including the Windows tray & live-log desktop app), generates strong random encryption/HMAC/TOTP secrets, configures your Gemini API key & optional Discord token, initializes SQLite, and creates a Desktop shortcut.
3. **Start MyPrivateBot**:
   Double-click your **Desktop shortcut** (`MyPrivateBot` / your configured `BOT_NAME`) or **`start_windows.bat`** to run in the background with a System Tray icon, live error/log viewer GUI, and automatic browser launch.
4. Open `http://127.0.0.1:8000/` for the Web Control Plane, or `http://127.0.0.1:8000/chat` for Focus Chat.

### Updating Without Losing Config or Database
Run **`update_windows.bat`** (Windows) or **`./deploy/update_linux.sh`** (Linux/Pi):
- Automatically creates a timestamped hot SQLite backup in `backups/`
- Pulls repository updates via `git pull --ff-only`
- Preserves your `.env` and appends only new default keys from `.env.example`
- Runs idempotent SQLite migrations without resetting existing records

### Multi-Model Gemini & Live Logs
- Default primary model: `gemini-3.5-flash-lite` with automatic fallback (`gemini-2.5-flash-lite, gemini-2.5-flash, gemini-2.0-flash`) on quota (`429`) or availability (`404`/`503`) errors.
- Switch active models anytime via the top header dropdown, **Models & Google**, Focus Chat (`/chat`), or `!model <model_id>`.
- Inspect live server/API errors in **Live Logs & Audit** in the Web UI or from **Live Logs & Errors** in the Windows tray menu.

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
