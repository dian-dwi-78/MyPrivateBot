# MyPrivateBot

Personal, privacy-first AI companion & productivity control plane featuring a **Web Control Plane (`/`)**, installable **PWA Focus Chat (`/chat`)**, **Android Companion App + Home Widget (`mobile_android/`)**, **Multi-Model Gemini Auto-Fallback**, **Grounded Proactive AI Check-ins**, **Multi-Persona Engine**, **Long-Term Memory (SQLite + FTS5)**, **Pro Finance Append-Only Ledger**, **Natural-Language Schedules v2**, **Google Workspace (Gmail Draft/Preview/Send & Calendar)**, **MQTT IoT Control**, and optional **Discord** & **Telegram** adapters.

Designed to run cleanly on **Windows 10/11**, **Linux / Raspberry Pi (`systemd` or `PM2`)**, and **VPS (`Docker` + Caddy/Nginx)** with zero personal data committed to the repository and **non-destructive updates** that preserve `.env`, your SQLite database, and CSS overrides.

```mermaid
flowchart LR
  Web["Web Dashboard / PWA /chat"] --> Core["MyPrivateBot Core (FastAPI + APScheduler)"]
  Desktop["Desktop Tray + Pop-up (desktop_app.py)"] --> Core
  Android["Android Companion App & Widget"] -->|REST + SSE + WorkManager| Core
  Discord["Discord Adapter (HMAC)"] --> Core
  Telegram["Telegram Adapter (HMAC)"] --> Core
  Core --> DB["SQLite + FTS5 + Append-Only Finance"]
  Core --> Gemini["Gemini Multi-Model + Auto-Fallback"]
  Core --> Google["Google Workspace (OAuth2 PKCE)"]
  Core --> MQTT["MQTT Broker (AES-GCM Config)"]
```

---

## Key Features

### 1. Web Control Plane (`/`) & PWA Focus Chat (`/chat`)
- Cookie-session dashboard (`mpb_session`) with CSRF tokens and **RFC 6238 6-digit TOTP step-up verification** on sensitive actions (unlocking kill switch, revoking OAuth/principals, rotating bot tokens, exporting financial CSV).
- Manage **Discord** and **Telegram** bot tokens, Owner IDs, **Gemini API key**, timezone (`BOT_TIMEZONE`), command prefix, and managed adapter processes (**Start / Stop / Restart**) directly from the browser.
- Built-in **Live Logs Viewer**, **UI-only Clear Chat** with cross-device restore watermark sync, and a **Tes Pop-up Desktop** trigger (`POST /v1/dashboard/desktop/test-popup`) in **Status & Kontrol**.
- **Light / Dark SaaS UI** with git-ignored **`user_custom/custom.css`** auto-loaded at `/user-custom.css`.

### 2. Multi-Model Gemini with Automatic Fallback
- Configure primary model (`gemini-3.5-flash-lite` by default), custom model IDs, and an ordered fallback list (`gemini-2.5-flash-lite, gemini-2.5-flash, gemini-2.0-flash, gemini-2.5-pro, gemini-3.1-pro-preview, gemini-3.1-flash-lite-preview`).
- Automatically retries across fallback candidates on quota (`429`), overload/unavailable (`500`/`503`/`504`), missing model (`404`), or timeout errors across both standard calls and streaming SSE turns.
- Accessible from the header dropdown on `/`, `/chat`, `/v1/dashboard/models`, `/v1/mobile/models`, and `!model <model_id>` in chat.

### 3. Proactive AI Check-ins & Grounded Morning Briefing
- Includes 3 toggleable built-in rules (`builtin_morning_briefing` at `07:00`, `builtin_night_sleep` at `23:00`, `builtin_idle_checkin` after `6h` idle) plus unlimited custom schedule (`HH:MM` + weekdays) or idle check-in rules.
- **Full Edit & Delete (Including Built-Ins):** Every proactive rule (including built-ins) can be edited, toggled, tested immediately, or deleted from both Web Dashboard and Android (`proactive_builtin_seeded` prevents deleted built-ins from re-appearing on restart).
- **Anti-Hallucination Grounding:** When `include_briefing_card` is enabled, real Google Calendar events, active schedules, backlog to-dos, unread email counts, and host telemetry are fetched *first* and injected inside `<data_asli_hari_ini>` so the LLM greets in character strictly from verified data without fabricating events.
- **Quiet Hours & System Self-Alerts:** Configurable Quiet Hours window + Sleep Mode sync, plus rate-limited self-alerts when MQTT, adapters, or LLM calls encounter errors.

### 4. Natural-Language Schedules v2 & Editable Agenda Wordings
- Parse natural schedules (`!remind setiap hari jam 07:30 minum vitamin`, `!remind besok 09:00 rapat`) with next-3-occurrence previews before saving.
- Supports `once`, `daily`, `weekly`, `monthly`, lead-time alerts (`lead_minutes`), persistent nag loops (`nag_interval_min`, `nag_max`), `done`, `snooze`, `pause`, `resume`, `edit`, and `delete` from both Web and Android.
- **Editable Ringkasan Agenda Templates:** Customize empty-agenda and agenda-header wording (using `{label}` placeholder) directly in **Schedules -> Ringkasan Agenda -> Edit Kata** (`/v1/agenda/template`), reflected across Web, `/chat`, Android, and `!agenda`.

### 5. Android Companion App & Home-Screen Widget (`mobile_android/`)
- **Jetpack Compose + Material 3 + Glance Widget** in Light/Dark theme with custom wallpaper + blur/dim controls and launcher icon presets (`MyPrivateBot` star / `Assistant` CLI).
- **QR Code Pairing:** Scan `/v1/dashboard/mobile/qr.svg` directly from the Setup tab or enter URL + 6-character pairing code manually.
- **Reliable Background Alarms & Pop-ups:** Uses `remoteMessaging` foreground SSE (`YunoPushService` + `onTimeout` handling), `WindowManager` overlay pop-ups without background FGS crashes, server-verified alarm checks (`ReminderActionReceiver` cancels paused/deleted alarms before firing), 90-second alert deduplication, sampled async bitmap decoding, and optional **ntfy** instant push fallback.
- **Zero-LLM Phone Notification Triage:** `NotificationListenerService` masks OTP/sensitive codes locally, filters noisy chat-summary alerts, syncs important notifications to desktop, and removes acknowledged notifications immediately on **Tandai Dibaca**.
- **On-the-Go Productivity:** Voice note / image chat composer, Android Share Sheet intake, Approvals (including Email draft preview/edit & R3 TOTP approve), To-Do CRUD, Schedule/Proactive AI editor, and quick Finance entry with privacy blur.

### 6. Multi-Persona Engine & Stranger Isolation
- Built-in personas (`assistant`, `coach`, `engineer`), custom persona CRUD, JSON import/export, and shared owner long-term memory with isolated per-persona chat history.
- Unified persona-aware automated scheduler messages (`_persona_system_copy`).
- **Stranger Mode (Canned vs Context-Aware LLM):** Unverified external callers on Discord/Telegram are strictly blocked from owner memory and tools (`STRANGER_COOLDOWN_SEC`), with one-click toggle between static canned replies and context-aware sharp LLM rejections.

### 7. Google Workspace (Gmail & Calendar Pro)
- OAuth 2.0 + PKCE setup via Web Dashboard.
- Reads unread inbox with prompt-injection screening, syncs active Calendar events into automatic Busy Mode, creates Gmail drafts, and enforces **Draft Preview & Revision (`gmail_send_email`)** before dispatching any real email.

### 8. Pro Finance (Append-Only Integer Ledger)
- Strictly isolated from LLM memory (`SI-12`) and adapter tokens (`SI-16`), using exact integer IDR arithmetic (`SI-15`).
- Database triggers block `UPDATE`/`DELETE` mutations on `fin_transactions` (adjustments use compensating reversal entries).
- Supports `fin_accounts`, `fin_categories`, `fin_budgets`, `fin_recurring`, `fin_goals`, trend/category charts, privacy blur toggle, and TOTP-protected CSV export.

### 9. MQTT IoT Control
- Web-managed broker settings with AES-GCM encrypted credentials, live sensor telemetry, allowlisted actuator publishing with `R0`–`R3` risk gates, and `!send <device_name> <payload>`.

---

## Project Structure

```text
MyPrivateBot/
├── adapters/
│   ├── discord_bot/             # Optional Discord adapter (HMAC-SHA256)
│   └── telegram_bot/            # Optional Telegram adapter (HMAC-SHA256)
├── core/
│   ├── api/
│   │   ├── dashboard_routes.py  # Web Control Plane, /v1/reminders, /v1/agenda/template, /v1/finance/*
│   │   ├── mobile_routes.py     # /v1/mobile/* companion API, SSE, models, proactive rules
│   │   └── routes.py            # /chat, /health, /outbox, agenda renderer & command parser
│   ├── adapter_manager.py       # Managed subprocess supervisor (MPB_MANAGED_ADAPTERS=1)
│   ├── agent.py                 # Planner loop, tool registry execution, R0-R3 approval gates
│   ├── config.py                # Env settings, model catalog, non-destructive .env helpers
│   ├── database.py              # SQLite + FTS5 schema, triggers, idempotent migrations
│   ├── finance_engine.py        # Pure integer ledger math, analytics, budgets, goals, CSV
│   ├── google_workspace.py      # OAuth2 PKCE, Gmail reader/draft/send, Google Calendar
│   ├── llm.py                   # Gemini client, multi-model auto-fallback, host telemetry
│   ├── log_buffer.py            # In-memory ring buffer for live dashboard logs
│   ├── main.py                  # FastAPI lifespan, lockfile (msvcrt/fcntl), static & CSS mount
│   ├── memory_worker.py         # Event-driven background FTS5 memory extraction
│   ├── mobile_push.py           # Mobile SSE pub/sub + optional ntfy integration
│   ├── mqtt_service.py          # Dynamic MQTT client manager
│   ├── persona.py               # Built-in presets & persona prompt builders
│   ├── qr_svg.py                # Pure-Python QR SVG generator (zero native deps)
│   ├── schedule_engine.py       # Natural-language schedule parser & recurrence engine
│   ├── scheduler.py             # 30s tick engine, grounded briefing, proactive rules, nag/snooze
│   ├── security.py              # HMAC auth, AES-GCM token crypto, TOTP, CSRF, network policies
│   └── tools.py                 # Declarative R0-R3 tool definitions
├── deploy/
│   ├── Caddyfile.example        # HTTPS reverse proxy (Caddy)
│   ├── Dockerfile               # Container build
│   ├── docker-compose.yml       # Persistent volumes (.env, data/, backups/, logs/, user_custom/)
│   ├── ecosystem.config.cjs     # PM2 process definitions
│   ├── nginx.conf.example       # HTTPS reverse proxy (Nginx)
│   ├── setup_linux.sh           # Interactive systemd setup for Debian/Ubuntu/Raspi/Arch
│   └── update_linux.sh          # Safe updater + systemd/PM2 restart
├── mobile_android/              # Android Jetpack Compose app + Glance widget
├── scripts/
│   ├── create_shortcut.py       # Windows Desktop shortcut creator
│   ├── setup.py                 # Cross-platform interactive .env & DB wizard
│   ├── test_core.py             # 16 core, security, finance, email, agenda & fallback tests
│   ├── test_mobile_and_proactive.py # Mobile pairing, sync, proactive CRUD & popup tests
│   ├── test_mqtt.py             # MQTT integration test
│   └── update.py                # Non-destructive updater (backup + stash + .env merge)
├── web/
│   ├── chat.html                # Installable PWA Focus Chat
│   ├── index.html               # Web Control Plane SPA
│   ├── icon.svg
│   └── manifest.json
├── .env.example                 # Sanitized configuration template
├── desktop_app.py               # Cross-platform System Tray + Live Logs + Desktop Pop-ups
├── requirements.txt
├── run.py                       # Cross-platform CLI launcher
├── setup_windows.bat            # Windows setup double-click launcher
├── setup_windows.ps1            # Windows PowerShell installer
├── start_windows.bat            # Windows tray launcher
└── update_windows.bat           # Windows non-destructive updater
```

---

## Installation & Quick Start

### Prerequisites
- **Python 3.10+** (`pip` and `venv` included)
- **Git**
- **Google Gemini API Key** ([Google AI Studio](https://aistudio.google.com/))
- *(Optional)* **JDK 17 + Android SDK** if building the Android Companion APK yourself

---

### Option 1: Windows 10 / 11 (Desktop Tray + Auto-Popups)

1. **Clone the repository**:
   ```powershell
   git clone https://github.com/dian-dwi-78/MyPrivateBot.git
   cd MyPrivateBot
   ```
2. **Run initial setup** — double-click **`setup_windows.bat`** in File Explorer, or execute:
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\setup_windows.ps1
   ```
   What the setup wizard configures:
   - Creates `.venv` and installs all Python dependencies (`fastapi`, `google-genai`, `aiomqtt`, `tzdata`, `pystray`, etc.).
   - Prompts for `BOT_NAME`, `OWNER_NAME`, `COMMAND_PREFIX` (default `!`), `BOT_TIMEZONE` (default `Asia/Jakarta`), `GEMINI_API_KEY`, `CORE_HOST` (`127.0.0.1` for local only or `0.0.0.0` for LAN/Tailscale access), Web username/password, and optional Discord/Telegram tokens.
   - Auto-generates cryptographic secrets (`TOKEN_ENCRYPTION_KEY`, `ADAPTER_SERVICE_TOKEN`, `ADAPTER_SHARED_SECRET`, `DASHBOARD_TOTP_SECRET`) and prints your TOTP setup URI for Google Authenticator / Authy.
   - Initializes SQLite (`myprivatebot.db`) and creates a **Desktop Shortcut**.
3. **Launch MyPrivateBot**:
   Double-click **`start_windows.bat`** or your **Desktop Shortcut**. It runs minimized in the Windows System Tray (`desktop_app.py`) with a **Live Log & Error Viewer** and native floating reminder pop-ups.
4. Open in browser:
   - **Web Control Plane**: `http://127.0.0.1:8000/`
   - **PWA Focus Chat**: `http://127.0.0.1:8000/chat`

#### Tip: Windows App Hotkey (PWA Quick-Access)
1. Open `http://127.0.0.1:8000/chat` in Chrome or Microsoft Edge.
2. Choose **Apps -> Install this site as an app**.
3. Bind a global keyboard shortcut (e.g., `Win + Alt + A`) using **Windows PowerToys** or **AutoHotkey** to summon/focus the chat window anytime.

---

### Option 2: Linux, Raspberry Pi & VPS (`systemd`)

1. **Clone & run installer**:
   ```bash
   git clone https://github.com/dian-dwi-78/MyPrivateBot.git
   cd MyPrivateBot
   chmod +x deploy/setup_linux.sh deploy/update_linux.sh
   ./deploy/setup_linux.sh
   ```
2. This creates `.venv`, runs `scripts/setup.py`, and registers:
   - `myprivatebot-core.service` (`MPB_MANAGED_ADAPTERS=0` so `systemd` manages each adapter cleanly)
   - `myprivatebot-discord.service` (auto-enabled if `DISCORD_TOKEN` is set)
   - `myprivatebot-telegram.service` (auto-enabled if `TELEGRAM_BOT_TOKEN` is set)
3. **Inspect status & logs**:
   ```bash
   sudo systemctl status myprivatebot-core myprivatebot-discord myprivatebot-telegram
   sudo journalctl -u myprivatebot-core -f
   ```

---

### Option 3: VPS via Docker Compose + Reverse Proxy

1. **Prepare `.env` locally first** (so secrets and DB paths are initialized):
   ```bash
   git clone https://github.com/dian-dwi-78/MyPrivateBot.git
   cd MyPrivateBot
   python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
   .venv/bin/python scripts/setup.py
   ```
2. **Start containers**:
   ```bash
   docker compose -f deploy/docker-compose.yml up -d --build
   ```
   Persistent state is mounted from `.env`, `data/`, `backups/`, `logs/`, and `user_custom/`.
3. **Expose over HTTPS** (when hosting behind a domain):
   - Set `DASHBOARD_NETWORK_POLICY=any` in `.env` (login, CSRF, and TOTP remain enforced).
   - Use **`deploy/Caddyfile.example`** or **`deploy/nginx.conf.example`**. Ensure SSE streams (`/v1/mobile/events/stream`) disable proxy buffering (`X-Accel-Buffering: no`, already included in `nginx.conf.example`).

---

### Option 4: PM2 or Manual CLI Run (Any OS)

```bash
# Manual
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python scripts/setup.py
.venv/bin/python run.py

# Or PM2
pm2 start deploy/ecosystem.config.cjs
pm2 save
```

---

## Android Companion App Setup (`mobile_android/`)

### 1. Build & Install APK
Ensure **JDK 17** and **Android SDK** (`ANDROID_HOME` or `local.properties` `sdk.dir=...`) are installed:
```bash
cd mobile_android
./gradlew :app:testDebugUnitTest :app:assembleDebug
adb install -r app/build/outputs/apk/debug/app-debug.apk
```
*(Or open `mobile_android/` in Android Studio and click **Run**).*

### 2. First-Time Pairing & Permissions
1. **Reachability:** Ensure your phone can reach your host IP (e.g., local Wi-Fi LAN IP when `CORE_HOST=0.0.0.0`, Tailscale IP, or HTTPS domain). Notice `DASHBOARD_NETWORK_POLICY=lan` permits `127.0.0.1`, LAN subnets, and Tailscale `100.64.0.0/10` automatically.
2. **Generate QR Pairing:** On Web Dashboard (`/`) -> **Kontrol Darurat & Pairing Identitas** -> click **+ Buat Pairing Code (5 Menit)**.
3. **Pair in App:** Open the Android app -> **Setup** -> **Scan QR Pairing** (or enter Server URL + 6-character code manually).
4. **Recommended Android Permissions (Setup -> Alarm & Push / Notif):**
   - **Notifications (`POST_NOTIFICATIONS`)**: required for push/reminder alerts.
   - **Alarms & Reminders (`SCHEDULE_EXACT_ALARM`)**: keeps scheduled reminders firing on exact time in Doze mode.
   - **Display over other apps (`SYSTEM_ALERT_WINDOW`)**: enables floating SMS-style pop-up reminder cards even when the app is closed.
   - **Notification Access (`NotificationListenerService`)**: enables zero-LLM phone notification triage & OTP masking.
   - **Battery Optimization -> Unrestricted**: prevents OEM background killers from stopping `YunoPushService` SSE streaming.
   - *(Optional)* Configure **ntfy** URL & token under **Setup -> Alarm & Push** as an extra push channel.

---

## Configuring Discord, Telegram, Gemini Models & Google Workspace

Everything below can be changed **after setup** directly in the Web Control Plane (`/`):

1. **Bots & Core Settings (`Bots, Models & Google`):**
   - Update **Discord Bot Token**, **Discord Owner ID**, **Telegram Bot Token** (`@BotFather`), **Telegram Numeric Owner ID** (`@userinfobot`), **Gemini API Key**, **Bot Name**, **Command Prefix**, and **Timezone** (`BOT_TIMEZONE`).
   - Confirm with your **6-digit TOTP code** -> click **Simpan Pengaturan & Restart Bot (TOTP)**.
   - When running with `MPB_MANAGED_ADAPTERS=1` (`run.py` / `desktop_app.py` / Docker), start/stop/restart Discord & Telegram directly from the UI. Under `systemd` or `PM2`, restart the matching service.
2. **Multi-Model Gemini & Auto-Fallback:**
   - Switch active models instantaneously from the topbar dropdown (`/` or `/chat`), or configure fallback chains and toggle **Auto-Fallback** inside **Bots, Models & Google**.
3. **Google Workspace (Gmail & Calendar):**
   - Create an OAuth Web Client in Google Cloud Console with redirect URI `http://<your-host>:<port>/v1/dashboard/integrations/google/callback`, enter `GOOGLE_CLIENT_ID` & `GOOGLE_CLIENT_SECRET` in `.env`, then authorize via Web Dashboard (**Google & Todo -> Hubungkan Akun Google**).

---

## Safe Non-Destructive Updates & Customizations

Never run raw `git reset --hard`—use the built-in updater:
- **Windows**: Double-click **`update_windows.bat`**
- **Linux / Raspberry Pi / VPS**: Run **`./deploy/update_linux.sh`**
- **Direct Python CLI**: `.venv/bin/python scripts/update.py`

What the updater guarantees:
1. Creates a hot SQLite backup (`backups/pre_update_<timestamp>.db`).
2. Auto-stashes any local modifications to tracked files (`git stash push`), pulls upstream changes (`git pull --ff-only`), and re-applies your edits (`git stash pop`).
3. Appends only **missing new keys** from `.env.example` into `.env` without overwriting existing secrets or settings.
4. Preserves your SQLite DB, `backups/`, `logs/`, and `user_custom/`.
5. Runs idempotent schema migrations (`init_db()`) and restarts active `systemd` or `PM2` services on Linux.

### Persistent CSS Overrides (`user_custom/custom.css`)
Customize themes, accents, fonts, or backgrounds inside `user_custom/custom.css` (git-ignored, automatically created on first update/run and served at `/user-custom.css` by both `/` and `/chat`):
```css
:root {
  --accent: #8b5cf6;
  --accent-hover: #7c3aed;
}
```

---

## Environment Variables Reference

See [`.env.example`](.env.example) for the full template:

| Variable | Default | Purpose |
| --- | --- | --- |
| `BOT_NAME` / `OWNER_NAME` | `MyPrivateBot` / `Owner` | Displayed brand name and owner reference |
| `COMMAND_PREFIX` | `!` | Chat command prefix (`!` or custom; `/` also accepted) |
| `BOT_TIMEZONE` | `Asia/Jakarta` | IANA timezone (`LOCAL_TZ` via `tzdata`) |
| `GEMINI_API_KEY` | *(required)* | Google Gemini API key |
| `GEMINI_MODEL` | `gemini-3.5-flash-lite` | Primary LLM model ID |
| `GEMINI_FALLBACK_MODELS` | `gemini-2.5-flash-lite,...` | Comma-separated fallback order on errors |
| `GEMINI_AUTO_FALLBACK` | `1` | Enable (`1`) or disable (`0`) automatic fallback |
| `CORE_HOST` / `CORE_PORT` | `127.0.0.1` / `8000` | Bind address (`0.0.0.0` for LAN/Tailscale/Docker) |
| `DASHBOARD_NETWORK_POLICY` | `lan` | Web/Mobile IP access gate: `lan`, `localhost`, `tailscale`, `any` |
| `DASHBOARD_USERNAME` / `DASHBOARD_PASSWORD` | `admin` / *(set during setup)* | Web dashboard login credentials |
| `DASHBOARD_TOTP_SECRET` | *(auto-generated)* | Base32 secret for RFC 6238 6-digit TOTP |
| `TOKEN_ENCRYPTION_KEY` | *(auto-generated)* | 64-hex AES-256-GCM key for OAuth/MQTT secrets |
| `MPB_MANAGED_ADAPTERS` | `1` | `1` = core supervises Discord/Telegram; `0` = external (`systemd`/`PM2`) |

---

## Deterministic Chat Commands (`PREFIX`, default `!`)

Available in **Web Chat**, **PWA (`/chat`)**, **Android App**, **Discord**, and **Telegram**:
- `!help` — Show all commands
- `!status` / `!stats` — Hardware CPU/RAM/temp, kill switch, and active persona
- `!persona [slug]` — View or switch persona (`assistant`, `coach`, `engineer`, or custom)
- `!model [model_id]` — View or change active Gemini model
- `!agenda [hari ini|besok|minggu ini]` — Render scheduled reminders/agenda using customizable template
- `!remind <natural text>` — Create one-shot, recurring, or nag schedule
- `!done <id>` / `!snooze <id> [duration]` — Acknowledge or snooze active reminder
- `!todo [title]` / `!done_todo <id>` — List or manage backlog to-dos
- `!money [period]` — Financial summary across ledger accounts
- `!income <amount> [@acc] [note]` — Record income
- `!expense <amount> [@acc] [note]` — Record expense
- `!transfer <amount> <@from> <@to> [note]` — Transfer between accounts
- `!send <device_name> <payload>` — Publish actuator command via MQTT
- `!busy <duration> [reason]` / `!unbusy` — Toggle Busy Mode
- `!sleep` / `!wake` — Mute/unmute proactive check-ins
- `!pair` / `!claim <code>` — Pair a new Discord/Telegram account as verified owner

---

## Security & Privacy Architecture

- **Trust & Tool Tiers (`R0`–`R3`)**: Read-only tools run freely (`R0`/`R1`); external mutations such as sending emails (`gmail_send_email`), publishing MQTT actuators, or Calendar modifications require approval (`R2` confirmation or `R3` TOTP).
- **Adapter Isolation (`SI-16`)**: Discord/Telegram adapters authenticate with `X-Service-Token`, `X-Timestamp`, `X-Nonce` replay defense, and HMAC-SHA256 `X-Signature`. Service tokens are strictly blocked from `/v1/finance/*`, `/v1/reminders/*`, and `/v1/agenda`.
- **Financial Privacy (`SI-12`)**: Ledger totals and transaction rows are excluded from LLM long-term memory extraction.
- **Secret Hygiene**: OAuth tokens and MQTT passwords are encrypted at rest via AES-256-GCM (`TOKEN_ENCRYPTION_KEY`); `.env`, `*.db`, backups, and `user_custom/` are excluded via `.gitignore`.

---

## Verification & Automated Tests

Run all automated suites before deploying or after customizing:

```bash
# 1. Core, Security, Portability, Multi-Model, Email, Pro Finance & Agenda Templates (16 suites)
.venv/bin/python scripts/test_core.py

# 2. Android Mobile API, QR Pairing, OTP Filter, Proactive CRUD & SSE Popups
.venv/bin/python scripts/test_mobile_and_proactive.py

# 3. Android Unit Tests & APK Build
cd mobile_android && ./gradlew :app:testDebugUnitTest :app:assembleDebug
```

*(On Windows, replace `.venv/bin/python` with `.\.venv\Scripts\python.exe` and `./gradlew` with `.\gradlew.bat`.)*

---

## Troubleshooting

- **Windows opens `.ps1` in Notepad:** Double-click **`setup_windows.bat`** instead, or run `powershell -ExecutionPolicy Bypass -File .\setup_windows.ps1`.
- **`HTTP 403` / Dashboard Blocked from Another Device:** Check `CORE_HOST=0.0.0.0` (so it binds beyond `127.0.0.1`) and verify `DASHBOARD_NETWORK_POLICY` (`lan` allows private LAN + Tailscale; use `any` behind a public HTTPS reverse proxy).
- **Gemini `429 RESOURCE_EXHAUSTED` or `403 PERMISSION_DENIED`:** Verify billing/free-tier quota in Google AI Studio or enable **Auto-Fallback** (`GEMINI_AUTO_FALLBACK=1`) with secondary models (`gemini-2.5-flash-lite, gemini-2.5-flash, gemini-2.0-flash`) in **Bots, Models & Google**.
- **Android Alarms Missed or Delayed:** Grant **Alarms & Reminders**, **Display over other apps**, and set Battery usage to **Unrestricted** in Android App Info.
- **Stale Browser Assets After Update:** Press `Ctrl+F5` to clear cached dashboard HTML/JS.

---

## License

[MIT License](LICENSE)
