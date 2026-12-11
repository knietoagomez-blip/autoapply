"""Health check (Top 10 #10): one list of green, amber and red checks, each with a fix.

GET /api/doctor?online=0|1 -> {"checks": [...], "summary": {...}}. Each check is
{"id", "group", "status": "ok|warn|fail|unknown", "title", "detail", "fix", "link"}.

Never returns a secret value: keys are only reported as set or not set, and the one online check
(the Apify token, only when the user presses "Check keys online") scrubs the token from anything it says.
Things other parts of the app are still adding (version, last update, logs, Gmail token age) are read
defensively and show "unknown" until they exist. Does not import paths.py: everything comes from `web`.
"""
import importlib.util
import json
import os
import shutil
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import yaml

import ats
import csvstore
import resume_pick

GB = 1024 ** 3
MB = 1024 ** 2
DISK_WARN, DISK_FAIL = 3 * GB, 1 * GB
FILE_WARN, FILE_FAIL = 5 * MB, 10 * MB
APIFY_URL = "https://api.apify.com/v2/users/me"
CACHE_SECONDS = 3600
_online_cache = {}  # (data folder, person) -> (time, status, detail)

BASICS = (("first_name", "first name"), ("last_name", "last name"), ("email", "email"), ("phone", "phone"),
          ("school", "school"), ("grad_year", "graduation year"))
OK_UPDATE = ("updated", "same", "kept_installed", "bundled")


def _c(cid, group, status, title, detail="", fix="", link=""):
    return {"id": cid, "group": group, "status": status, "title": title, "detail": detail, "fix": fix, "link": link}


def _size(n):
    return f"{n / GB:.1f} GB" if n >= GB else f"{n / MB:.1f} MB"


def release_mode():
    return os.environ.get("HANDSOFF_RELEASE_MODE") == "1"


def support_dir(web):
    return Path(web.DATA_ROOT).parent if release_mode() else None


def _folder_size(p):
    total = 0
    for root, _dirs, files in os.walk(p):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
    return total


def _secret_value(web, name, key):
    """Only used to send the token to its own service. Never put the result in a check."""
    files = [Path(web.DATA_ROOT) / "secrets.env"]
    try:
        files.append(Path(web.folder(name)) / "secrets.env")
    except KeyError:
        pass
    value = os.environ.get(key, "")
    for f in files:
        try:
            for line in f.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if "=" in line and not line.startswith("#"):
                    k, v = line.split("=", 1)
                    if k.strip().removeprefix("export ").strip() == key and v.strip().strip("'\""):
                        value = v.strip().strip("'\"")
        except OSError:
            pass
    return value


# ---------- App ----------

def _app(web):
    out = []
    info = None
    if hasattr(web, "ping_info"):  # contract 1
        try:
            info = web.ping_info()
        except Exception:
            info = None
    version = (info or {}).get("version") or os.environ.get("HANDSOFF_VERSION")
    if version:
        mode = "packaged build" if (info or {}).get("release", release_mode()) else "run from source"
        out.append(_c("app.version", "App", "ok", "HandsOff version", f"{version} ({mode})"))
    else:
        out.append(_c("app.version", "App", "unknown", "HandsOff version", "This build doesn't report its version yet."))

    sup = support_dir(web)  # contract 2
    last = None
    if sup is not None:
        try:
            last = json.loads((sup / "last-update.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            last = None
    if not isinstance(last, dict):
        out.append(_c("app.update", "App", "unknown", "Last update",
                      "No update record yet." if release_mode() else "Only packaged builds keep an update record."))
    else:
        state = str(last.get("state", ""))
        msg = str(last.get("message", "") or "")
        detail = f"{state}{': ' + msg if msg else ''} ({str(last.get('at', ''))[:10]})".strip()
        if state in OK_UPDATE:
            out.append(_c("app.update", "App", "ok", "Last update", detail))
        elif state == "rolled_back":
            out.append(_c("app.update", "App", "warn", "Last update", detail,
                          "The newest version didn't start, so the previous one is running. Quit and open HandsOff again later."))
        elif state == "failed":
            out.append(_c("app.update", "App", "fail", "Last update", detail,
                          "Check your internet connection and open HandsOff again. If it keeps failing, send a report."))
        else:
            out.append(_c("app.update", "App", "unknown", "Last update", detail or "Unrecognized update record."))

    v = sys.version_info
    out.append(_c("app.python", "App", "ok" if v >= (3, 9) else "fail", "Python",
                  f"{v.major}.{v.minor}.{v.micro}", "" if v >= (3, 9) else "HandsOff needs Python 3.9 or newer."))

    if importlib.util.find_spec("playwright") is None:
        out.append(_c("app.playwright", "App", "fail", "Playwright (the browser driver)", "Not installed.",
                      "Run: pip install -r requirements.txt, then: python -m playwright install chromium"))
    else:
        found = _chromium_dirs(web)
        if found:
            out.append(_c("app.playwright", "App", "ok", "Playwright and Chromium", "Installed."))
        else:
            out.append(_c("app.playwright", "App", "fail", "Chromium for Playwright", "Playwright is installed but no Chromium was found.",
                          "Run: python -m playwright install chromium"))

    log_dir = os.environ.get("HANDSOFF_LOG_DIR")  # contract 3
    log = Path(log_dir) / "launcher.log" if log_dir else None
    if log is not None and log.exists():
        try:
            out.append(_c("app.log", "App", "ok", "Launcher log", f"{_size(log.stat().st_size)} at {log}"))
        except OSError:
            out.append(_c("app.log", "App", "unknown", "Launcher log", "Couldn't read the log file."))
    else:
        out.append(_c("app.log", "App", "unknown", "Launcher log", "This build doesn't keep a launcher log yet."))
    return out


def _chromium_dirs(web):
    bases = []
    if os.environ.get("PLAYWRIGHT_BROWSERS_PATH"):
        bases.append(Path(os.environ["PLAYWRIGHT_BROWSERS_PATH"]))
    sup = support_dir(web)
    if sup is not None:
        bases.append(sup / "browsers")
    home = Path.home()
    bases += [home / "Library" / "Caches" / "ms-playwright", home / ".cache" / "ms-playwright"]
    if os.environ.get("LOCALAPPDATA"):
        bases.append(Path(os.environ["LOCALAPPDATA"]) / "ms-playwright")
    found = []
    for b in bases:
        try:
            if b.is_dir():
                found += list(b.glob("chromium*")) + list(b.glob("*/chromium*"))
        except OSError:
            pass
    return found


# ---------- Keys ----------

def _firms_use_careers_page(web, name):
    for f in (Path(web.folder(name)) / "firms.yaml", Path(web.ROOT) / "firms.yaml"):
        if f.exists():
            try:
                data = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
            except (OSError, yaml.YAMLError):
                return False
            firms = data.get("firms") if isinstance(data, dict) else None
            return any(isinstance(x, dict) and "careers_page" in x for x in (firms or []))
    return False


def _apify_online(web, name):
    key = (str(web.DATA_ROOT), name)
    hit = _online_cache.get(key)
    if hit and time.time() - hit[0] < CACHE_SECONDS:
        return hit[1], hit[2]
    token = _secret_value(web, name, "APIFY_TOKEN")
    req = urllib.request.Request(APIFY_URL, headers={"Authorization": "Bearer " + token})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            res = ("ok", "Apify accepted the token.") if 200 <= r.status < 300 else ("warn", f"Apify answered {r.status}.")
    except urllib.error.HTTPError as e:
        res = ("fail", "Apify rejected the token.") if e.code in (401, 403) else ("warn", f"Apify answered {e.code}.")
    except Exception:
        res = ("warn", "Couldn't reach Apify to check the token.")
    if res[0] != "warn":
        _online_cache[key] = (time.time(), *res)
    return res


def _keys(web, name, online):
    have = web.read_secret_names(name)
    out = []
    if not have.get("APIFY_TOKEN"):
        out.append(_c("keys.apify", "Keys", "warn", "Apify token", "Not set. Finding jobs on LinkedIn needs it.",
                      "Add APIFY_TOKEN in Settings, then Check keys online.", "settings"))
    elif online:
        status, detail = _apify_online(web, name)
        out.append(_c("keys.apify", "Keys", status, "Apify token", detail,
                      "" if status == "ok" else "Check APIFY_TOKEN in Settings.", "" if status == "ok" else "settings"))
    else:
        out.append(_c("keys.apify", "Keys", "ok", "Apify token", "Set. Press Check keys online to test it."))
    if _firms_use_careers_page(web, name):
        if have.get("FIRECRAWL_API_KEY"):
            out.append(_c("keys.firecrawl", "Keys", "ok", "Firecrawl key", "Set."))
        else:
            out.append(_c("keys.firecrawl", "Keys", "warn", "Firecrawl key", "Your firms list has careers pages, which need it.",
                          "Add FIRECRAWL_API_KEY in Settings.", "settings"))
    out.append(_c("keys.anthropic", "Keys", "ok" if have.get("ANTHROPIC_API_KEY") else "unknown",  # M0: optional, never fail
                  "Anthropic key (optional, for AI drafts)",
                  "Set." if have.get("ANTHROPIC_API_KEY") else "Not set. Only AI drafts need it."))
    return out


# ---------- Profile ----------

def _file_check(web, name, key, label, prof, required):
    cid = f"profile.{key}"
    p = prof.get(key)
    if not p:
        if required:
            return _c(cid, "Profile", "fail", label, "No file chosen.", f"Set {key} on the Profile screen.", "profile")
        return _c(cid, "Profile", "ok", label, "Not set. Forms that ask for it will pause.")
    f = web.resolve_file(name, p)
    if f is None or not f.is_file():
        return _c(cid, "Profile", "fail", label, f"Not found: {p}",
                  "Put the file in your profile folder and check the name on the Profile screen.", "profile")
    try:
        size = f.stat().st_size
        with f.open("rb") as fh:
            head = fh.read(5)
    except OSError:
        return _c(cid, "Profile", "fail", label, f"Can't read {p}.", "Check the file's permissions.", "profile")
    if size > FILE_FAIL:
        return _c(cid, "Profile", "fail", label, f"{p} is {_size(size)}.", "Most sites refuse files over 10 MB. Export a smaller PDF.", "profile")
    if head != b"%PDF-":
        return _c(cid, "Profile", "warn", label, f"{p} isn't a PDF.", "Most application forms want a PDF. Export one and point to it.", "profile")
    if size > FILE_WARN:
        return _c(cid, "Profile", "warn", label, f"{p} is {_size(size)}.", "Some sites cap uploads at 5 MB. A smaller PDF is safer.", "profile")
    return _c(cid, "Profile", "ok", label, f"{p}, {_size(size)}.")


def _desk_resume_checks(web, name, prof):
    """R16: one row per resumes_by_desk file. No setting = no rows."""
    try:
        rules = resume_pick.settings(prof)
    except ValueError as e:
        return [_c("profile.resumes_by_desk", "Profile", "fail", "Resumes by desk", str(e),
                   "Fix resumes_by_desk on the Profile screen.", "profile")]
    out = []
    for i, (rx, raw) in enumerate(rules):
        c = _file_check(web, name, "resumes_by_desk", f"Resume for {rx.pattern}", {"resumes_by_desk": raw}, True)
        c["id"] = f"profile.resumes_by_desk.{i + 1}"
        out.append(c)
    return out


def _workday_rows(web, name):
    try:
        rows = csvstore.load_rows(web.tracker_file(name))
    except Exception:
        return 0
    return sum(1 for r in rows if ats.from_url(r.get("url", "")) == "Workday")


def _token_age(web, name):  # contract 9
    try:
        import email_integration
        fn = getattr(email_integration, "token_age", None)
        return fn(web, name) if fn else None
    except Exception:
        return None


def _profile(web, name):
    out = []
    f = Path(web.folder(name)) / "profile.yaml"
    prof = None
    try:
        data = yaml.safe_load(f.read_text(encoding="utf-8")) if f.exists() else {}
        prof = data if isinstance(data, dict) else {}
    except (OSError, yaml.YAMLError):
        pass
    if prof is None:
        out.append(_c("profile.yaml", "Profile", "fail", "Profile file", "profile.yaml can't be read.",
                      "Fix it on the Profile screen or restore profile.yaml.bak.", "profile"))
        return out
    if not f.exists():
        out.append(_c("profile.yaml", "Profile", "fail", "Profile file", "profile.yaml is missing.",
                      "Create your profile.", "profile"))
        return out
    out.append(_c("profile.yaml", "Profile", "ok", "Profile file", "Readable."))

    missing = [label for k, label in BASICS if not str(prof.get(k) or "").strip()]
    if missing:
        out.append(_c("profile.basics", "Profile", "fail", "Basic details", "Missing: " + ", ".join(missing) + ".",
                      "Fill them in on the Profile screen.", "profile"))
    else:
        out.append(_c("profile.basics", "Profile", "ok", "Basic details", "Name, email, phone, school and graduation year are filled."))

    out.append(_file_check(web, name, "resume_path", "Resume", prof, True))
    out.append(_file_check(web, name, "transcript_path", "Transcript", prof, False))
    out.append(_file_check(web, name, "cover_letter_path", "Cover letter", prof, False))
    out.extend(_desk_resume_checks(web, name, prof))

    have = web.read_secret_names(name)
    n = _workday_rows(web, name)
    if n:
        if have.get("WORKDAY_PASSWORD"):
            out.append(_c("profile.workday", "Profile", "ok", "Workday password", f"Set. {n} Workday job{'s' if n != 1 else ''} in your tracker."))
        else:
            out.append(_c("profile.workday", "Profile", "fail", "Workday password",
                          f"{n} Workday job{'s' if n != 1 else ''} in your tracker, and no password is set.",
                          "Add WORKDAY_PASSWORD in Settings.", "settings"))

    age = _token_age(web, name)
    connected = bool(age and age.get("connected"))
    if have.get("EMAIL_APP_PASSWORD") or connected:
        out.append(_c("profile.codes", "Profile", "ok", "Email codes", "HandsOff can read verification codes."))
    else:
        out.append(_c("profile.codes", "Profile", "warn", "Email codes",
                      "Not set up. Sites that email a code will pause.",
                      "Add an app password or connect Gmail in Settings.", "settings"))
    if age is None:
        out.append(_c("profile.gmail", "Profile", "unknown", "Gmail connection age", "This build can't tell yet."))
    elif not connected:
        out.append(_c("profile.gmail", "Profile", "ok", "Gmail connection age", "Gmail isn't connected."))
    else:
        left = age.get("expires_in_days")
        days = age.get("age_days")
        detail = f"Connected{f' for {days} days' if days is not None else ''}."
        if left is not None and left <= 3:
            out.append(_c("profile.gmail", "Profile", "warn", "Gmail connection age", detail + f" Expires in {max(left, 0)} days.",
                          "Disconnect and connect Gmail again in Settings.", "settings"))
        else:
            out.append(_c("profile.gmail", "Profile", "ok", "Gmail connection age", detail))
    return out


# ---------- Machine and old data ----------

def _machine(web):
    out = []
    root = Path(web.DATA_ROOT)
    try:
        free = shutil.disk_usage(root).free
    except OSError:
        free = None
    if free is None:
        out.append(_c("machine.disk", "Machine", "unknown", "Free disk space", "Couldn't read it."))
    elif free < DISK_FAIL:
        out.append(_c("machine.disk", "Machine", "fail", "Free disk space", f"{_size(free)} left.", "Free up space. Runs need room for the browser and files."))
    elif free < DISK_WARN:
        out.append(_c("machine.disk", "Machine", "warn", "Free disk space", f"{_size(free)} left.", "Free up a few GB soon."))
    else:
        out.append(_c("machine.disk", "Machine", "ok", "Free disk space", f"{_size(free)} free."))
    sup = support_dir(web)
    if sup is not None:
        for sub, label in (("browsers", "Browser downloads"), ("envs", "Python environments")):
            p = sup / sub
            out.append(_c(f"machine.{sub}", "Machine", "ok" if p.is_dir() else "unknown", label,
                          _size(_folder_size(p)) if p.is_dir() else "Not found."))
        old = Path.home() / "Desktop" / "autoapply" / "profiles"
        if old.is_dir() and any(old.iterdir()):
            link = "migrate" if "/api/migrate" in {p for _m, p in _routes()} else ""
            out.append(_c("machine.olddata", "Machine", "warn", "Data in the old HandsOff folder",
                          f"You have profiles in {old}.",
                          "Use the import button when it shows, or follow START_HERE.md to move them." if link else "Follow START_HERE.md to move them into the new folder.",
                          link))
    return out


def _routes():
    try:
        import webext
        return list(webext.ROUTES)
    except Exception:
        return []


# ---------- entry points ----------

def run_checks(web, name, online=False):
    checks = _app(web) + _keys(web, name, online) + _profile(web, name) + _machine(web)
    checks += _plain_passwords(web, name)  # R12
    return checks


def summarize(checks):
    n = {k: sum(1 for c in checks if c["status"] == k) for k in ("ok", "warn", "fail", "unknown")}
    n["fix"] = n["warn"] + n["fail"]
    return n


def handle(web, name, args):
    raw = (args or {}).get("online", ["0"])
    raw = raw[0] if isinstance(raw, list) else raw
    checks = run_checks(web, name, online=str(raw) == "1")
    return {"checks": checks, "summary": summarize(checks), "online": str(raw) == "1"}


# ---------- R12: passwords in plain text ----------

def _plain_passwords(web, name):
    if name == getattr(web, "ROOT_NAME", "_root"):
        return []
    try:
        import secret_store
        env = Path(web.folder(name)) / "secrets.env"
        keys = secret_store.plain_keys(env)
        have = secret_store.available()
    except Exception:
        return [_c("profile.plain_passwords", "Profile", "unknown", "Passwords in plain text", "Couldn't check.")]
    if not keys:
        return [_c("profile.plain_passwords", "Profile", "ok", "Passwords in plain text",
                   "None. Personal passwords are in the keychain or not set." if have else "None.")]
    if not have:
        return [_c("profile.plain_passwords", "Profile", "ok", "Passwords in plain text",
                   "No keychain on this computer, so passwords stay in secrets.env (a private file).")]
    n = len(keys)
    return [_c("profile.plain_passwords", "Profile", "warn", "Passwords in plain text",
               f"{n} saved in secrets.env: {', '.join(keys)}.",
               "Move them to the keychain in Settings.", "settings")]
