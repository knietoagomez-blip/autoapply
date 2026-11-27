"""T12: work history entries outside Workday ("Add another" sections). Does not import paths.py.

Uses the same `experience:` list in profile.yaml as Workday (title, company, location, from, to, current,
description). On a page with job title + company boxes, it clicks the section's "Add another" /
"Add experience" button until there is one entry per job (never more), then fills entry N with job N.
Boxes that already have a value (resume autofill) are left alone. No experience listed = no change.
"""
import re

import dates

KINDS = (  # order matters: first match wins
    ("current", r"currently (work|employed)|current(ly)? (job|role|position|employer)|i (still )?work here|present"),
    ("description", r"description|responsibilit|duties|summary of (your )?(role|work)|accomplishments"),
    ("start", r"start date|from( date)?\b|^\s*start\b|date started|begin"),
    ("end", r"end date|to( date)?\b|^\s*end\b|date (ended|left)|until"),
    ("title", r"(job|position|role) ?title|^\s*title\s*\*?\s*$|^\s*position\s*\*?\s*$|^\s*role\s*\*?\s*$"),
    ("company", r"company|employer|organi[sz]ation( name)?\b"),
    ("location", r"location|city"),
)
SKIP = re.compile(r"school|universit|college|degree|major|reference|emergency|preferred|desired|referr|"
                  r"how did you hear|salary|address|e-?mail|phone", re.I)
ADD_TEXT = re.compile(r"^\s*\+?\s*add\b.{0,30}(experience|employment|work|job|position|employer)|^\s*\+?\s*add another\s*$", re.I)


def kind_of(label):
    t = " ".join(str(label or "").split())
    if not t or SKIP.search(t):
        return None
    for kind, pat in KINDS:
        if re.search(pat, t, re.I):
            return kind
    return None


def jobs(profile):
    return [j for j in (profile or {}).get("experience") or [] if str(j.get("title") or "").strip()]


SCAN_JS = r"""(LABEL) => {
  const lab = new Function('return ' + LABEL)();
  return [...document.querySelectorAll('input,textarea,select')]
    .filter(e => e.offsetParent !== null && !e.disabled && !/^(hidden|submit|button|file|radio|search)$/.test(e.type))
    .map((e, i) => { e.setAttribute('data-aa-exp', i);
      return {id: String(i), tag: e.tagName, type: e.type, label: (e.closest('label') && e.closest('label').innerText.trim()) || lab(e) || '', value: e.type === 'checkbox' ? (e.checked ? 'on' : '') : (e.value || ''),
              placeholder: e.getAttribute('placeholder') || ''}; });
}"""

ADD_JS = r"""(PAT) => {
  const re = new RegExp(PAT, 'i');
  const cands = [...document.querySelectorAll('button,a,[role=button]')].filter(b => b.offsetParent !== null && re.test((b.innerText || b.getAttribute('aria-label') || '').trim()));
  const heads = [...document.querySelectorAll('h1,h2,h3,h4,h5,legend,[role=heading]')];
  const ok = b => { const t = (b.innerText || b.getAttribute('aria-label') || '').trim();
    if (!/^\+?\s*add another\s*$/i.test(t)) return true;
    // a bare "Add another" counts only under a Work Experience / Employment heading (the nearest one above it)
    const above = heads.filter(h => h.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING);
    const h = above[above.length - 1];
    return !!h && /experience|employment|work history/i.test(h.innerText || ''); };
  const b = cands.find(ok);
  if (!b) return false;
  b.setAttribute('data-aa-add', '1');
  return true;
}"""


def scan(page, label_js):
    try:
        items = page.evaluate(SCAN_JS, label_js)
    except Exception:
        return {}
    by = {}
    for it in items:
        k = kind_of(it["label"])
        if k == "current" and it["type"] != "checkbox":
            k = None
        if k not in (None, "current") and it["type"] == "checkbox":
            k = None
        if k:
            by.setdefault(k, []).append(it)
    return by


def has_section(by):
    return bool(by.get("title")) and bool(by.get("company"))


def click_add(page):
    try:
        if not page.evaluate(ADD_JS, ADD_TEXT.pattern):
            return False
        page.locator('[data-aa-add="1"]').first.click(timeout=5000)
        page.evaluate("() => document.querySelectorAll('[data-aa-add]').forEach(b => b.removeAttribute('data-aa-add'))")
        page.wait_for_timeout(800)
        return True
    except Exception:
        return False


def value_for(kind, job, placeholder):
    if kind in ("start", "end"):
        raw = job.get("from" if kind == "start" else "to")
        d = dates.parse(raw)
        return dates.formatted(d, placeholder or "MM/YYYY") if d else (str(raw or "").strip() or None)
    return str(job.get(kind) or "").strip() or None


def fill_experience(page, profile, label_js, done):
    """Adds and fills work entries. `done` (generic.fill_all's set) keeps the add clicks to one round per page."""
    want = jobs(profile)
    if not want:
        return 0
    by = scan(page, label_js)
    if not has_section(by):
        return 0
    key = ("experience_added", page.url)
    if key not in done:
        done.add(key)
        for _ in range(len(want)):
            have = len(by.get("title", []))
            if have >= len(want) or not click_add(page):
                break
            by = scan(page, label_js)
            if len(by.get("title", [])) <= have:
                break  # the button didn't add an entry; stop instead of clicking forever
    n = 0
    for kind, items in by.items():
        for i, it in enumerate(items[:len(want)]):
            job = want[i]
            el = page.locator(f'[data-aa-exp="{it["id"]}"]').first
            try:
                if kind == "current":
                    if job.get("current") and not it["value"]:
                        el.check(force=True)
                        n += 1
                    continue
                if it["value"].strip():
                    continue
                if kind == "end" and job.get("current"):
                    continue
                v = value_for(kind, job, it["placeholder"])
                if not v:
                    continue
                if it["tag"] == "SELECT":
                    continue  # dropdown dates/locations are left to the dropdown fillers
                el.fill(v)
                if kind in ("start", "end"):
                    el.press("Escape")
                n += 1
            except Exception:
                pass
    if n:
        print(f"  filled {n} work history boxes ({min(len(want), len(by.get('title', [])))} jobs)")
    return n
