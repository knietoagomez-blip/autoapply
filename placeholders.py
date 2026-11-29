"""R10: {firm} {desk} {location} {title} inside saved answers. Stdlib only, no paths import.

A saved answer in profile.yaml (essays: or text_answers:) can say
    I want to join {firm}'s {desk} team in {location}.
and each application gets the current job's values (apply.py passes the tracker row to
generic.apply_generic, which calls set_job / clear).

Rules, in one place:
  * A single-brace name is a placeholder: {firm}. Only the four NAMES exist; {salary} is a problem.
  * {{ and }} are literal braces. They are turned into { and } ONLY in a text that has a real
    placeholder or an escaped known name ({{firm}} types {firm}). Any other text is returned byte for byte,
    so answers that never used placeholders (code, JSON-like text) never change.
  * Values are stripped, not rewritten. A blank value, an unknown name or no current job = no text
    (fill returns None and the reason) so the caller leaves the box empty and holds it for the person.
  * Never types a brace that came from a placeholder: substituted values are inserted as plain text,
    and are not scanned again.
"""
import re

NAMES = ("firm", "desk", "location", "title")

_TOKEN = re.compile(r"\{\{|\}\}|\{(\w+)\}")
_JOB = None


def set_job(job):
    global _JOB
    _JOB = dict(job) if job else None


def clear():
    global _JOB
    _JOB = None


def current():
    return _JOB


def _tokens(text):
    return list(_TOKEN.finditer(str(text)))


def has(text):
    """True when fill() would change this text: a real placeholder, or an escaped known name."""
    toks = _tokens(text)
    if any(m.group(1) for m in toks):
        return True
    s = str(text)
    return any(("{{" + n + "}}") in s for n in NAMES)


def names_in(text):
    return [m.group(1) for m in _tokens(text) if m.group(1)]


def fill(text):
    """(filled text, None), or (None, reason) when it can't be filled for this job."""
    if text is None:
        return None, None
    s = str(text)
    if not has(s):
        return s, None
    out, pos = [], 0
    for m in _TOKEN.finditer(s):
        out.append(s[pos:m.start()])
        pos = m.end()
        tok = m.group(0)
        if tok == "{{":
            out.append("{")
        elif tok == "}}":
            out.append("}")
        else:
            name = m.group(1)
            if name not in NAMES:
                return None, f"unknown placeholder {{{name}}}"
            if _JOB is None:
                return None, f"needs {{{name}}}, no job is open"
            value = str(_JOB.get(name) or "").strip()
            if not value:
                return None, f"needs {{{name}}}, this job has none"
            out.append(value)
    out.append(s[pos:])
    return "".join(out), None
