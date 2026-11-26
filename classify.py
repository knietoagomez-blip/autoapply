"""Decides if a posting is a front or middle office finance role. Edit the lists to taste."""
import re

FRONT = [
    r"investment bank", r"\bIBD?\b", r"M&A", r"mergers", r"capital markets", r"\b[ED]CM\b",
    r"leveraged finance", r"lev ?fin", r"restructuring", r"financial sponsors", r"coverage",
    r"sales (and|&) trading", r"\bS&T\b", r"global markets", r"\bmarkets\b", r"trading", r"institutional sales",
    r"equity research", r"credit research", r"research analyst",
    r"private equity", r"growth equity", r"venture capital", r"\bVC\b", r"hedge fund", r"principal investing",
    r"private credit", r"direct lending", r"credit (analyst|investing)", r"distressed",
    r"asset management", r"investment management", r"portfolio", r"investment (analyst|team|associate)", r"investments?\b",
    r"wealth management", r"private wealth", r"real estate (investment|private equity|acquisitions)", r"acquisitions",
    r"corporate development", r"corp\.? ?dev", r"strategy (&|and) (corporate )?development",
    r"corporate banking", r"commercial banking", r"infrastructure (investing|finance)", r"project finance",
]
MIDDLE = [
    r"\brisk\b", r"treasury", r"product control", r"valuation", r"model validation",
    r"FP&A", r"financial planning", r"corporate finance", r"financial analyst", r"finance (intern|summer)",
    r"compliance", r"strategy",
]
EXCLUDE = [
    r"operations", r"technology", r"software", r"engineer", r"developer", r"data scien", r"cyber",
    r"\bIT\b", r"audit", r"\btax\b", r"accounting", r"human resources", r"\bHR\b", r"marketing",
    r"actuar", r"teller", r"branch", r"customer", r"call center", r"mortgage", r"collections",
    r"legal", r"paralegal", r"design", r"recruit",
    r"associate", r"\bMBA\b", r"post-?grad", r"full[- ]time",
]
UNPAID = r"\bunpaid\b|for (academic )?credit only|volunteer|no compensation"


def _any(pats, text):
    return any(re.search(p, text, re.I) for p in pats)


# ---------- optional per-profile settings (firms.yaml, search:). Absent = nothing below runs ----------

PROFILE_KEYS = ("extra_front", "extra_middle", "extra_exclude", "allow", "relevance_tiers", "eligibility")

# low_confidence: true (needs eligibility): a student / entry-level title with one of these finance words,
# that no pattern above placed, is kept with desk "low" for a person to look at instead of being dropped.
# A word alone is never enough: the title must also look early-career (EARLY), and every exclusion,
# the senior, unpaid and commission-only checks still run first.
FINANCE_WORDS = (r"financ|capital|credit|\bfunds?\b|invest|\basset|\bbank|lending|\bloans?\b|equity|securit|"
                 r"fixed income|underwrit|insur|wealth|advisory|\bdeals?\b|transaction|liquidity|derivative|"
                 r"commodit|\brates\b|\bFX\b|foreign exchange|econom|\bquant(itative|s)?\b|ratings?\b|broking|brokerage|"
                 r"fintech|\bprivate (markets|client)|alternatives?\b|real estate|infrastructure|\bM&A\b")
# finance words that also show up in jobs nobody here wants: never enough for the low tier
NOT_FINANCE = (r"\bagents?\b|construction|diversity|inclusion|\bcard sales\b|\bretail\b|\bstore\b|"
               r"(insurance|loan) (sales|officer)|\bteller\b|\bcamp\b")
EARLY = r"\bintern(ship)?s?\b|\bsummer\b|\banalyst\b|fellow|student|co-?op|early (career|insight)|program|" \
        r"graduate|new grad|entry[- ]level|off[- ]cycle|\b20(2[6-9])\b"

# With eligibility checking on, these title words are for eligibility.py to judge from the posting.
LEFT_TO_ELIGIBILITY = (r"associate", r"\bMBA\b", r"post-?grad", r"full[- ]time")
# Clearly senior titles are dropped. "Manager", "Principal" and "II" only suggest experience: those are
# kept and eligibility.py sends them to review.
SENIOR = (r"\b(senior|sr\.?)\s+(?!(year|analyst intern))|\b(vice president|[SE]?VP|director|managing director|"
          r"managing partner|head of|chief)\b")
STUDENT = r"\bintern(ship)?\b|\bsummer\b|fellow|student|co-?op|early (career|insight)|program"
SALES_SCHEMES = r"commission[- ]only|100% commission|multi-?level marketing|unlimited commission"


_GENERIC_WORDS = set("""summer winter spring fall autumn intern interns internship internships analyst associate
program programme graduate new grad full time part entry level early career careers rotation rotational
development leadership fellow fellowship student undergraduate co op coop off cycle class of the a an
and""".split())


def is_generic(title):
    words = re.findall(r"[a-z]+", title.lower())
    return bool(words) and all(w in _GENERIC_WORDS for w in words)


def profile_settings(s):
    return bool(s) and any(k in s for k in PROFILE_KEYS)


def _profile_categorize(title, desc, s):
    # an allowed phrase is taken out of the title before the exclusions look at it, so it excuses
    # only those words: "Investment Operations Software Engineer" is still excluded
    rest = title
    for p in s.get("allow") or []:
        rest = re.sub(p, " ", rest, flags=re.I)
    excluded = EXCLUDE
    if s.get("eligibility"):
        excluded = [p for p in EXCLUDE if p not in LEFT_TO_ELIGIBILITY]
        if re.search(SENIOR, title, re.I) and not re.search(STUDENT, title, re.I):
            return None
    if _any(excluded, rest) or _any(s.get("extra_exclude") or [], title):  # allow never excuses extra_exclude
        return None
    if re.search(UNPAID, f"{title} {desc}", re.I) or re.search(SALES_SCHEMES, f"{title} {desc}", re.I):
        return None
    if _any(s.get("extra_front") or [], title):
        return "front"
    if _any(s.get("extra_middle") or [], title):
        return "middle"
    if _any(FRONT, title):
        return "front"
    if _any(MIDDLE, title):
        return "middle"
    # only a generic student / entry-level title may lean on the description
    generic = r"\b(intern(ship)?|analyst|program|fellow(ship)?)\b"
    if desc and re.search(generic, title, re.I) and _any(FRONT, desc[:1500]):
        return "front"
    # A title that names no field ("2027 Summer Analyst") can't be judged from the title. With no real
    # description, or one that mentions any target area, a person decides.
    if s.get("eligibility") and is_generic(title):
        areas = FRONT + MIDDLE + (s.get("extra_front") or []) + (s.get("extra_middle") or [])
        if len(desc.strip()) < 300 or _any(areas, desc):
            return "unclear"
    if s.get("low_confidence") and s.get("eligibility") and re.search(FINANCE_WORDS, rest, re.I) \
            and re.search(EARLY, title, re.I) and not re.search(NOT_FINANCE, title, re.I):
        return "low"
    return None


def tier(title, s):
    """'1', '2', '3' or '' from relevance_tiers. 3 is checked first: its patterns are the narrower
    ones ("investment accounting" is tier 3 even though "investment" words appear in tier 1)."""
    tiers = {str(k): v for k, v in (s.get("relevance_tiers") or {}).items()}
    return next((n for n in ("3", "1", "2") if _any(tiers.get(n) or [], title)), "")


def categorize(title, desc="", s=None):
    """Returns 'front', 'middle', or None (skip)."""
    if profile_settings(s):
        return _profile_categorize(title, desc, s)
    if _any(EXCLUDE, title):
        return None
    if re.search(UNPAID, f"{title} {desc}", re.I):
        return None
    if _any(FRONT, title):
        return "front"
    if _any(MIDDLE, title):
        return "middle"
    # Generic titles ("2027 Summer Analyst") lean on the description
    if desc and _any(FRONT, desc[:1500]):
        return "front"
    return None
