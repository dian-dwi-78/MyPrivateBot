# MyPrivateBot

Personal, privacy-first AI assistant featuring a self-hosted **Web Control Plane**, installable **PWA Focus Chat (`/chat`)**, **Multi-Persona Editor**, **Long-Term Memory (SQLite + FTS5)**, **Pro Finance Append-Only Ledger**, **Natural-Language Schedules**, **Google Workspace (Gmail Triage/Preview/Send & Calendar)**, **MQTT IoT Control**, and optional **Discord** & **Telegram** bot adapters.

Built from the ground up to run natively on **Windows 10/11**, **Linux / Raspberry Pi** (`systemd` or `PM2`), and **VPS (`Docker` + Caddy/Nginx)** with zero personal data baked into the repository and **non-destructive updates** that preserve your `.env`, SQLite database, and CSS overrides.

---

## Key Features

- **Web Control Plane (`/`) & Installable PWA Focus Chat (`/chat`)**
  - Session-authenticated dashboard with CSRF headers and RFC 6238 **6-digit TOTP step-up verification** for sensitive actions (revoking OAuth, toggling tools, exporting financial CSV, rotating bot tokens, unlocking kill switch).
  - Manage Discord/Telegram bot tokens, Owner IDs, Gemini API key, branding, and adapter processes (**Start / Stop / Restart**) directly from the Web UI.
- **Multi-Model Gemini with Automatic Fallback**
  - Configurable primary model (`gemini-3.5-flash-lite` by default) with automatic retry/fallback across candidate models (`gemini-2.5-flash-lite`, `gemini-2.5-flash`, `gemini-2.0-flash`) on quota (`429`) or availability (`404`/`503`) errors.
- **Proactive AI Check-ins & Floating Pop-ups (Mobile & Desktop)**
  - Toggleable built-in check-ins (`07:00` Morning Briefing, `23:00` Rest Reminder, `6h` Idle Check-in) plus custom LLM-context proactive rules (custom schedule `HH:MM` + weekdays or `X` hours idle) managed from both the Web Dashboard (`Schedules`) and the Android Companion app.
  - Real-time floating pop-up notifications via SSE/WorkManager + `SYSTEM_ALERT_WINDOW` overlay on Android, and centered Tkinter SaaS pop-ups in `desktop_app.py` (Windows & Linux).
- **Android Companion App (`mobile_android/`)**
  - Jetpack Compose + Glance home-screen widget styled in Light/Dark Cyan SaaS theme, QR Code pairing (`/v1/dashboard/mobile/qr.svg`), zero-LLM phone notification triage/sync with read acknowledgement, Quick Chat & voice/image composer, **Bersihkan Chat** (UI-only clear keeping DB intact), Approvals, Finance, and Schedules.
- **Multi-Persona & Stranger Isolation**
  - Built-in presets (`assistant`, `coach`, `engineer`), full JSON import/export, and per-persona conversation histories sharing unified owner memory.
  - Toggleable **Stranger Mode (Canned vs Context-Aware LLM)** keeps unverified users strictly isolated from owner memory and tools.
- **Daily Productivity (Google Workspace + Schedules v2 + Todos)**
  - Google OAuth 2.0 + PKCE for **Gmail & Calendar**.
  - **Inbox Triage**, **Draft Creation**, and **Draft Preview & Revision (`gmail_send_email`)** so you can inspect and edit recipients, subject, and body before approving delivery.
  - Natural-language recurring schedules (`setiap hari jam 08:00 ...`) with snooze/done acknowledgements and proactive reminders.
- **Pro Finance (Append-Only Integer Ledger)**
  - Isolated from LLM memory (`SI-12`) with strict integer arithmetic (`SI-15`), `fin_accounts`, `fin_categories`, `fin_transactions` (SQLite triggers blocking mutation/deletion), `fin_budgets`, `fin_recurring`, `fin_goals`, 6-month trend & category donut charts, privacy blur toggle, and TOTP-protected CSV export.
- **MQTT IoT Control**
  - Dynamic MQTT broker settings (encrypted credentials via AES-GCM), sensor subscriptions, risk-tiered actuator publishing, and quick chat commands (`!send <device> <payload>`).
- **Safe Non-Destructive Updates & Customizations**
  - Automatic hot SQLite backup (`backups/`), auto-stash & re-apply of tracked code customizations around `git pull --ff-only`, non-destructive `.env` key merging, and git-ignored `user_custom/custom.css` loaded automatically by `/` and `/chat`.

---

## Project Structure

```text
MyPrivateBot/
├── adapters/
│   ├── discord_bot/         # Optional Discord adapter (HMAC-authenticated)
│   └── telegram_bot/        # Optional Telegram adapter (python-telegram-bot + HMAC)
├── core/
│   ├── api/                 # FastAPI routes (/v1/*, /v1/dashboard/*, /v1/finance/*)
│   ├── adapter_manager.py   # In-core supervisor for Discord & Telegram (MPB_MANAGED_ADAPTERS=1)
│   ├── agent.py             # Tool-calling planner, risk gates (R0-R3) & approval workflow
│   ├── config.py            # Env config, multi-model catalog, .env key upserter
│   ├── database.py          # SQLite + FTS5 schema, append-only finance tables, migrations
│   ├── finance_engine.py    # Pure integer ledger math, budgets, recurring bills, goals, CSV
│   ├── google_workspace.py  # OAuth2 PKCE, Gmail read/draft/send, Google Calendar
│   ├── llm.py               # Gemini client + auto-fallback + hardware telemetry
│   ├── memory_worker.py     # Async background memory extraction
│   ├── mqtt_service.py      # Dynamic MQTT client manager
│   ├── schedule_engine.py   # Natural-language schedule parser & recurrence engine
│   ├── scheduler.py         # Background reminders, morning briefing, email & finance checks
│   ├── security.py          # HMAC signing, AES-GCM token crypto, CSRF, TOTP, network policy
│   └── tools.py             # Declarative R0-R3 tool registry
├── deploy/
│   ├── Caddyfile.example    # HTTPS reverse proxy example (Caddy)
│   ├── Dockerfile           # Container image for VPS hosting
│   ├── docker-compose.yml   # Persistent volumes for .env, data/, backups/, logs/, user_custom/
│   ├── ecosystem.config.cjs # PM2 config (Core + Discord + Telegram)
│   ├── nginx.conf.example   # Reverse proxy example (Nginx)
│   ├── setup_linux.sh       # Ubuntu/Debian VPS & Raspberry Pi systemd setup
│   └── update_linux.sh      # Safe updater + systemd/PM2 restart
├── scripts/
│   ├── create_shortcut.py   # Windows Desktop shortcut generator
│   ├── setup.py             # Cross-platform interactive setup wizard
│   ├── test_core.py         # Automated verification suite
│   ├── test_mobile_and_proactive.py # Mobile, QR pairing, notification ack & proactive popup tests
│   └── update.py            # Cross-platform non-destructive updater
├── mobile_android/          # Android Jetpack Compose Companion App & Glance Widget
├── web/
│   ├── index.html           # Web Control Plane SPA (Light/Dark SaaS UI)
│   ├── chat.html            # Standalone PWA Focus Chat UI
│   ├── icon.svg
│   └── manifest.json
├── desktop_app.py           # Windows/Desktop tray launcher + Live Log viewer GUI
├── run.py                   # CLI launcher (Core + in-core managed adapters)
├── setup_windows.bat        # One-click Windows setup wrapper
├── setup_windows.ps1        # Windows PowerShell installer
├── start_windows.bat        # Windows background tray launcher
└── update_windows.bat       # Windows non-destructive updater wrapper
```

---

## Quick Start: Windows 10 / 11

1. **Clone the repository**:
   ```powershell
   git clone https://github.com/dian-dwi-78/MyPrivateBot.git
   cd MyPrivateBot
   ```
2. **Run initial setup** (double-click **`setup_windows.bat`** in File Explorer, or run in PowerShell):
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\setup_windows.ps1
   ```
   The wizard creates `.venv`, installs dependencies (including tray & desktop log GUI support), generates encryption/HMAC/TOTP secrets, configures your Gemini API key and optional Discord/Telegram tokens, initializes SQLite, and creates a Desktop shortcut.
3. **Start MyPrivateBot**:
   Double-click your **Desktop shortcut** or **`start_windows.bat`** to start in the background with a System Tray icon and Live Log & Error window.
4. Open:
   - **Web Control Plane**: `http://127.0.0.1:8000/`
   - **PWA Focus Chat**: `http://127.0.0.1:8000/chat`

### Tip: Windows App-Window Hotkey (Sidebar Replacement)
1. Open `http://127.0.0.1:8000/chat` in Microsoft Edge or Chrome.
2. Click **Apps -> Install this site as an app**.
3. Bind a global shortcut (e.g., `Win + Alt + A`) via **Windows PowerToys** or **AutoHotkey** to focus/launch the chat window anytime.

---

## Quick Start: Linux, Raspberry Pi & VPS

### Option A: Systemd Services (Ubuntu/Debian VPS & Raspberry Pi)
```bash
git clone https://github.com/dian-dwi-78/MyPrivateBot.git
cd MyPrivateBot
chmod +x deploy/setup_linux.sh deploy/update_linux.sh
./deploy/setup_linux.sh
```
This configures:
- `myprivatebot-core.service` (sets `MPB_MANAGED_ADAPTERS=0` so `systemd` owns each process cleanly)
- `myprivatebot-discord.service` (auto-enabled when `DISCORD_TOKEN` is set)
- `myprivatebot-telegram.service` (auto-enabled when `TELEGRAM_BOT_TOKEN` is set)

View live logs:
```bash
sudo journalctl -u myprivatebot-core -f
sudo journalctl -u myprivatebot-discord -f
sudo journalctl -u myprivatebot-telegram -f
```

### Option B: Docker Compose (VPS Hosting)
```bash
git clone https://github.com/dian-dwi-78/MyPrivateBot.git
cd MyPrivateBot
cp .env.example .env
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python scripts/setup.py
docker compose -f deploy/docker-compose.yml up -d --build
```
Persistent data is mounted from `.env`, `data/`, `backups/`, `logs/`, and `user_custom/`.
When hosting behind HTTPS on a domain, set `DASHBOARD_NETWORK_POLICY=any` in `.env` and configure **`deploy/Caddyfile.example`** or **`deploy/nginx.conf.example`**.

### Option C: PM2 Process Manager (VPS / Raspberry Pi)
```bash
pm2 start deploy/ecosystem.config.cjs
pm2 save
```

### Option D: Manual Run (Any OS)
```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python scripts/setup.py
.venv/bin/python run.py
```

---

## Configuring Discord & Telegram Bots from Web UI

You do **not** have to configure Discord or Telegram during initial setup—you can enable, rotate, or clear them anytime from the browser:
1. Open the Web Control Plane (`/`) -> **Bots, Models & Google**.
2. Under **Bot Tokens & Adapter Control (Discord & Telegram)**:
   - Enter **Discord Bot Token** / **Discord Owner User ID** and/or **Telegram Bot Token** (`@BotFather`) / **Telegram Numeric Owner ID** (`@userinfobot`).
   - Optionally update **Gemini API Key**, **Bot Name**, **Command Prefix**, or **Timezone** (`BOT_TIMEZONE`).
3. Click **Simpan Pengaturan & Restart Bot (TOTP)** and enter your 6-digit Authenticator code.
4. When running with `MPB_MANAGED_ADAPTERS=1` (`run.py`, `desktop_app.py`, or Docker), use **Start / Restart / Stop** buttons per adapter directly from the dashboard. Under external supervisors (`systemd` or `PM2`), restart the matching service after saving tokens.

---

## Updating Safely Without Losing Data or Customizations

Run **`update_windows.bat`** (Windows) or **`./deploy/update_linux.sh`** (Linux / Raspberry Pi / VPS):
1. Creates a timestamped hot SQLite backup in `backups/pre_update_<timestamp>.db`.
2. Stashes any local edits you made to tracked files (`git stash push`), pulls upstream updates (`git pull --ff-only`), and re-applies your local edits (`git stash pop`).
3. Merges only missing new keys from `.env.example` into `.env` without modifying existing values.
4. Leaves your database (`*.db` / `data/`), `backups/`, and `user_custom/` untouched, creating a starter `user_custom/custom.css` if absent.
5. Runs idempotent `db.init_db()` schema migrations and (on Linux) restarts active `systemd` or `PM2` services.

### Persistent CSS Customization (`user_custom/custom.css`)
Place custom themes, colors, background gradients, or typography rules inside `user_custom/custom.css`. It is git-ignored and served automatically at `/user-custom.css` by both `/` and `/chat`:
```css
:root {
  --accent: #8b5cf6;
  --accent-hover: #7c3aed;
}
```

---

## Deterministic Chat Commands (`PREFIX`, default `!`)

Usable in **Web Chat**, **Focus Chat (`/chat`)**, **Discord**, and **Telegram** (by verified owner):
- `!help` — Show available commands
- `!status` / `!stats` — System CPU, RAM, uptime, kill switch, and active persona
- `!persona [slug]` — View active persona or switch (`assistant`, `coach`, `engineer`, or custom)
- `!model [model_id]` — View or switch active Gemini model at runtime
- `!money [period]` — Show account balances and monthly financial summary
- `!income <amount> [@account] [note]` — Record income to the integer ledger
- `!expense <amount> [@account] [note]` — Record expense to the integer ledger
- `!transfer <amount> <@from> <@to> [note]` — Transfer between accounts
- `!todo [title]` — List or add backlog tasks
- `!send <device_name> <payload>` — Publish command to a registered MQTT actuator topic
- `!pair` / `!claim <code>` — Pair a new Discord/Telegram account as verified owner

---

## Security & Network Policies

Set `DASHBOARD_NETWORK_POLICY` in `.env` based on how you host the Web Control Plane:
- `lan` *(default)*: Allows `127.0.0.1`, private LAN subnets (`192.168.x.x`, `10.x.x.x`, `172.16-31.x.x`), and Tailscale (`100.64.0.0/10`).
- `localhost`: Restricts dashboard routes to loopback (`127.0.0.1` / `::1`) only.
- `tailscale`: Restricts dashboard routes to loopback + Tailscale CGNAT IPs.
- `any`: Permits remote access behind an HTTPS reverse proxy (`Caddy` / `Nginx`); login, CSRF, and TOTP step-up remain strictly enforced.

Adapter-to-core requests require valid `X-Service-Token`, `X-Timestamp`, `X-Nonce`, and HMAC-SHA256 `X-Signature`. Adapter tokens are strictly rejected on `/v1/finance/*` (`SI-16` isolation).

---

## Verification & Tests

Run the automated test suite anytime:
```bash
python scripts/test_core.py
```
This validates cross-platform locking, network policies, identity & pairing, tool approvals, FTS5 memory, personas, stranger guard, schedules v2, MQTT commands, multi-model fallback, Telegram owner routing, Web Bot Settings TOTP API, email draft preview/edit, Pro Finance ledger/analytics/CSV, and non-destructive `.env` syncing.

---

## License

[MIT License](LICENSE)
