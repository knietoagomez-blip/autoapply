"""Tracker cleanup, dry run first. Changes nothing unless you add --apply.

  python tracker_review.py [--profile NAME] [--confirmed applied.csv] [--apply]

What it proposes (written to tracker_review.csv in the person's folder, and printed):
  1. Confirmed applications (from --confirmed, e.g. a list made from confirmation emails):
     a sure match turns the row into submitted (or skipped if the outcome says rejected),
     with a note like "confirmed by Gmail 2026-10-24". A possible match is only listed.
     Confirmed applications with no row in the tracker are listed as "already applied, not in tracker".
  2. Duplicates inside the tracker: same job (cleaned URL or requisition ID) is a sure duplicate;
     same employer + title is only listed for a person to check. Rows are never merged or deleted.
     Also only listed: the same posting under another company's name (a job board such as BioSpace, or
     a specific title in the same place), and job-board rows with no employer row to go with them.
  3. With require_approval on: 'new' rows that were never approved move to 'review'.
  4. Unknown statuses are listed.

--apply makes a timestamped backup (tracker.csv.bak-YYYYmmdd-HHMMSS) and applies ONLY the sure changes.
--confirmed CSV columns (header row needed): firm, title, and any of date, outcome, location, url, req_id.
  outcome: submitted / applied / interview / assessment / under review  -> submitted
           rejected / declined / closed                                  -> skipped (applied, then rejected)
Nothing here submits, opens a browser or reads email.
"""
import argparse
import csv
import re
import shutil
import sys
from datetime import datetime

import paths
import approval
import csvstore
import dedupe
import importer

KNOWN = csvstore.STATUSES
CLOSED = re.compile(r"closed|withdrawn", re.I)  # the job went away: skipped, but no outcome
REPORT_COLS = ["line", "firm", "title", "location", "url", "status", "proposed", "note", "why", "sure", "outcome"]


def words(text):
    return set(dedupe._plain(text).split()) - {"the", "a", "an", "and", "of", "for", "in", "summer", "2027",
                                               "2028", "intern", "internship", "analyst", "program"}


def load_confirmed(f):
    with open(f, newline="", encoding="utf-8-sig") as fh:
        rows = [{(k or "").strip().lower(): (v or "").strip() for k, v in r.items()} for r in csv.DictReader(fh)]
    bad = [i + 2 for i, r in enumerate(rows) if not r.get("firm") or not (r.get("title") or r.get("url"))]
    if bad:
        raise SystemExit(f"{f}: lines {bad} need at least firm and title (or url).")
    return rows


def match_confirmed(c, rows):
    """('sure' | 'possible', [row indexes]) for one confirmed application."""
    if c.get("url"):
        hits = [i for i, r in enumerate(rows) if dedupe.same_job_rows([r], c["url"])]
        if hits:
            return "sure", hits
    firm = dedupe.employer(c["firm"])
    same_firm = [i for i, r in enumerate(rows) if dedupe.employer(r.get("firm")) == firm]
    if c.get("req_id"):
        hits = [i for i in same_firm if c["req_id"].upper() in (rows[i].get("url") or "").upper()
                or c["req_id"].upper() == (rows[i].get("req_id") or "").upper()]
        if hits:
            return "sure", hits
    title = dedupe._plain(c.get("title"))
    exact = [i for i in same_firm if dedupe._plain(rows[i].get("title")) == title]
    if exact and c.get("location"):
        here = [i for i in exact if dedupe._legacy_place(rows[i].get("location")) == dedupe._legacy_place(c["location"])]
        if here:
            return "sure", here
    if len(exact) == 1:
        return "sure", exact
    if exact:  # several locations of one title and no location given: a person picks
        return "possible", exact
    want = words(c.get("title"))
    close = [i for i in same_firm if want and len(want & words(rows[i].get("title"))) / len(want) >= 0.6]
    return ("possible", close) if close else (None, [])


def flag_reposts(rows, add):
    """Listed for a person only (sure = no), so --apply never touches them."""
    line = {id(r): i + 2 for i, r in enumerate(rows)}
    named = lambda r: f"line {line[id(r)]}, {r.get('firm', '')} ({r.get('status', '')})"
    for i, r in enumerate(rows):
        others = dedupe.repost(r, rows)
        employers = [x for x in others if not dedupe.is_board(x.get("firm"))]
        if dedupe.is_board(r.get("firm")):
            if employers:
                add(i, "", f"job board: likely a repost of {named(employers[0])}: apply to only one", sure=False)
            else:
                add(i, "", "job-board listing: find the employer's own posting", sure=False)
        else:  # each pair of real companies once, on the later row. A board's pair is on the board's row.
            for x in employers:
                if line[id(x)] < i + 2:
                    add(i, "", f"possible repost: same title and place as {named(x)}", sure=False)


def review(rows, confirmed, gated):
    """List of proposals: dicts with line, proposed status, note, why, sure."""
    out = []

    def add(i, proposed, why, note="", sure=True, outcome=""):
        r = rows[i]
        out.append({"line": i + 2, "firm": r.get("firm", ""), "title": r.get("title", ""),
                    "location": r.get("location", ""), "url": r.get("url", ""), "status": r.get("status", ""),
                    "proposed": proposed, "note": note, "why": why, "sure": "yes" if sure else "no", "outcome": outcome,
                    "outcome_was": r.get("outcome", "")})

    for c in confirmed:
        kind, hits = match_confirmed(c, rows)
        date = c.get("date") or "unknown date"
        real = importer.status_rejected(c.get("outcome", ""))
        rejected = real or bool(CLOSED.search(c.get("outcome", "")))
        label = f"{c['firm']} | {c.get('title') or c.get('url')}"
        if not kind:
            out.append({"line": "", "firm": c["firm"], "title": c.get("title", ""), "location": c.get("location", ""),
                        "url": c.get("url", ""), "status": "", "proposed": "", "note": "",
                        "why": "already applied, not in tracker", "sure": "yes", "outcome": ""})
            continue
        for i in hits:
            if kind == "sure":
                current = rows[i].get("status")
                if rejected and current in approval.SENT:
                    status = current  # sent stays sent; only the outcome is recorded
                else:
                    status = "skipped" if rejected else "submitted"
                note = (f"applied {date}, {c.get('outcome')} (confirmed by Gmail)" if rejected
                        else f"confirmed by Gmail {date}")
                want_outcome = "rejected" if real else ""
                if current == status and not (want_outcome and rows[i].get("outcome") != "rejected"):
                    continue
                add(i, status, f"confirmed application: {label}", note, outcome=want_outcome)
            else:
                add(i, "", f"maybe the confirmed application {label}", sure=False)

    for i, r in enumerate(rows):
        earlier = rows[:i]
        kind, other = dedupe.match(r, earlier)
        if kind == "same":
            j = next(k for k, x in enumerate(earlier) if x is other)
            add(i, "", f"same job as line {j + 2} ({other.get('status')})", sure=False)
        elif kind == "possible":
            j = next(k for k, x in enumerate(earlier) if x is other)
            add(i, "", f"same employer and title as line {j + 2} ({other.get('status')}); different location "
                       "or no requisition ID: check if it is one posting", sure=False)

    flag_reposts(rows, add)

    if gated:
        changed = {p["line"] for p in out if p["sure"] == "yes" and p["proposed"]}
        for i, r in enumerate(rows):
            if r.get("status") == "new" and not (r.get("approved_at") or "").strip() and i + 2 not in changed:
                add(i, "review", "new but never approved (require_approval is on)")

    for i, r in enumerate(rows):
        if r.get("status") not in KNOWN:
            add(i, "", f"unknown status '{r.get('status')}'", sure=False)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--profile")
    ap.add_argument("--confirmed", help="CSV of applications already sent (firm,title,date,outcome,...)")
    ap.add_argument("--apply", action="store_true", help="make a backup, then apply the sure changes")
    a = ap.parse_args(argv)
    person = paths.ACTIVE
    if person.run_holder():
        raise SystemExit(f"An apply run is going for {person.label()}. Run this after it ends.")
    rows = csvstore.load_rows(person.tracker)
    profile = person.load_profile() if person.profile.exists() else {}
    try:
        gated = approval.required(profile)
    except ValueError as e:
        raise SystemExit(str(e))
    confirmed = load_confirmed(a.confirmed) if a.confirmed else []
    props = review(rows, confirmed, gated)

    report = person.dir / "tracker_review.csv"
    with report.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=REPORT_COLS, extrasaction="ignore")
        w.writeheader()
        w.writerows(props)
    sure = [p for p in props if p["sure"] == "yes" and p["proposed"]]
    print(f"Tracker: {person.tracker} ({len(rows)} rows)")
    for title, group in (("Will change (sure)", sure),
                         ("Check by hand (nothing changes)", [p for p in props if p["sure"] == "no"]),
                         ("Already applied, not in tracker", [p for p in props if not p["line"]])):
        print(f"\n{title}: {len(group)}")
        for p in group:
            arrow = f"{p['status']} -> {p['proposed']}  " if p["proposed"] else ""
            print(f"  line {p['line'] or '-'}: {p['firm']} | {p['title']} | {p['location']}  {arrow}{p['why']}"
                  + (f"  [note: {p['note']}]" if p["note"] else ""))
    print(f"\nFull list: {report}")
    if not a.apply:
        print("Dry run: the tracker was not changed. Add --apply to make a backup and apply the sure changes.")
        return
    if not sure:
        print("Nothing to apply.")
        return
    backup = person.tracker.with_name(f"tracker.csv.bak-{datetime.now():%Y%m%d-%H%M%S}")
    shutil.copy2(person.tracker, backup)
    # Reload at save time: only this run's changes (by url) go onto what is on disk now, so a web edit
    # (my_notes, favorite, interviewing, outcome...) saved since the first read is kept.
    rows = csvstore.load_rows(person.tracker)
    done = 0
    for p in sure:
        i = p["line"] - 2
        if 0 <= i < len(rows) and rows[i].get("url", "") == p["url"]:
            r = rows[i]
        else:
            r = next((x for x in rows if p["url"] and x.get("url", "") == p["url"]), None)
        if r is None:
            continue
        done += 1
        clash = False
        # a field is written only when the proposal changes it from what was loaded, and only when the
        # disk value is still what was loaded (a web edit or a run since then wins)
        if p["proposed"] and p["proposed"] != p["status"]:
            if (r.get("status", "") or "") != (p["status"] or ""):
                print(f"  line {p['line']}: status changed on disk since the review ({r.get('status')}); left as is")
                clash = True
            else:
                r["status"] = p["proposed"]
                if "approved_at" in r and p["proposed"] in ("review", "submitted", "skipped"):
                    r["approved_at"] = ""
        if p.get("outcome") and p["outcome"] != p.get("outcome_was", ""):
            if (r.get("outcome", "") or "") != (p.get("outcome_was", "") or ""):
                print(f"  line {p['line']}: outcome changed on disk since the review ({r.get('outcome')}); left as is")
                clash = True
            else:
                r["outcome"] = p["outcome"]  # person-owned column: saved with user_cols=True below
        if p["note"] and not clash and p["note"] not in (r.get("notes") or ""):  # no note when the row moved on
            r["notes"] = (r.get("notes", "") + " | " + p["note"]).strip(" |")
    csvstore.save_rows(rows, person.tracker, user_cols=True)
    print(f"Applied {done} change(s). Backup: {backup}")


if __name__ == "__main__":
    try:
        main()
    except csvstore.TrackerError as e:
        print(f"Tracker problem: {e}")
        sys.exit(1)
