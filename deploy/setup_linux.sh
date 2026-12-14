#!/usr/bin/env bash
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
APP_USER="$(whoami)"

echo "=== MyPrivateBot Linux / VPS / Raspberry Pi Setup (systemd) ==="
cd "$APP_DIR"

if [ ! -d "$APP_DIR/.venv" ]; then
    python3 -m venv "$APP_DIR/.venv"
fi

"$APP_DIR/.venv/bin/pip" install --upgrade pip
"$APP_DIR/.venv/bin/pip" install -r "$APP_DIR/requirements.txt"

mkdir -p "$APP_DIR/user_custom" "$APP_DIR/backups" "$APP_DIR/logs"

if [ ! -f "$APP_DIR/.env" ]; then
    "$APP_DIR/.venv/bin/python" "$APP_DIR/scripts/setup.py"
fi

sudo tee /etc/systemd/system/myprivatebot-core.service >/dev/null <<EOF
[Unit]
Description=MyPrivateBot Core (FastAPI + Web Control Plane + IoT)
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=$APP_USER
WorkingDirectory=$APP_DIR
Environment=PYTHONPATH=$APP_DIR
Environment=MPB_MANAGED_ADAPTERS=0
EnvironmentFile=$APP_DIR/.env
ExecStart=$APP_DIR/.venv/bin/python -m core.main
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF

sudo tee /etc/systemd/system/myprivatebot-discord.service >/dev/null <<EOF
[Unit]
Description=MyPrivateBot Discord Adapter
After=network-online.target myprivatebot-core.service
Requires=myprivatebot-core.service

[Service]
Type=simple
User=$APP_USER
WorkingDirectory=$APP_DIR
Environment=PYTHONPATH=$APP_DIR
EnvironmentFile=$APP_DIR/.env
ExecStart=$APP_DIR/.venv/bin/python $APP_DIR/adapters/discord_bot/bot.py
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF

sudo tee /etc/systemd/system/myprivatebot-telegram.service >/dev/null <<EOF
[Unit]
Description=MyPrivateBot Telegram Adapter
After=network-online.target myprivatebot-core.service
Requires=myprivatebot-core.service

[Service]
Type=simple
User=$APP_USER
WorkingDirectory=$APP_DIR
Environment=PYTHONPATH=$APP_DIR
EnvironmentFile=$APP_DIR/.env
ExecStart=$APP_DIR/.venv/bin/python $APP_DIR/adapters/telegram_bot/bot.py
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF

sudo systemctl daemon-reload
sudo systemctl enable --now myprivatebot-core.service

if grep -qE '^DISCORD_TOKEN=[^[:space:]#]+' "$APP_DIR/.env" && ! grep -qE '^DISCORD_TOKEN=your_discord' "$APP_DIR/.env"; then
    sudo systemctl enable --now myprivatebot-discord.service
fi
if grep -qE '^TELEGRAM_BOT_TOKEN=[^[:space:]#]+' "$APP_DIR/.env" && ! grep -qE '^TELEGRAM_BOT_TOKEN=your_telegram' "$APP_DIR/.env"; then
    sudo systemctl enable --now myprivatebot-telegram.service
fi

echo "Setup finished!"
echo "- Core logs    : sudo journalctl -u myprivatebot-core -f"
echo "- Discord logs : sudo journalctl -u myprivatebot-discord -f"
echo "- Telegram logs: sudo journalctl -u myprivatebot-telegram -f"
