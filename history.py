"""When each job was first seen as sent, kept by the web app in <person folder>/status_history.json.

It is a side file on purpose: stamping a date column in the tracker would change what apply.py
writes. The web app only watches the tracker (observe) and never edits it.

Shape: {"version": 1, "first_sent": "YYYY-MM-DD" | null,
        "jobs": {url: {"seen": date, "status": s, "changed": date, "sent": date | null, "approx": bool}}}
`approx` = the job was already sent the first time we saw it, so `sent` is the date found (or today),
not the real day. Jobs that leave the tracker stay in the file so a chart of the past doesn't shrink.
A status change made while the web app is closed is dated the day the app next sees it.
"""
import json
import os
import re
import tempfile
import time
from datetime import date, datetime
from pathlib import Path

import csvstore

FILE = "status_history.json"
SENT = ("submitted", "submitted?", "check")  # same as SENT in webapp/index.html
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def valid_date(s):
    if not isinstance(s, str) or not _DATE.match(s):
        return False
    try:
        datetime.strptime(s, "%Y-%m-%d")
    except ValueError:
        return False
    return True


def _empty():
    return {"version": 1, "first_sent": None, "jobs": {}}


def load(folder):
    """The saved history. A file that can't be read is set aside (never deleted) and we start again."""
    f = Path(folder) / FILE
    if not f.exists():
        return _empty()
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not isinstance(data.get("jobs"), dict):
            raise ValueError("bad shape")
        data.setdefault("version", 1)
        data.setdefault("first_sent", None)
        return data
    except (OSError, ValueError):
        try:
            stamp = f"{time.strftime('%Y%m%d-%H%M%S')}-{time.time_ns() % 1_000_000:06d}"
            f.rename(f.with_name(f"status_history.bad-{stamp}.json"))
        except OSError:
            pass
        return _empty()


def sent_urls(folder):
    """Set of URLs the history says were sent. Read only (never sets a bad file aside); any error = empty."""
    try:
        data = json.loads((Path(folder) / FILE).read_text(encoding="utf-8"))
        return frozenset(u for u, j in data["jobs"].items() if isinstance(j, dict) and j.get("sent"))
    except Exception:
        return frozenset()


def _save(folder, data):
    f = Path(folder) / FILE
    fd, tmp = tempfile.mkstemp(dir=f.parent, prefix=FILE + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=1, sort_keys=True)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, f)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def observe(folder, rows, today=None):
    """Record what the tracker shows now. Returns the history (written only when it changed)."""
    today = today or date.today().isoformat()
    data = load(folder)
    jobs, dirty = data["jobs"], False
    for r in rows:
        url, status = r.get("url") or "", r.get("status") or ""
        if not url:
            continue
        j = jobs.get(url)
        if j is None:
            found = (r.get("found") or "").strip()
            seen = found if valid_date(found) else today
            j = jobs[url] = {"seen": seen, "status": status, "changed": today, "sent": None, "approx": False}
            if status in SENT:  # already sent before we ever saw it: date it by when it was found
                j["sent"], j["approx"] = seen, True
            dirty = True
        elif j.get("status") != status:
            j["status"], j["changed"] = status, today
            if status in SENT and not j.get("sent"):
                j["sent"], j["approx"] = today, False
                if not data.get("first_sent"):
                    data["first_sent"] = today
            dirty = True
    if dirty:
        _save(folder, data)
    return data


def handle_get(web, name, args):
    """GET /api/history. Not called from web.tracker(), so /api/tracker stays as it was."""
    folder = web.folder(name)
    with web.LOCK:
        return observe(folder, csvstore.load_rows(web.tracker_file(name)))
