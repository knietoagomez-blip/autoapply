"""R22: the Calendar screen and an .ics export.

Dates come from three places, read only: tracker `closes` (closing dates of jobs not yet sent; shown as
"Deadline" like Programs deadlines since Dec 3), Programs deadlines (real dates only, not "rolling"), and interview dates saved on the Firms screen
(firm_notes.json), plus each saved contact's follow-up date. Each becomes an all-day event with a stable UID, so a calendar app that imports the
file again updates events instead of doubling them.

Routes (webext.ROUTES): GET /api/calendar (JSON for the month grid), GET /api/calendar.ics (token
required like every API call; the page passes it in the query). Never imports paths.py.
"""
import csv
import hashlib
import importlib
import re
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import unicodedata

import firm_notes

DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
DONE = {"submitted", "submitted?", "check", "skipped"}
# M0: modules that add events of their own (each has events(web, name)); missing or failing ones are skipped.
EXTRA_SOURCES = ("assessment_dates", "opens_soon")


def _day(s):
    s = str(s or "").strip()
    if not DATE.fullmatch(s):
        return None
    try:
        if date.fromisoformat(s).isoformat() != s:
            return None
    except ValueError:
        return None
    return s


def _uid(*parts):
    return hashlib.sha256("\x1f".join(str(p) for p in parts).encode("utf-8")).hexdigest()[:24] + "@handsoff"


def events(web, name):
    """[{date, kind: deadline|interview|followup|..., title, firm, url, uid, prep_url?}] sorted by date. Extra kinds come from EXTRA_SOURCES."""
    out = []
    try:
        with Path(web.tracker_file(name)).open(newline="", encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
    except OSError:
        rows = []
    for r in rows:
        d = _day(r.get("closes"))
        if d and (r.get("status") or "") not in DONE:
            firm = str(r.get("firm") or "").split("|")[0].strip()
            # T11: one "Deadline" marker for job closing dates and program deadlines (the uid keeps its old prefix
            # so calendars that imported it before update the event instead of adding a second one)
            out.append({"date": d, "kind": "deadline", "title": f"Deadline: {firm} {r.get('title') or ''}".strip(),
                        "firm": firm, "url": r.get("url") or "", "uid": _uid("closes", r.get("url"))})
    for p in firm_notes._programs(web, name):
        d = _day(p.get("deadline"))
        if d and p.get("my_status") not in ("submitted", "declined", "not_eligible"):
            out.append({"date": d, "kind": "deadline", "title": f"Deadline: {p.get('organization') or ''} {p.get('name') or ''}".strip(),
                        "firm": p.get("organization") or "", "url": p.get("url") or "",
                        "uid": _uid("deadline", p.get("kind"), p.get("organization"), p.get("name"))})
    for key, n in firm_notes.load(web.folder(name)).items():
        if not isinstance(n, dict):
            continue
        for i in n.get("interviews") or []:
            d = _day((i or {}).get("date"))
            if d:
                note = str(i.get("note") or "").strip()
                firm = str(n.get("name") or key)
                out.append({"date": d, "kind": "interview", "title": f"Interview: {firm}" + (f" ({note})" if note else ""),
                            "firm": firm, "url": "", "uid": _uid("interview", key, d, note)})
        for c in n.get("contacts") or []:  # T3: follow up with a contact
            d = _day((c or {}).get("follow_up")) if isinstance(c, dict) else None
            if d:
                firm = str(n.get("name") or key)
                who = str(c.get("name") or "a contact").strip()
                out.append({"date": d, "kind": "followup", "title": f"Follow up: {who} ({firm})",
                            "firm": firm, "url": "", "uid": _uid("followup", key, who, d)})
    for mod_name in EXTRA_SOURCES:
        try:
            mod = importlib.import_module(mod_name)
            extra = mod.events(web, name)
        except ImportError:
            continue
        except Exception as e:
            print(f"calendar: {mod_name} skipped: {type(e).__name__}", file=sys.stderr)
            continue
        for e in extra or []:
            if isinstance(e, dict) and _day(e.get("date")) and e.get("title") and e.get("uid"):
                out.append(e)
    out.sort(key=lambda e: (e["date"], e["kind"], e["title"].casefold()))
    return out


# ---------- RFC 5545 ----------

def _esc(text):
    return (str(text).replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")
            .replace("\r\n", "\\n").replace("\n", "\\n").replace("\r", "\\n"))


def fold(line):
    """Lines over 75 octets continue on the next line after CRLF + one space, never inside a UTF-8 character."""
    data = line.encode("utf-8")
    if len(data) <= 75:
        return line
    parts, cur, limit = [], b"", 75
    for ch in line:
        b = ch.encode("utf-8")
        if len(cur) + len(b) > limit:
            parts.append(cur.decode("utf-8"))
            cur, limit = b"", 74  # continuation lines start with a space
        cur += b
    parts.append(cur.decode("utf-8"))
    return "\r\n ".join(parts)


def _safe_url(value):
    """A URL property must be one line; control characters could inject other calendar fields."""
    return isinstance(value, str) and value.startswith("https://") and not any(
        unicodedata.category(ch) == "Cc" for ch in value)


def ics(evts, now=None):
    stamp = (now or datetime.now(timezone.utc)).strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//HandsOff//Calendar//EN", "CALSCALE:GREGORIAN",
             "METHOD:PUBLISH", "X-WR-CALNAME:HandsOff"]
    for e in evts:
        d = date.fromisoformat(e["date"])
        lines += ["BEGIN:VEVENT", f"UID:{e['uid']}", f"DTSTAMP:{stamp}", f"DTSTART;VALUE=DATE:{d:%Y%m%d}"]
        try:
            end = d + timedelta(days=1)
        except OverflowError:  # date.max still has a representable one-day duration
            lines.append("DURATION:P1D")
        else:
            lines.append(f"DTEND;VALUE=DATE:{end:%Y%m%d}")
        lines += [f"SUMMARY:{_esc(e['title'])}", "TRANSP:TRANSPARENT"]
        url = e.get("url", "")
        if _safe_url(url):
            lines.append(f"URL:{url}")
        prep = e.get("prep_url", "")
        if _safe_url(prep):
            lines.append(f"DESCRIPTION:{_esc('Prep: ' + prep)}")
        lines.append("END:VEVENT")
    lines.append("END:VCALENDAR")
    return "".join(fold(l) + "\r\n" for l in lines)


# ---------- routes ----------

def handle_get(web, name, args):
    return {"events": events(web, name)}


def handle_ics(web, name, args):
    from webext import Raw
    body = ics(events(web, name)).encode("utf-8")
    safe = re.sub(r"[^A-Za-z0-9_-]", "", str(name)) or "profile"
    return Raw(body, "text/calendar; charset=utf-8", {"Content-Disposition": f'attachment; filename="HandsOff-{safe}.ics"'})
