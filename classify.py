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


def categorize(title, desc=""):
    """Returns 'front', 'middle', or None (skip)."""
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
