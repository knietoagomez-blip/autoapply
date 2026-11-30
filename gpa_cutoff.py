"""Yes/No GPA questions ("Is your GPA above 3.5?"): read the cutoff, compare it to the profile's GPA.

Only rule lists passed through attach() get this, so typed boxes (text_answers, plain lists) keep
getting the GPA itself. Anything unclear returns None and the normal answer rules decide.
Stdlib only, no paths import.
"""
import re

_NUM = r"(?<![\d.])([0-4]\.\d{1,3})(?!\.?\d)"
_FILLER = r"(?:\W+(?:a|an|the|of|cumulative|overall|unweighted|major|undergraduate|gpa|grade|point|average|score|requirement))*\W+"
_BEFORE = re.compile(r"\b(?:above|over|at least|minimum|greater than(?: or equal to)?)\b" + _FILLER + _NUM, re.I)
_AFTER = re.compile(_NUM + r"\s*(?:\+|(?:gpa\s+)?(?:or (?:higher|above|better|greater)|and above)\b)", re.I)

# a question answered Yes or No, not "What is your GPA?"
_YES_NO = re.compile(r"(?:^|[.?!:,]\s+)\W*(?:is|are|do|does|did|have|has|can|will|would)\b|\bconfirm\b.{0,30}\b(?:your|that|you)\b", re.I)
# reversed comparisons, other scores, or a second condition that GPA alone can't answer
_UNCLEAR = re.compile(r"\bwhat\b|\bif (?:so|yes|not)\b|\b(?:below|under|less than|lower than|not)\b|high school|"
                      r"\bgraduat\w* (?:in|between|by)\b|\band\s+(?:are|do|have|will|can|is)\b", re.I)
_OTHER_TEST = re.compile(r"\b(?:SAT|ACT)\b")  # capitals only
_MAJOR = re.compile(r"\bmajor gpa\b|gpa in (?:your )?major|\bmajor grade", re.I)


def cutoff(question):
    """The cutoff a Yes/No GPA question asks about, or None."""
    q = " ".join(str(question).split())
    if not re.search(r"\bgpa\b|grade point", q, re.I) or not _YES_NO.search(q):
        return None
    if _UNCLEAR.search(q) or _OTHER_TEST.search(q):
        return None
    found = {float(m.group(1)) for rx in (_BEFORE, _AFTER) for m in rx.finditer(q)}
    return found.pop() if len(found) == 1 else None  # two different cutoffs: don't guess


def rule(question, rules):
    """A rule dict answering this question from the GPA ('Yes' when GPA >= cutoff), or None."""
    gpas = getattr(rules, "gpas", None)
    if not gpas:
        return None
    x = cutoff(question)
    if x is None:
        return None
    mine = gpas[1] if _MAJOR.search(str(question)) else gpas[0]
    try:
        mine = float(str(mine).split("/")[0].strip())
    except ValueError:
        return None
    return {"match": "gpa cutoff", "answer": "Yes" if mine >= x else "No", "source": "gpa_cutoff"}


class Rules(list):
    """A plain rule list that also knows the GPAs."""


def attach(rules, profile):
    """The same rules, able to answer GPA cutoff questions."""
    gpa = (profile or {}).get("gpa")
    if not gpa:
        return rules
    if type(rules) is list:
        rules = Rules(rules)
    rules.gpas = (gpa, profile.get("major_gpa") or gpa)
    return rules
