#!/bin/bash
# Starts the Application Assistant on this Mac and opens it in the browser.
set -e
cd "$(dirname "$0")"
# Needs Python 3.10+. macOS ships 3.9, so prefer a newer one (e.g. from `brew install python@3.12`).
PY=""
for c in python3.13 python3.12 python3.11 python3.10 python3; do
  if command -v "$c" >/dev/null && "$c" -c 'import sys; sys.exit(sys.version_info < (3, 10))'; then PY="$c"; break; fi
done
if [ -z "$PY" ]; then
  echo "This app needs Python 3.10 or newer. Install it with: brew install python@3.12"
  exit 1
fi
if [ ! -d .venv ]; then
  echo "First run: setting things up (one minute)..."
  "$PY" -m venv .venv
  ./.venv/bin/pip install --quiet --upgrade pip
fi
./.venv/bin/pip install --quiet -r requirements.txt
PORT="${PORT:-8765}"
[ -n "$TAILOR_NO_OPEN" ] || ( sleep 2 && open "http://localhost:$PORT" 2>/dev/null || true ) &
echo "Application Assistant is running at http://localhost:$PORT  (press Ctrl+C to stop)"
exec ./.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port "$PORT"
