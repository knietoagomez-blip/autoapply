"""The person's own preferences that aren't form answers: for now the roles they want most (IB, S&T...).

profiles/<name>/prefs.json (git-ignored). GET /api/prefs -> {roles, asked}; POST /api/prefs {roles} saves them.
"asked" is true once the person has answered (even with none), so the first-visit question shows only once.
Read by the Overview's "A few good fits" card. Allowed during a run: apply.py never reads it.
"""
import json
import os
import tempfile
import threading
from pathlib import Path

from job_labels import ROLES

NAME = "prefs.json"
LOCK = threading.Lock()


def load(folder):
    try:
        data = json.loads((Path(folder) / NAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"roles": [], "asked": False}
    roles = data.get("roles") if isinstance(data, dict) else None
    roles = [r for r in roles if r in ROLES] if isinstance(roles, list) else []
    return {"roles": roles, "asked": bool(isinstance(data, dict) and data.get("asked"))}


def save(folder, roles):
    if not isinstance(roles, list) or not all(isinstance(r, str) for r in roles):
        raise ValueError("Pick roles from the list.")
    bad = [r for r in roles if r not in ROLES]
    if bad:
        raise ValueError(f"Unknown role: {bad[0]}.")
    out = {"roles": [r for r in ROLES if r in roles], "asked": True}
    folder = Path(folder)
    with LOCK:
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
    return save(web.folder(name), args.get("roles"))
