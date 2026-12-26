#!/usr/bin/env bash
set -euo pipefail
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin:$PATH"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

HOST="${PMM_HOST:-127.0.0.1}"
PORT="${PMM_PORT:-8089}"

if [ ! -d "backend/venv" ]; then
  echo "Creazione ambiente virtuale Python..."
  python3 -m venv backend/venv
  backend/venv/bin/pip install -q -r backend/requirements.txt
fi

if [ ! -f "frontend/dist/index.html" ]; then
  echo "Compilazione frontend in corso..."
  npm --prefix frontend run build
fi

(sleep 1.5 && command -v open >/dev/null 2>&1 && open "http://127.0.0.1:${PORT}") &

echo "Avvio Personal Media Manager su http://${HOST}:${PORT} ..."
cd backend
exec ./venv/bin/uvicorn app.main:app --host "$HOST" --port "$PORT"
