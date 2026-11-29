"""Re-check rows already in a tracker against the eligibility rules. DRY RUN ONLY: there is no way to
mark anything from here, and the tracker is only read.

  python eligibility_recheck.py --profile NAME [--text-dir FOLDER] [--report NEW.csv]

find_jobs.py checks a job once, when it is new, and doesn't keep the description. So most old rows can
only be checked by their title. To check a posting's text, save it in --text-dir as a .txt file whose
first line is the job's link and the rest is the posting. Nothing is fetched from the internet.
Waiting rows (new, review) are checked. A row without text that the title doesn't rule out is counted
as "no description": that means unchecked, not fine.
"""
import argparse
import csv
import os
import sys
from pathlib import Path

import yaml

import eligibility
import program_guard

ROOT = Path(os.environ.get("HANDSOFF_DATA_DIR", Path(__file__).resolve().parent)).expanduser().resolve()
WAITING = ("new", "review")
REPORT_COLUMNS = ["row", "firm", "title", "url", "status", "result", "checked", "reason"]


def folder(name, root=None):
    root = Path(root or ROOT)
    return root / "profiles" / name if name else root


def settings_for(person, root=None):
    """search: eligibility: from the person's firms.yaml, else the shared one. None = not set."""
    for f in (person / "firms.yaml", Path(root or ROOT) / "firms.yaml"):
        if f.exists():
            data = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
            return (data.get("search") or {}).get("eligibility")
    return None


def texts(directory):
    """{cleaned link: posting text} from the .txt files in directory."""
    out = {}
    for f in sorted(Path(directory).glob("*.txt")) if directory else []:
        link, _, body = f.read_text(encoding="utf-8-sig", errors="replace").partition("\n")
        if link.strip().startswith("http") and body.strip():
            out[program_guard.clean(link.strip())] = body
    return out


def recheck(rows, settings, found_texts=None):
    """One result per waiting row. result: ineligible, review, eligible, or "no description"."""
    out = []
    for n, row in enumerate(rows, start=2):  # the header is row 1
        if (row.get("status") or "").strip() not in WAITING:
            continue
        desc = (found_texts or {}).get(program_guard.clean(row.get("url", "")), "")
        got = eligibility.assess(row.get("title", ""), desc, settings)
        result, reason = got["eligibility"], got["eligibility_reason"]
        if not desc and result != "ineligible":
            result, reason = "no description", ""
        out.append({"row": n, "firm": row.get("firm", ""), "title": row.get("title", ""), "url": row.get("url", ""),
                    "status": row.get("status", ""), "result": result,
                    "checked": "title and pasted text" if desc else "title only", "reason": reason})
    return out


def summary(results):
    count = {k: sum(r["result"] == k for r in results) for k in ("ineligible", "review", "eligible", "no description")}
    lines = [f"DRY RUN, nothing changed. {len(results)} waiting rows checked: "
             f"{count['ineligible']} would be ineligible, {count['review']} review, {count['eligible']} eligible, "
             f"{count['no description']} no description (only the title was checked)."]
    for r in results:
        if r["result"] == "ineligible":
            lines.append(f"  row {r['row']} [{r['status']}] {r['firm']} / {r['title']} ({r['checked']}): {r['reason']}")
    return "\n".join(lines)


def write_report(dest, results):
    """A NEW file; never overwrites. Cells that a spreadsheet would run as a formula are escaped."""
    with open(dest, "x", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=REPORT_COLUMNS)
        w.writeheader()
        for r in results:
            w.writerow({k: ("'" + str(r[k]) if str(r[k])[:1] in ("=", "+", "-", "@", "\t", "\r") else r[k])
                        for k in REPORT_COLUMNS})


def main(argv=None):
    ap = argparse.ArgumentParser(description="Re-check waiting tracker rows for eligibility. Dry run only.")
    ap.add_argument("--profile", default=os.environ.get("AUTOAPPLY_PROFILE", ""))
    ap.add_argument("--text-dir", help="folder of .txt files: first line the job link, then the posting text")
    ap.add_argument("--report", help="also write the results to this NEW .csv file")
    a = ap.parse_args(argv)
    person = folder(a.profile)
    tracker = person / "tracker.csv"
    if not tracker.is_file():
        print(f"No tracker at {tracker}. Say whose: --profile NAME")
        return 2
    settings = settings_for(person)
    if not settings or "graduation" not in settings:
        print("firms.yaml has no search: eligibility: graduation: setting, so there is nothing to check against.")
        return 2
    if a.text_dir and not Path(a.text_dir).is_dir():
        print(f"No such folder: {a.text_dir}")
        return 2
    if a.report and Path(a.report).exists():
        print(f"{a.report} already exists; pick a new name.")
        return 2
    with open(tracker, newline="", encoding="utf-8-sig") as fh:
        rows = list(csv.DictReader(fh))
    results = recheck(rows, settings, texts(a.text_dir))
    print(summary(results))
    if a.report:
        write_report(a.report, results)
        print(f"Report: {a.report}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
