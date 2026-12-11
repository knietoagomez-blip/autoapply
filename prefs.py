"""The person's own preferences that aren't form answers: the roles they want most (IB, S&T...) and, since the Dec 2026 update,
a few settings other features read.

profiles/<name>/prefs.json (git-ignored, 0600). GET /api/prefs -> {roles, asked, class_year, needs_sponsorship, fill_stats,
inbox_auto, opens_all, terms_ack}; POST /api/prefs saves only the keys it carries (a body with just {roles} behaves as before).
"asked" is true once the person has answered the roles question (even with none), so the first-visit question shows only once.
Read by the Overview's "A few good fits" card. Allowed during a run: apply.py never reads it.
  class_year: "" | freshman | sophomore | junior | senior | graduate
  needs_sponsorship: true | false | null (not answered)
  fill_stats, opens_all: false by default; inbox_auto: true by default (bools)
  terms_ack: ISO date the person accepted the share terms, or ""
"""
import json
import os
import re
import tempfile
import threading
from datetime import date
from pathlib import Path

from job_labels import ROLES

NAME = "prefs.json"
LOCK = threading.Lock()
CLASS_YEARS = ("", "freshman", "sophomore", "junior", "senior", "graduate")
DEFAULTS = {"roles": [], "asked": False, "class_year": "", "needs_sponsorship": None, "fill_stats": False,
            "inbox_auto": True, "opens_all": False, "terms_ack": ""}
BOOLS = ("fill_stats", "inbox_auto", "opens_all")


def _day_ok(s):
    if not isinstance(s, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
        return False
    try:
        return date.fromisoformat(s).isoformat() == s
    except ValueError:
        return False


def _raw(folder):
    try:
        data = json.loads((Path(folder) / NAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def load(folder):
    data = _raw(folder)
    out = dict(DEFAULTS)
    roles = data.get("roles")
    out["roles"] = [r for r in roles if r in ROLES] if isinstance(roles, list) else []
    out["asked"] = bool(data.get("asked"))
    if data.get("class_year") in CLASS_YEARS:
        out["class_year"] = data["class_year"]
    if data.get("needs_sponsorship") in (True, False):
        out["needs_sponsorship"] = data["needs_sponsorship"]
    for k in BOOLS:
        if isinstance(data.get(k), bool):
            out[k] = data[k]
    if _day_ok(data.get("terms_ack")) or data.get("terms_ack") == "":
        out["terms_ack"] = data.get("terms_ack") or ""
    return out


def save(folder, updates):
    """Merge the keys in updates into the saved file. Unknown keys are refused, bad values too."""
    if isinstance(updates, list):  # old call style: save(folder, roles)
        updates = {"roles": updates}
    if not isinstance(updates, dict):
        raise ValueError("Nothing to save.")
    clean = {}
    for k, v in updates.items():
        if k == "roles":
            if not isinstance(v, list) or not all(isinstance(r, str) for r in v):
                raise ValueError("Pick roles from the list.")
            bad = [r for r in v if r not in ROLES]
            if bad:
                raise ValueError(f"Unknown role: {bad[0]}.")
            clean["roles"] = [r for r in ROLES if r in v]
            clean["asked"] = True
        elif k == "class_year":
            if v not in CLASS_YEARS:
                raise ValueError("Pick your class year from the list.")
            clean[k] = v
        elif k == "needs_sponsorship":
            if v not in (True, False, None):
                raise ValueError("Sponsorship must be yes, no or not answered.")
            clean[k] = v
        elif k in BOOLS:
            if not isinstance(v, bool):
                raise ValueError(f"{k} must be true or false.")
            clean[k] = v
        elif k == "terms_ack":
            if v != "" and not _day_ok(v):
                raise ValueError("Enter the date as YYYY-MM-DD.")
            clean[k] = v
        elif k == "asked":
            continue  # only saving roles sets it
        else:
            raise ValueError(f"Unknown setting: {k}.")
    folder = Path(folder)
    with LOCK:
        out = load(folder)
        out.update(clean)
        fd, tmp = tempfile.mkstemp(prefix=".prefs.", dir=folder)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(out, fh, indent=1)
            os.chmod(tmp, 0o600)
            os.replace(tmp, folder / NAME)
        finally:
            Path(tmp).unlink(missing_ok=True)
    return out


def handle_get(web, name, args):
    return load(web.folder(name))


def handle_post(web, name, args):
    body = {k: v for k, v in (args or {}).items() if k != "person"}
    return save(web.folder(name), body)
