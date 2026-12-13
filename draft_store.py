"""M4: small atomic JSON store for the person's saved drafts (drafts.json, thankyou.json). 0600, temp file + swap.
Never imports paths.py. These files are never in a support report."""
import json
import os
import tempfile
import threading
from pathlib import Path

LOCK = threading.Lock()


def read(folder, name, key):
    try:
        data = json.loads((Path(folder) / name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    items = data.get(key) if isinstance(data, dict) else None
    return [i for i in items if isinstance(i, dict)] if isinstance(items, list) else []


def write(folder, name, key, items):
    folder = Path(folder)
    fd, tmp = tempfile.mkstemp(prefix="." + name + ".", dir=folder)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump({key: items}, fh, ensure_ascii=False, indent=1)
        os.chmod(tmp, 0o600)
        os.replace(tmp, folder / name)
    finally:
        Path(tmp).unlink(missing_ok=True)
