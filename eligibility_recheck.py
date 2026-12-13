"""Re-check rows already in a tracker against the eligibility rules. DRY RUN ONLY: there is no way to
mark anything from here, and the tracker is only read.

  python eligibility_recheck.py --profile NAME [--text-dir FOLDER ...] [--include-ineligible] [--report NEW.csv]

find_jobs.py checks a job once, when it is new, and doesn't keep the description. So most old rows can
only be checked by their title. To check a posting's text, save it in --text-dir as a .txt file whose
first line is the job's link and the rest is the posting. Nothing is fetched from the internet.
Postings saved by find_jobs.py in <person folder>/descriptions/ are read automatically. Rows that say sent,
skipped, rejected or interviewing are never checked.
Waiting rows (new, review) are checked. A row without text that the title doesn't rule out is counted
as "no description": that means unchecked, not fine.
"""
import argparse
import csv
import os
import re
import sys
from pathlib import Path

import yaml

import eligibility
import dedupe
import protect

ROOT = Path(os.environ.get("HANDSOFF_DATA_DIR", Path(__file__).resolve().parent)).expanduser().resolve()
WAITING = ("new", "review")
REPORT_COLUMNS = ["row", "firm", "title", "url", "status", "result", "checked", "reason", "stored_eligibility",
                  "new_eligibility", "transition", "flag", "text_source"]




def _loose(key):
    """program_guard.clean, but a fragment stays (#job-1 and #job-2 are two jobs); None when unreadable."""
    import program_guard
    from urllib.parse import urlsplit
    try:
        frag = urlsplit(key).fragment
        return program_guard.clean(key) + (f"#{frag}" if frag else "")
    except ValueError:
        return None

def link_key(url):
    """The same key find_jobs.save_description writes; a malformed link gets no key (no text), never a crash."""
    from urllib.parse import urlsplit
    try:
        parts = urlsplit(url or "")
        if not parts.hostname:
            return None  # no host: not a job link
        parts.port  # raises ValueError on a malformed port
        return dedupe.canonical_url(url or "") or None
    except ValueError:
        return None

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


PROTECTED_STATUSES = ("submitted", "submitted?", "check", "skipped")
KEYWORDS = (  # (words in the reason's own lead, words its quote must contain)
    (re.compile(r"\bMBA\b", re.I), re.compile(r"\bMBA\b", re.I)),
    (re.compile(r"\bPh\.?D\b", re.I), re.compile(r"\bPh\.?\s?D\b", re.I)),
    (re.compile(r"\bmaster", re.I), re.compile(r"\bmaster", re.I)),
    (re.compile(r"\byears?\b", re.I), re.compile(r"\byears?\b", re.I)),
    (re.compile(r"\bsophomore", re.I), re.compile(r"\bsophomore", re.I)),
    (re.compile(r"graduat", re.I), re.compile(r"graduat", re.I)),
)


FLAG_A = "quote lacks its keyword"
FLAG_B = "new check disagrees"
FLAG_C = "old graduation-date verdict, no quote"
_GRAD_VERDICT = re.compile(r"graduation (?:dates?|months?)|graduat\w* dates?", re.I)


def old_graduation_verdict(reason):
    """The stored reason is the graduation-date rule and quotes nothing (the old reader had month-pair and
    range bugs, so it needs a look)."""
    reason = reason or ""
    return reason.count('"') < 2 and bool(_GRAD_VERDICT.search(reason))


def is_protected(row):
    """Rows that say sent, skipped, rejected or interviewing are never checked or proposed."""
    return ((row.get("status") or "").strip().lower() in PROTECTED_STATUSES
            or (row.get("outcome") or "").strip().lower() == "rejected"
            or (row.get("interviewing") or "").strip().lower() == "yes"
            or bool(protect.own_block(row)) or bool(protect.rejected(row)))


def quote_lacks_keyword(reason):
    """True when a stored reason quotes the posting but the quote doesn't hold the word the reason is about
    (the rule eligibility._guard applies to a fresh verdict)."""
    reason = reason or ""
    if reason.count('"') < 2:
        return False
    lead, quoted = reason[:reason.index('"')], reason[reason.index('"') + 1:reason.rindex('"')]
    return any(want.search(lead) and not have.search(quoted) for want, have in KEYWORDS)


def texts(directory, sources=None, label="text-dir"):
    """{cleaned link: posting text} from the .txt files in directory (or several). sources, when given, gets
    {cleaned link: label} for each text read."""
    out = {}
    dirs = [directory] if isinstance(directory, (str, Path)) else list(directory or [])
    for d in dirs:
        for f in sorted(Path(d).glob("*.txt")):
            try:
                link, _, body = f.read_text(encoding="utf-8-sig", errors="replace").partition("\n")
            except OSError as e:
                print(f"Skipped unreadable file {f}: {e.strerror or e}")
                continue
            if link.strip().startswith("http") and body.strip():
                key = link_key(link.strip())
                if key is None:
                    continue  # malformed link: the text can't be matched to a job
                out[key] = body
                if sources is not None:
                    sources[key] = label
    return out


def override(found, given):
    """found updated with given; a given text also replaces any earlier text for the same page under a looser key
    (?ref=, www.), so --text-dir always wins over saved descriptions."""
    mine = {_loose(k) for k in given if _loose(k) is not None}
    kept = {k: v for k, v in found.items() if _loose(k) is None or _loose(k) not in mine}
    kept.update(given)
    return kept


def recheck(rows, settings, found_texts=None, sources=None, include_ineligible=False):
    """One result per checked row: waiting rows (new, review), plus ineligible ones with include_ineligible.
    Protected rows are skipped. result / new_eligibility: ineligible, review, eligible, or "no description"."""
    out = []
    shared = {}
    for r in rows:
        k = link_key(r.get("url", ""))
        shared[k] = shared.get(k, 0) + 1
    # second chance: tracking parameters / www. / http dropped (program_guard.clean), used only when exactly one
    # saved text and exactly one tracker row share that looser key
    loose_texts, loose_rows = {}, {}
    for k in (found_texts or {}):
        if _loose(k) is not None:
            loose_texts.setdefault(_loose(k), []).append(k)
    for k in shared:
        if k is not None and _loose(k) is not None:
            loose_rows[_loose(k)] = loose_rows.get(_loose(k), 0) + shared[k]
    loose = {lk: ks[0] for lk, ks in loose_texts.items() if len(ks) == 1 and loose_rows.get(lk, 0) == 1}
    watch = WAITING + (("ineligible",) if include_ineligible else ())
    for n, row in enumerate(rows, start=2):  # the header is row 1
        status = (row.get("status") or "").strip().lower()
        if status not in watch or is_protected(row):
            continue
        key = link_key(row.get("url", ""))
        if key is not None and key not in (found_texts or {}):
            key = loose.get(_loose(key), key) if _loose(key) is not None else key  # same page with a tracking parameter (?ref=, utm_) or www.
        ambiguous = shared.get(key, 0) > 1 and key in (found_texts or {})
        desc = "" if ambiguous or key is None else (found_texts or {}).get(key, "")
        got = eligibility.assess(row.get("title", ""), desc, settings)
        result, reason = got["eligibility"], got["eligibility_reason"]
        raw = result
        if not desc and (status == "ineligible" or (result != "ineligible" and status in WAITING)):
            result, reason = "no description", ""
        stored = (row.get("eligibility") or "").strip()
        source = (sources or {}).get(key, "text-dir") if desc else ("ambiguous link" if ambiguous else "title only")
        flags = []
        if status == "ineligible":
            if quote_lacks_keyword(row.get("eligibility_reason")):
                flags.append(FLAG_A)
            if desc and raw != "ineligible":
                flags.append(FLAG_B)
            if old_graduation_verdict(row.get("eligibility_reason")):
                flags.append(FLAG_C)
        out.append({"row": n, "firm": row.get("firm", ""), "title": row.get("title", ""), "url": row.get("url", ""),
                    "status": status, "result": result,
                    "checked": "title and pasted text" if desc else "title only", "reason": reason,
                    "stored_eligibility": stored, "new_eligibility": result,
                    "transition": f"{stored or 'blank'} -> {result}", "flag": "; ".join(flags),
                    "text_source": source})
    return out


def tally(rows, results):
    """How every row was handled: checked + protected + other statuses = all rows."""
    done = {r["row"] for r in results}
    protected = sum(is_protected(r) for n, r in enumerate(rows, start=2) if n not in done)
    return {"total": len(rows), "checked": len(results), "protected": protected,
            "other": len(rows) - len(results) - protected}


def summary(results, counts=None):
    waiting = [r for r in results if r["status"] in WAITING]
    count = {k: sum(r["result"] == k for r in waiting) for k in ("ineligible", "review", "eligible", "no description")}
    lines = [f"DRY RUN, nothing changed. {len(waiting)} waiting rows checked: "
             f"{count['ineligible']} would be ineligible, {count['review']} review, {count['eligible']} eligible, "
             f"{count['no description']} no description (only the title was checked)."]
    for r in waiting:
        if r["result"] == "ineligible":
            lines.append(f"  row {r['row']} [{r['status']}] {r['firm']} / {r['title']} ({r['checked']}): {r['reason']}")
    if counts:
        lines.append(f"Rows: {counts['total']} total = {counts['checked']} checked + {counts['protected']} "
                     f"protected, not checked + {counts['other']} other statuses, not checked.")
    moves = {}
    for r in waiting:
        moves[r["transition"]] = moves.get(r["transition"], 0) + 1
    if moves:
        lines.append("Stored -> new (eligible rows are only listed, nothing is approved):")
        lines += [f"  {k}: {v}" for k, v in sorted(moves.items())]
    inel = [r for r in results if r["status"] == "ineligible"]
    if inel:
        with_text = sum(r["text_source"] not in ("title only", "ambiguous link") for r in inel)
        lines.append(f"Ineligible rows checked: {len(inel)} ({with_text} with posting text, "
                     f"{len(inel) - with_text} title only or ambiguous link).")
        flagged = [r for r in inel if r["flag"]]
        lines.append(f"Possibly wrong ineligible: {len(flagged)}")
        for flag in (FLAG_B, FLAG_A, FLAG_C):
            hit = [r for r in flagged if flag in r["flag"].split("; ")]
            if hit:
                lines.append(f"  {flag}: {len(hit)}")
                lines += [f"    row {r['row']} {r['firm']} / {r['title']} ({r['text_source']})" for r in hit]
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
    ap.add_argument("--text-dir", action="append", default=[],
                    help="folder of .txt files: first line the job link, then the posting text (repeatable; wins "
                         "over the person's descriptions/ folder)")
    ap.add_argument("--include-ineligible", action="store_true",
                    help="also check ineligible rows and list the ones that look wrongly ineligible")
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
    for d in a.text_dir:
        if not Path(d).is_dir():
            print(f"No such folder: {d}")
            return 2
    if a.report and Path(a.report).exists():
        print(f"{a.report} already exists; pick a new name.")
        return 2
    if a.report and not Path(a.report).resolve().parent.is_dir():
        print(f"No such folder for the report: {Path(a.report).resolve().parent}")
        return 2
    if not (person / "firms.yaml").exists():
        print("Note: this person has no firms.yaml; the shared firms.yaml settings were used.")
    with open(tracker, newline="", encoding="utf-8-sig") as fh:
        rows = list(csv.DictReader(fh))
    sources = {}
    found = texts(person / "descriptions", sources, "descriptions") if (person / "descriptions").is_dir() else {}
    for d in a.text_dir:  # later folders win, and all win over descriptions/
        given = texts(d, sources, "text-dir")
        found = override(found, given)
    results = recheck(rows, settings, found, sources, a.include_ineligible)
    print(summary(results, tally(rows, results)))
    if a.report:
        write_report(a.report, results)
        print(f"Report: {a.report}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
