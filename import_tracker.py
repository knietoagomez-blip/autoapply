"""Add the applications you already sent, from your own spreadsheet, to your tracker. Dry run first.

  python import_tracker.py SHEET.csv|SHEET.xlsx [--profile NAME] [--set "Status in sheet=ACTION" ...] [--apply]

Reads the column names (Company, Job title, Location, URL, Date applied, Status, Notes and similar) and
shows what each status will do:
  submitted     added as Submitted (applied, waiting for reply, assessment, offer ...)
  interviewing  added as Submitted with the Interviewing flag on
  skip          left out (rejected, ghosted, withdrawn ...). If that job is already in the tracker and
                not sent yet, it becomes Skipped so a run never applies to it.
A job already in the tracker is updated, not added twice. Change a status's action with
--set "Assessment=interviewing". --apply keeps a copy (tracker.before-import-DATE.csv) and saves.
The web app does the same thing: Applications > Import my sheet.
"""
import argparse
import shutil
import time
from pathlib import Path

import csvstore
import importer
import paths


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("sheet")
    ap.add_argument("--profile")
    ap.add_argument("--set", action="append", default=[], metavar="STATUS=ACTION",
                    help=f"what to do with one status value ({', '.join(importer.ACTIONS)})")
    ap.add_argument("--apply", action="store_true", help="keep a copy of the tracker, then save")
    a = ap.parse_args(argv)
    person = paths.ACTIVE
    actions = {}
    for x in a.set:
        value, _, act = x.rpartition("=")
        if act.strip() not in importer.ACTIONS:
            raise SystemExit(f"--set {x!r}: the action must be one of {', '.join(importer.ACTIONS)}.")
        actions[value.strip()] = act.strip()
    sheet = Path(a.sheet)
    try:
        header, table = importer.read_table(sheet.name, sheet.read_bytes())
        p = importer.plan(header, table, None, actions, csvstore.load_rows(person.tracker), source=sheet.name)
    except (OSError, ValueError) as e:
        raise SystemExit(str(e))
    print(f"Columns: " + ", ".join(f"{importer.FIELD_LABELS[f]} = {header[i]!r}" if i is not None
                                   else f"{importer.FIELD_LABELS[f]} = (none)" for f, i in p["columns"].items()))
    print("\nStatuses:")
    for s in p["statuses"]:
        print(f"  {s['value'] or '(blank)':30} {s['count']:4}  -> {s['action']}" + ("" if s["known"] else "   (new word, check it)"))
    print()
    for i in p["items"]:
        if i["result"] != "add":
            print(f"  line {i['line']:4} {i['result']:9} {i['firm']} | {i['title'][:60]}  {i['why']}")
    c = p["counts"]
    print(f"\n{c['add']} to add, {c['update']} to update, {c['skip']} left out, {c['duplicate']} duplicates, "
          f"{c['ignored']} ignored. {p['interviewing']} interviewing.")
    if not a.apply:
        print("Dry run. Add --apply to save.")
        return
    if person.run_holder():
        raise SystemExit(f"An apply run is going for {person.label()}. Run this after it ends.")
    if not (c["add"] or c["update"]):
        print("Nothing to save.")
        return
    if person.tracker.exists():
        backup = person.tracker.with_name(f"tracker.before-import-{time.strftime('%Y%m%d-%H%M%S')}.csv")
        shutil.copy2(person.tracker, backup)
        print(f"Copy kept: {backup}")
    csvstore.save_rows(p["rows"], person.tracker, user_cols=True)
    print(f"Saved {person.tracker}")


if __name__ == "__main__":
    main()
