#!/usr/bin/env bash
# ==============================================================================
# Personal Media Manager - Avvio Rapido macOS (Sicuro & Produzione Locale)
# ==============================================================================

set -u
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin:$PATH"
umask 077

echo -ne "\033]0;Personal Media Manager (In Esecuzione)\007"

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$PROJECT_DIR"

HOST="${PMM_HOST:-127.0.0.1}"
PORT="${PMM_PORT:-8000}"
LOG_DIR="${HOME}/Library/Logs/PersonalMediaManager"
PID_FILE="${PROJECT_DIR}/backend/data/.pmm.pid"
mkdir -p "$LOG_DIR" "${PROJECT_DIR}/backend/data"
chmod 700 "$LOG_DIR" "${PROJECT_DIR}/backend/data"
BACKEND_LOG="${LOG_DIR}/backend.log"

clear
cat << "EOF"
  ____                               _   __  __          _ _
 |  _ \ ___ _ __ ___  ___  _ __   __ _| | |  \/  | ___   __| (_) __ _
 | |_) / _ \ '__/ __|/ _ \| '_ \ / _` | | | |\/| |/ _ \ / _` | |/ _` |
 |  __/  __/ |  \__ \ (_) | | | | (_| | | | |  | |  __/| (_| | | (_| |
 |_|   \___|_|  |___/\___/|_| |_|\__,_|_| |_|  |_|\___| \__,_|_|\__,_|

             GESTORE MULTIMEDIALE LOCALE & BACKUP PRIVATO
==========================================================================
EOF

echo ""
echo "[1/4] Controllo istanza precedente..."
if [ -f "$PID_FILE" ]; then
    OLD_PID="$(cat "$PID_FILE" 2>/dev/null || true)"
    if [ -n "$OLD_PID" ] && kill -0 "$OLD_PID" 2>/dev/null; then
        OLD_CMD="$(ps -p "$OLD_PID" -o command= 2>/dev/null || true)"
        if [[ "$OLD_CMD" == *"uvicorn"* && "$OLD_CMD" == *"app.main:app"* ]]; then
            echo "  ↻ Arresto istanza PMM precedente (PID $OLD_PID)..."
            kill "$OLD_PID" 2>/dev/null || true
            for _ in {1..10}; do
                kill -0 "$OLD_PID" 2>/dev/null || break
                sleep 0.3
            done
        fi
    fi
    rm -f "$PID_FILE"
fi

# Verifica ambiente virtuale Python Backend
if [ ! -d "$PROJECT_DIR/backend/venv" ]; then
    echo "📦 Creazione ambiente virtuale Python..."
    python3 -m venv "$PROJECT_DIR/backend/venv"
    "$PROJECT_DIR/backend/venv/bin/pip" install -q -r "$PROJECT_DIR/backend/requirements.txt"
fi

# Compila frontend di produzione se mancante
echo "[2/4] Verifica build Frontend..."
if [ ! -f "$PROJECT_DIR/frontend/dist/index.html" ]; then
    echo "  ↻ Compilazione frontend di produzione in corso..."
    npm --prefix "$PROJECT_DIR/frontend" run build
fi

# Avvio server unico FastAPI (API + Frontend dist compilato, senza --reload)
echo "[3/4] Avvio server locale su http://${HOST}:${PORT} ..."
cd "$PROJECT_DIR/backend"
"$PROJECT_DIR/backend/venv/bin/uvicorn" app.main:app --host "$HOST" --port "$PORT" >> "$BACKEND_LOG" 2>&1 &
BACKEND_PID=$!
echo "$BACKEND_PID" > "$PID_FILE"
chmod 600 "$PID_FILE" "$BACKEND_LOG" 2>/dev/null || true

cleanup() {
    echo ""
    echo "=========================================================================="
    echo "Arresto di Personal Media Manager in corso..."
    if [ -n "${BACKEND_PID:-}" ] && kill -0 "$BACKEND_PID" 2>/dev/null; then
        kill "$BACKEND_PID" 2>/dev/null || true
        for _ in {1..10}; do
            kill -0 "$BACKEND_PID" 2>/dev/null || break
            sleep 0.3
        done
        kill -0 "$BACKEND_PID" 2>/dev/null && kill -9 "$BACKEND_PID" 2>/dev/null || true
    fi
    rm -f "$PID_FILE"
    echo "✓ Servizi terminati correttamente. Puoi chiudere questa finestra."
    echo "=========================================================================="
    exit 0
}
trap cleanup SIGINT SIGTERM EXIT

echo "  ↻ Attesa disponibilità del server..."
for _ in {1..30}; do
    if curl -sf "http://127.0.0.1:${PORT}/api/v1/health" >/dev/null 2>&1; then
        echo "  ✓ Server pronto su http://${HOST}:${PORT}"
        break
    fi
    sleep 0.4
done

echo "[4/4] Apertura automatica nel browser..."
open "http://127.0.0.1:${PORT}"

echo ""
echo "=========================================================================="
echo "  PERSONAL MEDIA MANAGER È ATTIVO (Modalità Locale Sicura)"
echo "--------------------------------------------------------------------------"
echo "  Web App:   http://${HOST}:${PORT}"
echo "  Log (0600): ${BACKEND_LOG}"
echo "--------------------------------------------------------------------------"
echo "  Premi [q] o [Ctrl + C] per fermare l'applicazione."
echo "=========================================================================="
echo ""

while kill -0 "$BACKEND_PID" 2>/dev/null; do
    if read -r -t 1 -n 1 key 2>/dev/null; then
        if [[ "$key" == "q" || "$key" == "Q" ]]; then
            break
        fi
    fi
done
cleanup
