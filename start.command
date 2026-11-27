#!/bin/bash
# T25: double-click on a Mac to open HandsOff (first time: right-click > Open).
cd "$(dirname "$0")" || exit 1
if [ ! -f venv/bin/activate ]; then
  echo "No venv yet. In Terminal, run once in this folder:"
  echo "  python3 -m venv venv && source venv/bin/activate && pip install -r requirements.txt && playwright install chromium"
  read -r -p "Press Enter to close." _; exit 1
fi
source venv/bin/activate
# web.py first updates HandsOff to the newest version when it safely can (updater.py).
exec python web.py
