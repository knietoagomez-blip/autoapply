#!/bin/bash
# Build one universal (Apple silicon + Intel) unsigned app and DMG on an Apple silicon Mac.
# Signs the source zip when HANDSOFF_SIGNING_KEY is set (base64 of the 32-byte Ed25519 seed);
# HANDSOFF_REQUIRE_SIGNING=1 makes a missing key fail the build. Every build self-tests the
# bundled verify-source binary with a throwaway key, and checks a real signature with it.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
ACTUAL_ARCH="$(/usr/bin/uname -m)"
[[ "$ACTUAL_ARCH" == "arm64" ]] || { echo "Use an Apple silicon Mac runner." >&2; exit 2; }

OUT="$ROOT/build/mac-universal"
APP="$OUT/HandsOff.app"
TMP="$OUT/uv-download"
UV_VERSION="0.13.10"
CRYPTOGRAPHY="cryptography==50.0.1"  # signing only, in a throwaway env; never shipped in the app
PUBKEY="$ROOT/release_keys/handsoff-ed25519.pub"
if [[ "${HANDSOFF_REQUIRE_SIGNING:-}" == "1" && -z "${HANDSOFF_SIGNING_KEY:-}" ]]; then
  echo "HANDSOFF_REQUIRE_SIGNING=1 but HANDSOFF_SIGNING_KEY is not set. Not building an unsigned release." >&2
  exit 1
fi
if [[ -n "${HANDSOFF_SIGNING_KEY:-}" && ! -s "$PUBKEY" ]]; then
  echo "Missing $PUBKEY. Run mac/release/make_signing_key.py and commit the .pub file." >&2
  exit 1
fi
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

# verify-source: the CryptoKit checker bootstrap.sh runs on every downloaded update.
VERIFY="$APP/Contents/Resources/verify-source"
swiftc -target arm64-apple-macosx13.0 -O "$ROOT/mac/release/verify_source.swift" -o "$TMP/verify-arm64"
swiftc -target x86_64-apple-macosx13.0 -O "$ROOT/mac/release/verify_source.swift" -o "$TMP/verify-x86_64"
/usr/bin/lipo -create "$TMP/verify-arm64" "$TMP/verify-x86_64" -output "$VERIFY"
chmod 755 "$VERIFY"
if [[ -s "$PUBKEY" ]]; then
  cp "$PUBKEY" "$APP/Contents/Resources/release.pub"
else
  echo "WARNING: no release_keys/handsoff-ed25519.pub. This app will refuse every downloaded update." >&2
fi

ZIP="$APP/Contents/Resources/handsoff-source.zip"
# --no-build: wheels only, so no package build script ever runs. The first call (which installs
# cryptography) runs without the signing key in its environment.
SIGNPY=("$APP/Contents/Resources/uv-arm64" run --quiet --no-project --no-build --with "$CRYPTOGRAPHY" \
  python "$ROOT/mac/release/sign_source.py")
export UV_CACHE_DIR="$OUT/uv-cache"
env -u HANDSOFF_SIGNING_KEY "${SIGNPY[@]}" selftest "$VERIFY" "$ZIP"
if [[ -n "${HANDSOFF_SIGNING_KEY:-}" ]]; then
  "${SIGNPY[@]}" sign "$ZIP" "$OUT/handsoff-source.zip.sig"
  "$VERIFY" "$(tr -d '[:space:]' < "$APP/Contents/Resources/release.pub")" "$ZIP" "$OUT/handsoff-source.zip.sig" || {
    echo "The signed source zip failed verify-source. Not publishing." >&2; exit 1; }
  echo "Source zip signed and verified."
else
  echo "HANDSOFF_SIGNING_KEY not set: the source zip is not signed (fine for a build-only run)."
fi
unset UV_CACHE_DIR
/usr/bin/codesign --force --deep --sign - "$APP"

DMGROOT="$OUT/dmg"
mkdir -p "$DMGROOT"
cp -R "$APP" "$DMGROOT/HandsOff.app"
ln -s /Applications "$DMGROOT/Applications"
/usr/bin/hdiutil create -quiet -volname HandsOff -srcfolder "$DMGROOT" \
  -ov -format UDZO "$OUT/HandsOff-macos-universal.dmg"
cp "$APP/Contents/Resources/handsoff-source.zip" "$OUT/handsoff-source.zip"
cp "$APP/Contents/Resources/handsoff-source.sha256" "$OUT/handsoff-source.sha256"
