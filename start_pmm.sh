#!/usr/bin/env bash
# Personal Media Manager - Launcher Linux sicuro (127.0.0.1, frontend dist, log privati)
set -euo pipefail
umask 077

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HOST="${PMM_HOST:-127.0.0.1}"
PORT="${PMM_PORT:-8000}"
LOG_DIR="${XDG_STATE_HOME:-$HOME/.local/state}/personal-media-manager"
PID_FILE="${PROJECT_DIR}/backend/data/.pmm.pid"
mkdir -p "$LOG_DIR" "${PROJECT_DIR}/backend/data"
chmod 700 "$LOG_DIR" "${PROJECT_DIR}/backend/data"

if [ ! -d "${PROJECT_DIR}/backend/venv" ]; then
  python3 -m venv "${PROJECT_DIR}/backend/venv"
  "${PROJECT_DIR}/backend/venv/bin/pip" install -q -r "${PROJECT_DIR}/backend/requirements.txt"
fi

if [ ! -f "${PROJECT_DIR}/frontend/dist/index.html" ]; then
  npm --prefix "${PROJECT_DIR}/frontend" run build
fi

cd "${PROJECT_DIR}/backend"
./venv/bin/uvicorn app.main:app --host "$HOST" --port "$PORT" >> "${LOG_DIR}/backend.log" 2>&1 &
PID=$!
echo "$PID" > "$PID_FILE"
chmod 600 "$PID_FILE"

cleanup() {
  kill "$PID" 2>/dev/null || true
  rm -f "$PID_FILE"
}
trap cleanup SIGINT SIGTERM EXIT

for _ in {1..30}; do
  if curl -sf "http://127.0.0.1:${PORT}/api/v1/health" >/dev/null 2>&1; then
    command -v xdg-open >/dev/null 2>&1 && xdg-open "http://127.0.0.1:${PORT}" >/dev/null 2>&1 || true
    break
  fi
  sleep 0.4
done

echo "Personal Media Manager attivo su http://${HOST}:${PORT} (log: ${LOG_DIR}/backend.log)"
wait "$PID"
