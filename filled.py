"""T-F: "What I filled". Keeps a list of every field the form fillers set on the current application and writes
it to filled_fields.json in the person's folder, so the web app can show it at each pause (the review page above all).

No Playwright import and no paths import here: generic.py passes the page and the folder in.

filled_fields.json (contract 7 of docs/plans/top10-plan.md):
  {"url": page url, "at": iso time, "job": tracker url or "", "fields": [
      {"label", "value", "kind": text|select|radio|checkbox|react|date|textarea|file|button, "source", "confidence": high|medium|low}]}

source strings (numbers count from 1):
  profile:<key>        a profile.yaml value (first_name, gpa, school ...)
  text_answers:<n>     your n-th text_answers rule
  answers:<n>          your n-th answers rule
  checkbox_answers:<n> your n-th checkbox_answers rule
  builtin:<n>          the n-th rule in the built-in list (generic.rules_for), protections included
  essay:<name>         a saved essay
  experience:<n>       work history entry n
  date:<what>          graduation / start date from the profile
  fallback:<what>      a standard answer the app falls back on (job hours, "see attached resume" ...)
  default              no rule said so, the app guessed
  upload:<kind>        a file (resume, transcript, cover)
confidence: high = a profile key or a rule you wrote; medium = a built-in rule, essay keywords, a fallback;
low = a guess, or a closest-option pick that was not an exact text match.
"""
import json
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path

NAME = "filled_fields.json"
KINDS = {"text", "select", "radio", "checkbox", "react", "date", "textarea", "file", "button"}
LEVELS = {"high", "medium", "low"}
HIDDEN = "(hidden)"
SECRET = re.compile(r"pass(word|code|phrase)|\bpin\b|social security|\bssn\b", re.I)

_state = {"job": "", "fields": {}, "seen": {}, "profile": None}


# ---------- the list ----------

def start(job_url=""):
    """A new job begins: forget the last one."""
    _state.update(job=str(job_url or ""), fields={}, seen={}, profile=None)


def begin_pass(profile=None):
    """A fill_all pass begins. The same box filled in an earlier pass is replaced, not listed twice."""
    _state["seen"] = {}
    if profile is not None:
        _state["profile"] = profile


def current():
    return list(_state["fields"].values())


def _text(v, limit=500):
    return " ".join(str(v if v is not None else "").split())[:limit]


def confidence_for(source, exact=True):
    if not exact:
        return "low"
    head = str(source or "default").split(":", 1)[0]
    if head in ("profile", "text_answers", "answers", "checkbox_answers", "upload", "experience", "date"):
        return "high"
    if head in ("builtin", "essay", "fallback"):
        return "medium"
    return "low"


def record(label, value, kind, source, confidence=None, secret=False):
    """One field the app set. A password / passcode / PIN box keeps only '(hidden)'."""
    label, kind = _text(label, 300), kind if kind in KINDS else "text"
    if not label:
        return
    hide = secret or kind == "password" or bool(SECRET.search(label))
    seen = _state["seen"]
    n = seen[(kind, label)] = seen.get((kind, label), 0) + 1
    conf = confidence if confidence in LEVELS else confidence_for(source)
    _state["fields"][(kind, label, n)] = {
        "label": label, "value": HIDDEN if hide else _text(value), "kind": kind,
        "source": str(source or "default"), "confidence": conf}


def sheet(url=""):
    """The current list as the dict save() writes."""
    return {"url": str(url or ""), "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "job": _state["job"], "fields": current()}


def _write(path, data):
    path = Path(path)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".filled-", suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def save(folder, url=""):
    """Write filled_fields.json (best effort: a full disk must never stop a run)."""
    try:
        _write(Path(folder) / NAME, sheet(url))
    except Exception:
        pass


# ---------- R20: one sheet per queued tab ----------

TABS = "filled_fields"  # folder in the person's folder: <n>.json and index.json


def clear_tabs(folder):
    """A run starts: forget the last run's per-tab sheets."""
    try:
        d = Path(folder) / TABS
        for f in d.glob("*.json"):
            f.unlink()
    except Exception:
        pass


def save_tab(folder, n, data, meta=None):
    """filled_fields/<n>.json = the sheet, filled_fields/index.json = [{n, url, firm, title, state}]. Best effort."""
    try:
        d = Path(folder) / TABS
        d.mkdir(parents=True, exist_ok=True)
        _write(d / f"{int(n)}.json", data)
        try:
            index = json.loads((d / "index.json").read_text(encoding="utf-8"))
            if not isinstance(index, list):
                index = []
        except (OSError, ValueError):
            index = []
        meta = dict(meta or {})
        row = {"n": int(n), "url": str(meta.get("url") or data.get("url") or ""), "firm": str(meta.get("firm") or ""),
               "title": str(meta.get("title") or ""), "state": str(meta.get("state") or "queued")}
        index = [r for r in index if not (isinstance(r, dict) and r.get("n") == int(n))] + [row]
        index.sort(key=lambda r: r.get("n", 0))
        _write(d / "index.json", index)
    except Exception:
        pass


def restore(folder, data):
    """Make a queued tab's sheet the current filled_fields.json again (its review pause is next)."""
    try:
        _write(Path(folder) / NAME, data)
    except Exception:
        pass


def handle_get(web, name, args):
    """GET /api/filled: the last list for this person, {} when there is none."""
    f = web.folder(name) / NAME
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


# ---------- which rule answered ----------

def norm(t):
    return re.sub(r"[^a-z0-9]+", "", str(t or "").lower())


def exact(answer, chosen):
    """True when the box ended up showing what the rule said: same text ignoring case and punctuation, a number
    inside the range picked for it, or a decline-to-answer option for a decline answer."""
    if norm(answer) == norm(chosen):
        return True
    if norm(answer) in ("unitedstatesofamerica", "usa", "us", "unitedstates") and norm(chosen) in ("unitedstates", "unitedstatesofamerica", "usa", "us"):
        return True
    try:
        num = float(str(answer).strip())
    except ValueError:
        num = None
    if num is not None:
        nums = [float(x) for x in re.findall(r"\d+\.\d+|\d+", str(chosen))]
        if len(nums) == 2 and nums[0] <= num <= nums[1]:
            return True
        if len(nums) == 1 and re.search(r"above|\+|or (higher|more)", str(chosen), re.I) and num >= nums[0]:
            return True
    return bool(re.search(r"decline|not wish|prefer not|choose not|do not want|don.t wish|not to (self.?)?identify|not to (answer|disclose)",
                          str(answer), re.I) and re.search(r"decline|not wish|prefer not|choose not|do not want|don.t wish|not to (self.?)?identify|not to (answer|disclose)",
                                                            str(chosen), re.I))


class Match:
    def __init__(self, source, answer):
        self.source, self.answer = source, answer
        self.confidence = confidence_for(source)

    def __repr__(self):
        return f"Match({self.source!r}, {self.answer!r})"


def which_rule(label, rules, profile=None, origin=None):
    """The rule workday.answer_for(label, rules) would use, as Match(source, answer), or None.
    Same first match as answer_for (tests compare them). rules is whatever the filler used: a plain list
    (builtins, then the profile's answers, then profile_fields rules) or answers.ProfileFirst.
    origin names a list that is not the built-in one ('text_answers', 'checkbox_answers')."""
    profile = profile if profile is not None else _state["profile"]
    try:
        import answers
        profile_first = isinstance(rules, answers.ProfileFirst)
    except ImportError:
        answers, profile_first = None, False
    if not origin:
        import gpa_cutoff
        cut = gpa_cutoff.rule(label, rules)
        if cut and not (profile_first and answers.pause_kind(label, rules)):
            return Match("profile:gpa", cut["answer"])
    if profile_first and isinstance(rules, answers.Classic):
        rule = answers.find(label, rules)  # same first match as answer_for (R1: always-pause subjects answered only by own rules)
        if rule is None:
            return None
        if origin:
            n = next((i for i, r in enumerate(rules) if r is rule), 0) + 1
            return Match(f"{origin}:{n}", str(rule["answer"]))
        mine = (profile or {}).get("answers") or []
        for k, own in enumerate(mine):
            if own is rule:
                return Match(f"answers:{k + 1}", str(rule["answer"]))
        n = next((i for i, r in enumerate(rules) if r is rule), 0) + 1
        return Match(f"builtin:{n}", str(rule["answer"]))
    if profile_first:
        rule = answers.find(label, rules)
        if rule is None:
            return None
        src = rule.get("source")
        if src == "profile":
            own = [r for r in rules if r.get("source") == "profile"]
            n = next((i for i, r in enumerate(own) if r is rule), 0) + 1
            return Match(f"{origin or 'answers'}:{n}", str(rule["answer"]))
        n = next((i for i, r in enumerate(rules) if r is rule), 0) + 1
        return Match(f"builtin:{n}", str(rule["answer"]))
    for i, r in enumerate(rules):
        if re.search(r["match"], label, re.I | re.M):
            if origin:
                return Match(f"{origin}:{i + 1}", str(r["answer"]))
            mine = (profile or {}).get("answers") or []
            for k, own in enumerate(mine):
                if own is r:
                    return Match(f"answers:{k + 1}", str(r["answer"]))
            return Match(f"builtin:{i + 1}", str(r["answer"]))
    return None


# ---------- reading the page ----------

# Every visible box with its label and current value. Changes between two snapshots are what a filler set.
# label_js is generic.LABEL_JS (an arrow function source).
SNAPSHOT_JS = r"""() => {
  const labelOf = __LABEL__;
  const out = [], seen = {};
  document.querySelectorAll('input, select, textarea').forEach(el => {
    const t = (el.type || '').toLowerCase();
    if (['hidden', 'file', 'button', 'submit', 'reset', 'image', 'radio', 'checkbox'].includes(t)) return;
    if (!el.getClientRects().length) return;
    let label = ''; try { label = labelOf(el) || ''; } catch (e) {}
    label = label.replace(/\s+/g, ' ').trim();
    const base = el.id || el.name || label;
    seen[base] = (seen[base] || 0) + 1;
    const value = el.tagName === 'SELECT' ? (el.options[el.selectedIndex] ? el.options[el.selectedIndex].text : '') : el.value;
    out.push({key: base + '#' + seen[base], label, value: value || '', kind: el.tagName === 'SELECT' ? 'select'
      : el.tagName === 'TEXTAREA' ? 'textarea' : t === 'password' ? 'password' : /date|month/.test(t) ? 'date' : 'text'});
  });
  return out;
}"""

# Checked radios: id -> question and option text (same grouping idea as workday.RADIO_JS, but for the ones that ARE checked)
RADIOS_JS = r"""() => {
  const out = [];
  document.querySelectorAll('input[type=radio]').forEach(r => {
    if (!r.checked) return;
    let g = r.closest('fieldset') || r.closest('[data-automation-id^="formField"]');
    const radios = g ? [...g.querySelectorAll('input[type=radio]')]
      : (r.name ? [...document.querySelectorAll('input[type=radio]')].filter(x => x.name === r.name) : [r]);
    if (!g) {
      g = r.parentElement;
      while (g && g.parentElement && !radios.every(x => g.contains(x))) g = g.parentElement;
      const optText = radios.map(x => (x.labels && x.labels[0] ? x.labels[0].innerText : '')).join('');
      const extra = n => (n.innerText || '').replace(/\s/g, '').length - optText.replace(/\s/g, '').length;
      for (let i = 0; i < 3 && g.parentElement && extra(g) < 5; i++) g = g.parentElement;
    }
    const lab = x => { const l = x.labels && x.labels[0] || document.querySelector(`label[for="${x.id}"]`); return l ? l.innerText : ''; };
    out.push({key: r.id || r.name + '|' + lab(r), q: (g.querySelector('legend') || g).innerText, label: lab(r),
              ids: radios.map(x => x.id), labels: radios.map(lab)});
  });
  return out;
}"""


def snapshot(page, label_js):
    try:
        return page.evaluate(SNAPSHOT_JS.replace("__LABEL__", label_js))  # no eval(): strict-CSP pages refuse it
    except Exception:
        return []


def changed(before, after):
    """Boxes in `after` whose value is new or different from `before` (same key)."""
    old = {b["key"]: b["value"] for b in before}
    return [a for a in after if str(a["value"]).strip() and a["value"] != old.get(a["key"], "")]


def checked_radios(page):
    try:
        return page.evaluate(RADIOS_JS)
    except Exception:
        return []


def newly_checked(before, after):
    was = {b["key"] for b in before}
    return [a for a in after if a["key"] not in was]


def outline_setting(profile):
    """R15: confidence_outlines in profile.yaml. False when absent; ValueError when it isn't true / false."""
    v = (profile or {}).get("confidence_outlines")
    if v is None:
        return False
    if not isinstance(v, bool):
        raise ValueError("confidence_outlines in profile.yaml must be true or false.")
    return v
