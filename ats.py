"""T50: which job system (ATS) each application uses. Does not import paths.py.

The tracker column `ats` is OPTIONAL. Only ats_backfill.py adds it. find_jobs.py, importer.py and
apply.py keep it filled in when the tracker already has it, and leave a tracker without it as it was.

Where a value comes from:
  1. the apply link's HOST (never words in its path or query: company links carry utm_source=linkedin.com)
  2. LinkedIn links: "LinkedIn Easy Apply" from the notes, else a company address an earlier run left in
     the notes, else the employer's system in ATS_MAP.md, else Unknown
  3. when a run lands on the company's site, the real address (landed())
The support level next to it (SUPPORT; the same table is in webapp/app/ats.js) is how far the form
filler has been run for real.
"""
import re
from functools import lru_cache
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from firm_limits import norm

NAMES = ("Workday", "Greenhouse", "Lever", "iCIMS", "Oracle", "Taleo", "SuccessFactors", "SmartRecruiters",
         "Ashby", "Phenom", "OnCampusNation", "LinkedIn Easy Apply", "Other", "Unknown")

HOSTS = (  # the host is this domain or ends with .domain
    ("myworkdayjobs.com", "Workday"), ("myworkdaysite.com", "Workday"),
    ("greenhouse.io", "Greenhouse"), ("grnh.se", "Greenhouse"),
    ("lever.co", "Lever"), ("icims.com", "iCIMS"), ("oraclecloud.com", "Oracle"), ("taleo.net", "Taleo"),
    ("successfactors.com", "SuccessFactors"), ("successfactors.eu", "SuccessFactors"),
    ("sapsf.com", "SuccessFactors"), ("sapsf.eu", "SuccessFactors"),
    ("smartrecruiters.com", "SmartRecruiters"), ("ashbyhq.com", "Ashby"), ("phenompeople.com", "Phenom"),
    ("oncampusnation.com", "OnCampusNation"),
)

TESTED, PARTIAL, UNTESTED = "Tested to review", "Partial", "Untested"
SUPPORT = {"Workday": TESTED, "Greenhouse": TESTED, "Phenom": TESTED, "Oracle": TESTED, "iCIMS": PARTIAL}

MAP_FILE = Path(__file__).resolve().parent / "ATS_MAP.md"
_URL = re.compile(r"https?://[^\s|<>\"')]+")


def support(name):
    return SUPPORT.get(name, UNTESTED)


def _host(url):
    try:
        parts = urlparse(str(url or "").strip())
        return (parts.hostname or "").lower() if parts.scheme in ("http", "https") else ""
    except ValueError:
        return ""


def _is(host, domain):
    return host == domain or host.endswith("." + domain)


def is_linkedin(url):
    return _is(_host(url), "linkedin.com")


def from_url(url):
    """The system this address belongs to, "Other" for any other website, None for LinkedIn or no web address."""
    host = _host(url)
    if not host or _is(host, "linkedin.com"):
        return None
    for domain, name in HOSTS:
        if _is(host, domain):
            return name
    if "gh_jid" in parse_qs(urlparse(str(url).strip()).query):  # a Greenhouse job shown on the firm's own site
        return "Greenhouse"
    return "Other"


# ---------- ATS_MAP.md ----------

def _system(words):
    """ATS_MAP.md's wording for a system -> one of NAMES."""
    w = words.strip().lower()
    if "not shown" in w and "greenhouse" not in w:
        return "Unknown"  # "TalentBrew front end, system not shown"
    if "not identified" in w:
        return "Unknown"
    for name in NAMES:
        if re.match(re.escape(name.lower()) + r"\b", w) and name not in ("Other", "Unknown"):
            return name
    return "Other"  # TalentLink, Eightfold, ADP, own site...


def _employers(cell):
    out, depth, word = [], 0, ""
    for ch in cell + ",":  # commas inside "(Morgan Stanley)" don't split
        depth += (ch == "(") - (ch == ")")
        if ch == "," and depth == 0:
            out.append(re.sub(r"\s*\(.*?\)", "", word).strip())
            word = ""
        else:
            word += ch
    return [e for e in out if e]


def parse_map(text):
    """{normalized employer: system} from the tables in ATS_MAP.md. Keys from the "Name on job sites" table
    start with "=": those match a firm's name exactly, never as the start of a longer one."""
    found, table = {}, None
    for line in text.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if not line.startswith("|") or len(cells) < 2:
            table = None
            continue
        if cells[:2] == ["Employer", "System"]:
            table = "by employer"
        elif cells[:2] == ["System", "Employers"]:
            table = "by system"
        elif cells[:2] == ["Name on job sites", "System"]:
            table = "exact"
        elif table and not set(cells[0]) <= set("-: "):
            if table == "exact":
                if norm(cells[0]):
                    found["=" + norm(cells[0])] = _system(cells[1])
                continue
            if table == "by employer":
                names = cells[0].split(" and ") if cells[0] == "TD Bank and TD Securities" else [cells[0]]
                pairs = [(n, _system(cells[1])) for n in names]
            else:
                pairs = [(n, _system(cells[0])) for n in _employers(cells[1])]
            for employer, system in pairs:
                if norm(employer):
                    found[norm(employer)] = system
    return found


@lru_cache(maxsize=None)
def _default_map():
    try:
        return parse_map(MAP_FILE.read_text(encoding="utf-8"))
    except OSError:
        return {}


def from_firm(firm, table=None):
    """The system ATS_MAP.md lists for this employer ("Apollo Global Management" counts for Apollo), or None."""
    table = _default_map() if table is None else table
    f = norm(str(firm or "").split("|")[0])  # "RRA Capital | CRE Bridge Lender": a tagline after the bar
    if not f:
        return None
    if "=" + f in table:
        return table["=" + f]
    hits = [k for k in table if f == k or f.startswith(k + " ") or f.replace(" ", "") == k.replace(" ", "")]
    return table[max(hits, key=len)] if hits else None


# ---------- one tracker row ----------

def explain(row, table=None):
    """(system, where it came from) for a row."""
    url, notes = row.get("url", ""), row.get("notes", "") or ""
    if not is_linkedin(url):
        found = from_url(url)
        return (found, "apply link") if found else ("Unknown", "no web link")
    if "Easy Apply" in notes:
        return "LinkedIn Easy Apply", "Easy Apply note"
    for seen in _URL.findall(notes):  # apply.py adds the company's address to the notes after LinkedIn
        found = from_url(seen)
        if found and found != "Other":
            return found, "company address from an earlier run"
    mapped = from_firm(row.get("firm"), table)
    if mapped:
        return mapped, "ATS_MAP.md"
    return "Unknown", "LinkedIn, firm not in ATS_MAP.md"


def for_row(row, table=None):
    return explain(row, table)[0]


def tracked(rows):
    """Does this tracker have the column?"""
    return any("ats" in r for r in rows)


def landed(row, url):
    """A run reached this address on the company's side: record it. Rows without the column stay without.
    A recognised system replaces a guess; any other website only fills a blank or Unknown."""
    if "ats" not in row:
        return
    found = from_url(url)
    if found and (found != "Other" or (row.get("ats") or "Unknown") == "Unknown"):
        row["ats"] = found
