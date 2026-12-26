#!/usr/bin/env bash
# ==============================================================================
# Personal Media Manager - Script di Arresto Sicuro (PID File)
# ==============================================================================

set -u
PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PID_FILE="${PROJECT_DIR}/backend/data/.pmm.pid"

echo -ne "\033]0;Arresta Personal Media Manager\007"
echo ""
echo "Arresto di Personal Media Manager..."

if [ -f "$PID_FILE" ]; then
    PID="$(cat "$PID_FILE" 2>/dev/null || true)"
    if [ -n "$PID" ] && kill -0 "$PID" 2>/dev/null; then
        CMD="$(ps -p "$PID" -o command= 2>/dev/null || true)"
        if [[ "$CMD" == *"uvicorn"* && "$CMD" == *"app.main:app"* ]]; then
            echo "  ↻ Terminazione server PMM (PID $PID)..."
            kill "$PID" 2>/dev/null || true
            for _ in {1..15}; do
                kill -0 "$PID" 2>/dev/null || break
                sleep 0.3
            done
            kill -0 "$PID" 2>/dev/null && kill -9 "$PID" 2>/dev/null || true
            echo "  ✓ Server terminato."
        else
            echo "  ! Il PID $PID non corrisponde a PMM; nessuna azione."
        fi
    else
        echo "  ✓ Nessuna istanza attiva registrata."
    fi
    rm -f "$PID_FILE"
else
    echo "  ! Nessun PID file trovato (${PID_FILE})."
    echo "    Se avviato col vecchio script, chiudi la finestra del Terminale PMM."
fi

sleep 1.2
