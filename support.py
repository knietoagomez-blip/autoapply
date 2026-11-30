"""Report a problem (Top 10 #9): one zip a developer can debug from, with personal values removed.

Nothing is uploaded or sent. The zip is written to DATA_ROOT/reports/ and the user chooses who gets it.

Handlers are called by webext as fn(web, name, args). This module never imports paths (web.py already
did, and it would pick one person for the whole server): it gets folders from the web object.

What goes in (each text file is redacted first): run.log (last 2000 lines), debug_fields.json,
filled_fields.json, the launcher logs from HANDSOFF_LOG_DIR (last 2000 lines each), about.json,
profile-keys.json (key names only), tracker-counts.json (status counts only).

What never goes in: secrets.env, accounts.json, browser-profile/, PDFs and uploads, profile.yaml,
tracker.csv, status_history.json, email files, learn_pending.json. The allow-list in build_report()
is the guard: a file is added only if it is named there.
"""
import csv
import json
import os
import platform
import re
import subprocess
import sys
import time
import unicodedata
import zipfile
from importlib import metadata
from pathlib import Path
from urllib.parse import quote

import yaml

KEEP_REPORTS = 5
TAIL_LINES = 2000
MAX_FILE_BYTES = 5_000_000
NAME_RE = re.compile(r"^handsoff-report-\d{8}-\d{6}-\d{3}\.zip$")

# Whole values that say nothing about a person. Redacting them would only wreck the log.
GENERIC = {"yes", "no", "true", "false", "on", "off", "none", "null", "n/a", "na", "other", "linkedin", "decline",
           "bachelor", "master", "united states", "united states of america"}
GENERIC |= {str(y) for y in range(2020, 2036)}  # internship and graduation years
# Words that are not identifying when a name or address is split into words.
GENERIC_WORDS = {"university", "college", "school", "institute", "street", "avenue", "road", "drive", "lane",
                 "the", "and", "for", "united", "states", "america", "inc", "llc", "corp", "company",
                 "new", "north", "south", "east", "west", "apt", "suite", "unit"}
# Settings whose values are patterns or generic switches, not personal data.
SKIP_KEYS = {"match", "keywords", "require_approval", "accept_terms"}
NAME_KEYS = {"first_name", "last_name", "middle_name", "full_name", "preferred_name", "name"}

STATES = ("AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND "
          "OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY DC PR").split()
_ST = "(?:" + "|".join(STATES) + ")"
STREET_WORDS = ("Street|St|Avenue|Ave|Road|Rd|Boulevard|Blvd|Drive|Dr|Lane|Ln|Court|Ct|Way|Place|Pl|Terrace|Ter|"
                "Parkway|Pkwy|Circle|Cir|Highway|Hwy|Square|Sq|Trail|Trl|Alley|Row|Plaza|Loop")

OPEN, CLOSE = "", ""  # placeholders while patterns run, so one replacement is never re-matched

REGEXES = [  # (label, compiled pattern), applied after the profile values
    ("email", re.compile(r"[A-Za-z0-9._%+'-]+(?:@|%40|&#64;|&#x40;)[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+", re.I)),
    ("ssn", re.compile(r"(?<!\d)\d{3}-\d{2}-\d{4}(?!\d)")),
    ("phone", re.compile(r"(?<![\w.])(?:\+?\d{1,3}[\s.-]?)?(?:\(\d{3}\)|\d{3})[\s.-]?\d{3}[\s.-]?\d{4}(?![\w])")),
    ("address", re.compile(r"\b\d{1,6}\s+(?:[A-Za-z0-9.'-]+\s+){0,4}?(?:" + STREET_WORDS + r")\b\.?"
                           r"(?:,?\s*(?:Apt|Unit|Suite|Ste|#)\.?\s*[\w-]+)?", re.I)),
    ("zip", re.compile(r"\b" + _ST + r"[,\s]+\d{5}(?:-\d{4})?\b|\b\d{5}(?:-\d{4})?[,\s]+" + _ST + r"\b")),
    ("zip", re.compile(r"(?i)\b(zip|postal)[ _-]?(?:code)?(\W{1,4})\d{5}(?:-\d{4})?\b")),
    ("secret", re.compile(r"(?i)\b(authorization|proxy-authorization)(\W{0,3}:\W{0,3}(?:Bearer|Basic|Token|Digest)?\s*)"
                          r"[^\s\"',;&]+")),
    ("secret", re.compile(r"(?i)\b((?:[A-Za-z0-9]+[_-])*(?:password|passwd|passcode|pin|token|secret|api[_-]?key|"
                          r"apikey|auth|cookie|session(?:[_-]?id)?|sid|csrf|xsrf|jsessionid|signature|sig))"
                          r"(\W{0,3}[:=]\W{0,3})(?!(?:set|blank)\b)[^\s\"',;&]+")),
    ("secret", re.compile(r"(?i)\b(?:Bearer|Basic)\s+[A-Za-z0-9._~+/=-]{8,}")),
    # well-known key formats, even when the key is not in any secrets.env (exported in the shell, say)
    ("secret", re.compile(r"\b(?:apify_api_[A-Za-z0-9]{8,}|fc-[A-Fa-f0-9]{16,}|sk-[A-Za-z0-9_-]{16,}|"
                          r"gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|xox[abprs]-[A-Za-z0-9-]{10,}|"
                          r"AKIA[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{30,}|eyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]+)")),
]
QUERY = re.compile(r"[?#;](?=[^\s\"'<>\\;?#]*=)[^\s\"'<>\\]*")  # ?a=b, #a=b, ;jsessionid=x to the end
HOME_PATH = re.compile(r"(/Users/|/home/|[A-Za-z]:\\Users\\|[A-Za-z]:/Users/)[^/\\\s\"']+")


# ---------- redaction ----------

def _label(s):
    return re.sub(r"[^A-Za-z0-9_.-]", "_", str(s))[:40] or "value"


def collect_values(profile=None, secrets_files=(), extra=()):
    """(label, value, mode) of everything personal. profile = parsed profile.yaml; secrets_files = KEY=value
    files; extra = more (label, value) pairs (folder name, home, accounts.json values).
    mode: "name" and "short" (a top-level one-line setting) also redact each word on its own; "whole"
    (answers, essays, jobs, secrets) only the whole value and, for long text, its sentences."""
    out = []

    def walk(node, key, depth):
        if isinstance(node, dict):
            for k, v in node.items():
                if str(k) not in SKIP_KEYS:
                    walk(v, str(k), depth + 1)
        elif isinstance(node, (list, tuple)):
            for v in node:
                walk(v, key, depth + 1)
        elif isinstance(node, bool) or node is None:
            return
        else:
            mode = "name" if key in NAME_KEYS else ("short" if depth == 1 else "whole")
            out.append((_label(key), str(node), mode))

    walk(profile, "profile", 0)
    for f in secrets_files:
        try:
            lines = Path(f).read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for line in lines:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k = k.strip().removeprefix("export ").strip()
            v = v.strip().strip("'\"")
            if v:
                out.append((_label(k), v, "whole"))
    for label, v in extra:
        out.append((_label(label), str(v), "whole"))
    return out


def _accent_classes():
    """base letter -> regex class of that letter and every accented form of it."""
    groups = {}
    for cp in list(range(0xC0, 0x250)) + list(range(0x1E00, 0x1F00)):
        ch = chr(cp)
        base = _strip_accents(ch)
        if len(base) == 1 and base.isascii() and base.isalpha() and base != ch:
            groups.setdefault(base.lower(), set()).add(ch.lower())
            groups.setdefault(base.lower(), set()).add(ch.upper())
    return {b: "[" + b + b.upper() + "".join(sorted(g)) + "]" for b, g in groups.items()}


_ACCENTS = {}
# a page or editor may turn straight quotes into curly ones (or back)
QUOTES = {c: "['\u2018\u2019\u02bc`]" for c in "'\u2018\u2019\u02bc`"}
QUOTES.update({c: "[\"\u201c\u201d]" for c in "\"\u201c\u201d"})


def _flex(text):
    """Regex source for a value: any run of whitespace matches any run of whitespace, and a plain
    letter also matches its accented forms (the log may spell the name differently from the profile)."""
    if not _ACCENTS:
        _ACCENTS.update(_accent_classes())
    plain = _strip_accents(text)
    parts = []
    for p in plain.split():
        parts.append("".join(_ACCENTS.get(c.lower(), re.escape(c)) if c.isascii() and c.isalpha()
                             else QUOTES.get(c, re.escape(c)) for c in p))
    return r"\s+".join(parts)


def _phone_pattern(value):
    """Digits in any separators, with or without a leading 1 or +1, for a value that is a phone number."""
    digits = re.sub(r"\D", "", value)
    if not (7 <= len(digits) <= 15) or not re.fullmatch(r"[\d\s().+-]+", value.strip()):
        return None
    return r"(?<!\d)(?:\+?1[\s.()-]*)?" + r"[\s().+-]*".join(digits[-10:] if len(digits) > 10 and digits[0] == "1"
                                                              else digits) + r"(?!\d)"


def _strip_accents(s):
    return "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")


def _variants(value):
    """Every spelling of a value a log may hold: raw, without accents, JSON-escaped, URL-encoded, without
    the scheme, digits only, a phone number in any separators."""
    v = value.strip()
    forms = {v, _strip_accents(v), " ".join(v.split())}
    forms.add(json.dumps(v)[1:-1])
    forms.add(json.dumps(v, ensure_ascii=False)[1:-1])
    forms.add(quote(v, safe=""))
    forms.add(quote(v, safe="").replace("%20", "+"))
    forms.add(v.replace(" ", "_"))
    forms.add(v.replace(" ", "-"))
    forms.add(v.replace(" ", ""))
    m = re.match(r"(?i)^https?://(?:www\.)?(.+?)/?$", v)
    if m:
        forms.add(m.group(1))
    digits = re.sub(r"\D", "", v)
    if 7 <= len(digits) <= 15 and re.fullmatch(r"[\d\s().+-]+", v):
        forms.add(digits)
        forms.add(digits[-10:] if len(digits) > 10 else digits)
    return {f for f in forms if len(f) >= 3}


def _pieces(value, mode):
    """Extra parts worth redacting on their own: words of a name or short setting, the local part of an
    email, sentences of a long answer."""
    parts = set()
    if re.fullmatch(r"[^@\s]+@[^@\s]+", value.strip()):
        parts.add(value.split("@", 1)[0])
    words = value.split()
    if "@" in value or "://" in value:
        pass  # emails and links: the local part (above) is enough, their other words are domains
    elif mode == "name" or (mode == "short" and len(words) <= 8 and len(value) <= 70):
        for w in re.findall(r"[^\W_]+(?:['-][^\W_]+)*", value):
            if (len(w) > 3 or (mode == "name" and len(w) >= 3)) and w.lower() not in GENERIC_WORDS \
                    and not w.isdigit():
                parts.add(w)
    if len(value) > 80:  # essays and descriptions can show up cut or re-wrapped
        parts.add(" ".join(words[:6]))
        for s in re.split(r"(?<=[.!?])\s+|\n+", value):
            if len(s.strip()) >= 25:
                parts.add(s.strip())
                if len(s.split()) > 6:
                    parts.add(" ".join(s.split()[:6]))
    return parts


_CACHE = {}


def _compile(pairs):
    key = tuple(pairs)
    if key in _CACHE:
        return _CACHE[key]
    entries = {}  # lowercase text -> (label, whole-word?)
    for label, value, mode in pairs:
        value = str(value)
        if value.strip().lower() in GENERIC:
            continue
        if len(value.strip()) < 3:
            if mode == "name" and len(value.strip()) == 2 and value.strip().isalpha():
                entries.setdefault(value.strip().lower(), (label, True))
            continue
        for form in _variants(value):
            entries.setdefault(form.lower(), (label, len(form) < 5))
        for part in _pieces(value, mode):
            if len(part) >= 3 and part.lower() not in GENERIC and part.lower() not in GENERIC_WORDS:
                for form in _variants(part):
                    entries.setdefault(form.lower(), (label, len(form) < 5))
    ordered = sorted(entries.items(), key=lambda kv: -len(kv[0]))
    compiled = []
    for label, value, mode in pairs:
        p = _phone_pattern(str(value))
        if p:
            compiled.append((label, re.compile(p)))
    for text, (label, whole) in ordered:
        body = _flex(text)
        if whole:
            body = r"(?<![A-Za-z0-9])" + body + r"(?![A-Za-z0-9])"
        compiled.append((label, re.compile(body, re.I)))
    if len(_CACHE) > 8:
        _CACHE.clear()
    _CACHE[key] = compiled
    return compiled


def redact(text, values=()):
    """Remove personal data from text. values = (label, value) pairs from collect_values()."""
    if not text:
        return text
    pairs = [tuple(p) if len(p) == 3 else (p[0], p[1], "whole") for p in values]
    text = text.replace(OPEN, "").replace(CLOSE, "")
    # JSON writes accents as \u00e9: read them as letters first so names match in any spelling
    text = re.sub(r"\\u([0-9a-fA-F]{4})", lambda m: chr(int(m.group(1), 16)) if not 0xD800 <= int(m.group(1), 16) < 0xE000
                  and int(m.group(1), 16) not in (0x22, 0x5C) and int(m.group(1), 16) >= 0x20 else m.group(0), text)
    tokens = []

    def token(replacement):
        tokens.append(replacement)
        return f"{OPEN}{len(tokens) - 1}{CLOSE}"

    def sub_label(label):
        return lambda m: token(f"[redacted:{label}]")

    for label, pat in _compile(pairs):
        text = pat.sub(sub_label(label), text)
    text = HOME_PATH.sub(lambda m: token(m.group(1) + "[user]"), text)
    for label, pat in REGEXES:
        if label == "secret" and pat.groups:
            text = pat.sub(lambda m: token(f"{m.group(1)}{m.group(2)}[redacted:secret]"), text)
        elif label == "zip" and pat.groups:
            text = pat.sub(lambda m: token(f"{m.group(1)}{m.group(2)}[redacted:zip]"), text)
        else:
            text = pat.sub(sub_label(label), text)
    text = QUERY.sub(lambda m: token(m.group(0)[0] + "[redacted]"), text)
    return re.sub(OPEN + r"(\d+)" + CLOSE, lambda m: tokens[int(m.group(1))], text)


# ---------- gathering ----------

def _read_tail(path, lines=None, limit=MAX_FILE_BYTES):
    p = Path(path)
    size = p.stat().st_size
    with p.open("rb") as f:
        if size > limit:
            f.seek(size - limit)
        data = f.read()
    text = data.decode("utf-8", errors="replace")
    if lines:
        text = "\n".join(text.splitlines()[-lines:]) + "\n"
    return text


def _secrets_files(web, name):
    files = [web.DATA_ROOT / "secrets.env"]
    folder = web.folder(name)
    if folder != web.DATA_ROOT:
        files.append(folder / "secrets.env")
    return files


def _scalars(node):
    if isinstance(node, dict):
        for v in node.values():
            yield from _scalars(v)
    elif isinstance(node, (list, tuple)):
        for v in node:
            yield from _scalars(v)
    elif node is not None and not isinstance(node, bool):
        yield str(node)


def personal_values(web, name):
    folder = web.folder(name)
    profile = {}
    try:
        profile = yaml.safe_load((folder / "profile.yaml").read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        pass
    extra = []
    if folder != web.DATA_ROOT:
        extra.append(("profile-folder", name))
    extra.append(("home", str(Path.home())))
    try:
        accounts = json.loads((folder / "accounts.json").read_text(encoding="utf-8"))
        extra += [("accounts", s) for s in _scalars(accounts)]
    except (OSError, ValueError):
        pass
    try:  # BaseLoader keeps every scalar as written: zip 07102 (octal to safe_load), gpa 3.80, dates
        raw = yaml.load((folder / "profile.yaml").read_text(encoding="utf-8"), Loader=yaml.BaseLoader) or {}
    except (OSError, yaml.YAMLError):
        raw = {}
    extra += [(k, v) for k, v in os.environ.items()
              if re.search(r"(?i)KEY|TOKEN|SECRET|PASSWORD|PASSWD", k) and len(v) >= 8]
    if folder != web.DATA_ROOT:  # R12: passwords moved to the keychain are redacted too
        import secret_store
        extra += list(secret_store.values(name).items())
    out = collect_values(profile if isinstance(profile, dict) else {}, _secrets_files(web, name), extra)
    seen = set(out)
    return out + [v for v in collect_values(raw if isinstance(raw, dict) else {}) if v not in seen]


def _flat_keys(profile):
    out = {}
    for k, v in (profile or {}).items():
        if isinstance(v, dict):
            for k2, v2 in v.items():
                out[f"{k}.{k2}"] = _blank(v2)
        else:
            out[str(k)] = _blank(v)
    return out


def _blank(v):
    if v is None:
        return True
    if isinstance(v, (str, list, tuple, dict)):
        return len(v) == 0 or (isinstance(v, str) and not v.strip())
    return False


def _git_sha(root):
    try:
        r = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=root, capture_output=True, text=True,
                           timeout=5)
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return None


def _about(web):
    info = {}
    if hasattr(web, "ping_info"):
        try:
            info = dict(web.ping_info())
        except Exception:  # noqa: BLE001 - a broken ping must not block the report
            info = {}
    if not info:
        info = {"app": "HandsOff", "version": os.environ.get("HANDSOFF_VERSION") or _git_sha(web.ROOT) or "dev",
                "release": os.environ.get("HANDSOFF_RELEASE_MODE", "") not in ("", "0", "false", "False")}
    try:
        pw = metadata.version("playwright")
    except metadata.PackageNotFoundError:
        pw = None
    info.update({"os": platform.platform(), "python": sys.version.split()[0], "playwright": pw,
                 "time": time.strftime("%Y-%m-%dT%H:%M:%S%z")})
    return info


def _tracker_counts(folder):
    """Status counts only: no rows, no urls. An odd status word is counted as 'other'."""
    counts, total = {}, 0
    try:
        with (folder / "tracker.csv").open(newline="", encoding="utf-8", errors="replace") as fh:
            for r in csv.DictReader(fh):
                total += 1
                s = (r.get("status") or "").strip()
                s = s if re.fullmatch(r"[a-z_?]{1,20}", s) else "other"
                counts[s] = counts.get(s, 0) + 1
    except OSError:
        pass
    return {"total": total, "by_status": counts}


def _prune(reports):
    zips = sorted((p for p in reports.glob("handsoff-report-*.zip") if NAME_RE.match(p.name)),
                  key=lambda p: p.name, reverse=True)  # fixed-width stamp: name order is time order
    for old in zips[KEEP_REPORTS:]:
        try:
            old.unlink()
        except OSError:
            pass


# ---------- build ----------

def build_report(web, name):
    folder = web.folder(name)
    values = personal_values(web, name)
    texts = {}  # name in zip -> redacted text. Only the names below can ever enter the zip.

    def add_file(arc, path, lines=None):
        p = Path(path)
        if not p.is_file():
            return
        raw = _read_tail(p, lines)
        texts[arc] = redact(raw, values)

    add_file("run.log", folder / "run.log", TAIL_LINES)
    add_file("debug_fields.json", folder / "debug_fields.json")
    add_file("filled_fields.json", folder / "filled_fields.json")
    log_dir = os.environ.get("HANDSOFF_LOG_DIR")
    if log_dir:
        for fname in ("launcher.log", "launcher.log.1", "launcher.log.2"):
            add_file(fname, Path(log_dir) / fname, TAIL_LINES)

    profile = {}
    try:
        profile = yaml.safe_load((folder / "profile.yaml").read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        pass
    keys = _flat_keys(profile if isinstance(profile, dict) else {})
    secrets = {}
    try:
        secrets = {k: ("set" if v else "blank") for k, v in web.read_secret_names(name).items()}
    except Exception:  # noqa: BLE001
        pass
    texts["about.json"] = redact(json.dumps(_about(web), indent=2, default=str), values)
    texts["profile-keys.json"] = redact(json.dumps(
        {"profile": {k: ("blank" if b else "set") for k, b in sorted(keys.items())}, "secrets": secrets},
        indent=2), values)
    texts["tracker-counts.json"] = json.dumps(_tracker_counts(folder), indent=2)

    reports = web.DATA_ROOT / "reports"
    reports.mkdir(parents=True, exist_ok=True)
    now = time.time()
    while True:  # to the millisecond, so two reports in one second never share a name
        stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(now)) + f"-{int(now * 1000) % 1000:03d}"
        out = reports / f"handsoff-report-{stamp}.zip"
        if not out.exists():
            break
        now += 0.001
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for arc, text in texts.items():
            z.writestr(arc, text)
    _prune(reports)
    return {"path": str(out), "file": out.name, "files": sorted(texts), "size": out.stat().st_size}


# ---------- routes ----------

def _report_path(web, fname):
    """A report in the reports folder, by exact file name. Anything else is refused."""
    if not isinstance(fname, str) or not NAME_RE.match(fname):
        raise ValueError("That is not a report file.")
    reports = web.DATA_ROOT / "reports"
    if not reports.is_dir() or fname not in {p.name for p in reports.iterdir()}:
        raise KeyError("No such report.")
    return reports / fname


def handle_build(web, name, args):
    web.folder(name)  # unknown person -> 404
    return build_report(web, name)


def handle_download(web, name, args):
    from webext import Raw
    fname = (args.get("file") or [""])[0] if isinstance(args.get("file"), list) else args.get("file")
    path = _report_path(web, fname)
    return Raw(path.read_bytes(), "application/zip",
               {"Content-Disposition": f'attachment; filename="{path.name}"'})


def handle_reveal(web, name, args):
    path = _report_path(web, args.get("file"))
    if sys.platform == "darwin":
        subprocess.run(["open", "-R", str(path)], check=False, timeout=10)
        return {"path": str(path), "revealed": True}
    return {"path": str(path), "revealed": False}
