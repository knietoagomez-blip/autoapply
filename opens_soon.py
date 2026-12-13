"""M3: "Opens (est.)" on the Calendar, from early_calendar.json (a byte copy of handsoff-cloud web/lib/early-calendar.json,
which is canonical: change it there, then copy it here).

Each entry names a program, who may apply, the day (or month) it opened last year and, when an official page says so, the
day the next cycle opens (`next_open` / `next_open_month`). `estimated_open` mirrors early-calendar-core.ts: a stated date
wins, else last year's day repeats (a month-only entry uses the 1st). Nothing here applies to anything: it is dates and links.
A calendar source (calendar_feed.EXTRA_SOURCES): events(web, name) -> kind "opens". Does not import paths.py.

Shown only for firms the person already has (tracker, Firms notes, Programs), unless prefs opens_all is on. When prefs class_year
is freshman..senior only programs open to that year show ("graduate" or blank = all). Window: 7 days back to 180 days ahead.
"""
import json
import re
import sys
from datetime import date, timedelta
from pathlib import Path

import firm_limits

FILE = Path(__file__).resolve().parent / "early_calendar.json"
KINDS = ("internship", "insight", "diversity", "early_id", "fellowship")
CLASS_YEARS = ("freshman", "sophomore", "junior", "senior")
BASIS_TEXT = {"next_open": "stated by the firm", "next_open_month": "stated by the firm",
              "last_open": "estimated from last year", "last_open_month": "estimated from last year"}
BACK_DAYS, AHEAD_DAYS = 7, 180
_DATE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
_MONTH = re.compile(r"^(\d{4})-(\d{2})$")


def real_date(s):
    if not isinstance(s, str) or not _DATE.fullmatch(s):
        return False
    try:
        return date.fromisoformat(s).isoformat() == s
    except ValueError:
        return False


def real_month(s):
    m = _MONTH.fullmatch(s) if isinstance(s, str) else None
    return bool(m) and 1 <= int(m.group(2)) <= 12


def _leap(y):
    return (y % 4 == 0 and y % 100 != 0) or y % 400 == 0


def _next_occurrence(month, day, today):
    """First date on or after today (YYYY-MM-DD) on month/day. Feb 29 becomes Mar 1 in other years."""
    ty = int(today[:4])
    for y in range(ty, ty + 6):
        m, d = (3, 1) if (month, day) == (2, 29) and not _leap(y) else (month, day)
        s = f"{y:04d}-{m:02d}-{d:02d}"
        if s >= today:
            return s
    return f"{ty + 1:04d}-{month:02d}-{day:02d}"


def estimated_open(entry, today):
    """{date, approximate, basis} for the next opening on or after today, or None (no date known)."""
    if not real_date(today):
        raise ValueError("today must be YYYY-MM-DD")
    no, nm = entry.get("next_open"), entry.get("next_open_month")
    if no and real_date(no) and no >= today:
        return {"date": no, "approximate": False, "basis": "next_open"}
    if nm and real_month(nm) and f"{nm}-01" >= today:
        return {"date": f"{nm}-01", "approximate": True, "basis": "next_open_month"}
    lo, lm = entry.get("last_open"), entry.get("last_open_month")
    if lo and real_date(lo):
        return {"date": _next_occurrence(int(lo[5:7]), int(lo[8:10]), today), "approximate": False, "basis": "last_open"}
    if lm and real_month(lm):
        return {"date": _next_occurrence(int(lm[5:7]), 1, today), "approximate": True, "basis": "last_open_month"}
    return None


def load_entries(path=None):
    """The entries that pass the basic checks. A missing or damaged file gives []."""
    try:
        data = json.loads(Path(path or FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    out = []
    for e in (data.get("entries") if isinstance(data, dict) else None) or []:
        if (isinstance(e, dict) and e.get("id") and e.get("firm") and e.get("program") and e.get("kind") in KINDS
                and isinstance(e.get("class_years"), list) and str(e.get("url") or "").startswith("https://")):
            out.append(e)
    return out


def for_class_year(entries, cy):
    if cy not in CLASS_YEARS:
        return list(entries)
    return [e for e in entries if cy in e.get("class_years", [])]


def firm_matches(firm, known):
    """known: set of firm_limits.norm names. Same firm, or one name starts with the other's words."""
    f = firm_limits.norm(firm)
    return bool(f) and any(f == k or f.startswith(k + " ") or k.startswith(f + " ") for k in known if k)


def known_firms(web, name):
    import firm_notes
    try:
        return {firm_limits.norm(f["name"]) for f in firm_notes.firms(web, name)}
    except Exception:  # unreadable Programs data: the tracker alone still works
        import csv
        try:
            with Path(web.tracker_file(name)).open(newline="", encoding="utf-8") as fh:
                return {firm_limits.norm(str(r.get("firm") or "").split("|")[0]) for r in csv.DictReader(fh)}
        except OSError:
            return set()


def _prefs(web, name):
    import prefs
    try:
        return prefs.load(web.folder(name))
    except Exception:
        return dict(prefs.DEFAULTS)


def upcoming(entries, today, back=BACK_DAYS, ahead=AHEAD_DAYS):
    """[(entry, estimate)] whose estimated open day is in the window, soonest first."""
    t = date.fromisoformat(today)
    lo, hi = (t - timedelta(days=back)).isoformat(), (t + timedelta(days=ahead)).isoformat()
    out = []
    for e in entries:
        est = estimated_open(e, today)
        if est and lo <= est["date"] <= hi:
            out.append((e, est))
    return sorted(out, key=lambda x: (x[1]["date"], x[0]["firm"].casefold(), x[0]["program"].casefold()))


def events(web, name, today=None, entries=None):
    """Calendar events (kind opens). Empty when nothing matches, so /api/calendar is unchanged for people with no matches."""
    import calendar_feed
    today = today or date.today().isoformat()
    entries = load_entries() if entries is None else entries
    if not entries:
        return []
    p = _prefs(web, name)
    entries = for_class_year(entries, p.get("class_year"))
    if not p.get("opens_all"):
        known = known_firms(web, name)
        entries = [e for e in entries if firm_matches(e["firm"], known)]
    out = []
    for e, est in upcoming(entries, today):
        stated = est["basis"].startswith("next_")
        title = f"Opens ({'stated by the firm' if stated else 'est.'}): {e['firm']} {e['program']}"
        out.append({"date": est["date"], "kind": "opens", "title": title, "firm": e["firm"], "url": e["url"],
                    "uid": calendar_feed._uid("opens", e["id"], est["date"]),
                    "basis": BASIS_TEXT[est["basis"]], "approximate": est["approximate"]})
    return out


if __name__ == "__main__":
    print(len(load_entries()), "entries", file=sys.stderr)
