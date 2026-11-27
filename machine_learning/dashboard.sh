#!/usr/bin/env bash
# Usage: bash dashboard.sh {start|stop|restart|status|logs}
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
case "${OSTYPE:-}" in
    msys*|cygwin*)
        exec powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$(cygpath -w "$ROOT/dashboard.ps1")" "${1:-status}"
        ;;
esac
STATE="$ROOT/runs/dashboard"
PID_FILE="$STATE/dashboard.pid"
LOG_FILE="$STATE/streamlit.log"
PORT="${DASHBOARD_PORT:-8501}"
mkdir -p "$STATE"

running() {
    [[ -f "$PID_FILE" ]] || return 1
    read -r PID < "$PID_FILE"
    [[ "$PID" =~ ^[0-9]+$ ]] || return 1
    kill -0 "$PID" 2>/dev/null || return 1
    # Refuse to signal an unrelated process if a stale PID was reused.
    [[ -r "/proc/$PID/cmdline" ]] || return 1
    local command
    command="$(tr '\0' ' ' < "/proc/$PID/cmdline")"
    [[ "$command" == *"streamlit run $ROOT/src/symbol_classifier/dashboard.py"* ]]
}

start() {
    if running; then
        echo "Dashboard draait al (PID $PID)."
        return
    fi
    local python="${DASHBOARD_PYTHON:-}"
    if [[ -z "$python" ]]; then
        for candidate in "$ROOT/.venv/bin/python" "${VIRTUAL_ENV:-/nonexistent}/bin/python" "$HOME/projects/computer_vision/machine_learning/.venv/bin/python"; do
            if [[ -x "$candidate" ]]; then
                python="$candidate"
                break
            fi
        done
        python="${python:-python3}"
    fi
    if ! "$python" -c 'import streamlit' >/dev/null 2>&1; then
        echo "Streamlit ontbreekt in: $python" >&2
        echo "Installeer vanuit de projectroot: $python -m pip install -e ." >&2
        echo "Of kies een andere omgeving: DASHBOARD_PYTHON=/pad/naar/python bash dashboard.sh start" >&2
        return 1
    fi
    cd "$ROOT"
    nohup env PYTHONPATH="$ROOT/src${PYTHONPATH:+:$PYTHONPATH}" "$python" -m streamlit run \
        "$ROOT/src/symbol_classifier/dashboard.py" --server.headless true \
        --server.address 127.0.0.1 --server.port "$PORT" > "$LOG_FILE" 2>&1 < /dev/null &
    echo "$!" > "$PID_FILE"
    for ((attempt=0; attempt<30; attempt++)); do
        if ! running; then
            echo "Starten mislukt. Zie $LOG_FILE" >&2
            tail -n 20 "$LOG_FILE"
            return 1
        fi
        if "$python" -c 'import sys, urllib.request; urllib.request.urlopen(sys.argv[1], timeout=1)' "http://127.0.0.1:$PORT/_stcore/health" >/dev/null 2>&1; then
            echo "Dashboard gestart: http://localhost:$PORT (PID $PID)"
            return
        fi
        sleep 1
    done
    echo "Proces draait, maar reageert nog niet. Bekijk: bash dashboard.sh logs" >&2
    return 1
}

stop() {
    if ! running; then
        echo "Dashboard draait niet via dit script."
        return
    fi
    kill "$PID"
    for ((attempt=0; attempt<20; attempt++)); do
        if ! running; then
            rm -f -- "$PID_FILE"
            echo "Dashboard gestopt."
            return
        fi
        sleep 1
    done
    echo "Proces $PID is nog bezig met afsluiten; controleer status en logs." >&2
    return 1
}

case "${1:-status}" in
    start) start ;;
    stop) stop ;;
    restart) stop; start ;;
    status)
        if running; then echo "Dashboard draait (PID $PID)."; else echo "Dashboard draait niet via dit script."; fi
        ;;
    logs) touch "$LOG_FILE"; tail -n 60 -f "$LOG_FILE" ;;
    *) echo "Gebruik: bash dashboard.sh {start|stop|restart|status|logs}" >&2; exit 2 ;;
esac
