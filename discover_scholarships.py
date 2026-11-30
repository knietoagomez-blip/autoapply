"""Find scholarships on scholarshipamerica.org and review them. Tracking only. Nothing is scheduled: run it
when you want; it fetches only what is due.

  python discover_scholarships.py --profile NAME run --dry-run  # read the sitemaps, say what is due
  python discover_scholarships.py --profile NAME run            # fetch what is due, add finds to your review queue
        [--cap 200] [--only N] [--include-closed]
  python discover_scholarships.py --profile NAME queue          # what is waiting for you
  python discover_scholarships.py --profile NAME show ID
  python discover_scholarships.py --profile NAME accept ID [--year 2027] [--org "Sponsor name"]
  python discover_scholarships.py --profile NAME reject ID      # not for me (asks again if it reopens)
  python discover_scholarships.py --profile NAME ignore ID      # never show it again
  python discover_scholarships.py --profile NAME failures [--days 7]
  python discover_scholarships.py parse SAVED.html ...          # offline: what would be read from a saved page

Only open and opening-soon scholarships are queued (--include-closed queues all). Nothing reaches your
scholarship list until you accept it. A dry run still counts its 3 requests against the daily cap.
Exit code: 0 fine, 1 the run stopped early or something failed, 2 bad arguments.
"""
import argparse
import json
import sys
from datetime import date
from pathlib import Path

import scholarship_america
import scholarship_discovery as discovery
import scholarships
from import_scholarships import ROOT, pick_profile


def _line(item):
    p = item["proposal"]
    what = "new" if item["kind"] == "new" else "page changed: " + ", ".join(item["changed"])
    amount = " to ".join(dict.fromkeys(v for v in (p["award_min"], p["award_max"]) if v)) or "amount not listed"
    return (f"{item['id']:>4}  {p['name']}\n      {what} | {p['status']} | deadline {p['deadline']} | {amount}"
            + (f"\n      note: {item['note']}" if item["note"] else "") + f"\n      {item['url']}")


def main(argv=None, fetcher=None):
    ap = argparse.ArgumentParser(description="Scholarship discovery and review (tracking only).")
    ap.add_argument("--profile")
    ap.add_argument("--db", help=argparse.SUPPRESS)  # tests
    sub = ap.add_subparsers(dest="command", required=True)
    r = sub.add_parser("run")
    r.add_argument("--dry-run", action="store_true")
    r.add_argument("--cap", type=int, default=discovery.DAILY_CAP, help="most requests per day")
    r.add_argument("--only", type=int, help="fetch at most N pages this run")
    r.add_argument("--include-closed", action="store_true")
    sub.add_parser("queue")
    for name in ("show", "accept", "reject", "ignore"):
        s = sub.add_parser(name)
        s.add_argument("id", type=int)
        if name == "accept":
            s.add_argument("--year", type=int)
            s.add_argument("--org")
    sub.add_parser("failures").add_argument("--days", type=int, default=7)
    sub.add_parser("parse").add_argument("files", nargs="+")
    a = ap.parse_args(argv)

    if a.command == "parse":
        bad = 0
        for f in a.files:
            try:
                html = Path(f).read_text(encoding="utf-8", errors="replace")
                fields, warnings = scholarship_america.parse_page(
                    html, f"https://{scholarship_america.HOST}/scholarship/{Path(f).stem.lower()}/", date.today())
                print(json.dumps({"file": f, "fields": fields, "warnings": warnings}, indent=2, ensure_ascii=False))
            except (OSError, scholarship_america.Layout) as e:
                print(f"{f}: {e}")
                bad = 1
        return bad

    name = pick_profile(a.profile)
    db = Path(a.db) if a.db else scholarships.db_path(ROOT)
    try:
        if a.command == "run":
            if a.only is not None and a.only < 0:
                raise ValueError("--only can't be negative")
            out = discovery.crawl(db, fetcher=fetcher, cap=a.cap, dry_run=a.dry_run, only=a.only)
            if a.dry_run:
                print(f"DRY RUN: no scholarship page fetched, nothing queued. {out['requests']} requests used.")
            else:
                waiting = discovery.sync_queue(db, name, include_closed=a.include_closed)
                print(f"{out['fetched']} pages read ({out['new']} first time, {out['changed']} changed), "
                      f"{out['failures']} logged problems, {out['requests']} requests. "
                      f"{waiting} waiting for your review: python discover_scholarships.py --profile {name} queue")
            if out["stopped"]:
                print(f"Stopped: {out['stopped']}")
            return 1 if out["stopped"] else 0
        if a.command == "queue":
            items = discovery.queue_items(db, name)
            print("\n".join(_line(i) for i in items) or "Nothing waiting for review.")
        elif a.command == "show":
            item = discovery.get_item(db, name, a.id)
            print(_line(item))
            for k, v in item["proposal"].items():
                print(f"\n{k}: {v}")
        elif a.command == "accept":
            got = discovery.accept(db, name, a.id, year=a.year, organization=a.org)
            print(f"On your scholarship list for {got['year']}.")
        elif a.command in ("reject", "ignore"):
            discovery.decide(db, name, a.id, a.command)
            print("Done.")
        else:
            rows = discovery.failures(db, a.days)
            print("\n".join(f"{x['at']} {x['stage']}: {x['url']} {x['result']}" for x in rows) or "No problems logged.")
    except discovery.Halt as e:
        print(f"Stopped: {e}")
        return 1
    except (ValueError, KeyError) as e:
        print(e.args[0] if e.args else e)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
