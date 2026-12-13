"""M5 (A4): warn when the same essay answer went to one firm twice for different desks.

job_end listener. When a job ends as reviewed, submitted, submitted?, check or queued, the essay answers on its
filled sheet (source "essay:...") are logged in profiles/<name>/essay_log.json: firm, desk, title, url, label, a
hash of the text and the date. The text itself is never stored. Stdlib only; does not import paths.py.

  duplicates(folder, firm=None)         groups of one hash at one firm that went to different jobs
  check_sheet(folder, sheet, job)       warnings for the job being filled right now (the pause banner)
File: 0600, atomic, max 2000 entries, kept out of support reports.
"""
import hashlib
import json
import os
import re
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path

from firm_limits import norm

NAME = "essay_log.json"
MAX = 2000
LOCK = threading.Lock()
DONE = ("reviewed", "submitted", "submitted?", "check", "queued")


def text_hash(text):
    return hashlib.sha256(" ".join(str(text or "").split()).lower().encode("utf-8")).hexdigest()


def load(folder):
    try:
        data = json.loads((Path(folder) / NAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [e for e in data if isinstance(e, dict) and e.get("hash") and e.get("url")] if isinstance(data, list) else []


def _write(folder, entries):
    folder = Path(folder)
    fd, tmp = tempfile.mkstemp(prefix=".essay_log.", dir=folder)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(entries, fh, ensure_ascii=False, indent=1)
        os.chmod(tmp, 0o600)
        os.replace(tmp, folder / NAME)
    finally:
        Path(tmp).unlink(missing_ok=True)


def _read_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def sheet_for(folder, url):
    """The filled sheet of the job with this link: its queue tab, else the single filled_fields.json."""
    folder = Path(folder)
    index = _read_json(folder / "filled_fields" / "index.json")
    for r in index if isinstance(index, list) else []:
        if isinstance(r, dict) and r.get("url") == url and isinstance(r.get("n"), int):
            s = _read_json(folder / "filled_fields" / f"{r['n']}.json")
            if isinstance(s, dict):
                return s
    s = _read_json(folder / "filled_fields.json")
    if isinstance(s, dict) and s.get("job") in (url, "", None):
        return s
    return None


def essay_fields(sheet):
    out = []
    for f in (sheet or {}).get("fields") or []:
        if isinstance(f, dict) and str(f.get("source") or "").startswith("essay:") and str(f.get("value") or "").strip():
            out.append(f)
    return out


def _entry(job, f, at):
    return {"firm": norm(job.get("firm") or ""), "firm_label": str(job.get("firm") or ""),
            "desk": str(job.get("desk") or ""), "title": str(job.get("title") or ""), "url": str(job.get("url") or ""),
            "label": " ".join(str(f.get("label") or "").split())[:200], "hash": text_hash(f.get("value")), "at": at}


def _differs(a, b):
    return a.get("url") != b.get("url") and (
        (a.get("desk") or "").casefold(), (a.get("title") or "").casefold()) != ((b.get("desk") or "").casefold(), (b.get("title") or "").casefold())


def on_job_end(folder, job):
    if str(job.get("status") or "") not in DONE or not job.get("url"):
        return
    fields = essay_fields(sheet_for(folder, job["url"]))
    if not fields:
        return
    at = datetime.now(timezone.utc).date().isoformat()
    new = [_entry(job, f, at) for f in fields]
    with LOCK:
        keep = [e for e in load(folder) if not (e["url"] == job["url"] and e["label"] in {n["label"] for n in new})]
        _write(folder, (keep + new)[-MAX:])


def duplicates(folder, firm=None):
    """[{firm, firm_label, hash, label, entries: [{desk, title, url, at}]}] for answers sent to one firm for
    different jobs (different link and a different desk or title). firm = a name to look at only that firm."""
    want = norm(firm) if firm else None
    groups = {}
    for e in load(folder):
        if want is not None and e["firm"] != want:
            continue
        groups.setdefault((e["firm"], e["hash"]), []).append(e)
    out = []
    for (f, h), es in groups.items():
        if any(_differs(a, b) for i, a in enumerate(es) for b in es[i + 1:]):
            out.append({"firm": f, "firm_label": es[-1]["firm_label"], "hash": h, "label": es[-1]["label"],
                        "entries": [{k: e[k] for k in ("desk", "title", "url", "at")} for e in es]})
    return out


def check_sheet(folder, sheet, job):
    """Warnings for the job being filled: earlier logged answers at the same firm with the same text for another
    job. [{label, firm_label, desk, title, url, at}] (the newest earlier one for each answer)."""
    log = load(folder)
    me = {"url": str(job.get("url") or ""), "desk": str(job.get("desk") or ""), "title": str(job.get("title") or "")}
    f_norm = norm(job.get("firm") or "")
    out, seen = [], set()
    for f in essay_fields(sheet):
        h = text_hash(f.get("value"))
        for e in reversed(log):
            if e["firm"] == f_norm and e["hash"] == h and _differs(e, me) and (h, e["url"]) not in seen:
                seen.add((h, e["url"]))
                out.append({"label": " ".join(str(f.get("label") or "").split())[:200], "firm_label": e["firm_label"],
                            "desk": e["desk"], "title": e["title"], "url": e["url"], "at": e["at"]})
                break
    return out


# ---------- route: GET /api/essay-dupes?url= ----------

def handle_get(web, name, args):
    """{warnings: [...], urls: [links that share an essay with another job]}. With ?url= the warnings are for that
    job's current sheet; without it, for the job on filled_fields.json. Read only."""
    import csvstore
    folder = web.folder(name)
    got = (args or {}).get("url") or [""]
    url = str(got[0] if isinstance(got, list) else got)
    if not url:
        s = _read_json(folder / "filled_fields.json")
        url = str(s.get("job") or "") if isinstance(s, dict) else ""
    groups = duplicates(folder)
    urls = sorted({e["url"] for g in groups for e in g["entries"]})
    warnings = []
    if url:
        sheet = sheet_for(folder, url)
        row = next((r for r in csvstore.load_rows(web.tracker_file(name)) if r.get("url") == url), None)
        if sheet and row:
            warnings = check_sheet(folder, sheet, {**row, "url": url})
    return {"warnings": warnings, "urls": urls}
