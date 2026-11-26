import csv
from pathlib import Path

FILE = Path("tracker.csv")
COLS = ["firm", "desk", "title", "location", "posted", "url", "status", "notes", "found"]


def load_rows():
    if not FILE.exists():
        return []
    with FILE.open(newline="", encoding="utf-8") as f:
        return [{c: r.get(c, "") or "" for c in COLS} for r in csv.DictReader(f)]


def save_rows(rows):
    with FILE.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLS)
        w.writeheader()
        w.writerows(rows)
