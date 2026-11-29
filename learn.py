"""T8: learn the answers a person types by hand at a pause.

generic.pause() takes a snapshot of the form before and after the person works on it (capture), and
note_changes() keeps the boxes they filled or changed as suggestions in learn_pending.json. Nothing is
ever saved into profile.yaml on its own: the web app shows the suggestions after the run and each one
needs the person's click (save). A saved rule goes through web.save_profile (YAML + regex checks, backup
to profile.yaml.bak), and never while that person has a run going.

A rule that matches the wrong question could make HandsOff give a wrong answer, so rules are cautious:
  - the regex must match its own question and none of the other questions seen so far (labels_seen)
  - never offered: password / ID boxes, file boxes, boxes the profile fills by itself (name, email, school...),
    questions about previous applications, referrals or criminal history
  - an answer over 300 characters is offered as an essay, not a text answer
Does not import paths.py or generic.py at import time (web.py loads this through webext).
"""
import hashlib
import json
import os
import re
from datetime import datetime, timezone
from urllib.parse import urlparse

import yaml

import answers

PENDING = "learn_pending.json"
MAX_ITEMS = 200
MAX_LABELS = 500
ESSAY_LEN = 300
BLOCKS = ("answers", "text_answers", "essays")

STOP = set("""a an the of to in on at for and or is are was were be been being do does did you your yours we our us i my me
have has had will would can could should shall may might please if any with this that these those as by from it its what
which who whom how when where why select choose enter provide required optional ever currently following below above
answer question field not than then there their they them his her him she he also other such each both all some more most
about into over under between during before after""".split())

# questions a learned rule must never answer: legal truthfulness, and secrets / identity numbers
NEVER_LABEL = re.compile(r"social security|\bssn\b|birth|passport|tax id|national id|driver|licen[sc]e number|"
                         r"bank|routing|account number|credit card|\bcvv\b|"
                         r"criminal|convict|felon|arrest|charge|misdemeanor|lawsuit|disciplin|sanction|bankrupt", re.I)

# generic.fill_text only fills plain text boxes from TEXT_FIELDS (name, email, school...), not from
# text_answers:, so a learned rule for a one-line text box would never be used. Textareas, dropdowns and
# radios do use rules. Switch this on if fill_text ever answers from text_answers:.
FILLS_TEXT_INPUTS = False

# ---------- reading the page ----------

CAPTURE_JS = r"""(LABEL) => {
  const lab = eval(LABEL);
  const clean = s => (s || '').replace(/\s+/g, ' ').trim();
  const secret = e => e.type === 'password' || /pass ?word|pass ?code|pass ?phrase|passwd|\bpwd\b|\bpin\b|\bpin ?code\b/i.test(
    [lab(e), ...[...(e.labels || [])].map(l => l.innerText), e.name, e.id,
     ...['autocomplete', 'placeholder', 'aria-label'].map(a => e.getAttribute(a))]
      .join(' | ').replace(/([a-z0-9])([A-Z])/g, '$1 $2').replace(/[_\-\[\].]+/g, ' '));
  const shown = e => e.offsetParent !== null || e.getClientRects().length > 0;
  const out = [], seenGroups = new Set();
  document.querySelectorAll('input,select,textarea').forEach(e => {
    const t = (e.type || '').toLowerCase();
    if (['hidden', 'file', 'button', 'submit', 'reset', 'image', 'checkbox'].includes(t)) return;
    if (t === 'radio') {
      const gkey = e.name || e.id;
      if (!gkey || seenGroups.has(gkey)) return;
      seenGroups.add(gkey);
      const radios = [...document.querySelectorAll('input[type=radio]')].filter(x => x.name === e.name);
      if (!radios.some(x => shown(x) || (x.labels && x.labels[0] && shown(x.labels[0])))) return;
      let g = e.closest('fieldset');
      if (!g) { g = e.parentElement;
        while (g && g.parentElement && !radios.every(x => g.contains(x))) g = g.parentElement;
        for (let i = 0; i < 3 && g && g.parentElement && clean(g.innerText).length < 5 + radios.length * 3; i++) g = g.parentElement; }
      const optLabel = x => { const l = (x.labels && x.labels[0]) || document.querySelector(`label[for="${CSS.escape(x.id)}"]`); return clean(l ? l.innerText : x.value); };
      const on = radios.find(x => x.checked);
      const lg = g && g.querySelector('legend');
      out.push({key: e.name, kind: 'radio', label: clean(lg ? lg.innerText : (g ? g.innerText : '')).slice(0, 300),
                value: on ? optLabel(on) : '', options: radios.map(optLabel).slice(0, 15), secret: false});
      return;
    }
    if (!shown(e)) return;
    const base = {key: e.name || e.id || '', label: clean(lab(e)).slice(0, 300), secret: secret(e)};
    if (base.secret) { out.push({...base, kind: 'text', value: e.value ? '(hidden)' : ''}); return; }
    if (e.tagName === 'SELECT') {
      const o = e.options[e.selectedIndex];
      out.push({...base, kind: 'select', value: o && o.value !== '' ? clean(o.text) : '',
                options: [...e.options].slice(0, 15).map(x => clean(x.text))});
    } else if (e.tagName === 'TEXTAREA') {
      out.push({...base, kind: 'textarea', value: (e.value || '').slice(0, 3000)});
    } else if (e.getAttribute('role') === 'combobox') {
      // react-select style dropdown: the chosen answer is drawn next to the box, the input stays empty
      let n = e, v = e.value || '';
      for (let i = 0; i < 5 && !v && n.parentElement; i++) { n = n.parentElement;
        const s = n.querySelector('[class*="singleValue"],[class*="single-value"]'); if (s) v = clean(s.innerText); }
      out.push({...base, kind: 'select', value: v});
    } else {
      out.push({...base, kind: 'text', value: (e.value || '').slice(0, 3000)});
    }
  });
  return {url: location.href, fields: out};
}"""


def capture(page):
    """What the person can see and type on the page now: [{key, label, kind, value, options?}]. Never raises."""
    try:
        import generic
        data = page.evaluate(CAPTURE_JS, generic.LABEL_JS)
        data["url"] = page.url
        return data
    except Exception:
        return {"url": "", "fields": []}


# ---------- text helpers ----------

def norm(text):
    """Label used to compare questions: lower case, no star, no 'required', single spaces."""
    t = str(text or "").lower()
    t = re.sub(r"\(?\brequired\b\)?|\*", " ", t)
    t = re.sub(r"[^\w]+", " ", t)
    return " ".join(t.split())


def clean_label(label, options=()):
    t = " ".join(str(label or "").split())
    for o in sorted((o for o in options or () if o), key=len, reverse=True):  # radio groups: the question only
        t = re.sub(r"(?<!\w)" + re.escape(o) + r"(?!\w)", " ", t, flags=re.I)
    t = re.sub(r"\(?\brequired\b\)?|\*", " ", t, flags=re.I)
    return " ".join(t.split())[:200]


def _same_path(a, b):
    try:
        return urlparse(a or "").path.rstrip("/") == urlparse(b or "").path.rstrip("/") and bool(a and b)
    except Exception:
        return False


def _words(label):
    seen, out = set(), []
    for w in re.findall(r"[a-z0-9]+", str(label).lower()):
        if (len(w) >= 3 or w.isdigit()) and w not in STOP and w not in seen:
            seen.add(w)
            out.append(w)
    return out


def _pick(words, k):
    """The k longest words (earlier wins a tie), back in label order."""
    ranked = sorted(range(len(words)), key=lambda i: (-len(words[i]), i))[:k]
    return [words[i] for i in sorted(ranked)]


def _hits(match, label, others):
    """Other known questions this pattern would also match."""
    try:
        rx = re.compile(match, re.I | re.M)
    except re.error:
        return []
    mine = norm(label)
    return [o for o in others if norm(o) != mine and rx.search(o)]


def rule_for(label, others=()):
    """A cautious pattern for this question: its 2 to 5 most distinctive words, in label order, joined with
    .{0,40}. Returns {match, words, ok, reason, hits}. ok is False when it can't be told apart from other
    questions seen (then the person must edit it) or there are too few distinctive words."""
    words = _words(label)
    if not words:
        return {"match": "", "words": 0, "ok": False, "reason": "No distinctive words in this question.", "hits": []}
    best = None
    for k in range(min(2, len(words)), min(5, len(words)) + 1):
        picked = _pick(words, k)
        match = ".{0,40}".join(re.escape(w) for w in picked)
        if not re.search(match, label, re.I | re.M):
            continue  # words too far apart to match their own question
        hits = _hits(match, label, others)
        best = {"match": match, "words": len(picked), "hits": hits}
        if not hits:
            break
    if best is None:
        return {"match": "", "words": 0, "ok": False, "reason": "Couldn't build a pattern that matches the question.", "hits": []}
    if best["hits"]:
        best.update(ok=False, reason="This pattern would also match other questions. Edit it to be more specific.")
    elif best["words"] < 2:
        best.update(ok=False, reason="Only one distinctive word. Edit the pattern to be more specific.")
    else:
        best.update(ok=True, reason="")
    return best


# A saved rule is checked against these too, not only against the questions seen so far (which can be
# few or none on the first pause). SENSITIVE: a learned rule must never answer them (a profile rule also
# wins for conviction / applied / referral questions, so a broad "have you ever" = "No" would answer them).
# COMMON: everyday questions; a pattern that matches 3 or more of them is too broad to be about one question.
SENSITIVE = (
    "Have you ever been convicted of a felony or misdemeanor?",
    "Do you have any pending criminal charges?",
    "Have you ever been arrested?",
    "What is your Social Security number?",
    "What is your date of birth?",
    "Have you previously applied to this company?",
    "Were you referred by a current employee?",
    "Have you ever worked for this company before?",
    "Enter your bank account and routing number",
    "Create a password",
)
COMMON = (
    "Are you legally authorized to work in the United States?",
    "Will you now or in the future require visa sponsorship?",
    "Are you willing to relocate?",
    "How did you hear about this position?",
    "What is your expected graduation date?",
    "Are you at least 18 years of age?",
    "What is your gender?",
    "Are you a protected veteran?",
    "Do you have a disability?",
    "Which office location do you prefer?",
    "Are you comfortable working in the office five days a week?",
    "What is your desired start date?",
)


def _too_broad(rx, label):
    """The reason this compiled pattern is too broad, or ''."""
    mine = norm(label)
    if rx.search(""):
        return "The pattern matches every question. Make it more specific."
    bad = [q for q in SENSITIVE if norm(q) != mine and rx.search(q)]
    if bad:
        return f"The pattern would also answer a sensitive question: {bad[0]}"
    if sum(1 for q in COMMON if norm(q) != mine and rx.search(q)) >= 3:
        return "The pattern matches many different questions. Make it more specific."
    return ""


def _keyword_hits(words, label, others):
    """Other known questions (and the sensitive / common ones) a keywords essay would also answer."""
    import essays
    mine = norm(label)
    pool = list(others) + list(SENSITIVE)
    return [o for o in pool if norm(o) != mine and words and all(essays._keyword_hit(w, o) for w in words)]


def check_match(match, label, others=()):
    """Raises ValueError unless the pattern is valid, matches this question and no other seen question,
    and isn't broad enough to answer a sensitive or many common questions."""
    match = str(match or "").strip()
    if not match:
        raise ValueError("The pattern is empty.")
    if len(match) > 300:
        raise ValueError("The pattern is too long.")
    try:
        rx = re.compile(match, re.I | re.M)
    except re.error as e:
        raise ValueError(f"The pattern is broken: {e}")
    if not rx.search(label):
        raise ValueError("The pattern doesn't match its own question.")
    hits = _hits(match, label, others)
    if hits:
        raise ValueError(f"The pattern also matches another question: {hits[0][:80]}")
    broad = _too_broad(rx, label)
    if broad:
        raise ValueError(broad)


# ---------- the pending file ----------

def _path(directory):
    return os.path.join(str(directory), PENDING)


def load(directory):
    try:
        with open(_path(directory), encoding="utf-8") as f:
            data = json.load(f)
        items = [i for i in data.get("items", []) if isinstance(i, dict) and i.get("id")]
        labels = [l for l in data.get("labels", []) if isinstance(l, str)]
        return {"items": items, "labels": labels}
    except (OSError, ValueError, AttributeError):
        return {"items": [], "labels": []}


def _write(directory, data):
    data = {"items": data["items"][-MAX_ITEMS:], "labels": data["labels"][-MAX_LABELS:]}
    tmp = _path(directory) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1, ensure_ascii=False)
    os.replace(tmp, _path(directory))


def _by_keywords(item):
    """True when this item is saved as a keywords essay (see _entry)."""
    return item.get("block") == "essays" and bool(item.get("keywords")) and not item.get("use_match")


def evaluate(item, labels):
    """Fresh ok / reason / hits for a stored item against every question seen so far."""
    others = [l for l in labels if norm(l) != norm(item.get("label"))]
    if _by_keywords(item):  # what gets saved is the keywords, so check those, not the pattern
        hits = _keyword_hits(item["keywords"], item.get("label", ""), others)
        if hits:
            return {"ok": False, "reason": f"These keywords would also match another question: {hits[0][:80]}", "hits": hits}
        return {"ok": True, "reason": "", "hits": []}
    try:
        check_match(item.get("match"), item.get("label", ""), others)
    except ValueError as e:
        return {"ok": False, "reason": str(e), "hits": _hits(item.get("match", ""), item.get("label", ""), others)}
    if item.get("words", 2) < 2:
        return {"ok": False, "reason": "Only one distinctive word. Edit the pattern to be more specific.", "hits": []}
    return {"ok": True, "reason": "", "hits": []}


# ---------- noticing what the person did ----------

def _profile():
    try:
        import paths
        return paths.ACTIVE.load_profile()
    except (Exception, SystemExit):
        return {}


def _matching_rule(label, profile, kind):
    """(answer, source) of the rule the run already has for this question, else (None, None).
    kind: 'choice' = dropdowns and radios (built-ins + answers:), 'text' = text_answers:."""
    import answers
    import generic
    if kind == "text":
        pool = answers.build([], profile.get("text_answers") or []) if answers.enabled(profile) else (profile.get("text_answers") or [])
        profile_part = profile.get("text_answers") or []
    else:
        pool = generic.rules_for(profile)
        profile_part = profile.get("answers") or []
    if isinstance(pool, answers.Classic):
        rule = answers.find(label, pool)
        return (str(rule["answer"]), "profile" if id(rule) in pool.own else "builtin") if rule else (None, None)
    if isinstance(pool, answers.ProfileFirst):
        rule = answers.find(label, pool)
        return (str(rule["answer"]), "profile" if rule["source"] == "profile" else "builtin") if rule else (None, None)
    for r in pool:
        if re.search(str(r["match"]), label, re.I | re.M):
            return str(r["answer"]), ("profile" if r in profile_part else "builtin")
    return None, None


def _profile_covers(label, profile):
    """True when the profile already fills a box with this label by itself (name, email, school, ...)."""
    import generic
    import profile_fields
    if any(re.search(rx, label, re.I) for rx, _ in generic.TEXT_FIELDS):
        return True
    try:
        return profile_fields.text_field(label, profile)[0] is not None
    except Exception:
        return False


def _settings(profile):
    """The profile's never_answer / allow_auto (R1), or None when they are invalid (the run refuses those anyway)."""
    import answers
    try:
        return answers.settings(profile)
    except ValueError:
        return None


def _never(label, never=None):
    import answers
    return bool(NEVER_LABEL.search(label) or answers.guarded(label) or answers.CONVICTION.search(label)
                or answers.pause_kind(label, None) or (never is not None and answers.pause_kind(label, never)))


def _item(field, label, value, profile, labels):
    import essays
    kind_field = field["kind"]
    text = kind_field in ("text", "textarea")
    long = text and len(value) > ESSAY_LEN
    old, source = (None, None)
    if long:
        found = essays.find(label, profile)
        if found:
            if norm(found.get("answer")) == norm(value):
                return None
            old, source = str(found["answer"]), "profile"
    else:
        old, source = _matching_rule(label, profile, "text" if text else "choice")
        if old is not None and norm(old) == norm(value):
            return None  # the rules already give this answer
    others = [l for l in labels if norm(l) != norm(label)]
    built = rule_for(label, others)
    item = {
        "id": hashlib.sha1(norm(label).encode()).hexdigest()[:10],
        "kind": "essay" if long else ("override" if old is not None else "answer"),
        "block": "essays" if long else ("text_answers" if text else "answers"),
        "field": kind_field, "label": label, "answer": value,
        "match": built["match"], "words": built["words"], "ok": built["ok"], "reason": built["reason"],
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    if field.get("options"):
        item["options"] = field["options"]
    if old is not None:
        item.update(old_answer=old[:300], old_source=source)
    if long and old is None:  # an override is saved as a pattern: in essays.find a pattern beats keywords
        item["keywords"] = _pick(_words(label), 3)
    return item


def note_changes(directory, before, after, url=None, profile=None):
    """Compare two capture() results taken around a pause and keep what the person typed or picked as
    suggestions. Returns the new items. Never saves a rule."""
    if not isinstance(before, dict) or not isinstance(after, dict):
        return []
    if not _same_path(before.get("url") or url, after.get("url") or url):
        return []  # a different page: the form changed under the person, nothing to compare
    profile = profile if profile is not None else _profile()
    data = load(directory)
    seen = {norm(l) for l in data["labels"]}
    for f in after.get("fields", []):
        lab = clean_label(f.get("label"), f.get("options"))
        if lab and norm(lab) not in seen:
            seen.add(norm(lab))
            data["labels"].append(lab)
    old_by_key = {}
    for f in before.get("fields", []):
        old_by_key[f.get("key") or "label:" + norm(clean_label(f.get("label"), f.get("options")))] = f
    new = []
    for f in after.get("fields", []):
        try:
            if f.get("secret") or f.get("kind") not in ("text", "textarea", "select", "radio"):
                continue
            if f.get("kind") == "text" and not FILLS_TEXT_INPUTS:
                continue
            value = " ".join(str(f.get("value") or "").split()) if f.get("kind") != "textarea" else str(f.get("value") or "").strip()
            label = clean_label(f.get("label"), f.get("options"))
            if not value or value == "(hidden)" or not label:
                continue
            key = f.get("key") or "label:" + norm(label)
            prev = old_by_key.get(key)
            if prev is not None and str(prev.get("value") or "").strip() == str(f.get("value") or "").strip():
                continue  # untouched, or filled before the pause
            if _never(label, _settings(profile)) or (f["kind"] in ("text", "textarea") and _profile_covers(label, profile)):
                continue
            item = _item(f, label, value, profile, data["labels"])
            if item:
                new.append(item)
        except Exception:
            continue
    if new:
        ids = {i["id"] for i in new}
        data["items"] = [i for i in data["items"] if i["id"] not in ids] + new
    if new or data["labels"]:
        _write(directory, data)
    return new


# ---------- saving into profile.yaml (as text, so comments and order survive) ----------

def _quote(s):
    return json.dumps(str(s), ensure_ascii=False)


def _entry(item, indent):
    pad = " " * indent
    sub = pad + "  "
    if item["block"] == "essays":
        kws = "[" + ", ".join(_quote(k) for k in item.get("keywords") or []) + "]"
        if item.get("use_match") or not item.get("keywords"):
            head = f"{pad}- match: {_quote(item['match'])}\n"
        else:
            head = f"{pad}- keywords: {kws}\n"
        return head + f"{sub}answer: {_quote(item['answer'])}\n"
    return f"{pad}- match: {_quote(item['match'])}\n{sub}answer: {_quote(item['answer'])}\n"


def _block_span(lines, key):
    """(key line index, index after the last content line of the block), or None."""
    start = next((i for i, l in enumerate(lines) if re.match(rf"{key}\s*:", l)), None)
    if start is None:
        return None
    last = start
    for i in range(start + 1, len(lines)):
        l = lines[i]
        if not l.strip() or l.lstrip().startswith("#"):
            continue
        if l[0] not in " \t-":
            break  # next top-level key
        last = i
    return start, last + 1


def insert_entries(raw, block, items, top=False):
    """Add items to the top-level list `block` in profile.yaml text. Everything else stays byte for byte."""
    if not items:
        return raw
    lines = raw.splitlines(keepends=True)
    if lines and not lines[-1].endswith("\n"):
        lines[-1] += "\n"
    span = _block_span(lines, block)
    if span is None:
        text = "".join(_entry(i, 2) for i in items)
        sep = "" if not lines or not lines[-1].strip() else "\n"
        return "".join(lines) + f"{sep}{block}:\n{text}"
    start, end = span
    head = lines[start]
    inline = head.split(":", 1)[1].split("#", 1)[0].strip()
    if inline in ("[]", "~", "null"):
        comment = ("  #" + head.split("#", 1)[1].rstrip("\n")) if "#" in head else ""
        lines[start] = f"{block}:{comment}\n"
    elif inline:
        raise ValueError(f"{block}: in profile.yaml is written on one line. Open Profile & answers and put one rule per line, then save again.")
    indent = 2
    for l in lines[start + 1:end]:
        m = re.match(r"(\s*)-\s", l)
        if m:
            indent = len(m.group(1))
            break
    text = "".join(_entry(i, indent) for i in items)
    at = start + 1 if top else end
    lines.insert(at, text)
    return "".join(lines)


def _check_result(before, raw, todo):
    """The edited text must read back as the old profile plus exactly the new entries, in place. Catches a
    block insert_entries didn't recognise (quoted key, byte order mark: a second answers: key would hide
    the first) and answers YAML would read differently than typed."""
    try:
        after = yaml.safe_load(raw)
    except yaml.YAMLError:
        after = None
    ok = isinstance(after, dict) and all(before.get(k) == after.get(k) for k in set(before) | set(after) if k not in BLOCKS)
    for block in BLOCKS:
        if not ok:
            break
        mine = [i for i in todo if i["block"] == block]
        new = [yaml.safe_load(_entry(i, 0))[0] for i in mine]
        if any(e.get("answer") != str(i["answer"]) for e, i in zip(new, mine)):
            ok = False  # a character YAML reads as something else (NEL, C1 controls)
            break
        first = [i["kind"] == "override" or (block == "essays" and bool(i.get("old_answer"))) for i in mine]
        top = [e for e, f in zip(new, first) if f]
        end = [e for e, f in zip(new, first) if not f]
        ok = (after.get(block) or []) == top + list(before.get(block) or []) + end
    if not ok:
        raise ValueError("Not saved. HandsOff couldn't add these answers to profile.yaml safely. "
                         "Add them in Profile & answers instead.")


def _view(web, name):
    d = web.folder(name)
    data = load(d)
    items = []
    for i in data["items"]:
        items.append({**i, **evaluate(i, data["labels"])})
    return d, data, items


def handle_list(web, name, args):
    _, _, items = _view(web, name)
    return {"items": items, "count": len(items)}


def handle_ignore(web, name, args):
    ids = {str(i) for i in (args.get("ids") or [])}
    with web.LOCK:
        web.check_idle(name)
        d = web.folder(name)
        data = load(d)
        data["items"] = [i for i in data["items"] if i["id"] not in ids]
        _write(d, data)
    return handle_list(web, name, {})


def handle_test(web, name, args):
    """A candidate pattern against the question it came from and every other question seen so far."""
    data = load(web.folder(name))
    match, label = str(args.get("match") or "").strip(), str(args.get("label") or "")
    out = {"valid": False, "matches_own": False, "hits": [], "error": ""}
    if not match or len(match) > 300:
        out["error"] = "The pattern is empty." if not match else "The pattern is too long."
        return out
    try:
        rx = re.compile(match, re.I | re.M)
    except re.error as e:
        out["error"] = f"The pattern is broken: {e}"
        return out
    broad = _too_broad(rx, label)
    if broad:
        out["error"] = broad
        return out
    out.update(valid=True, matches_own=bool(rx.search(label)), hits=_hits(match, label, data["labels"])[:5])
    return out


def handle_save(web, name, args):
    """Save the items the person picked: {items: [{id, match?, answer?}]}. All or nothing."""
    picked = args.get("items")
    if not isinstance(picked, list) or not picked:
        raise ValueError("Nothing was picked.")
    with web.LOCK:
        web.check_idle(name)  # a run saves its own copy of the profile files; wait for it
        d = web.folder(name)
        data = load(d)
        by_id = {i["id"]: i for i in data["items"]}
        todo = []
        for p in picked:
            item = by_id.get(str(p.get("id")))
            if item is None:
                raise ValueError("One of these answers is no longer in the list. Reload and try again.")
            item = dict(item)
            if "answer" in p:
                item["answer"] = str(p["answer"])
            edited = "match" in p and str(p["match"]).strip() != item["match"]
            if edited:
                item["match"] = str(p["match"]).strip()
                item["use_match"] = True
            elif not evaluate(item, data["labels"])["ok"]:
                raise ValueError(f"Not saved. {item['label'][:60]}: {evaluate(item, data['labels'])['reason']}")
            if not str(item["answer"]).strip():
                raise ValueError("An answer is empty.")
            others = [l for l in data["labels"] if norm(l) != norm(item["label"])]
            if _by_keywords(item):
                hits = _keyword_hits(item["keywords"], item["label"], others)
                if hits:
                    raise ValueError(f"Not saved. {item['label'][:60]}: these keywords would also match: {hits[0][:80]}")
            else:
                check_match(item["match"], item["label"], others)
            todo.append(item)
        raw = (d / "profile.yaml").read_text(encoding="utf-8")
        try:
            prof = yaml.safe_load(raw) or {}
            first = answers.enabled(prof)
        except (yaml.YAMLError, ValueError, AttributeError):
            raise ValueError("Not saved. profile.yaml has a mistake. Fix it in Profile & answers first.")
        for item in todo:
            if item["kind"] == "override" and item["block"] == "answers" and item.get("old_source") == "builtin" and not first:
                raise ValueError(f"Not saved. HandsOff's own answer for \"{item['label'][:60]}\" comes first. "
                                 "Turn on profile_answers_first in Profile & answers to change it.")
        for block in BLOCKS:
            for top in (False, True):
                group = [i for i in todo if i["block"] == block and bool(i["kind"] == "override" or (block == "essays" and i.get("old_answer"))) == top]
                raw = insert_entries(raw, block, group, top=top)
        _check_result(prof, raw, todo)
        web.save_profile(name, raw)  # YAML + regex checks, profile.yaml.bak
        saved = {i["id"] for i in todo}
        data["items"] = [i for i in data["items"] if i["id"] not in saved]
        _write(d, data)
    out = handle_list(web, name, {})
    out["saved"] = len(todo)
    return out
