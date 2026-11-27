#!/bin/bash
# Makes AutoApply.app (with its icon) so AutoApply opens from Applications, Launchpad or the Dock.
# Stopgap until the full desktop app (roadmap T28).
# Run once: double-click this file (first time: right-click > Open), or in Terminal: bash install_mac_app.command
# Options: --dest DIR (default ~/Applications), --no-reveal (don't open Finder at the end).
# Run it again after moving the autoapply folder. To remove: drag AutoApply.app to the Trash.
set -e
REPO="$(cd "$(dirname "$0")" && pwd)"
DEST="$HOME/Applications"
REVEAL=1
while [ $# -gt 0 ]; do
  case "$1" in
    --dest) DEST="$2"; shift 2 ;;
    --no-reveal) REVEAL=0; shift ;;
    *) echo "Unknown option: $1"; exit 2 ;;
  esac
done

APP="$DEST/AutoApply.app"
mkdir -p "$DEST"
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cp "$REPO/mac/AutoApply.icns" "$APP/Contents/Resources/AutoApply.icns"
cp "$REPO/mac/launcher.sh" "$APP/Contents/MacOS/AutoApply"
chmod 755 "$APP/Contents/MacOS/AutoApply"
printf '%s\n' "$REPO" > "$APP/Contents/Resources/repo_path"

cat > "$APP/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key><string>AutoApply</string>
  <key>CFBundleDisplayName</key><string>AutoApply</string>
  <key>CFBundleIdentifier</key><string>local.autoapply.launcher</string>
  <key>CFBundleExecutable</key><string>AutoApply</string>
  <key>CFBundleIconFile</key><string>AutoApply</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>0.1</string>
  <key>CFBundleVersion</key><string>1</string>
  <key>LSMinimumSystemVersion</key><string>10.13</string>
</dict>
</plist>
PLIST

# Gatekeeper: files downloaded from the internet carry a quarantine flag, and macOS then
# refuses to open them ("can't be opened because Apple cannot check it"). This app was built
# here, so drop any flag from it and from the launcher it opens, and give it a local signature.
chmod +x "$REPO/start.command" 2>/dev/null || true
if command -v xattr >/dev/null 2>&1; then
  xattr -dr com.apple.quarantine "$APP" 2>/dev/null || true
  xattr -d com.apple.quarantine "$REPO/start.command" 2>/dev/null || true
fi
if command -v codesign >/dev/null 2>&1; then
  codesign --force --sign - "$APP" >/dev/null 2>&1 || true
fi
touch "$APP"  # so Finder and the Dock pick up the icon

echo "Installed $APP"
echo "Open it from Launchpad or Applications. To keep it in the Dock: open it, then right-click its Dock icon > Options > Keep in Dock."
echo "If macOS still says it can't be opened: right-click AutoApply.app > Open > Open (once)."
if [ "$REVEAL" = 1 ] && command -v open >/dev/null 2>&1; then
  open -R "$APP" || true
fi
