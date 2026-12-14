#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."
PY_BIN=".venv/bin/python"
if [[ ! -x "$PY_BIN" ]]; then
  PY_BIN="$(command -v python3)"
fi

"$PY_BIN" scripts/update.py

if command -v systemctl >/dev/null 2>&1; then
  for svc in myprivatebot-core myprivatebot-discord myprivatebot-telegram; do
    if systemctl is-active --quiet "$svc" 2>/dev/null; then
      echo "[UPDATE] Restarting systemd service: $svc"
      sudo systemctl restart "$svc"
    fi
  done
fi

if command -v pm2 >/dev/null 2>&1; then
  if pm2 list 2>/dev/null | grep -q "myprivatebot-core"; then
    echo "[UPDATE] Restarting PM2 ecosystem..."
    pm2 restart myprivatebot-core || true
    pm2 restart myprivatebot-discord 2>/dev/null || true
    pm2 restart myprivatebot-telegram 2>/dev/null || true
  fi
fi
