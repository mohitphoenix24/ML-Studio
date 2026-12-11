#!/usr/bin/env bash
# Run backend (http://localhost:8000) and frontend (http://localhost:5173) together. Ctrl+C stops both.
# The frontend dev server proxies /api to the backend, so the browser needs no CORS setup.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PY="$ROOT/.venv/bin/python"
[[ -x "$PY" ]] || { echo "No virtualenv at $ROOT/.venv - run: make setup" >&2; exit 1; }
[[ -d "$ROOT/frontend/node_modules" ]] || { echo "Frontend deps missing - run: make setup" >&2; exit 1; }
# Stop any leftover instances (e.g. a previous `make dev`, a stray uvicorn or vite) so the ports are free.
# For each listener we also stop its parent when that is a reloader/launcher, otherwise it would respawn it.
free_port() {
  local port="$1" pid ppid pargs pids
  pids=$(ss -ltnp 2>/dev/null | awk -v p=":$port" '$4 ~ p"$"' | grep -o 'pid=[0-9]*' | cut -d= -f2 | sort -u || true)
  [[ -z "$pids" ]] && return 0
  for pid in $pids; do
    [[ "$pid" == "$$" ]] && continue
    ppid=$(ps -o ppid= -p "$pid" 2>/dev/null | tr -d ' ' || true)
    pargs=$(ps -o args= -p "$ppid" 2>/dev/null || true)
    echo "Port $port is in use by pid $pid ($(ps -o comm= -p "$pid" 2>/dev/null)); stopping it"
    # Only known launchers, matched at the START of the command line (never arbitrary text such as "dev.sh").
    if [[ -n "$ppid" && "$ppid" != "$$" && "$pargs" =~ ^(npm\ run\ dev|sh\ -c\ vite|[^\ ]*python[0-9.]*\ -m\ uvicorn\ app\.main:app) ]]; then
      kill "$ppid" 2>/dev/null || true
    fi
    kill "$pid" 2>/dev/null || true
  done
  for _ in $(seq 1 20); do ss -ltn 2>/dev/null | grep -q ":$port " || return 0; sleep 0.25; done
  for pid in $(ss -ltnp 2>/dev/null | awk -v p=":$port" '$4 ~ p"$"' | grep -o 'pid=[0-9]*' | cut -d= -f2 | sort -u); do kill -9 "$pid" 2>/dev/null || true; done
  sleep 0.5
  ss -ltn 2>/dev/null | grep -q ":$port " && { echo "Could not free port $port" >&2; exit 1; } || true
}
free_port 8000
free_port 5173

cd "$ROOT/backend"
PYTHONPATH= "$PY" -m uvicorn app.main:app --reload --port 8000 &
API_PID=$!
trap 'kill $API_PID 2>/dev/null || true' EXIT INT TERM

# wait until the API answers so the page doesn't open to an error
for _ in $(seq 1 40); do curl -fs http://127.0.0.1:8000/api/health >/dev/null 2>&1 && break; sleep 0.5; done
curl -fs http://127.0.0.1:8000/api/health >/dev/null 2>&1 || { echo "Backend did not start - see output above." >&2; exit 1; }
echo "Backend ready. Opening the frontend at http://localhost:5173"

cd "$ROOT/frontend"
npm run dev
