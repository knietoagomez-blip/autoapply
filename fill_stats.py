"""M5 (G5): opt-in fill counts. Off by default (prefs.json `fill_stats`).

job_end listener. When on, and only when cloud_public.json has a url and anon key, a finished job adds one row of
COUNTS to DATA_ROOT/fill_stats_outbox.json and the outbox is sent to the cloud (RPC report_fill_stats, 3 s timeout).
A row has exactly these keys: ats (a job system name from KNOWN, else "unknown"), step, filled, kept, blank,
attention. Never a value, label, link, firm, desk or title. The request also carries a random install id
(DATA_ROOT/install_id), "mac" and the app version. Off, or no cloud address = no file written, no request.

  step       review (reviewed, queued, submitted*, check), paused (manual), error (error, retry_later)
  filled     fields on the job's filled sheet
  kept       always 0 on the Mac (the extension counts boxes it left alone)
  blank      required fields still blank (debug_fields.json blank_required)
  attention  filled fields marked low confidence
Stdlib only; does not import paths.py.
"""
import json
import os
import re
import tempfile
import threading
import uuid
from pathlib import Path

import ats
import prefs
from essay_log import sheet_for

OUTBOX = "fill_stats_outbox.json"
MAX_OUTBOX = 500
BATCH = 20
TIMEOUT = 3
LOCK = threading.Lock()
KNOWN = ("workday", "greenhouse", "lever", "icims", "oracle", "taleo", "successfactors", "smartrecruiters", "ashby", "phenom")
STEPS = {"reviewed": "review", "queued": "review", "submitted": "review", "submitted?": "review", "check": "review",
         "manual": "paused", "error": "error", "retry_later": "error"}
ROW_KEYS = ("ats", "step", "filled", "kept", "blank", "attention")


def data_root(folder):
    env = os.environ.get("HANDSOFF_DATA_DIR")
    if env:
        return Path(env).expanduser()
    folder = Path(folder)
    return folder.parent.parent if folder.parent.name == "profiles" else folder


def cloud():
    """(url, anon key) from cloud_public.json, or None while either is empty."""
    path = Path(os.environ.get("HANDSOFF_CLOUD_PUBLIC") or Path(__file__).resolve().parent / "cloud_public.json")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    url, key = (str(data.get(k) or "").strip() for k in ("url", "anon_key")) if isinstance(data, dict) else ("", "")
    if not url or not key or not (url.startswith("https://") or url.startswith("http://127.0.0.1")):
        return None
    return url.rstrip("/"), key


def version():
    return re.sub(r"[^0-9A-Za-z._-]", "", os.environ.get("HANDSOFF_VERSION") or "dev")[:20] or "dev"


def _atomic(path, data):
    path = Path(path)
    fd, tmp = tempfile.mkstemp(prefix=".fill-stats.", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(data)
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


def install_id(root):
    f = Path(root) / "install_id"
    try:
        v = f.read_text(encoding="utf-8").strip()
        return str(uuid.UUID(v))
    except (OSError, ValueError):
        pass
    v = str(uuid.uuid4())
    _atomic(f, v + "\n")
    return v


def _num(n):
    return max(0, min(500, int(n)))


def row_for(folder, job):
    """The counts row for a finished job, or None when its status isn't one we count."""
    step = STEPS.get(str(job.get("status") or ""))
    if not step and str(job.get("status") or "").startswith("submitted"):
        step = "review"
    if not step:
        return None
    try:
        name = re.sub(r"[^a-z0-9]", "", str(ats.for_row(job)).lower())
    except Exception:
        name = ""
    sheet = sheet_for(folder, str(job.get("url") or "")) or {}
    fields = [f for f in sheet.get("fields") or [] if isinstance(f, dict)]
    blank = 0
    try:
        dbg = json.loads((Path(folder) / "debug_fields.json").read_text(encoding="utf-8"))
        b = dbg.get("blank_required") if isinstance(dbg, dict) else None
        blank = len(b) if isinstance(b, list) else 0
    except (OSError, ValueError):
        pass
    return {"ats": name if name in KNOWN else "unknown", "step": step, "filled": _num(len(fields)), "kept": 0,
            "blank": _num(blank), "attention": _num(sum(1 for f in fields if f.get("confidence") == "low"))}


def _load_outbox(root):
    try:
        data = json.loads((Path(root) / OUTBOX).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [r for r in data if isinstance(r, dict) and set(r) == set(ROW_KEYS)] if isinstance(data, list) else []


def _post(url, key, body):
    import urllib.request
    req = urllib.request.Request(url + "/rest/v1/rpc/report_fill_stats", data=json.dumps(body).encode("utf-8"), method="POST",
                                 headers={"apikey": key, "Authorization": "Bearer " + key, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        out = json.loads(r.read().decode("utf-8") or "null")
    return isinstance(out, dict) and out.get("ok") is True


def flush(root):
    """Send the outbox in batches of 20. Sent rows are removed; a failure keeps the rest for next time."""
    conf = cloud()
    if not conf:
        return 0
    sent = 0
    with LOCK:
        rows = _load_outbox(root)
        while rows:
            batch = rows[:BATCH]
            try:
                ok = _post(conf[0], conf[1], {"p_install": install_id(root), "p_client": "mac", "p_version": version(),
                                              "p_rows": batch})
            except Exception:
                ok = False
            if not ok:
                break
            rows = rows[len(batch):]
            sent += len(batch)
        if sent:
            _atomic(Path(root) / OUTBOX, json.dumps(rows))
    return sent


def on_job_end(folder, job):
    if not prefs.load(folder).get("fill_stats") or not cloud():
        return
    row = row_for(folder, job)
    if not row:
        return
    root = data_root(folder)
    with LOCK:
        rows = (_load_outbox(root) + [row])[-MAX_OUTBOX:]
        _atomic(Path(root) / OUTBOX, json.dumps(rows))
    flush(root)
