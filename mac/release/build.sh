#!/bin/bash
# Build one universal (Apple silicon + Intel) unsigned app and DMG on an Apple silicon Mac.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
ACTUAL_ARCH="$(/usr/bin/uname -m)"
[[ "$ACTUAL_ARCH" == "arm64" ]] || { echo "Use an Apple silicon Mac runner." >&2; exit 2; }

OUT="$ROOT/build/mac-universal"
APP="$OUT/HandsOff.app"
TMP="$OUT/uv-download"
UV_VERSION="0.13.10"
rm -rf "$OUT"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources" "$TMP"
cp "$ROOT/mac/release/Info.plist" "$APP/Contents/Info.plist"
cp "$ROOT/mac/release/bootstrap.sh" "$APP/Contents/Resources/bootstrap.sh"
cp "$ROOT/mac/HandsOff.icns" "$APP/Contents/Resources/HandsOff.icns"
if [[ -n "${HANDSOFF_GOOGLE_CLIENT_SECRET:-}" ]]; then
  printf '%s' "$HANDSOFF_GOOGLE_CLIENT_SECRET" > "$APP/Contents/Resources/gmail-oauth-client-secret"
  chmod 600 "$APP/Contents/Resources/gmail-oauth-client-secret"
  unset HANDSOFF_GOOGLE_CLIENT_SECRET
else
  echo "Building without the optional Gmail OAuth client secret." >&2
fi
python3 "$ROOT/mac/release/package_source.py" "$APP/Contents/Resources/handsoff-source.zip"
/usr/bin/shasum -a 256 "$APP/Contents/Resources/handsoff-source.zip" | \
  /usr/bin/awk '{print $1 "  handsoff-source.zip"}' > "$APP/Contents/Resources/handsoff-source.sha256"

download_uv() {
  local arch="$1" target="$2"
  local archive="uv-$arch-apple-darwin.tar.gz"
  local base="https://github.com/astral-sh/uv/releases/download/$UV_VERSION"
  /usr/bin/curl --fail --location --silent --show-error "$base/$archive" -o "$TMP/$archive"
  /usr/bin/curl --fail --location --silent --show-error "$base/$archive.sha256" -o "$TMP/$archive.sha256"
  local expected actual
  expected="$(/usr/bin/awk '{print $1}' "$TMP/$archive.sha256")"
  actual="$(/usr/bin/shasum -a 256 "$TMP/$archive" | /usr/bin/awk '{print $1}')"
  [[ -n "$expected" && "$expected" == "$actual" ]] || { echo "uv $arch checksum failed." >&2; exit 1; }
  /usr/bin/tar -xzf "$TMP/$archive" -C "$TMP"
  local binary
  binary="$(/usr/bin/find "$TMP/uv-$arch-apple-darwin" -type f -name uv -print -quit)"
  [[ -n "$binary" ]] || { echo "uv $arch binary is missing." >&2; exit 1; }
  cp "$binary" "$APP/Contents/Resources/uv-$target"
  chmod 755 "$APP/Contents/Resources/uv-$target"
}

download_uv aarch64 arm64
download_uv x86_64 x86_64
chmod 755 "$APP/Contents/Resources/bootstrap.sh"
swiftc -parse-as-library -target arm64-apple-macosx13.0 -O \
  -framework AppKit -framework SwiftUI "$ROOT/mac/release/HandsOffApp.swift" -o "$TMP/HandsOff-arm64"
swiftc -parse-as-library -target x86_64-apple-macosx13.0 -O \
  -framework AppKit -framework SwiftUI "$ROOT/mac/release/HandsOffApp.swift" -o "$TMP/HandsOff-x86_64"
/usr/bin/lipo -create "$TMP/HandsOff-arm64" "$TMP/HandsOff-x86_64" \
  -output "$APP/Contents/MacOS/HandsOff"
/usr/bin/codesign --force --deep --sign - "$APP"

DMGROOT="$OUT/dmg"
mkdir -p "$DMGROOT"
cp -R "$APP" "$DMGROOT/HandsOff.app"
ln -s /Applications "$DMGROOT/Applications"
/usr/bin/hdiutil create -quiet -volname HandsOff -srcfolder "$DMGROOT" \
  -ov -format UDZO "$OUT/HandsOff-macos-universal.dmg"
cp "$APP/Contents/Resources/handsoff-source.zip" "$OUT/handsoff-source.zip"
cp "$APP/Contents/Resources/handsoff-source.sha256" "$OUT/handsoff-source.sha256"
