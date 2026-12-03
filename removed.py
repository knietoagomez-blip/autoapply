"""Jobs the person removed from their tracker (Applications > Remove).

profiles/<name>/removed.json keeps url, firm, title and location of each removed row (newest 2,000), so
find_jobs.py doesn't add the same job back on the next search (exact link, or any dedupe.match: same link or requisition, or same firm, title and place).
Undo forgets the record again. git-ignored with the rest of profiles/. Stdlib only, never imports paths.py.
"""
import json
import os
import tempfile
import threading
from datetime import date
from pathlib import Path

NAME = "removed.json"
KEEP = 2000
FIELDS = ("url", "firm", "title", "location", "desk", "posted")
LOCK = threading.Lock()


def load(folder):
    """Removed jobs, oldest first. A missing or unreadable file = none (removing is never blocked by it)."""
    try:
        data = json.loads((Path(folder) / NAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    jobs = data.get("jobs") if isinstance(data, dict) else None
    return [j for j in jobs if isinstance(j, dict) and isinstance(j.get("url"), str)] if isinstance(jobs, list) else []


def _write(folder, jobs):
    folder = Path(folder)
    fd, tmp = tempfile.mkstemp(prefix=".removed.", dir=folder)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump({"jobs": jobs[-KEEP:]}, fh, ensure_ascii=False, indent=1)
        os.chmod(tmp, 0o600)
        os.replace(tmp, folder / NAME)
    finally:
        Path(tmp).unlink(missing_ok=True)


def remember(folder, rows):
    today = date.today().isoformat()
    with LOCK:
        jobs = load(folder)
        urls = {r.get("url") for r in rows}
        jobs = [j for j in jobs if j["url"] not in urls]
        jobs += [{**{k: str(r.get(k) or "") for k in FIELDS}, "removed": today} for r in rows if r.get("url")]
        _write(folder, jobs)


def forget(folder, urls):
    urls = set(urls)
    with LOCK:
        jobs = load(folder)
        keep = [j for j in jobs if j["url"] not in urls]
        if len(keep) != len(jobs):
            _write(folder, keep)
