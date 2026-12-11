"""R16: a resume per desk. Stdlib only, does not import paths.py (the caller passes the person's folder).

profile.yaml:
  resumes_by_desk:
    "IB|investment banking": resume-ib.pdf
    "S&T|sales|trading": resume-st.pdf
The first pattern (any case) that matches the job's desk, else the first that matches its title, else (M5, generic forms
only) the first that matches the posting text the page shows ("desc"), picks the file.
Relative paths are read from the person's folder. No match = the normal resume_path.
"""
import re
from pathlib import Path


def settings(profile):
    """[(compiled regex, raw path)] in file order. Absent or empty = []. A bad entry raises ValueError."""
    raw = (profile or {}).get("resumes_by_desk")
    if raw in (None, "", {}, []):
        return []
    if not isinstance(raw, dict):
        raise ValueError("resumes_by_desk must be a list of pattern: file lines.")
    out = []
    for key, path in raw.items():
        if not isinstance(key, str) or not isinstance(path, str) or not key.strip() or not path.strip():
            raise ValueError(f"resumes_by_desk: '{key}' needs a pattern and a file name, both text.")
        try:
            out.append((re.compile(key, re.I), path.strip()))
        except re.error as e:
            raise ValueError(f"resumes_by_desk: '{key}' is not a valid pattern ({e}).")
    return out


def choose(profile, job, folder):
    """(path or None, note or None). None path = use resume_path."""
    rules = settings(profile)
    if not rules or not job:
        return None, None
    for field in ("desk", "title", "desc"):
        text = str(job.get(field) or "")
        if not text:
            continue
        for rx, raw in rules:
            if rx.search(text):
                p = Path(raw).expanduser()
                if not p.is_absolute():
                    p = Path(folder) / p
                if p.is_file():
                    return str(p), None
                return None, f"resume for {rx.pattern} not found: {Path(raw).name}, used resume_path"
    return None, None


# M5: roles (job_labels.ROLES) found in a posting's words, first match wins. Same idea as the page's HO.role.guess.
ROLE_PATTERNS = {
    "Quant": r"\bquant|quantitative|\bstrats?\b",
    "Research": r"equity research|credit research|investment research|\bresearch analyst",
    "PE": r"private equity|growth equity|venture capital|\bbuyout|\bpe\b|private capital",
    "IB": r"investment bank|\bibd?\b|m&a|mergers|leveraged finance|\becm\b|\bdcm\b|restructuring|capital markets|advisory",
    "SWE": r"software|\bswe\b|developer|engineer|data scien|\btech\b|cyber",
    "S&T": r"sales (&|and) trading|s&t|\btrad(ing|er)\b|global markets|structuring",
    "Risk": r"\brisk\b|compliance|audit",
    "Credit": r"credit|lending|underwriting|loan",
    "Corp Dev": r"corporate development|corp\.? ?dev|corporate strategy",
    "AM": r"asset management|investment management|wealth|portfolio|hedge fund|fixed income|equities",
    "Consulting": r"consult",
}


def suggest(profile, text):
    """(role, file or None): the role the posting text points to, and the first resumes_by_desk file whose pattern
    matches that role's name (else the text). The file is the raw entry, not checked on disk. (None, None) = no idea."""
    text = str(text or "")
    role = next((r for r, rx in ROLE_PATTERNS.items() if re.search(rx, text, re.I)), None)
    if not role:
        return None, None
    try:
        rules = settings(profile)
    except ValueError:
        return role, None
    for probe in (role, text):
        for rx, raw in rules:
            if rx.search(probe):
                return role, raw
    return role, None
