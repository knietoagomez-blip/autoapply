"""T50: add the `ats` column (job system) to existing trackers.

  python ats_backfill.py                       # dry run, every profile: counts only, writes nothing
  python ats_backfill.py --profile NAME        # dry run, one person
  python ats_backfill.py --profile NAME --apply

--apply copies the tracker to tracker.before-ats-<time>.csv first, and changes only the `ats` column.
A value already there is kept, except blank or Unknown, which are worked out again. Refused while that
person has an apply run going. Uses the shared data directory without selecting one active profile.
"""
import argparse
import os
import shutil
from collections import Counter
from datetime import datetime
from pathlib import Path

import ats
import csvstore

ROOT = Path(__file__).resolve().parent


def data_root():
    """The same data-root rule as paths.DATA_ROOT, without selecting a profile."""
    return Path(os.environ.get("HANDSOFF_DATA_DIR", ROOT)).expanduser().resolve()


def people(root, name=None):
    """[(label, folder)] that have a tracker. No profiles/ folder = the old one-person layout."""
    profiles = root / "profiles"
    if not profiles.is_dir():
        found = [("(root folder)", root)]
    else:
        found = [(p.name, p) for p in sorted(profiles.iterdir()) if p.is_dir()]
    if name and name != "all":
        found = [(label, d) for label, d in found if label == name]
        if not found:
            raise SystemExit(f"No profile '{name}'.")
    return [(label, d) for label, d in found if (d / "tracker.csv").exists()]


def running(folder):
    try:
        pid = int((folder / ".run.lock").read_text().split()[0])
    except (OSError, ValueError, IndexError):
        return False
    return csvstore._running(pid)


def plan(rows):
    """[(row, new value, where it came from)] for every row."""
    out = []
    for r in rows:
        old = (r.get("ats") or "").strip()
        if old and old != "Unknown":
            out.append((r, old, "already filled in"))
        else:
            out.append((r, *ats.explain(r)))
    return out


def report(label, planned, had_column):
    changed = sum(1 for r, new, _ in planned if (r.get("ats") or "") != new)
    print(f"\n== {label}: {len(planned)} jobs, {changed} would change"
          + ("" if had_column else " (the tracker has no ats column yet)"))
    counts = Counter(new for _, new, _ in planned)
    waiting = Counter(new for r, new, _ in planned if r.get("status") in ("new", "review"))  # not applied to yet
    print(f"  {'Job system':<22}{'Jobs':>6}{'Waiting':>9}  Support")
    for name, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])):
        print(f"  {name:<22}{n:>6}{waiting[name]:>9}  {ats.support(name)}")
    print("  Where the values come from: "
          + ", ".join(f"{why} {n}" for why, n in Counter(why for _, _, why in planned).most_common()))


def backfill(folder, label, apply=False, now=None):
    """Report one tracker, and write it when apply. Returns the backup's path when it wrote."""
    tracker = folder / "tracker.csv"
    rows = csvstore.load_rows(tracker)
    had = ats.tracked(rows)
    planned = plan(rows)
    report(label, planned, had)
    if not apply:
        return None
    if running(folder):
        print("  NOT written: an apply run is going for this person. Try again after it ends.")
        return None
    if not any((r.get("ats") or "") != new or "ats" not in r for r, new, _ in planned):
        print("  nothing to change")
        return None
    backup = folder / f"tracker.before-ats-{(now or datetime.now()).strftime('%Y%m%d-%H%M%S')}.csv"
    shutil.copy2(tracker, backup)
    for r, new, _ in planned:
        r["ats"] = new
    csvstore.save_rows(rows, tracker)
    print(f"  written. The tracker as it was: {backup}")
    return backup


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--profile", help="one person in profiles/ (default: all)")
    ap.add_argument("--apply", action="store_true", help="write the column (default: dry run)")
    a = ap.parse_args(argv)
    found = people(data_root(), a.profile)
    if not found:
        raise SystemExit("No tracker.csv found.")
    for label, folder in found:
        backfill(folder, label, a.apply)
    if not a.apply:
        print("\nDry run: nothing was written. Add --apply to write the column.")


if __name__ == "__main__":
    try:
        main()
    except csvstore.TrackerError as e:
        raise SystemExit(f"Tracker problem: {e}")
