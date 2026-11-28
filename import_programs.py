"""Import a Programs CSV (fellowships, ambassador roles, insight programs...) for one profile. Tracking only.

  python import_programs.py --profile NAME --kind program    profiles/NAME/programs/programs.csv
  python import_programs.py --profile NAME --kind internship profiles/NAME/programs/internships.csv
  python import_programs.py --profile NAME FILE --dry-run     # check and count, save nothing

--kind defaults from the file name ("internship" in it = internship, else program).
Rows go to data/programs.db (git-ignored), never to tracker.csv, and are never auto-applied to.
Exit code: 0 all rows fine, 1 some rows rejected, 2 the whole file was rejected (wrong columns) or bad arguments.
"""
import argparse
import os
import sys
from pathlib import Path

import programs
# Same data folder as paths.DATA_ROOT, without importing paths.py: it picks a person at import and exits
# on an unknown one, before pick_profile can answer (exit 2, old root layout as '_root').
ROOT = Path(os.environ.get("HANDSOFF_DATA_DIR", Path(__file__).resolve().parent)).expanduser().resolve()
ROOT_NAME = "_root"  # same name web.py uses for the old layout (files in the repo root)


def pick_profile(given):
    name = given or os.environ.get("AUTOAPPLY_PROFILE", "").strip()
    folders = sorted(p.name for p in (ROOT / "profiles").iterdir() if p.is_dir()) if (ROOT / "profiles").is_dir() else []
    if not folders and ((ROOT / "profile.yaml").exists() or (ROOT / "tracker.csv").exists()):
        if name in ("", ROOT_NAME):  # old single-person layout: the web app calls this person "_root"
            return ROOT_NAME
    if not name:
        if len(folders) == 1:
            return folders[0]
        print("Say whose programs these are: --profile NAME" + (f" (one of: {', '.join(folders)})" if folders else ""))
        sys.exit(2)
    if name not in folders:
        print(f"No profile folder profiles/{name}/. Make one with: python new_profile.py {name}")
        sys.exit(2)
    return name


def main(argv=None):
    ap = argparse.ArgumentParser(description="Import a Programs CSV for one profile (tracking only).")
    ap.add_argument("file")
    ap.add_argument("--profile")
    ap.add_argument("--kind", choices=programs.KINDS)
    ap.add_argument("--dry-run", action="store_true", help="check and count, save nothing")
    ap.add_argument("--db", help=argparse.SUPPRESS)  # tests
    a = ap.parse_args(argv)
    f = Path(a.file)
    if not f.is_file():
        print(f"No such file: {f}")
        return 2
    name = pick_profile(a.profile)
    kind = a.kind or programs.guess_kind(f.name)
    try:
        out = programs.import_file(a.db or programs.db_path(ROOT), name, kind, f, dry_run=a.dry_run)
    except programs.HeaderError as e:
        print("Whole file rejected, nothing written: the header must be exactly these 13 columns, in order.")
        print("  expected: " + ", ".join(programs.COLUMNS))
        print("  found:    " + ", ".join(e.found))
        return 2
    print(programs.summary_text(out))
    return 1 if out["rejected"] else 0


if __name__ == "__main__":
    sys.exit(main())
