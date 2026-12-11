"""M0: due dates of online assessments (HireVue, SHL, Codility...), kept per person. Store only; the screens come in M3.

profiles/<name>/assessments.json = {"items": [{id, url, firm, vendor, due YYYY-MM-DD, source email|manual, added, done}]}
(0600, written atomically, git-ignored, never in a support report). A calendar source (calendar_feed.EXTRA_SOURCES):
events(web, name) -> kind "assessment", with the vendor's own practice page as prep_url. Does not import paths.py.
"""
import hashlib
import json
import os
import re
import tempfile
import threading
from datetime import date
from pathlib import Path

from assessments import VENDORS as _HOSTS

NAME = "assessments.json"
LOCK = threading.Lock()
VENDORS = sorted(set(_HOSTS.values()))  # the same list assessments.py knows
# Official candidate or practice pages (HTTPS), each checked on Dec 11, 2026. A vendor without one has no prep link.
PREP_LINKS = {
    "HireVue": "https://www.hirevue.com/candidates/interview-tips",
    "SHL": "https://www.shl.com/shldirect/en/practice-tests/",
    "Codility": "https://app.codility.com/programmers/lessons/",
    "HackerRank": "https://candidatesupport.hackerrank.com/articles/6145743949-frequently-asked-questions-before-the-test",
    "CodeSignal": "https://support.codesignal.com/hc/en-us/articles/12984563824279-Practice-Content-Overview",
}
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _valid_day(s):
    if not isinstance(s, str) or not DATE.fullmatch(s):
        return False
    try:
        return date.fromisoformat(s).isoformat() == s
    except ValueError:
        return False


def _key(url, vendor):
    return (str(url or "").strip().casefold(), str(vendor or "").strip().casefold())


def _id(url, vendor):
    return hashlib.sha256("\x1f".join(_key(url, vendor)).encode("utf-8")).hexdigest()[:16]


def load(folder):
    try:
        data = json.loads((Path(folder) / NAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"items": []}
    items = data.get("items") if isinstance(data, dict) else None
    return {"items": [i for i in (items or []) if isinstance(i, dict) and i.get("id")]}


def _save(folder, data):
    folder = Path(folder)
    fd, tmp = tempfile.mkstemp(prefix=".assessments.", dir=folder)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=1)
        os.chmod(tmp, 0o600)
        os.replace(tmp, folder / NAME)
    finally:
        Path(tmp).unlink(missing_ok=True)


def add(folder, item):
    """Add one assessment. Same url + vendor = the same one: a later due date wins. Returns the stored item."""
    if not isinstance(item, dict):
        raise ValueError("Enter the assessment details.")
    url = str(item.get("url") or "").strip()
    vendor = str(item.get("vendor") or "").strip()
    due = str(item.get("due") or "").strip()
    if not _valid_day(due):
        raise ValueError("Enter the due date as YYYY-MM-DD.")
    if not vendor:
        raise ValueError("Enter the assessment vendor.")
    if url and not url.startswith("https://"):
        raise ValueError("The link must start with https://.")
    source = item.get("source") if item.get("source") in ("email", "manual") else "manual"
    with LOCK:
        data = load(folder)
        k = _key(url, vendor)
        old = next((i for i in data["items"] if _key(i.get("url"), i.get("vendor")) == k), None)
        if old:
            if due > str(old.get("due") or ""):
                old["due"] = due
            if item.get("firm"):
                old["firm"] = str(item["firm"]).strip()
            out = old
        else:
            out = {"id": _id(url, vendor) if url else _id(f"{item.get('firm')}|{due}", vendor), "url": url,
                   "firm": str(item.get("firm") or "").strip(), "vendor": vendor, "due": due, "source": source,
                   "added": date.today().isoformat(), "done": False}
            data["items"].append(out)
        _save(folder, data)
    return out


def set_done(folder, item_id, done):
    with LOCK:
        data = load(folder)
        for i in data["items"]:
            if i.get("id") == item_id:
                i["done"] = bool(done)
                _save(folder, data)
                return i
    raise KeyError("No such assessment.")


def remove(folder, item_id):
    with LOCK:
        data = load(folder)
        keep = [i for i in data["items"] if i.get("id") != item_id]
        if len(keep) == len(data["items"]):
            raise KeyError("No such assessment.")
        data["items"] = keep
        _save(folder, data)


def events(web, name):
    """Calendar events for assessments not marked done."""
    import calendar_feed
    out = []
    for i in load(web.folder(name))["items"]:
        d = i.get("due")
        if i.get("done") or not _valid_day(d):
            continue
        firm = str(i.get("firm") or "")
        vendor = str(i.get("vendor") or "")
        ev = {"date": d, "kind": "assessment", "title": f"Assessment due: {firm} ({vendor})" if firm else f"Assessment due ({vendor})",
              "firm": firm, "url": i.get("url") or "", "uid": calendar_feed._uid("assessment", i.get("id"))}
        if PREP_LINKS.get(vendor):
            ev["prep_url"] = PREP_LINKS[vendor]
        out.append(ev)
    return out
