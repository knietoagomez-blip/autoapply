"""T18: post-submit assessments (HireVue, Pymetrics, SHL, Codility...) are done by the person. Does not import paths.py.

A run that lands on an assessment site, or on a page that starts one, stops and marks the job manual.
A confirmation page that says an assessment comes next stays submitted, with a note so it isn't missed.
"""
import re
from urllib.parse import urlparse

VENDORS = {  # host part -> name shown in notes
    "hirevue": "HireVue", "pymetrics": "Pymetrics", "shl.com": "SHL", "shl.": "SHL", "talentcentral": "SHL",
    "codility": "Codility", "hackerrank": "HackerRank", "codesignal": "CodeSignal", "sonru": "Sonru",
    "cappfinity": "Cappfinity", "arctic-shores": "Arctic Shores", "arcticshores": "Arctic Shores",
    "harver": "Harver", "criteriacorp": "Criteria", "modernhire": "Modern Hire", "talview": "Talview",
    "spark-hire": "Spark Hire", "sparkhire": "Spark Hire", "aon.com": "Aon", "cut-e": "Aon", "mettl": "Mercer Mettl",
    "wonderlic": "Wonderlic", "plum.io": "Plum", "testgorilla": "TestGorilla",
}
_NAMES = sorted(set(VENDORS.values()), key=len, reverse=True)
NAME_RE = re.compile(r"\b(" + "|".join(re.escape(n) for n in _NAMES) + r")\b", re.I)
START_RE = re.compile(r"\b(start|begin|launch|take|complete)\b[^.\n]{0,40}\b(assessment|video interview|"
                      r"online test|aptitude test|coding (challenge|test)|game-?based|psychometric)", re.I)


def vendor_from_url(url):
    host = (urlparse(str(url or "")).hostname or "").lower()
    return next((name for part, name in VENDORS.items() if part in host), None)


def name_in(text):
    m = NAME_RE.search(str(text or ""))
    return next((n for n in _NAMES if n.lower() == m.group(1).lower()), m.group(1)) if m else None


START_BTN = r"^\s*(start|begin|launch|take|continue to)\b.{0,30}\b(assessment|video interview|test|challenge)"


def on_assessment(url, text, has_fields, start_button=False):
    """Vendor name when this page is an assessment to do by hand, else None. Words alone only count with
    a "Start assessment" style button and no form fields, so a job description that mentions one doesn't."""
    v = vendor_from_url(url)
    if v:
        return v
    if start_button and not has_fields and START_RE.search(str(text or "")):
        return name_in(text) or "online assessment"
    return None


def manual_result(name):
    return f"manual:assessment ({name}), do it yourself"


def submitted_note(text):
    """'submitted:assessment next (X)' when a confirmation page mentions one, else 'submitted'."""
    t = str(text or "")
    name = name_in(t)
    if name or START_RE.search(t) or re.search(r"\b(assessment|video interview)\b", t, re.I):
        return f"submitted:assessment next ({name or 'check email'})"
    return "submitted"
