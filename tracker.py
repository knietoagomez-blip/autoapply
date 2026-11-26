import csv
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
    with _file(f).open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=COLS)
        w.writeheader()
        w.writerows(rows)
