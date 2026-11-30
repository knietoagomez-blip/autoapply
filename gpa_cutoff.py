"""Yes/No GPA questions ("Is your GPA above 3.5?"): read the cutoff, compare it to the profile's GPA.

Only rule lists passed through attach() get this, so typed boxes (text_answers, plain lists) keep
getting the GPA itself. Anything unclear returns None and the normal answer rules decide.
Stdlib only, no paths import.
"""
import re
from decimal import Decimal, InvalidOperation

_NUM = r"(?<![\d.])[0-4]\.\d{1,3}(?!\.?\d)"
_FILLER = r"(?:\W+(?:a|an|the|of|cumulative|overall|unweighted|major|undergraduate|gpa|grade|point|average|score|requirement))*\W+"
_BEFORE = re.compile(
    r"\b(?:(?P<inclusive>at least|minimum|greater than or equal to)\b" + _FILLER
    + r"(?P<inclusive_num>" + _NUM + r")|(?P<strict>above|over|greater than)\b" + _FILLER
    + r"(?P<strict_num>" + _NUM + r"))", re.I)
_AFTER = re.compile(r"(?P<num>" + _NUM + r")\s*(?P<inclusive>\+|(?:gpa\s+)?(?:or (?:higher|above|better|greater)|and above)\b)", re.I)

# a question answered Yes or No, not "What is your GPA?"
_YES_NO = re.compile(r"(?:^|[.?!:,]\s+)\W*(?:is|are|do|does|did|have|has|can|will|would)\b|\bconfirm\b.{0,30}\b(?:your|that|you)\b", re.I)
# reversed comparisons, other scores, or a second condition that GPA alone can't answer
_UNCLEAR = re.compile(r"\bwhat\b|\bif (?:so|yes|not)\b|\b(?:below|under|less than|lower than|not)\b|high school|"
                      r"\bgraduat\w* (?:in|between|by)\b|\band\s+(?:are|do|have|will|can|is)\b", re.I)
_OTHER_TEST = re.compile(r"\b(?:SAT|ACT)\b")  # capitals only
_MAJOR = re.compile(r"\bmajor gpa\b|gpa in (?:your )?major|\bmajor grade", re.I)


def comparison(question):
    """Return (operator, Decimal threshold) for one unambiguous Yes/No GPA comparison, else None."""
    q = " ".join(str(question).split())
    if not re.search(r"\bgpa\b|grade point", q, re.I) or not _YES_NO.search(q):
        return None
    if _UNCLEAR.search(q) or _OTHER_TEST.search(q):
        return None
    found = set()
    for match in _BEFORE.finditer(q):
        op, raw = (">=", match.group("inclusive_num")) if match.group("inclusive") else (">", match.group("strict_num"))
        found.add((op, Decimal(raw)))
    for match in _AFTER.finditer(q):
        found.add((">=", Decimal(match.group("num"))))
    return found.pop() if len(found) == 1 else None  # repeated same comparison is fine; ambiguity isn't


def cutoff(question):
    """Numeric compatibility wrapper for the cutoff, or None when the question is unclear."""
    parsed = comparison(question)
    return None if parsed is None else float(parsed[1])


def rule(question, rules):
    """A rule dict answering this question from the profile GPA, or None when it can't be parsed."""
    gpas = getattr(rules, "gpas", None)
    if not gpas:
        return None
    parsed = comparison(question)
    if parsed is None:
        return None
    op, threshold = parsed
    raw = gpas[1] if _MAJOR.search(str(question)) else gpas[0]
    try:
        mine = Decimal(str(raw).split("/")[0].strip())
    except (InvalidOperation, ValueError, TypeError):
        return None
    if not mine.is_finite() or mine < 0:
        return None
    yes = mine >= threshold if op == ">=" else mine > threshold
    return {"match": "gpa cutoff", "answer": "Yes" if yes else "No", "source": "gpa_cutoff"}


class Rules(list):
    """A plain rule list that also knows the GPAs."""


def attach(rules, profile):
    """The same rules, able to answer GPA cutoff questions."""
    gpa = (profile or {}).get("gpa")
    if gpa is None or not str(gpa).strip():
        return rules
    if type(rules) is list:
        rules = Rules(rules)
    major = profile.get("major_gpa")
    rules.gpas = (gpa, major if major is not None and str(major).strip() else gpa)
    return rules
