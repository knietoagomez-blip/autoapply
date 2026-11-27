#!/bin/bash
# Runs inside AutoApply.app (copied there by install_mac_app.command).
# If AutoApply is already running, just opens the page; else starts it with start.command in Terminal,
# so the log stays visible and closing the window (or Ctrl+C) stops it.
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cat "$HERE/../Resources/repo_path" 2>/dev/null)"
PORT="${AUTOAPPLY_PORT:-8765}"

say() {
  if command -v osascript >/dev/null 2>&1; then
    osascript -e "display dialog \"$1\" with title \"AutoApply\" buttons {\"OK\"} default button 1 with icon caution" >/dev/null 2>&1
  else
    echo "$1"
  fi
}

if [ -z "$REPO" ] || [ ! -f "$REPO/start.command" ]; then
  say "Can't find the autoapply folder (it was at: ${REPO:-unknown}). If you moved it, run install_mac_app.command again from its new place."
  exit 1
fi

if (exec 3<>"/dev/tcp/127.0.0.1/$PORT") 2>/dev/null; then
  open "http://127.0.0.1:$PORT/"
else
  open -a Terminal "$REPO/start.command"
fi
