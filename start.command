#!/bin/bash
# CareerWell — double-click to start (macOS), or run ./start.command (macOS/Linux).
# The first run sets everything up (a few minutes); after that it opens straight away.
cd "$(dirname "$0")" || exit 1

fail() { echo; echo "❌ $1"; read -r -p "Press Enter to close..."; exit 1; }

PY=""
for p in python3.14 python3.13 python3.12 python3.11 python3; do
  if command -v "$p" >/dev/null 2>&1 && "$p" -c 'import sys; sys.exit(sys.version_info < (3, 11))'; then PY="$p"; break; fi
done
[ -x venv/bin/python ] || [ -n "$PY" ] || fail "Python 3.11 or newer is needed. Install it from https://www.python.org/downloads/ and double-click start.command again."

if [ ! -x venv/bin/python ]; then
  echo "First run: setting up CareerWell (this takes a few minutes)..."
  "$PY" -m venv venv || fail "Couldn't create the Python environment."
fi
# (Re)install when requirements.txt changes, e.g. after 'git pull'.
if [ ! -f venv/.installed ] || [ requirements.txt -nt venv/.installed ]; then
  echo "Installing / updating packages..."
  venv/bin/python -m pip install -q --upgrade pip
  venv/bin/python -m pip install -q -r requirements.txt || fail "Installing packages failed (check your internet connection)."
  venv/bin/python -m playwright install chromium || fail "Installing the browser for auto-fill failed."
  touch venv/.installed
fi

echo "Starting CareerWell — it opens in your web browser. Keep this window open while you use it (close it to stop)."
venv/bin/python branding.py
exec venv/bin/python -m streamlit run app.py --server.headless false --browser.gatherUsageStats false
