"""T41: find a posting's closing date in its description text.

find_close_date(text, posted="", today=None) -> "YYYY-MM-DD" or "".
Only dates right after wording like "apply by" or "application deadline" count. A date next to
"start date", "program begins", "graduation", "class of" or "posted on" never does.
Nothing found = "" (the normal case); nothing is guessed.
"""
import re
from datetime import date, timedelta

MONTHS = {"jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6, "jul": 7, "aug": 8,
          "sep": 9, "oct": 10, "nov": 11, "dec": 12}
_MON = r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?|Sept?(?:ember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"

# wording that introduces a closing date
TRIGGER = re.compile(
    r"apply\s+(?:by|before|no\s+later\s+than)|application\s+deadline|deadline\s+(?:to\s+apply|for\s+applications?|for\s+this)|"
    r"applications?\s+(?:will\s+)?(?:close|closes|closed|are\s+due|is\s+due|due|must\s+be\s+(?:submitted|received))|"
    r"closing\s+date|close\s+date|(?:job\s+)?posting\s+end\s+date|closes\s+on|"
    r"(?:accepting|accepted|accept|reviewing)\s+applications?\s+(?:until|through|till)|"
    r"applications?\s+(?:will\s+be\s+)?accepted\s+(?:until|through)|open\s+until|"
    r"deadline\s*[:\-]", re.I)

# wording that means the date after it is NOT a closing date
TRAP = re.compile(r"start|begin|commenc|graduat|class\s+of|posted|program|summer|internship\s+(?:runs|period)|"
                  r"orientation|training|first\s+day|end\s+date\s+of\s+the\s+program|report", re.I)

_DATES = [
    re.compile(r"(?P<y>20\d\d)-(?P<m>\d\d)-(?P<d>\d\d)\b"),
    re.compile(rf"\b(?P<mon>{_MON})\.?\s+(?P<d>\d{{1,2}})(?:st|nd|rd|th)?(?:\s*,\s*|\s+)(?P<y>(?:20)?\d\d)\b(?!:)", re.I),
    re.compile(rf"\b(?P<d>\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?(?P<mon>{_MON})\.?,?\s+(?P<y>(?:20)?\d\d)\b(?!:)", re.I),
    re.compile(r"\b(?P<m>\d{1,2})/(?P<d>\d{1,2})/(?P<y>\d{4}|\d\d)\b"),
    re.compile(rf"\b(?P<mon>{_MON})\.?\s+(?P<d>\d{{1,2}})(?:st|nd|rd|th)?\b(?!\s*[,:]?\s*\d)", re.I),  # no year
    re.compile(rf"\b(?P<d>\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?(?P<mon>{_MON})\b", re.I),  # no year
]
WINDOW = 90  # characters after the trigger that may hold the date
GAP = 45  # characters allowed between the trigger and the date


def _day(s):
    try:
        return date.fromisoformat((s or "")[:10])
    except ValueError:
        return None


def _month(word):
    key = word[:3].lower()
    if key == "may" and word[0] != "M":  # the verb "may", not the month
        return None
    return MONTHS.get(key)


def _first_date(chunk, ref):
    """The first date in chunk, as (start, date). A date with no year = the next one on or after ref."""
    best = None
    for rx in _DATES:
        for m in rx.finditer(chunk):
            g = m.groupdict()
            mon = int(g["m"]) if g.get("m") else _month(g["mon"])
            if not mon:
                continue
            day, y = int(g["d"]), g.get("y")
            try:
                if y:
                    y = int(y)
                    y += 2000 if y < 100 else 0
                    d = date(y, mon, day)
                else:
                    d = date(ref.year, mon, day)
                    if d < ref:
                        d = date(ref.year + 1, mon, day)
            except ValueError:
                continue
            if best is None or m.start() < best[0]:
                best = (m.start(), d)
            break  # the first match of this pattern is enough
    return best


def find_close_date(text, posted="", today=None):
    today = today or date.today()
    ref = _day(posted) or today
    if ref > today:
        ref = today
    text = re.sub(r"\s+", " ", text or "")
    found = []
    for t in TRIGGER.finditer(text):
        chunk = text[t.end():t.end() + WINDOW]
        hit = _first_date(chunk, ref)
        if not hit:
            continue
        start, d = hit
        between = chunk[:start]
        if start > GAP or TRAP.search(between) or re.search(r"[.!?;]\s", between.replace(".,", "")):
            continue
        if today - timedelta(days=1) <= d <= today + timedelta(days=400):
            found.append(d)
    return min(found).isoformat() if found else ""
