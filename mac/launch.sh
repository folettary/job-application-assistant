#!/bin/bash
# What the Tailor app runs when you double-click it:
# get the latest version, start Tailor if it isn't running (or restart it after an update), open it in the browser.
REPO="$(cd "$(dirname "$0")/.." && pwd)"
# Apps opened from Finder get a bare PATH; add Homebrew's so a newer Python is found.
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
LOG="$HOME/Library/Logs/Tailor.log"
PORT=8765
URL="http://127.0.0.1:$PORT"
cd "$REPO" || exit 1
mkdir -p "$(dirname "$LOG")"
echo "--- $(date) opening Tailor" >>"$LOG"

notify() { osascript -e "display notification \"$1\" with title \"Tailor\"" >/dev/null 2>&1 || true; }
fail() {
  osascript -e "display alert \"Tailor couldn't start\" message \"$1\" as critical" >/dev/null 2>&1 || echo "$1" >&2
  exit 1
}
running() { curl -s -m 2 -H 'x-tailor: 1' "$URL/api/ext/status" 2>/dev/null | grep -q '"app":"Tailor"'; }

# Update, but never touch local edits.
before="$(git rev-parse HEAD 2>/dev/null)"
if [ -z "$(git status --porcelain --untracked-files=no 2>/dev/null)" ]; then
  git pull --ff-only -q >>"$LOG" 2>&1 || echo "(couldn't update; using this version)" >>"$LOG"
else
  echo "(local changes; skipped update)" >>"$LOG"
fi
after="$(git rev-parse HEAD 2>/dev/null)"

if running; then
  if [ "$before" = "$after" ]; then
    open "$URL"
    exit 0
  fi
  notify "Updating to the newest version…"
  pkill -f "uvicorn app.main:app" || true
  for _ in 1 2 3 4 5 6 7 8 9 10; do running || break; sleep 0.5; done
fi

notify "Starting Tailor…"
TAILOR_NO_OPEN=1 nohup ./run.sh >>"$LOG" 2>&1 &
pid=$!
# First start installs packages, so allow a few minutes.
for _ in $(seq 1 360); do
  if running; then
    open "$URL"
    exit 0
  fi
  if ! kill -0 "$pid" 2>/dev/null; then
    msg="$(tail -n 3 "$LOG" | tr '"' "'" | tr '\n' ' ')"
    fail "$msg  (Details: ~/Library/Logs/Tailor.log)"
  fi
  sleep 0.5
done
fail "It's taking too long to start. Details are in ~/Library/Logs/Tailor.log"
