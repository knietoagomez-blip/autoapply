"""Import or export one profile's scholarships. Tracking only.

  python import_scholarships.py --profile NAME FILE.csv --dry-run   # check and count, save nothing
  python import_scholarships.py --profile NAME FILE.csv
  python import_scholarships.py --profile NAME --export OUT.csv [--with-mine]

The CSV header must be exactly (one line per scholarship per year):
  organization, name, cycle_year, url, source_url, award_min, award_max, award_type, renewable, need_based,
  recommendations, eligibility, notes, deadline, status, priority, last_verified
An old 13-column scholarship sheet is converted first with convert_scholarships_v5.py.

Rows go to their own tables in data/programs.db (git-ignored), never to tracker.csv, and are never auto-applied to.
Exit code: 0 all rows fine, 1 some rows rejected, 2 the whole file was rejected (wrong columns) or bad arguments.
"""
import argparse
import os
import sys
from pathlib import Path

import scholarships
# Same data folder as paths.DATA_ROOT, without importing paths.py: it picks a person at import and exits
# on an unknown one, before pick_profile can answer (exit 2, old root layout as '_root').
ROOT = Path(os.environ.get("HANDSOFF_DATA_DIR", Path(__file__).resolve().parent)).expanduser().resolve()
ROOT_NAME = "_root"  # same name web.py uses for the old layout (files in the repo root)


def pick_profile(given):
    name = given or os.environ.get("AUTOAPPLY_PROFILE", "").strip()
    folders = sorted(p.name for p in (ROOT / "profiles").iterdir() if p.is_dir()) if (ROOT / "profiles").is_dir() else []
    if not folders and ((ROOT / "profile.yaml").exists() or (ROOT / "tracker.csv").exists()):
        if name in ("", ROOT_NAME):
            return ROOT_NAME
    if not name:
        if len(folders) == 1:
            return folders[0]
        print("Say whose scholarships these are: --profile NAME" + (f" (one of: {', '.join(folders)})" if folders else ""))
        sys.exit(2)
    if name not in folders:
        print(f"No profile folder profiles/{name}/. Make one with: python new_profile.py {name}")
        sys.exit(2)
    return name


def main(argv=None):
    ap = argparse.ArgumentParser(description="Import or export one profile's scholarships (tracking only).")
    ap.add_argument("file", nargs="?", help="CSV to import")
    ap.add_argument("--profile")
    ap.add_argument("--dry-run", action="store_true", help="check and count, save nothing")
    ap.add_argument("--export", metavar="OUT.csv", help="write a new CSV instead of importing")
    ap.add_argument("--with-mine", action="store_true", help="export: add your status, notes and dates, and flagged rows")
    ap.add_argument("--db", help=argparse.SUPPRESS)  # tests
    a = ap.parse_args(argv)
    if bool(a.file) == bool(a.export):
        print("Give a CSV to import, or --export OUT.csv (one of the two).")
        return 2
    if a.export and a.dry_run or a.with_mine and not a.export:
        print("--dry-run is for importing, --with-mine is for --export.")
        return 2
    if a.file and not Path(a.file).is_file():
        print(f"No such file: {a.file}")
        return 2
    name = pick_profile(a.profile)
    db = a.db or scholarships.db_path(ROOT)
    if a.export:
        try:
            n = scholarships.export_file(db, name, a.export, with_mine=a.with_mine)
        except FileExistsError:
            print(f"{a.export} already exists. Nothing written, pick a new file name.")
            return 2
        print(f"{n} rows written to {a.export}")
        return 0
    try:
        out = scholarships.import_file(db, name, Path(a.file), dry_run=a.dry_run)
    except scholarships.HeaderError as e:
        print(f"Whole file rejected, nothing written: the header must be exactly these {len(scholarships.COLUMNS)} columns, in order.")
        print("  expected: " + ", ".join(scholarships.COLUMNS))
        print("  found:    " + ", ".join(e.found))
        return 2
    print(scholarships.summary_text(out))
    return 1 if out["rejected"] else 0


if __name__ == "__main__":
    sys.exit(main())
