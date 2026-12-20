#!/bin/bash
# Qpilot — one-click start.
# Frees port 8000 if an old copy is stuck, then launches the Studio.
# The server opens http://127.0.0.1:8000 in your browser automatically.
# Run it by double-clicking this file in Finder, or `./start.command` in a terminal.

cd "$(dirname "$0")" || exit 1

# Make sure adb / node / python are findable even when launched from Finder.
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:$HOME/Library/Android/sdk/platform-tools:$PATH"

# First run: create the virtual environment and install dependencies.
if [ ! -x .venv/bin/python ]; then
  echo "Setting up for the first time (this happens once)..."
  python3 -m venv .venv || { echo "Could not create .venv — install Python 3 and try again."; exit 1; }
  ./.venv/bin/pip install -q --upgrade pip
  ./.venv/bin/pip install -q -r requirements.txt
fi

# Free port 8000 if a previous Studio is stuck holding it.
OLD=$(lsof -ti tcp:8000 2>/dev/null)
if [ -n "$OLD" ]; then
  echo "Closing the previous Studio on port 8000..."
  kill $OLD 2>/dev/null
  sleep 1
  OLD=$(lsof -ti tcp:8000 2>/dev/null)
  [ -n "$OLD" ] && kill -9 $OLD 2>/dev/null && sleep 1
fi

echo "Starting Qpilot Studio — your browser will open at http://127.0.0.1:8000"
echo "Keep this window open while you test. Close it to stop."
exec ./.venv/bin/python -m backend.server
