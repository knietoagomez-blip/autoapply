#!/bin/bash
# HandsOff Mac launcher. Finds the newest signed source, prepares its Python env, starts web.py,
# and only marks a version as current once it has answered on the local port.
#
# Files in $SUPPORT (~/Library/Application Support/HandsOff):
#   current, previous      source SHA-256 of the running and the last good version
#   skip-version           a version that failed to start (or that the person left): not retried
#   use-previous           set by the app's "Use previous version" button, honored once
#   defer-update           full sha the person put off (R13): honored once, then removed
#   last-update.json       result of this launch (contract 2 in the Top 10 plan)
#   logs/launcher.log      this script's and web.py's output, rotated at 5 MB (contract 3)
#   versions/<sha>/        unpacked source; .env-name says which env it runs in
#   envs/<arch>-<req hash> Python env, shared by every version with the same requirements.txt
#
# Every outside program can be swapped by a HANDSOFF_TEST_* variable so test_release.py can run
# this script on Linux with fakes. The app removes HANDSOFF_TEST_* from its environment.
set -euo pipefail

OWNER_REPO="knietoagomez-blip/handsoff-releases"
RELEASE="https://github.com/${OWNER_REPO}/releases/download/beta"
SUPPORT="${HANDSOFF_SUPPORT_DIR:?missing support directory}"
RESOURCES="${HANDSOFF_APP_RESOURCES:?missing app resources directory}"

CURL="${HANDSOFF_TEST_CURL:-/usr/bin/curl}"
SHASUM="${HANDSOFF_TEST_SHASUM:-/usr/bin/shasum}"
UNZIP="${HANDSOFF_TEST_UNZIP:-/usr/bin/unzip}"
DITTO="${HANDSOFF_TEST_DITTO:-/usr/bin/ditto}"
OPEN="${HANDSOFF_TEST_OPEN:-/usr/bin/open}"
UNAME="${HANDSOFF_TEST_UNAME:-/usr/bin/uname}"
CAFFEINATE="${HANDSOFF_TEST_CAFFEINATE:-/usr/bin/caffeinate}"
VERIFY="${HANDSOFF_TEST_VERIFY:-$RESOURCES/verify-source}"
PUBKEY="$RESOURCES/release.pub"
PORT="${HANDSOFF_TEST_PORT:-8765}"
HEALTH_SECONDS="${HANDSOFF_TEST_HEALTH_SECONDS:-90}"
BASE="http://127.0.0.1:$PORT"

case "$("$UNAME" -m)" in
  arm64) ARCH="arm64" ;;
  x86_64) ARCH="x86_64" ;;
  *) echo "This beta supports Apple silicon and Intel Macs."; exit 1 ;;
esac
UV="${HANDSOFF_TEST_UV:-$RESOURCES/uv-$ARCH}"

mkdir -p "$SUPPORT/versions" "$SUPPORT/envs" "$SUPPORT/data" "$SUPPORT/logs"
chmod 700 "$SUPPORT" "$SUPPORT/data" "$SUPPORT/logs"

# ---------- launcher log (contract 3) ----------
LOG="$SUPPORT/logs/launcher.log"
if [[ -f "$LOG" ]] && (( $(/usr/bin/wc -c < "$LOG") > 5 * 1024 * 1024 )); then
  if [[ -f "$LOG.1" ]]; then mv -f "$LOG.1" "$LOG.2"; fi
  mv -f "$LOG" "$LOG.1"
fi
# R3: after a restart for an update the output already goes to the log, so don't tee twice.
if [[ -z "${HANDSOFF_BOOTSTRAP_REEXEC:-}" ]]; then
  exec > >(/usr/bin/tee -a "$LOG") 2>&1
fi
unset HANDSOFF_BOOTSTRAP_REEXEC
export HANDSOFF_LOG_DIR="$SUPPORT/logs"

say() { printf '%s %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*"; }
# R4: machine lines for the launcher window (no timestamp, so the app can match ^@@):
#   @@step <id> <state> [eta]   id: download python packages browser start
#                               state: start | done | skip | fail | 0..100
#   @@updated <old12> <new12>   a new version was installed (just before @@ready)
#   @@ready <version12>         web.py answered       @@failed <reason>   the person must see it
step() { printf '@@step %s\n' "$*"; }
all_steps() { local id; for id in download python packages browser start; do step "$id" "$1"; done; }

# ---------- stopping ----------
WEB=""
CHILD=""
TMP=""
# Long steps run in the background and are waited for, so a quit signal is handled at once
# instead of after a several-minute install.
run() {
  "$@" &
  CHILD=$!
  local code=0
  wait "$CHILD" || code=$?
  CHILD=""
  return "$code"
}
stop_web() {  # SIGTERM web.py (it stops its runs and Chromium), SIGKILL after 15 s
  [[ -n "$WEB" ]] || return 0
  kill -TERM "$WEB" 2>/dev/null || true
  local i
  for ((i = 0; i < 30; i++)); do
    kill -0 "$WEB" 2>/dev/null || break
    sleep 0.5
  done
  kill -KILL "$WEB" 2>/dev/null || true
  wait "$WEB" 2>/dev/null || true
  WEB=""
}
on_signal() {
  trap - TERM INT HUP
  say "Closing HandsOff."
  if [[ -n "$CHILD" ]]; then kill -TERM "$CHILD" 2>/dev/null || true; fi
  stop_web
  if [[ -n "$TMP" ]]; then rm -rf "$TMP"; fi
  exit 0
}
trap on_signal TERM INT HUP
trap 'if [[ -n "$TMP" ]]; then rm -rf "$TMP"; fi' EXIT

# ---------- small helpers ----------
sha_of() { "$SHASUM" -a 256 "$1" | /usr/bin/awk '{print tolower($1)}'; }
is_sha() { [[ "$1" =~ ^[0-9a-f]{64}$ ]]; }
installed() { is_sha "$1" && [[ -f "$SUPPORT/versions/$1/web.py" ]]; }
read_sha() {  # prints the file's sha, or nothing if it is missing or not a sha
  local value
  value="$(/usr/bin/tr -d '[:space:]' < "$SUPPORT/$1" 2>/dev/null | /usr/bin/tr 'A-F' 'a-f' || true)"
  if is_sha "$value"; then printf '%s' "$value"; fi
}
write_file() {  # atomic write of one line
  printf '%s\n' "$2" > "$SUPPORT/$1.tmp"
  mv -f "$SUPPORT/$1.tmp" "$SUPPORT/$1"
}
json_str() {  # "text" with JSON escapes, or null when empty
  if [[ -z "$1" ]]; then printf 'null'; return; fi
  local s="${1//\\/\\\\}"
  s="${s//\"/\\\"}"
  printf '"%s"' "$s"
}

# What answers on the port: handsoff, other or none. /api/ping first (contract 1), then the
# Server header, which web.py has always sent as "HandsOff".
probe() {
  local body headers
  if body="$("$CURL" -fsS --max-time 2 "$BASE/api/ping" 2>/dev/null)" && \
     [[ "$body" =~ \"app\"[[:space:]]*:[[:space:]]*\"HandsOff\" ]]; then
    echo handsoff; return
  fi
  headers="$("$CURL" -sS --max-time 2 -o /dev/null -D - "$BASE/" 2>/dev/null || true)"
  if [[ -z "$headers" ]]; then echo none
  elif printf '%s\n' "$headers" | /usr/bin/grep -qiE '^server:[[:space:]]*HandsOff'; then echo handsoff
  else echo other
  fi
}

# ---------- second launch ----------
case "$(probe)" in
  handsoff)
    say "HandsOff is already running. Opening it."
    all_steps skip
    printf '@@ready %s\n' "$(read_sha current | /usr/bin/cut -c1-12)"
    "$OPEN" "$BASE/"
    exit 0 ;;
  other)
    say "Port $PORT is used by another app. Quit it and open HandsOff again."
    printf '@@failed %s\n' "Port $PORT is used by another app. Quit it and open HandsOff again."
    exit 1 ;;
esac

TMP="$SUPPORT/download-$$"
rm -rf "$TMP"
mkdir -p "$TMP"
CUR="$(read_sha current)"; installed "$CUR" || CUR=""
PREV="$(read_sha previous)"; installed "$PREV" || PREV=""
ORIG_CUR="$CUR"
SKIP="$(read_sha skip-version)"
# R13: the person chose "Start the current version now, update next time". Lasts one launch.
DEFER="$(read_sha defer-update)"
rm -f "$SUPPORT/defer-update"
DEFERRED=""
OFFER_FOR=""
CANDIDATE=""
STATE=""
MESSAGE=""
REASON=""
DOWNLOADED=""

# Unpack a verified zip into versions/<sha>. A half copy is never left under the real name.
install_zip() {
  local zip="$1" sha="$2" dest="$SUPPORT/versions/$2"
  rm -rf "$TMP/unpacked" "$dest.partial"
  if ! "$UNZIP" -q "$zip" -d "$TMP/unpacked"; then REASON="its archive couldn't be unpacked"; return 1; fi
  if [[ ! -f "$TMP/unpacked/handsoff/web.py" || ! -f "$TMP/unpacked/handsoff/requirements.txt" ]]; then
    REASON="its archive is missing HandsOff files"; return 1
  fi
  mkdir -p "$dest.partial"
  "$DITTO" "$TMP/unpacked/handsoff" "$dest.partial" || { REASON="its files couldn't be copied"; return 1; }
  rm -rf "$dest"
  mv "$dest.partial" "$dest"
}

# Newest release from GitHub. Sets CANDIDATE, or REASON and returns 1.
# A download is installed only when its SHA-256 matches AND its Ed25519 signature verifies.
fetch_release() {
  local expected actual fresh
  fresh="$(date +%s)"
  if ! "$CURL" --fail --location --silent --show-error --retry 2 --connect-timeout 15 --max-time 60 \
       "$RELEASE/handsoff-source.sha256?fresh=$fresh" -o "$TMP/source.sha256"; then
    REASON="GitHub couldn't be reached"; return 1
  fi
  expected="$(/usr/bin/awk 'NR==1{print tolower($1)}' "$TMP/source.sha256")"
  if ! is_sha "$expected"; then REASON="the release checksum file is unreadable"; return 1; fi
  if [[ "$expected" == "$CUR" ]]; then CANDIDATE="$CUR"; return 0; fi
  if [[ "$expected" == "$SKIP" ]]; then
    REASON="the latest beta didn't start last time (or you went back from it). A newer beta will be tried"
    return 1
  fi
  if [[ -n "$CUR" && -n "$DEFER" && "$expected" == "$DEFER" ]]; then
    DEFERRED=1
    REASON="you chose to update next time"
    return 1
  fi
  if installed "$expected"; then CANDIDATE="$expected"; return 0; fi
  say "Downloading HandsOff update ${expected:0:12}..."
  if ! "$CURL" --fail --location --silent --show-error --retry 2 --connect-timeout 15 --max-time 600 \
       "$RELEASE/handsoff-source.zip?fresh=$fresh" -o "$TMP/source.zip"; then
    REASON="the update couldn't be downloaded"; return 1
  fi
  if ! "$CURL" --fail --location --silent --show-error --retry 2 --connect-timeout 15 --max-time 60 \
       "$RELEASE/handsoff-source.zip.sig?fresh=$fresh" -o "$TMP/source.zip.sig"; then
    REASON="the update has no signature"; return 1
  fi
  actual="$(sha_of "$TMP/source.zip")"
  if [[ "$actual" != "$expected" ]]; then REASON="the download didn't match its SHA-256"; return 1; fi
  if [[ ! -x "$VERIFY" || ! -s "$PUBKEY" ]]; then
    REASON="this copy of the app can't check signatures. Download the latest HandsOff app"; return 1
  fi
  if ! "$VERIFY" "$(/usr/bin/tr -d '[:space:]' < "$PUBKEY")" "$TMP/source.zip" "$TMP/source.zip.sig" >/dev/null 2>&1; then
    REASON="its signature didn't verify"; return 1
  fi
  say "Installing HandsOff update ${expected:0:12}..."
  install_zip "$TMP/source.zip" "$expected" || return 1
  DOWNLOADED=1
  CANDIDATE="$expected"
}

# The zip shipped inside the app: trusted because it came with the app. SHA-256 only catches damage.
use_bundled() {
  local expected actual
  expected="$(/usr/bin/awk 'NR==1{print tolower($1)}' "$RESOURCES/handsoff-source.sha256" 2>/dev/null || true)"
  actual="$(sha_of "$RESOURCES/handsoff-source.zip" 2>/dev/null || true)"
  if ! is_sha "$expected" || [[ "$actual" != "$expected" ]]; then
    say "The source included with this app failed its SHA-256 check. Nothing was installed."
    return 1
  fi
  if ! installed "$expected"; then
    install_zip "$RESOURCES/handsoff-source.zip" "$expected" || {
      say "The source included with this app couldn't be installed: $REASON."; return 1; }
  fi
  CANDIDATE="$expected"
}

# ---------- choose the version to start ----------
PINNED=""
step download start
if [[ -f "$SUPPORT/use-previous" ]]; then
  rm -f "$SUPPORT/use-previous"
  if [[ -n "$PREV" ]]; then
    say "Switching back to the previous version, as asked."
    CANDIDATE="$PREV"
    PINNED=1
    if [[ -n "$CUR" ]]; then write_file skip-version "$CUR"; SKIP="$CUR"; fi
  else
    say "There is no previous version to go back to."
  fi
fi
if [[ -z "$CANDIDATE" ]]; then
  say "Checking for the latest HandsOff beta..."
  if fetch_release; then
    if [[ "$CANDIDATE" == "$CUR" ]]; then STATE="same"; else STATE="updated"; fi
  elif [[ -n "$CUR" && -n "$DEFERRED" ]]; then
    say "Started the current version. The update installs next time you open HandsOff."
    CANDIDATE="$CUR"; STATE="kept_installed"
    MESSAGE="Started the current version. The update installs next time you open HandsOff."
  elif [[ -n "$CUR" ]]; then
    say "Keeping the installed version: $REASON."
    CANDIDATE="$CUR"; STATE="kept_installed"; MESSAGE="Kept the installed version: $REASON."
  else
    say "Using the version included with this app: $REASON."
    use_bundled || { step download fail; printf '@@failed %s\n' "The version included with this app couldn't be installed."; exit 1; }
    DOWNLOADED=1
    STATE="bundled"; MESSAGE="Installed the version included with the app: $REASON."
  fi
fi

# R13: a downloaded update that needs a new Python env or browser can be put off by one launch.
if [[ -n "$DOWNLOADED" && -n "$CUR" && "$CANDIDATE" != "$CUR" ]]; then OFFER_FOR="$CANDIDATE"; fi
if [[ -n "$DOWNLOADED" ]]; then step download done; else step download skip; fi

# ---------- env (keyed by requirements.txt) ----------
export UV_PYTHON_INSTALL_DIR="$SUPPORT/python/$ARCH"
export UV_CACHE_DIR="$SUPPORT/uv-cache/$ARCH"
export PLAYWRIGHT_BROWSERS_PATH="$SUPPORT/browsers/$ARCH"
export HANDSOFF_DATA_DIR="$SUPPORT/data"
export HANDSOFF_RELEASE_MODE=1
# R3: web.py checks this URL for newer betas while it is open, and writes restart-request here.
export HANDSOFF_RELEASE_URL="$RELEASE"
export HANDSOFF_SUPPORT_DIR="$SUPPORT"
export PYTHONUNBUFFERED=1

# R13: would preparing version $1 download a Python env or a browser?
needs_downloads() {
  local version="$SUPPORT/versions/$1" env pw_line
  [[ -f "$version/requirements.txt" ]] || return 1
  env="$SUPPORT/envs/$ARCH-$(sha_of "$version/requirements.txt" | /usr/bin/cut -c1-16)"
  [[ -f "$env/.requirements-installed" ]] || return 0
  pw_line="$(/usr/bin/grep -iE '^[[:space:]]*playwright' "$version/requirements.txt" || true)"
  [[ "$(/bin/cat "$env/.playwright-chromium" 2>/dev/null || true)" == "$pw_line" ]] || return 0
  /bin/ls -d "$PLAYWRIGHT_BROWSERS_PATH"/chromium* >/dev/null 2>&1 || return 0
  return 1
}

# R13: remember which browser folders env $1 uses, so unused builds can be pruned later.
# Nothing recorded (dry run fails or prints no location) means "prune nothing".
record_playwright_dirs() {
  local env="$1" out line
  out="$("$env/bin/python" -m playwright install --dry-run chromium 2>/dev/null || true)"
  rm -f "$env/.playwright-dirs"
  while IFS= read -r line; do
    if [[ "$line" =~ Install[[:space:]]location:[[:space:]]*(.+)$ ]]; then
      line="${BASH_REMATCH[1]%"${BASH_REMATCH[1]##*[![:space:]]}"}"
      printf '%s\n' "${line##*/}" >> "$env/.playwright-dirs"
    fi
  done <<< "$out"
  return 0
}

PY=""
prepare_env() {  # sets PY for version $1
  local version="$SUPPORT/versions/$1" req_hash name env pw_line
  req_hash="$(sha_of "$version/requirements.txt" | /usr/bin/cut -c1-16)"
  name="$ARCH-$req_hash"
  env="$SUPPORT/envs/$name"
  if [[ ! -f "$env/.requirements-installed" ]]; then
    step python start
    if ! "$UV" python find 3.12 >/dev/null 2>&1; then
      say "Preparing Python for this Mac (first launch only)..."
      run "$UV" python install 3.12 || { step python fail; say "Python couldn't be installed. Check your internet connection."; return 1; }
      step python done
    else
      step python skip
    fi
    step packages start
    say "Installing app components..."
    rm -rf "$env"
    if ! run "$UV" venv --python 3.12 "$env" || \
       ! run "$UV" pip install --python "$env/bin/python" -r "$version/requirements.txt"; then
      rm -rf "$env"
      step packages fail
      say "HandsOff couldn't install its components for version ${1:0:12}."
      return 1
    fi
    touch "$env/.requirements-installed"
    step packages done
  else
    step python skip
    step packages skip
  fi
  # Chromium only when the env is new or its playwright line changed (or the browsers were removed).
  pw_line="$(/usr/bin/grep -iE '^[[:space:]]*playwright' "$version/requirements.txt" || true)"
  if [[ "$(/bin/cat "$env/.playwright-chromium" 2>/dev/null || true)" != "$pw_line" ]] || \
     ! /bin/ls -d "$PLAYWRIGHT_BROWSERS_PATH"/chromium* >/dev/null 2>&1; then
    step browser start
    say "Preparing the browser (first launch may take a few minutes)..."
    if ! run "$env/bin/python" -m playwright install chromium; then
      step browser fail
      say "HandsOff couldn't prepare the browser. Check your internet connection."
      return 1
    fi
    printf '%s' "$pw_line" > "$env/.playwright-chromium"
    step browser done
  else
    step browser skip
  fi
  record_playwright_dirs "$env"
  printf '%s\n' "$name" > "$version/.env-name"
  PY="$env/bin/python"
}

# Start version $1 and wait for it to answer. 0 = answered, 1 = failed (and stopped).
start_version() {
  local sha="$1" i
  if [[ -n "$OFFER_FOR" && "$sha" == "$OFFER_FOR" ]] && needs_downloads "$sha"; then
    printf '@@offer defer %s\n' "$sha"
  fi
  OFFER_FOR=""
  prepare_env "$sha" || return 1
  export HANDSOFF_VERSION="$sha"
  step start start
  say "Starting HandsOff ${sha:0:12}. Your profile files stay in Application Support."
  (cd "$SUPPORT/versions/$sha" && exec "$PY" web.py --port "$PORT" --no-open) &
  WEB=$!
  for ((i = 0; i < HEALTH_SECONDS * 2; i++)); do
    if ! kill -0 "$WEB" 2>/dev/null; then
      wait "$WEB" 2>/dev/null || true
      WEB=""
      step start fail
      say "Version ${sha:0:12} stopped before it was ready."
      return 1
    fi
    if [[ "$(probe)" == "handsoff" ]]; then step start done; return 0; fi
    sleep 0.5
  done
  step start fail
  say "Version ${sha:0:12} didn't answer within $HEALTH_SECONDS seconds."
  stop_web
  return 1
}

promote() {  # $1 answered: it becomes current, the old current becomes previous
  if [[ "$1" != "$CUR" ]]; then
    if [[ -n "$CUR" ]]; then write_file previous "$CUR"; fi
    write_file current "$1"
    PREV="$CUR"
    CUR="$1"
  fi
}

write_status() {
  local tmp="$SUPPORT/last-update.json.tmp"
  printf '{"at": "%s", "version": %s, "previous": %s, "state": "%s", "message": %s}\n' \
    "$(date -u '+%Y-%m-%dT%H:%M:%SZ')" "$(json_str "$1")" "$(json_str "$PREV")" "$STATE" \
    "$(json_str "$MESSAGE")" > "$tmp"
  mv -f "$tmp" "$SUPPORT/last-update.json"
}

# Shared Gmail Desktop OAuth client credential (PR 84), bundled in the app, never in the source zip.
if [[ -f "$RESOURCES/gmail-oauth-client-secret" ]]; then
  HANDSOFF_GOOGLE_CLIENT_SECRET="$(/bin/cat "$RESOURCES/gmail-oauth-client-secret")"
  export HANDSOFF_GOOGLE_CLIENT_SECRET
fi

RUNNING=""
if start_version "$CANDIDATE"; then
  RUNNING="$CANDIDATE"
  if [[ -n "$PINNED" ]]; then STATE="rolled_back"; MESSAGE="Went back to the previous version, as asked."; fi
else
  FAILED="$CANDIDATE"
  for fallback in "$CUR" "$PREV"; do
    [[ -n "$fallback" && "$fallback" != "$FAILED" ]] || continue
    say "Rolling back to version ${fallback:0:12}."
    step download skip  # a second sequence: the app starts its list again
    if start_version "$fallback"; then RUNNING="$fallback"; break; fi
  done
  if [[ -z "$RUNNING" ]]; then
    STATE="failed"; MESSAGE="No installed version of HandsOff could start."
    write_status ""
    say "HandsOff couldn't start. You can try again, or download the app again."
    printf '@@failed %s\n' "No installed version of HandsOff could start."
    exit 1
  fi
  write_file skip-version "$FAILED"
  STATE="rolled_back"
  MESSAGE="Version ${FAILED:0:12} didn't start, so HandsOff went back to ${RUNNING:0:12}."
  say "$MESSAGE"
fi
promote "$RUNNING"
[[ -n "$MESSAGE" ]] || MESSAGE="Running version ${RUNNING:0:12}."

# Keep only current and previous, and the envs they use.
keep_envs=" "
for sha in "$CUR" "$PREV"; do
  if [[ -n "$sha" && -f "$SUPPORT/versions/$sha/.env-name" ]]; then
    keep_envs+="$(/usr/bin/tr -d '[:space:]' < "$SUPPORT/versions/$sha/.env-name") "
  fi
done
for folder in "$SUPPORT"/versions/* "$SUPPORT"/envs/*; do
  [[ -e "$folder" ]] || continue
  name="${folder##*/}"
  if [[ "$folder" == "$SUPPORT"/versions/* ]]; then
    if [[ "$name" != "$CUR" && "$name" != "$PREV" ]]; then rm -rf "$folder"; fi
  elif [[ "$keep_envs" != *" $name "* ]]; then
    rm -rf "$folder"
  fi
done
# R13: delete browser builds no kept env uses. Any kept env without a record = prune nothing.
prune_browsers() {
  local name file dirs=" " d dir count=0
  for name in $keep_envs; do
    file="$SUPPORT/envs/$name/.playwright-dirs"
    [[ -s "$file" ]] || return 0
    while IFS= read -r d; do [[ -n "$d" ]] && dirs+="$d "; done < "$file"
    count=$((count + 1))
  done
  (( count > 0 )) || return 0
  [[ "$PLAYWRIGHT_BROWSERS_PATH" == "$SUPPORT/browsers/"* ]] || return 0
  for dir in "$PLAYWRIGHT_BROWSERS_PATH"/*; do
    [[ -d "$dir" ]] || continue
    name="${dir##*/}"
    case "$name" in
      chromium*|ffmpeg*|firefox*|webkit*) [[ "$dirs" == *" $name "* ]] || rm -rf "$dir" ;;
    esac
  done
}
prune_browsers || true
rm -rf "$TMP"
TMP=""
write_status "$RUNNING"  # ready means the version and env cleanup is finished
if [[ -n "$DOWNLOADED" && "$RUNNING" != "$ORIG_CUR" ]]; then
  printf '@@updated %s %s\n' "${ORIG_CUR:0:12}" "${RUNNING:0:12}"
fi
printf '@@ready %s\n' "${RUNNING:0:12}"

"$OPEN" "$BASE/" || true
"$CAFFEINATE" -i -w "$WEB" >/dev/null 2>&1 &  # no sleep while HandsOff is open; ends with web.py
code=0
wait "$WEB" || code=$?
WEB=""
# R3: web.py exits 75 after writing restart-request when the person pressed "Restart to update".
# Run this whole script again in the same process: it downloads, verifies, health-checks, rolls back.
if [[ "$code" == 75 && -f "$SUPPORT/restart-request" ]]; then
  rm -f "$SUPPORT/restart-request"
  say "Restarting HandsOff to update."
  export HANDSOFF_BOOTSTRAP_REEXEC=1
  exec "$0" "$@"
fi
say "HandsOff stopped."
exit "$code"
