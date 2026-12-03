"""R21: the Firms screen. One view per firm: its applications (tracker rows), its programs (programs.db), and
the person's own notes about it: contacts (name, role, how met), free notes, interview dates.

Notes live in profiles/<name>/firm_notes.json (git-ignored, never in a support report). apply.py never
touches that file, so saving is allowed during a run, and a tracker rewrite can't undo it. Firm names are
matched with firm_limits.norm (case, punctuation, Inc / LLC / & Co). Routes (webext.ROUTES):
GET /api/firms, POST /api/firms/annotate. Never imports paths.py.
"""
import csv
import json
import os
import re
import sqlite3
import tempfile
import threading
from datetime import date
from pathlib import Path

from firm_limits import norm

NAME = "firm_notes.json"
LOCK = threading.Lock()
MAX_CONTACTS = 50
MAX_INTERVIEWS = 50
MAX_FIELD = 200
MAX_NOTES = 10000
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
SENT = {"submitted", "submitted?", "check"}


def key(firm):
    """Normalized firm name; a tagline after "|" is dropped ("Firm | What we do")."""
    return norm(str(firm or "").split("|")[0])


# ---------- the notes file ----------

def load(folder):
    path = Path(folder) / NAME
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    except (OSError, UnicodeError) as e:
        raise ValueError("Firm notes can't be read. The file was left unchanged.") from e
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as e:
        raise ValueError("Firm notes are not valid JSON. The file was left unchanged.") from e
    firms = data.get("firms") if isinstance(data, dict) else None
    if not isinstance(firms, dict):
        raise ValueError("Firm notes have an invalid format. The file was left unchanged.")
    return firms


def _write(folder, firms):
    folder = Path(folder)
    fd, tmp = tempfile.mkstemp(prefix=".firm_notes.", dir=folder)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump({"firms": firms}, fh, ensure_ascii=False, indent=1, sort_keys=True)
        os.chmod(tmp, 0o600)
        os.replace(tmp, folder / NAME)
    finally:
        Path(tmp).unlink(missing_ok=True)


def _text(v, limit, what):
    v = "" if v is None else v
    if not isinstance(v, str):
        raise ValueError(f"{what} must be text.")
    v = v.strip()
    if len(v) > limit:
        raise ValueError(f"{what} is too long (up to {limit} characters).")
    return v


def clean(args):
    if not isinstance(args, dict):
        raise ValueError("Firm notes must be an object.")
    contacts = args.get("contacts") or []
    interviews = args.get("interviews") or []
    if not isinstance(contacts, list) or len(contacts) > MAX_CONTACTS:
        raise ValueError(f"Up to {MAX_CONTACTS} contacts.")
    if not isinstance(interviews, list) or len(interviews) > MAX_INTERVIEWS:
        raise ValueError(f"Up to {MAX_INTERVIEWS} interview dates.")
    out_c = []
    for i, c in enumerate(contacts, 1):
        if not isinstance(c, dict):
            raise ValueError(f"Contact {i} isn't understood.")
        row = {k: _text(c.get(k), MAX_FIELD, f"Contact {i} {k}") for k in ("name", "role", "how")}
        follow = _text(c.get("follow_up"), 10, f"Contact {i} follow-up date")
        if follow and not _is_day(follow):
            raise ValueError(f"Contact {i}: pick a valid follow-up date.")
        if follow:
            row["follow_up"] = follow  # T3: shown on the Calendar
        if any(row.values()):
            out_c.append(row)
    out_i = []
    for i, d in enumerate(interviews, 1):
        if not isinstance(d, dict):
            raise ValueError(f"Interview {i} isn't understood.")
        interview_date = _text(d.get("date"), 10, f"Interview {i} date")
        note = _text(d.get("note"), MAX_FIELD, f"Interview {i} note")
        if not interview_date and not note:
            continue
        if not _is_day(interview_date):
            raise ValueError(f"Interview {i}: pick a valid date.")
        out_i.append({"date": interview_date, "note": note})
    out_i.sort(key=lambda x: x["date"])
    return {"contacts": out_c, "notes": _text(args.get("notes"), MAX_NOTES, "Notes"), "interviews": out_i}


def _is_day(s):
    try:
        return bool(DATE.fullmatch(s)) and date.fromisoformat(s).isoformat() == s
    except ValueError:
        return False


def save(folder, firm, args):
    k = key(firm)
    if not k:
        raise ValueError("Pick a firm.")
    entry = clean(args)
    with LOCK:
        firms = load(folder)
        if any(entry.values()):
            firms[k] = {"name": _text(firm, MAX_FIELD, "Firm"), **entry}
        else:
            firms.pop(k, None)
        _write(folder, firms)
    return firms.get(k) or {"name": str(firm), "contacts": [], "notes": "", "interviews": []}


# ---------- the screen's data ----------

def _rows(tracker):
    try:
        with Path(tracker).open(newline="", encoding="utf-8") as fh:
            return list(csv.DictReader(fh))
    except OSError:
        return []


def _programs(web, name):
    db = Path(web.DATA_ROOT) / "data" / "programs.db"
    if not db.exists():
        return []
    try:
        con = sqlite3.connect(f"file:{db.resolve().as_posix()}?mode=ro", uri=True, timeout=5)
        con.row_factory = sqlite3.Row
        try:
            have = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "programs" not in have:
                return []  # a valid programs.db can contain only Scholarships tables
            rows = [dict(r) for r in con.execute(
                "SELECT organization, name, kind, type, deadline, my_status, url, status, file_order FROM programs "
                "WHERE profile=? ORDER BY CASE kind WHEN 'program' THEN 0 WHEN 'internship' THEN 1 ELSE 2 END, file_order",
                (name,))]
            return rows
        finally:
            con.close()
    except sqlite3.Error as e:
        raise ValueError("Programs data can't be read. Check data/programs.db and try again.") from e


def firms(web, name):
    folder = web.folder(name)
    out = {}

    def entry(firm):
        k = key(firm)
        if not k:
            return None
        if k not in out:
            out[k] = {"key": k, "name": str(firm).split("|")[0].strip(), "apps": [], "programs": [],
                      "contacts": [], "notes": "", "interviews": []}
        return out[k]

    for r in _rows(web.tracker_file(name)):
        e = entry(r.get("firm"))
        if e is not None:
            e["apps"].append({k: r.get(k, "") or "" for k in ("title", "desk", "location", "status", "url", "closes", "interviewing")})
    for p in _programs(web, name):
        e = entry(p.get("organization"))
        if e is not None:
            e["programs"].append({k: p.get(k, "") for k in ("name", "kind", "type", "deadline", "my_status", "url", "status")})
    for k, n in load(folder).items():
        if not isinstance(n, dict):
            continue
        e = out.get(k) or entry(n.get("name") or k)
        if e is None:
            continue
        e["name"] = e["name"] or n.get("name") or k
        e["contacts"] = [c for c in n.get("contacts") or [] if isinstance(c, dict)]
        e["notes"] = n.get("notes") or ""
        e["interviews"] = [d for d in n.get("interviews") or [] if isinstance(d, dict)]
    for e in out.values():
        e["sent"] = sum(1 for a in e["apps"] if a["status"] in SENT or a["interviewing"] == "yes")
    return sorted(out.values(), key=lambda e: e["name"].casefold())


def handle_list(web, name, args):
    return {"firms": firms(web, name)}


def handle_annotate(web, name, args):
    folder = web.folder(name)
    return {"firm": save(folder, args.get("firm"), args)}


def handle_contacts(web, name, args):
    """{counts: {tracker firm text: number of contacts}} for the badge next to each application.
    Only firms with at least one contact are listed."""
    notes = load(web.folder(name))
    have = {k: len([c for c in (n.get("contacts") or []) if isinstance(c, dict)])
            for k, n in notes.items() if isinstance(n, dict)}
    counts = {}
    for r in _rows(web.tracker_file(name)):
        firm = r.get("firm") or ""
        if firm and firm not in counts and have.get(key(firm)):
            counts[firm] = have[key(firm)]
    return {"counts": counts}
