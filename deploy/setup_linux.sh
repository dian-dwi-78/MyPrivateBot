#!/usr/bin/env bash
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
APP_USER="$(whoami)"

echo "=== MyPrivateBot Linux / Systemd Setup ==="
cd "$APP_DIR"

if [ ! -d "$APP_DIR/.venv" ]; then
    python3 -m venv "$APP_DIR/.venv"
fi

"$APP_DIR/.venv/bin/pip" install --upgrade pip
"$APP_DIR/.venv/bin/pip" install -r "$APP_DIR/requirements.txt"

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

sudo systemctl daemon-reload
sudo systemctl enable --now myprivatebot-core.service
if grep -qE '^DISCORD_TOKEN=[^[:space:]]+' "$APP_DIR/.env"; then
    sudo systemctl enable --now myprivatebot-discord.service
fi

echo "Setup finished! Check logs with: sudo journalctl -u myprivatebot-core -f"
