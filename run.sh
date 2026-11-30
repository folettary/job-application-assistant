#!/bin/bash
# Starts the Application Assistant on this Mac and opens it in the browser.
set -e
cd "$(dirname "$0")"
if [ ! -d .venv ]; then
  echo "First run: setting things up (one minute)..."
  python3 -m venv .venv
  ./.venv/bin/pip install --quiet --upgrade pip
fi
./.venv/bin/pip install --quiet -r requirements.txt
PORT="${PORT:-8765}"
( sleep 2 && open "http://localhost:$PORT" 2>/dev/null || true ) &
echo "Application Assistant is running at http://localhost:$PORT  (press Ctrl+C to stop)"
exec ./.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port "$PORT"
