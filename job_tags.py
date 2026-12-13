"""Class year and visa sponsorship tags for a job posting (Dec 2026, F3 / F4).

tags(title, desc) reads the words of a posting and returns
  {"class_years": [...], "grad_years": [...], "sponsorship": "yes" | "no" | "", "us_auth_required": bool}
class_years: freshman, sophomore, junior, senior, graduate (fixed order). grad_years: ints, sorted, 2020 to 2039.
Blank / empty / False = the posting doesn't say. A tag is a hint from the text, never a promise.

Profile folder file: profiles/<name>/job_tags.json = {"tags": {url: tags}} (newest 20,000, 0600, atomic, git-ignored by
living under profiles/). find_jobs.py writes it when it adds rows; the tracker CSV is never touched, so sync bytes don't change.
GET /api/job-tags -> {"tags": {url: tags}}.

The rules below are plain regex and must stay equal to the website's catalog rules (handsoff-cloud, Postgres). Both repos run
tests/fixtures/job_tags_cases.json; this repo owns that file and the cloud repo copies it byte for byte. To stay portable:
  * text is normalized first (normalize()): lower case, tags and a few entities removed, curly quotes and dashes made plain,
    white space made single spaces;
  * the patterns use only classes, groups, alternation, ?, {m,n}, and lookahead / lookbehind of fixed width (no \\b: a word
    edge is written as (?<![a-z]) and (?![a-z]));
  * a grad year counts when a trigger word (graduat | class of | expected) sits in the 40 characters before or after it,
    checked on the title and on the description separately.
Stdlib only, never imports paths.py.
"""
import json
import os
import re
import tempfile
import threading
from pathlib import Path

NAME = "job_tags.json"
KEEP = 20000
LOCK = threading.Lock()
ORDER = ("freshman", "sophomore", "junior", "senior", "graduate")

_L = r"(?<![a-z])"   # start of a word
_E = r"(?![a-z])"    # end of a word
# job-title words that follow "senior" / "junior" / "first-year" when it is about the role, not the student
_ROLE = r"(analyst|associate|manager|vice|director|banker|trader|engineer|developer|leader|leadership|management|staff|executive|level|team|partner|professional|member|stakeholder|colleague|officer|advisor|adviser|consultant|specialist|lead|vp)"
_YR_ROLE = r"(analyst|associate|banker|trader|mba|law|jd|ph\.?d|master|resident|fellow|doctoral)"

CLASS_RULES = (
    ("freshman", _L + r"(freshm[ae]n|first[- ]year(?! " + _YR_ROLE + r")|rising sophomores?)" + _E),
    ("sophomore", _L + r"(sophomores?|second[- ]year(?! " + _YR_ROLE + r")|rising juniors?)" + _E),
    ("junior", _L + r"((?<!rising )juniors?(?! " + _ROLE + r")|penultimate|rising seniors?|third[- ]year(?! " + _YR_ROLE + r"))" + _E),
    ("senior", _L + r"((?<!rising )seniors?(?! " + _ROLE + r")|final[- ]year(?! " + _YR_ROLE + r")|fourth[- ]year(?! " + _YR_ROLE + r"))" + _E),
    ("graduate", _L + r"(master'?s students?|mba students?|ph\.?d\.? students?)" + _E),
)
GRAD_YEAR = r"(?<![0-9])20[23][0-9](?![0-9])"
GRAD_TRIGGER = r"graduat|class of|expected"
GRAD_WINDOW = 40

_SPON = r"(?:(?:work|employment|visa|immigration|h-?1b) )*sponsor"
SPONSOR_NO = (
    r"(unable|not able|cannot|can ?not|can't|will not|won't|do(es)? not|do(es)?n't) (to )?(provide |offer )?" + _SPON,
    r"(do(es)? not|do(es)?n't|will not|won't) (now or in the future |currently )?require (work |employment |visa |immigration )*sponsor",
    r"without (the need for )?(current or future )?(visa )?sponsorship",
    r"not eligible for (visa |employment )?sponsorship",
    r"no (visa |employment |immigration )?sponsorship (is |will be )?(available|offered|provided)",
    r"sponsorship (is |will be )?(not|unavailable)",
)
SPONSOR_YES = (
    r"(will|can|able to|does|do|may) (provide|offer) (visa |employment |immigration )?sponsorship",
    r"(visa |employment |immigration )?sponsorship (is )?available",
    r"we (do )?sponsor (visas?|work visas?|h-?1b)",
)
US_AUTH = (
    r"(must|required to|need to) be (legally )?(authorized|eligible) to work in the (u\.?s\.?|united states)" + _E,
    r"u\.?s\.? citizenship (is )?required",
    r"(?<!no )security clearance(?! (is )?(not|un))",
    r"u\.?s\.? (citizens?|persons?) only",
)

_ENTITIES = (("&nbsp;", " "), ("&amp;", "&"), ("&#39;", "'"), ("&rsquo;", "'"), ("&quot;", '"'))


def normalize(text):
    s = str(text or "")
    s = re.sub(r"<[^>]*>", " ", s)
    for a, b in _ENTITIES:
        s = s.replace(a, b)
    s = s.lower()
    s = s.replace("’", "'").replace("‘", "'").replace(" ", " ")
    s = re.sub("[‐‑‒–]", "-", s)
    return re.sub(r"\s+", " ", s).strip()


def _any(patterns, s):
    return any(re.search(p, s) for p in patterns)


def tags(title, desc=""):
    s = normalize(f"{title or ''} | {desc or ''}")
    years = [name for name, p in CLASS_RULES if re.search(p, s)]
    grads = set()
    for part in (normalize(title), normalize(desc)):  # each on its own, so a title year isn't paired with a word in the text
        for m in re.finditer(GRAD_YEAR, part):
            window = part[max(0, m.start() - GRAD_WINDOW):m.end() + GRAD_WINDOW]
            if re.search(GRAD_TRIGGER, window):
                grads.add(int(m.group()))
    spon = ""
    if _any(SPONSOR_NO, s):
        spon = "no"
    elif _any(SPONSOR_YES, s):
        spon = "yes"
    return {"class_years": years, "grad_years": sorted(grads), "sponsorship": spon, "us_auth_required": _any(US_AUTH, s)}


def empty(t):
    return not (t["class_years"] or t["grad_years"] or t["sponsorship"] or t["us_auth_required"])


def _clean(t):
    """One stored value, only the four known keys with the right kinds (the file is the person's own, but be strict)."""
    if not isinstance(t, dict):
        return None
    years = [y for y in ORDER if y in (t.get("class_years") or [])] if isinstance(t.get("class_years"), list) else []
    grads = sorted({g for g in (t.get("grad_years") or []) if isinstance(g, int) and 2020 <= g <= 2039}) \
        if isinstance(t.get("grad_years"), list) else []
    spon = t.get("sponsorship") if t.get("sponsorship") in ("yes", "no") else ""
    return {"class_years": years, "grad_years": grads, "sponsorship": spon, "us_auth_required": t.get("us_auth_required") is True}


def load(folder):
    """{url: tags}, oldest first. A missing or unreadable file = none."""
    try:
        data = json.loads((Path(folder) / NAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    raw = data.get("tags") if isinstance(data, dict) else None
    if not isinstance(raw, dict):
        return {}
    out = {}
    for url, t in raw.items():
        c = _clean(t)
        if isinstance(url, str) and c is not None:
            out[url] = c
    return out


def save_many(folder, found):
    """Add or replace {url: tags}. Postings with nothing to say aren't stored. Keeps the newest KEEP."""
    add = {}
    for url, t in (found or {}).items():
        c = _clean(t)
        if isinstance(url, str) and url and c is not None and not empty(c):
            add[url] = c
    if not add:
        return 0
    folder = Path(folder)
    with LOCK:
        cur = load(folder)
        for url, c in add.items():
            cur.pop(url, None)  # a re-read posting moves to the newest end
            cur[url] = c
        keep = dict(list(cur.items())[-KEEP:])
        fd, tmp = tempfile.mkstemp(prefix=".job_tags.", dir=folder)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump({"tags": keep}, fh, ensure_ascii=False)
            os.chmod(tmp, 0o600)
            os.replace(tmp, folder / NAME)
        finally:
            Path(tmp).unlink(missing_ok=True)
    return len(add)


def handle_get(web, name, args):
    return {"tags": load(web.folder(name))}
