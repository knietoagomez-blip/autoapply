#!/bin/bash
# Download/update the replaceable source and launch it with a private per-user runtime.
set -euo pipefail

OWNER_REPO="knietoagomez-blip/handsoff-releases"
RELEASE="https://github.com/${OWNER_REPO}/releases/download/beta"
SUPPORT="${HANDSOFF_SUPPORT_DIR:?missing support directory}"
RESOURCES="${HANDSOFF_APP_RESOURCES:?missing app resources directory}"
case "$(/usr/bin/uname -m)" in
  arm64) ARCH="arm64" ;;
  x86_64) ARCH="x86_64" ;;
  *) echo "This beta supports Apple silicon and Intel Macs."; exit 1 ;;
esac
UV="$RESOURCES/uv-$ARCH"
mkdir -p "$SUPPORT/versions" "$SUPPORT/envs" "$SUPPORT/data"
chmod 700 "$SUPPORT" "$SUPPORT/data"

# A second launch opens the running app instead of upgrading packages under a live server.
if /usr/bin/curl -fsS --max-time 2 http://127.0.0.1:8765/ >/dev/null 2>&1; then
  /usr/bin/open http://127.0.0.1:8765/
  exit 0
fi

echo "Checking for the latest HandsOff beta…"
TMP="$SUPPORT/download-$$"
mkdir -p "$TMP"
trap 'rm -rf "$TMP"' EXIT
OLD="$(/bin/cat "$SUPPORT/current" 2>/dev/null || true)"
if [[ ! "$OLD" =~ ^[[:xdigit:]]{64}$ ]]; then OLD=""; fi
: > "$TMP/source.sha256"
/usr/bin/curl --fail --location --silent --show-error --retry 2 \
  "$RELEASE/handsoff-source.sha256" -o "$TMP/source.sha256" || true
EXPECTED="$(/usr/bin/awk '{print $1}' "$TMP/source.sha256")"
ACTUAL=""
if [[ -n "$EXPECTED" && "$EXPECTED" == "$OLD" && -f "$SUPPORT/versions/$OLD/web.py" ]]; then
  ACTUAL="$OLD"
elif [[ -n "$EXPECTED" ]]; then
  /usr/bin/curl --fail --location --silent --show-error --retry 2 \
    "$RELEASE/handsoff-source.zip?fresh=$(date +%s)" -o "$TMP/source.zip" || true
  if [[ -f "$TMP/source.zip" ]]; then
    ACTUAL="$(/usr/bin/shasum -a 256 "$TMP/source.zip" | /usr/bin/awk '{print $1}')"
  fi
fi
if [[ -z "$ACTUAL" || ( -n "$EXPECTED" && "$EXPECTED" != "$ACTUAL" ) ]]; then
  if [[ -n "$OLD" && -f "$SUPPORT/versions/$OLD/web.py" ]]; then
    echo "The latest beta couldn't be downloaded or verified; keeping the installed source."
    ACTUAL="$OLD"
    EXPECTED="$OLD"
  else
    echo "The latest beta couldn't be downloaded or verified; using the source included with this app."
    cp "$RESOURCES/handsoff-source.zip" "$TMP/source.zip"
    cp "$RESOURCES/handsoff-source.sha256" "$TMP/source.sha256"
    EXPECTED="$(/usr/bin/awk '{print $1}' "$TMP/source.sha256")"
    ACTUAL="$(/usr/bin/shasum -a 256 "$TMP/source.zip" | /usr/bin/awk '{print $1}')"
  fi
  if [[ -z "$ACTUAL" || ( -n "$EXPECTED" && "$EXPECTED" != "$ACTUAL" ) ]]; then
    echo "The included source archive failed its SHA-256 check. Nothing was installed."
    exit 1
  fi
fi

VERSION="$SUPPORT/versions/$ACTUAL"
if [[ ! -f "$VERSION/web.py" ]]; then
  echo "Installing HandsOff update $ACTUAL…"
  /usr/bin/unzip -q "$TMP/source.zip" -d "$TMP/unpacked"
  SOURCE="$(/usr/bin/find "$TMP/unpacked" -type f -name web.py -print -quit | /usr/bin/sed 's#/web.py$##')"
  if [[ -z "$SOURCE" || ! -f "$SOURCE/requirements.txt" ]]; then
    echo "The release archive is missing HandsOff source files. Nothing was installed."
    exit 1
  fi
  /bin/mkdir -p "$VERSION"
  /usr/bin/ditto "$SOURCE" "$VERSION"
fi

export UV_PYTHON_INSTALL_DIR="$SUPPORT/python/$ARCH"
export UV_CACHE_DIR="$SUPPORT/uv-cache/$ARCH"
export PLAYWRIGHT_BROWSERS_PATH="$SUPPORT/browsers/$ARCH"
export HANDSOFF_DATA_DIR="$SUPPORT/data"
export HANDSOFF_RELEASE_MODE=1
export PYTHONUNBUFFERED=1

if ! "$UV" python find 3.12 >/dev/null 2>&1; then
  echo "Preparing Python for this Mac (first launch only)…"
  "$UV" python install 3.12
fi
ENV="$SUPPORT/envs/$ARCH-$ACTUAL"
PY="$ENV/bin/python"
if [[ ! -f "$ENV/.requirements-installed" ]]; then
  echo "Installing app components…"
  if ! "$UV" venv --python 3.12 "$ENV" || \
     ! "$UV" pip install --python "$PY" -r "$VERSION/requirements.txt"; then
    if [[ -n "$OLD" && -x "$SUPPORT/envs/$ARCH-$OLD/bin/python" && -f "$SUPPORT/versions/$OLD/web.py" ]]; then
      echo "The update couldn't install its components. Starting the previous version instead."
      ACTUAL="$OLD"
      VERSION="$SUPPORT/versions/$ACTUAL"
      ENV="$SUPPORT/envs/$ARCH-$ACTUAL"
      PY="$ENV/bin/python"
    else
      echo "HandsOff couldn't install its components. Check your internet connection and try again."
      exit 1
    fi
  else
    touch "$ENV/.requirements-installed"
  fi
fi
echo "Preparing the browser (first launch may take a few minutes)…"
if ! "$PY" -m playwright install chromium; then
  if [[ -n "$OLD" && "$ACTUAL" != "$OLD" && -x "$SUPPORT/envs/$ARCH-$OLD/bin/python" && -f "$SUPPORT/versions/$OLD/web.py" ]]; then
    echo "The update couldn't prepare its browser. Starting the previous version instead."
    ACTUAL="$OLD"
    VERSION="$SUPPORT/versions/$ACTUAL"
    PY="$SUPPORT/envs/$ARCH-$ACTUAL/bin/python"
  else
    echo "HandsOff couldn't prepare the browser. Check your internet connection and try again."
    exit 1
  fi
fi
echo "$ACTUAL" > "$SUPPORT/current"
for folder in "$SUPPORT"/versions/* "$SUPPORT"/envs/*; do
  [[ -e "$folder" ]] || continue
  candidate="${folder##*/}"
  if [[ "$folder" == "$SUPPORT"/versions/* && "$candidate" != "$ACTUAL" && "$candidate" != "$OLD" ]]; then
    rm -rf "$folder"
  elif [[ "$folder" == "$SUPPORT"/envs/* && "$candidate" != "$ARCH-$ACTUAL" && "$candidate" != "$ARCH-$OLD" ]]; then
    rm -rf "$folder"
  fi
done
rm -rf "$TMP"
trap - EXIT
echo "Starting HandsOff. Your profile files stay in Application Support."
cd "$VERSION"
if [[ -f "$RESOURCES/gmail-oauth-client-secret" ]]; then
  HANDSOFF_GOOGLE_CLIENT_SECRET="$(/bin/cat "$RESOURCES/gmail-oauth-client-secret")"
  export HANDSOFF_GOOGLE_CLIENT_SECRET
fi
exec "$PY" web.py
