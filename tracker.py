import csv
import os
from pathlib import Path

import paths

COLS = ["firm", "desk", "title", "location", "posted", "url", "status", "notes", "found"]


def _file(f):
    return Path(f) if f else paths.ACTIVE.tracker


def load_rows(f=None):
    f = _file(f)
    if not f.exists():
        return []
    with f.open(newline="", encoding="utf-8") as fh:
        return [{c: r.get(c, "") or "" for c in COLS} for r in csv.DictReader(fh)]


def save_rows(rows, f=None):
    """Write to a temp file, then swap it in, so a Stop/Ctrl+C mid-write can't leave a half-empty tracker."""
    f = _file(f)
    tmp = f.with_name(f.name + ".tmp")
    with tmp.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=COLS)
        w.writeheader()
        w.writerows(rows)
    os.replace(tmp, f)
