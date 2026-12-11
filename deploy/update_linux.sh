#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."
PY_BIN=".venv/bin/python"
if [[ ! -x "$PY_BIN" ]]; then
  PY_BIN="$(command -v python3)"
fi

"$PY_BIN" scripts/update.py
