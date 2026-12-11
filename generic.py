"""Fills any standard web application form (Phenom career sites like careers.truist.com, and most others)
by reading each field's label. Pauses for anything it can't answer, stops at Submit."""
import re
from pathlib import Path
import paths

import answers
import blank_fields
import gpa_cutoff
import profile_fields
import essays
import placeholders
import learn
import live_thumb
import richtext
import assessments
import dates
import experience
import file_limits
import resume_pick
import greenhouse_upload
import filled
import icims_auth
import progress
from workday import ask_human, answer_for, fill_radios, best_option, signature as step_heading
from workday import SOURCE_QUESTION, best_sources, word_re
import workday


# Questions workday.rules_for's "graduation year" rule misses, e.g. iCIMS (Susquehanna):
# "What year did you (or will you) graduate from your most recent degree program?"
GRAD_YEAR_Q = r"\byear\b.{0,40}\bgraduat|\bgraduat\w*.{0,30}\byear\b"


def rules_for(profile):
    """workday.rules_for, a wider graduation-year rule, then the optional profile fields (profile_fields.py),
    then answers.guard (R1: questions that always pause; a Classic list when profile_answers_first is off)."""
    rules = workday.rules_for(profile)
    if profile.get("grad_year"):
        rule = {"match": GRAD_YEAR_Q, "answer": str(profile["grad_year"])}
        if isinstance(rules, answers.ProfileFirst):
            rules = answers.ProfileFirst(list(rules) + [{**rule, "source": "builtin"}])
        else:
            rules = list(rules) + [rule]
    return answers.guard(profile_fields.add_rules(rules, profile), profile)  # R1: always-pause settings, last

LABEL_JS = """el => {
  const t = x => (x || '').trim();
  if (el.id) { const l = document.querySelector(`label[for="${CSS.escape(el.id)}"]`); if (l && t(l.innerText)) return l.innerText; }
  if (el.getAttribute('aria-label')) return el.getAttribute('aria-label');
  const lb = el.getAttribute('aria-labelledby');
  if (lb) { const x = lb.split(' ').map(i => (document.getElementById(i) || {}).innerText || '').join(' '); if (t(x)) return x; }
  let n = el;
  for (let i = 0; i < 5; i++) {
    n = n.parentElement; if (!n) break;
    const l = n.querySelector('label, legend, [class*="label"]');
    if (l && !l.contains(el) && t(l.innerText)) return l.innerText;
  }
  return el.name || el.placeholder || '';
}"""

TEXT_FIELDS = [
    (r"first name|given name", "first_name"),
    (r"last name|family name|surname", "last_name"),
    (r"e-?mail", "email"),
    (r"full (legal )?name|^\s*signature|e-?signature", "full_name"),
    (r"^(?!.*ext).*(phone|mobile)", "phone"),
    (r"address( line)? ?1|street", "address1"),
    (r"mailing address|full address|home address|current address|permanent address|^\W*address\W*$", "_full_address"),
    (r"\bcity\b", "city"),
    (r"^(?!.*exten).*(zip|postal)", "postal_code"),
    (r"school|university|college|institution", "school"),
    (r"\bgpa\b|grade point|overall result", "gpa"),
    (r"linked ?in", "linkedin_url"),
    (r"^\W*(discipline|major|field of study|area of study)\W*$", "major"),
    (r"preferred (first )?name|nick ?name", "first_name"),
]

# Empty dropdown text: "Select...", "Please choose", "-- ... --", "— Make a Selection —" (iCIMS), blank
PLACEHOLDER = re.compile(r"^[\s\-\u2012-\u2015]*(please (select|choose).*|select.*|choose.*|make a (selection|choice).*|--.*)?\s*$", re.I)


TEXT_INPUTS = ('input:not([type]), input[type="text"], input[type="email"], input[type="tel"], '
               'input[type="search"], input[role="combobox"]')


OPTION_SEL = ('[role="option"]:visible, [role="listbox"] li:visible, ul[class*="suggest"] li:visible, '
              'li[class*="option"]:visible, [class*="list-item"]:visible, [class*="dropdown"] li:visible')


def pick_suggestion(page, value, el=None):
    """Type-ahead boxes show a list after typing. Click the best match; if that doesn't take, use the keyboard."""
    page.wait_for_timeout(1500)
    opts = page.locator(OPTION_SEL)
    n = min(opts.count(), 40)
    target = None
    if n:
        texts = [opts.nth(i).inner_text().strip() for i in range(n)]
        choice = pick_option([(None, "")] + [(i, t) for i, t in enumerate(texts)], value)
        if choice is None:
            words = [w.lower() for w in re.findall(r"[A-Za-z]{4,}", value)]
            scores = [sum(w in t.lower() for w in words) for t in texts]
            if words and max(scores) > 0:
                choice = scores.index(max(scores))
            else:
                choice = next((i for i, t in enumerate(texts) if t.lower().startswith("other")), None)
        if choice is not None:
            target = opts.nth(choice)
    if target is not None:
        try:
            target.scroll_into_view_if_needed()
            target.click(timeout=3000)
            page.wait_for_timeout(600)
        except Exception:
            target = None
    still_open = el is not None and el.get_attribute("aria-expanded") == "true"
    if target is None or still_open:
        if el is not None:
            el.focus()
        page.keyboard.press("ArrowDown")
        page.wait_for_timeout(200)
        page.keyboard.press("Enter")
        page.wait_for_timeout(600)
    page.keyboard.press("Tab")  # close the list


def is_typeahead(el):
    return bool(el.get_attribute("role") == "combobox" or el.get_attribute("aria-autocomplete")
                or el.get_attribute("aria-haspopup") in ("listbox", "true") or el.get_attribute("list"))


# school / major only from a short label like "School*": "Are you attending university on an F-1 visa?" is a question
SHORT_ONLY = {"school", "major"}


def full_address(profile):
    tail = " ".join(str(profile.get(k) or "") for k in ("state", "postal_code")).strip()
    parts = [str(profile.get(k) or "").strip() for k in ("address1", "city")] + [tail]
    return ", ".join(x for x in parts if x)


def profile_field(label, profile):
    """(value, key) from TEXT_FIELDS for this label, or (None, None)."""
    for pat, key in TEXT_FIELDS:
        if not re.search(pat, label, re.I):
            continue
        if key in SHORT_ONLY and ("?" in label or len(" ".join(label.split())) > 40):
            continue
        value = full_address(profile) if key == "_full_address" else profile.get(key)
        if value:
            return str(value), key
    return profile_fields.text_field(label, profile)  # middle name, pronouns, minor, skills...


# ---------- React-style dropdowns (Greenhouse job-boards, many others): an <input role=combobox> inside a
# "...__control" box. The answer is picked from the list; the typed text never counts and the input stays
# empty after a pick, so "chosen" is read from the single-value box instead. ----------

RS_CONTROL = '[class*="__control"], [class*="-control"]'
RS_JS = r"""el => {
  const c = el.closest('[class*="__control"], [class*="-control"]');
  if (!c || c === el || el.getAttribute('role') !== 'combobox') return null;
  // react-select v5 wraps its input in a data-value box; older ones have a value container
  if (!(el.parentElement && el.parentElement.hasAttribute('data-value'))
      && !c.querySelector('[class*="value-container"], [class*="ValueContainer"]')) return null;
  return !!c.querySelector('[class*="single-value"], [class*="singleValue"], [class*="multi-value"], [class*="multiValue"]');
}"""
RS_MULTI_JS = r"""el => { const c = el.closest('[class*="__control"], [class*="-control"]');
  return !!(c && c.querySelector('[class*="value-container--is-multi"], [class*="ValueContainer--isMulti"], [class*="--is-multi"]')); }"""
RS_VALUE_JS = r"""el => { const c = el.closest('[class*="__control"], [class*="-control"]');
  const v = c && c.querySelector('[class*="single-value"], [class*="singleValue"]'); return v ? v.innerText : ''; }"""
RS_OPTIONS = ('[class*="__menu"] [class*="__option"]:visible, [class*="-menu"] [class*="-option"]:visible, '
              '[role="listbox"] [role="option"]:visible')

# "School*", "Discipline*", "Country": answered from the profile, everything else from the answer rules
PICK_FIELDS = [
    (r"^\W*(school|university|college|institution)( name)?\W*$", "school"),
    (r"^\W*(discipline|major|field of study|area of study|concentration)\W*$", "major"),
    (r"^\W*(country|country of residence)\W*$", "country"),
]
SOURCE_PREFS = [["LinkedIn"], ["job board", "job boards", "job site", "job posting", "online job"],
                ["internet", "online", "website"], ["other"]]
US = re.compile(r"^\s*(united states( of america)?|u\.?s\.?a?\.?|america)\s*$", re.I)


def rs_state(el):
    """True = a choice is shown, False = empty React dropdown, None = not a React dropdown."""
    try:
        return el.evaluate(RS_JS)
    except Exception:
        return None


def clean(t):
    return " ".join(str(t).replace("–", "-").replace("—", "-").split())


# ---------- "What I filled" (filled.py): one record() line where a filler really set a value ----------

def note_rule(label, value, kind, rules, profile=None, origin=None, shown=None, source=None):
    """Record a field set from a rule. shown = what the box ended up with: a different text than the rule's
    answer (a closest-option pick) is marked low."""
    try:
        m = None if source else filled.which_rule(label, rules, profile, origin)
        src = source or (m.source if m else "default")
        ok = shown is None or filled.exact(value, shown)
        filled.record(label, shown if shown not in (None, "") else value, kind, src,
                      None if ok else "low")
    except Exception:
        pass


def note(label, value, kind, source, confidence=None):
    try:
        filled.record(label, value, kind, source, confidence)
    except Exception:
        pass


def own_value(el):
    try:
        return el.input_value()
    except Exception:
        return None


def choose(texts, value, label):
    """Index of the option to pick, or None."""
    if not texts:
        return None
    if SOURCE_QUESTION.search(label) or re.search(r"\bsource\b|referred by|where did you (hear|find|see)", label, re.I):
        top = best_sources(texts, [[value]] + SOURCE_PREFS)
        if top:
            return texts.index(top[0])
    if US.match(value):
        for cand in ("United States", "United States of America", "USA", "US"):
            rx = word_re(cand)
            starts = [i for i, t in enumerate(texts) if rx.match(clean(t))]
            if starts:
                return min(starts, key=lambda i: len(texts[i]))  # "United States", not "... Minor Outlying Islands"
    k = pick_option([(None, "")] + [(i, clean(t)) for i, t in enumerate(texts)], clean(value))
    if k is not None:
        return k
    words = [w.lower() for w in re.findall(r"[A-Za-z]{4,}", value)]
    if len(words) >= 2:  # "Hudson University-New Brunswick" vs "Hudson University - New Brunswick"
        scores = [sum(w in t.lower() for w in words) for t in texts]
        best = max(scores)
        if best >= 2 and scores.count(best) == 1:
            return scores.index(best)
    return None


def search_terms(value, key):
    first = value.split()[0] if value.split() else value
    if US.match(value):
        return ["United States", "United"]
    if key == "school":
        return [first, value]
    return [value, first] if first != value else [value]


def shown(page):
    opts = page.locator(RS_OPTIONS)
    return opts, [clean(opts.nth(i).inner_text()) for i in range(min(opts.count(), 200))]


def loose_pick(texts, value):
    """First option that contains value (for school_fallback: plain "Hudson" takes any Hudson campus)."""
    v = clean(value).lower()
    return next((i for i, t in enumerate(texts) if v and v in t.lower()), None)


def pick_react_select(page, el, value, label, key, loose=False):
    """Open the list, click the closest option; type a short search only if it isn't shown. True if chosen.
    loose=True also takes the first option containing value when nothing matches closely."""
    el.click()
    page.wait_for_timeout(700)
    opts, texts = shown(page)
    k = choose(texts, value, label)
    if k is None and loose:
        k = loose_pick(texts, value)
    if k is None:
        for q in search_terms(value, key):
            el.fill(q)
            page.wait_for_timeout(1500)  # school/discipline lists load from the server
            opts, texts = shown(page)
            k = choose(texts, value, label)
            if k is None and loose:
                k = loose_pick(texts, value)
            if k is not None:
                break
    if k is None:
        first = value.split()[0].lower() if value.split() else ""
        near = [t for t in texts if first and first in t.lower()][:5]
        if near and not loose:  # several close options and no way to tell which: say what the profile should say
            print(f"  '{value}' matches several options, set the full name in profile.yaml: " + " | ".join(near))
        el.fill("")
        page.keyboard.press("Escape")
        return False
    try:
        opts.nth(k).scroll_into_view_if_needed(timeout=2000)
        opts.nth(k).click(timeout=3000)
    except Exception:
        el.focus()
        for _ in range(k + 1):
            page.keyboard.press("ArrowDown")
        page.keyboard.press("Enter")
    page.wait_for_timeout(500)
    return bool(rs_state(el))


def fill_react_selects(page, profile, rules):
    warned = profile.setdefault("_rs_warned", set())
    for el in page.locator('input[role="combobox"]').all():
        try:
            if not el.is_visible() or rs_state(el) is not False:
                continue
            label = clean(el.evaluate(LABEL_JS))
            many, many_key = richtext.multi_values(label, profile) if el.evaluate(RS_MULTI_JS) else ([], None)
            if many:  # T22: multi-select, one pick per value
                got = [v for v in many if pick_react_select(page, el, v, label, None)]
                if got:
                    note(label, ", ".join(got), "react", f"profile:{many_key}", None if len(got) == len(many) else "low")
                if len(got) < len(many) and label not in warned:
                    print(f"  not in the list for '{label[:60]}': " + ", ".join(v for v in many if v not in got))
                    warned.add(label)
                continue
            asked = guarded_question(el, label) if answers.profile_first(rules) else None
            kind = answers.pause_kind(label, rules)
            key = None
            src = None
            if kind:  # R1: only a profile rule about the subject answers it
                rule = answers.find(label, rules)
                if rule is None:
                    answers.hold(label, kind)
                    continue
                value = str(rule["answer"])
                src = (filled.which_rule(label, rules, profile) or filled.Match("default", "")).source
            elif asked:
                value = guarded_answer(asked, rules)
                if not value:
                    answers.hold(asked)
                    continue
                src = (filled.which_rule(asked, rules, profile) or filled.Match("default", "")).source
            else:
                value = next((profile.get(k) for pat, k in PICK_FIELDS if re.search(pat, label, re.I)), None)
                key = next((k for pat, k in PICK_FIELDS if re.search(pat, label, re.I)), None)
                if value:
                    src = f"profile:{key}"
                if not value:
                    value = answer_for(label, rules)
                    if value:
                        src = (filled.which_rule(label, rules, profile) or filled.Match("default", "")).source
            if not value:
                if label not in warned:
                    print(f"  no answer for dropdown: {label[:80]}")
                    warned.add(label)
                continue
            ok = pick_react_select(page, el, str(value), label, key)
            fallback = profile.get("school_fallback") if key == "school" else None
            if not ok and fallback:
                ok = pick_react_select(page, el, str(fallback), label, key, loose=True)
                if ok:
                    print(f"  '{value}' not in the School list, picked a '{fallback}' option instead")
                    src = "profile:school_fallback"
            if ok:
                try:
                    chosen = clean(el.evaluate(RS_VALUE_JS))
                except Exception:
                    chosen = ""
                note_rule(label, value, "react", rules, profile, shown=chosen or None, source=src)
            if not ok and label not in warned:
                print(f"  couldn't pick '{value}' in dropdown: {label[:80]}")
                warned.add(label)
        except Exception:
            pass


YEAR_EDU_JS = r"""el => { let n = el;
  for (let i = 0; i < 6 && n; i++) { n = n.parentElement;
    if (n && [...n.querySelectorAll('label')].some(l => /^\s*(school|university|college)\b/i.test(l.innerText))) return true; }
  return false; }"""


def fill_years(page, profile):
    """Education start/end year number boxes (Greenhouse). End = grad_year, start = school_start or grad_year - 4."""
    grad = str(profile.get("grad_year") or "")
    start = str(profile.get("school_start") or (int(grad) - 4 if grad.isdigit() else ""))
    for el in page.locator('input[type="number"]').all():
        try:
            if not el.is_visible() or el.input_value() or not el.evaluate(YEAR_EDU_JS):
                continue
            label = el.evaluate(LABEL_JS)
            if re.search(r"(end|graduation|grad)\b.{0,15}year", label, re.I):
                value = grad
            elif re.search(r"start\b.{0,15}year", label, re.I):
                value = start
            else:
                continue
            if value:
                el.fill(value)
                if value == grad:
                    note(label, value, "text", "profile:grad_year")
                elif profile.get("school_start"):
                    note(label, value, "text", "profile:school_start")
                else:
                    note(label, value, "text", "fallback:grad_year minus 4")
        except Exception:
            pass


def ordered_inputs(page):
    """Postal code first: on Oracle-style forms picking it fills in city/state/county."""
    els = page.locator(TEXT_INPUTS).all()
    def rank(el):
        try:
            return 0 if re.search(r"postal|zip", el.evaluate(LABEL_JS), re.I) else 1
        except Exception:
            return 1
    return sorted(els, key=rank)


# LABEL_JS skips a label wrapped around its box, so the guard also reads the box's own wording
OWN_WORDS_JS = r"""el => [...[...(el.labels || [])].map(l => {
    const c = l.cloneNode(true); c.querySelectorAll('select, textarea').forEach(x => x.remove()); return c.textContent; }),
  el.getAttribute('aria-label'), el.getAttribute('placeholder')].filter(Boolean)"""


def question_text(el, label):
    """Everything this box says: its label plus its own words (aria-label, placeholder, wrapping label)."""
    parts = [" ".join(x.split()) for x in [label, *el.evaluate(OWN_WORDS_JS)]]
    return " ".join(dict.fromkeys(x for x in parts if x))


def guarded_question(el, label):
    """Everything this box says, if it asks about previous applications or referrals; else None."""
    text = question_text(el, label)
    return text if answers.guarded(text) else None


def asks_the_person(el, rules):
    if not isinstance(rules, answers.ProfileFirst):
        return False
    label = el.evaluate(LABEL_JS)
    return bool(answers.pause_kind(question_text(el, label), rules)
                or (answers.profile_first(rules) and guarded_question(el, label)))


def user_rules(profile):
    """The user's own rules for typed boxes: text_answers, then answers."""
    return list(profile.get("text_answers") or []) + list(profile.get("answers") or [])


def pause_gate(text, profile, rules=None):
    """R1 for typed boxes. (False, None) = not an always-pause question. (True, answer) = it is: the answer
    from the user's own rule about the subject, or None after the question was held for the person."""
    kind = answers.pause_kind(text, rules if rules is not None else answers.settings(profile))
    if not kind:
        return False, None
    ans = answers.own_answer(text, user_rules(profile), kind)
    if ans is None:
        answers.hold(text, kind)
    return True, ans


def typed_answer(value, question):
    """R10: a saved text answer with its {firm} / {desk} / {location} / {title} filled from the current job.
    Text with no placeholder comes back unchanged. None (after holding the question for the person) when
    a placeholder can't be filled, so nothing with a brace in it is ever typed."""
    if value is None or not placeholders.has(value):
        return value
    text, why = placeholders.fill(value)
    if text is None:
        answers.hold(question, "placeholder")
        return None
    return text


def guarded_answer(label, rules):
    """For a previously-applied / referral box: the answer from a profile rule about it, else None."""
    if not isinstance(rules, answers.ProfileFirst):
        rules = answers.build([], rules)  # text_answers
    rule = answers.find(label, rules)
    return str(rule["answer"]) if rule is not None and rule["source"] == "profile" else None


def fill_text(page, profile):
    rules = rules_for(profile)
    for el in ordered_inputs(page):
        try:
            if not el.is_visible() or el.input_value() or rs_state(el) is not None:
                continue  # React dropdowns: fill_react_selects
            if el.get_attribute("data-aa-tags") is not None and richtext.multi_values(el.evaluate(LABEL_JS), profile)[0]:
                continue  # tag box: richtext.fill_tag_inputs typed one tag per value
            if not (el.get_attribute("id") or el.get_attribute("name")) and not asks_the_person(el, rules):
                continue  # helper box inside a dropdown, not a real field
            if re.search(r"honey|trap|\bbot\b", (el.get_attribute("id") or "") + (el.get_attribute("name") or ""), re.I):
                continue  # anti-bot trap field: real people never fill it
            label = el.evaluate(LABEL_JS)
            text = question_text(el, label)
            paused, own = pause_gate(text, profile, rules)
            if paused:
                own = typed_answer(own, text)
                if own:
                    el.click()
                    el.fill(own)
                    note_rule(text, own, "text", user_rules(profile), profile, origin="text_answers")
                continue
            asked = guarded_question(el, label) if answers.profile_first(rules) else None
            if asked:
                choose = is_typeahead(el)
                value = typed_answer(guarded_answer(asked, rules if choose else profile.get("text_answers", [])), asked)
                if value:
                    el.click()
                    el.fill(value)
                    if choose:
                        pick_suggestion(page, value, el)
                        note_rule(asked, value, "text", rules, profile, shown=own_value(el) or None)
                    else:
                        note_rule(asked, value, "text", profile.get("text_answers", []), profile, origin="text_answers")
                else:
                    answers.hold(asked)
                continue
            value, field = profile_field(label, profile)
            if field == "gpa" and is_typeahead(el) and gpa_cutoff.rule(label, rules):
                value, field = answer_for(label, rules), "rule"  # a Yes/No GPA dropdown never gets the number
            elif value is None and is_typeahead(el):      # e.g. State / County type-and-pick boxes
                value, field = typed_answer(answer_for(label, rules), label), "rule"
            if not value:
                continue
            el.click()
            if is_typeahead(el) or field == "school":
                el.fill(value.split()[0] if field == "school" else value)
                pick_suggestion(page, value, el)
                shown_now = own_value(el) or None
                if field == "rule":
                    note_rule(label, value, "text", rules, profile, shown=shown_now)
                else:
                    note_rule(label, value, "text", rules, profile, shown=shown_now,
                              source="profile:address" if field == "_full_address" else f"profile:{field}")
            else:
                el.fill(value)
                note(label, value, "text", "profile:address" if field == "_full_address" else f"profile:{field}")
        except Exception:
            pass


def fill_textareas(page, profile):
    rules = profile.get("text_answers", [])
    profile_first = answers.enabled(profile)
    settings = answers.settings(profile)
    for el in page.locator("textarea").all():
        try:
            if not el.is_visible() or el.input_value():
                continue
            if not (el.get_attribute("id") or el.get_attribute("name")) and not (
                    (profile_first and guarded_question(el, el.evaluate(LABEL_JS)))
                    or answers.pause_kind(question_text(el, el.evaluate(LABEL_JS)), settings)):
                continue
            label = el.evaluate(LABEL_JS)
            paused, own = pause_gate(question_text(el, label), profile, settings)
            if paused:
                own = typed_answer(own, label)
                if own:
                    el.fill(own)
                    note_rule(label, own, "textarea", rules, profile, origin="text_answers")
                continue
            asked = guarded_question(el, label) if profile_first else None
            if asked:
                ans = typed_answer(guarded_answer(asked, rules), asked)
                if ans:
                    el.fill(ans)
                    note_rule(asked, ans, "textarea", rules, profile, origin="text_answers")
                else:
                    answers.hold(asked)
                continue
            raw = answer_for(label, rules)
            ans = typed_answer(raw, label)
            if raw and ans is None:  # held: a placeholder this job can't fill, so no fallback types into it
                continue
            src = ("text_answers", None) if ans else None
            if not ans and re.search(r"hours (you are |you're )?available|indicate (the )?hours|available hours|hours of availability|hours.{0,30}available to work", label, re.I):
                ans = job_hours(profile.get("_job_text", ""))
                src = ("fallback:job hours", None)
            if not ans and re.search(r"(companies|employers).{0,40}(worked|employed)|reason for leaving|employment history", label, re.I):
                ans = profile.get("work_history") or "Please see attached resume."
                src = ("profile:work_history", None) if profile.get("work_history") else ("fallback:see attached resume", None)
            if not ans:
                value, key = profile_field(label, profile)
                if key in ("school", "major", "full_name", "honors", "coursework", "skills", "locations_ranked"):
                    ans = value
                    src = (f"profile:{key}", None)
            if not ans and essays.configured(profile):
                near = el.evaluate(NEAR_TEXT_JS)  # "0/500 characters" counters sit next to the box
                ans = essays.answer_for(f"{label} {near}", profile, el.get_attribute("maxlength"))
                src = (f"essay:{essay_name(f'{label} {near}', profile)}", None)
                if ans is None and (essays.problem(f"{label} {near}") or essays.looks_like_essay(label)):
                    essays.hold(label, essays.problem(f"{label} {near}"))
            if ans:
                el.fill(ans)
                if src and src[0] == "text_answers":
                    note_rule(label, ans, "textarea", rules, profile, origin="text_answers")
                else:
                    note(label, ans, "textarea", src[0] if src else "default")
        except Exception:
            pass


def essay_name(question, profile):
    """Short name of the saved essay that answers this question (its keywords, or its match pattern)."""
    try:
        e = essays.find(question, profile)
        words = e.get("keywords") or e.get("match") or "essay"
        return ",".join(words) if isinstance(words, (list, tuple)) else str(words)[:40]
    except Exception:
        return "essay"


def rich_answer(label, near, profile):
    """What fill_textareas would type into a box with this label, for rich-text editors (T22). None = leave it."""
    paused, own = pause_gate(label, profile)  # R1: always-pause subjects, never an essay or fallback
    if paused:
        return typed_answer(own, label)
    raw = answer_for(label, profile.get("text_answers", []))
    ans = typed_answer(raw, label)
    if raw and ans is None:  # held (placeholder this job can't fill): no fallback
        return None
    if not ans and re.search(r"(companies|employers).{0,40}(worked|employed)|reason for leaving|employment history", label, re.I):
        ans = profile.get("work_history") or "Please see attached resume."
    if not ans and essays.configured(profile):
        ans = essays.answer_for(f"{label} {near}", profile)
        if ans is None and (essays.problem(f"{label} {near}") or essays.looks_like_essay(label)):
            essays.hold(label, essays.problem(f"{label} {near}"))
    return ans or None


NEAR_TEXT_JS = r"""el => { const p = el.parentElement; return p ? (p.innerText || '').slice(0, 300) : ''; }"""


TIME = r"\d{1,2}(?::\d{2})?\s*(?:a\.?m\.?|p\.?m\.?|noon)?"
DAYS = r"(?:mon(?:day)?|tue(?:s(?:day)?)?|wed(?:nesday)?|thu(?:rs(?:day)?)?|fri(?:day)?|sat(?:urday)?|sun(?:day)?)"
def job_hours(text):
    """Pulls the work schedule out of the job description; a standard week if it says nothing."""
    t = re.sub(r"\s+", " ", text or "")
    rng = re.compile(TIME + r"\s*(?:-|\u2013|\u2014|to|until)\s*" + TIME, re.I)
    for m in rng.finditer(t):
        if not re.search(r"a\.?m|p\.?m|noon", m.group(0), re.I):
            continue
        before = t[max(0, m.start() - 60):m.start()]
        d = re.search(DAYS + r"\.?\s*(?:-|\u2013|through|thru|to)\s*" + DAYS, before, re.I)
        days = d.group(0) if d else "Monday-Friday"
        return f"{days}, {m.group(0).strip()}"
    m = re.search(r"\b(\d{2})\+?\s*hours (?:per|a|/) ?week", t, re.I)
    if m:
        return f"Monday-Friday, 8:00am-5:00pm ({m.group(1)} hours per week)"
    return "Monday-Friday, 8:00am-5:00pm (flexible to the program's schedule)"


def fill_missing_start_dates(page):
    """A role with no start date on the resume (e.g. incoming) gets this month, in the site's MM/YYYY style."""
    import datetime
    for el in page.locator(TEXT_INPUTS).all():
        try:
            key = (el.get_attribute("id") or "") + (el.get_attribute("name") or "")
            if not el.is_visible() or el.input_value() or re.search(r"end ?date", key, re.I):
                continue
            if not (re.search(r"start ?date", key, re.I) or re.match(r"\s*(from|start date)\b", el.evaluate(LABEL_JS), re.I)):
                continue
            ph = el.get_attribute("placeholder") or ""
            t = datetime.date.today()
            val = t.strftime("%m/%d/%Y") if re.search(r"dd", ph, re.I) else t.strftime("%m/%Y")
            el.click()
            page.wait_for_timeout(700)
            cell = page.get_by_text(t.strftime("%b"), exact=True).filter(visible=True)
            if cell.count():           # month-picker popup: click this month
                cell.first.click()
            else:                      # plain text box: type it
                el.fill(val)
                el.press("Enter")
            page.wait_for_timeout(500)
            page.keyboard.press("Escape")
            note(el.evaluate(LABEL_JS) or "Start date", own_value(el) or val, "date", "fallback:this month")
        except Exception:
            pass


def check_current_roles(page):
    """If a job has no end date, tick 'I currently work here' (or similar) for it."""
    for cb in page.locator('input[type="checkbox"]').all():
        try:
            if cb.is_checked():
                continue
            label = cb.evaluate(LABEL_JS)
            if not re.search(r"current(ly)? (work|employ)|present|still (work|employ)", label, re.I):
                continue
            to_empty = cb.evaluate("""cb => {
                let n = cb;
                for (let i = 0; i < 6; i++) {
                  n = n.parentElement; if (!n) return false;
                  const ins = [...n.querySelectorAll('input')].filter(x => x !== cb && x.type !== 'checkbox' && x.offsetParent);
                  const to = ins.find(x => /to|end/i.test((x.name || '') + (x.id || '') + (x.getAttribute('aria-label') || '')));
                  if (to) return !to.value;
                  if (ins.length >= 2) return !ins[ins.length - 1].value;
                }
                return false;
            }""")
            if to_empty:
                cb.check(force=True)
                note(label, "checked", "checkbox", "fallback:no end date on the role")
        except Exception:
            pass


DECLINE = re.compile(r"decline|not wish|prefer not|choose not|do not want|don.t wish|not to (self.?)?identify|not to (answer|disclose)", re.I)


def pick_option(opts, ans):
    """Option whose text contains the answer; for numbers like GPA 3.6, the range that contains it.
    An answer like 'not wish' / 'decline' matches any decline-to-answer wording."""
    if DECLINE.search(ans):
        for value, text in opts[1:]:
            if DECLINE.search(text):
                return value
        return None
    norm = lambda x: re.sub(r"\s+", " ", x.lower().replace("\u2019", "'")).strip()
    try:
        num = float(ans)
    except ValueError:
        num = None
    usable = opts[1:] if len(opts) > 1 else opts
    if num is None:
        k = best_option([norm(text) for _, text in usable], norm(ans))  # whole words: "male" never hits "female"
        if k is None:  # T17: her first-choice location isn't listed, try the next one she ranked
            for alt in profile_fields.ALTERNATES.get(str(ans).strip().casefold(), []):
                k = best_option([norm(text) for _, text in usable], norm(alt))
                if k is not None:
                    print(f"  {ans} isn't listed, picked her next choice: {alt}")
                    break
        return None if k is None else usable[k][0]
    for value, text in usable:  # "2024" is an option itself (a year list), not a number to place in a range
        if norm(text) == norm(ans):
            return value
    for value, text in usable:
        nums = [float(x) for x in re.findall(r"\d+\.\d+|\d+", text)]
        if len(nums) == 2 and nums[0] <= num <= nums[1]:
            return value
        if len(nums) == 1 and re.search(r"above|\+|or (higher|more)", text, re.I) and num >= nums[0]:
            return value
    return None


def fill_selects(page, rules, profile=None):
    for sel in page.locator("select").all():
        try:
            if not sel.is_visible():
                continue
            current = sel.evaluate("s => s.options[s.selectedIndex] ? s.options[s.selectedIndex].text : ''")
            if not PLACEHOLDER.match(current):
                continue
            label = sel.evaluate(LABEL_JS)
            if answers.profile_first(rules):
                label = guarded_question(sel, label) or label
            ans = answer_for(label, rules)
            if not ans:
                if answers.needs_person(label, rules):
                    answers.hold(label)
                continue
            opts = sel.evaluate("s => [...s.options].map(o => [o.value, o.text])")
            choice = pick_option(opts, ans)
            if choice is not None:
                sel.select_option(value=choice)
                try:
                    shown_text = sel.evaluate("s => s.options[s.selectedIndex] ? s.options[s.selectedIndex].text : ''")
                except Exception:
                    shown_text = None
                note_rule(label, ans, "select", rules, profile, shown=shown_text or None)
        except Exception:
            pass


def tick(page, cb):
    """Check a checkbox even when the site uses a custom one (Oracle, etc.)."""
    for how in ("check", "label", "js"):
        try:
            if how == "check":
                cb.check(force=True, timeout=3000)
            elif how == "label":
                cid = cb.get_attribute("id")
                if cid:
                    page.locator(f'label[for="{cid}"]').first.click(timeout=3000)
            else:
                cb.evaluate("el => el.click()")
            page.wait_for_timeout(300)
            if cb.is_checked():
                return True
        except Exception:
            pass
    return False


GROUP_Q_JS = r"""el => {
  const own = ((el.labels && el.labels[0]) || el.closest('label') || {}).innerText || '';
  let n = el;
  for (let i = 0; i < 10; i++) {
    n = n.parentElement; if (!n) return '';
    if (n.querySelectorAll('input[type=checkbox]').length < 2) continue;
    const lg = n.querySelector('legend');
    if (lg && lg.innerText.trim()) return lg.innerText.trim();
    const first = (n.innerText || '').trim().split('\n')[0].trim();
    // a box holding only the options starts with an option name; keep climbing to reach the question
    const opts = [...n.querySelectorAll('input[type=checkbox]')].map(c => (((c.labels && c.labels[0]) || c.closest('label') || c.parentElement || {}).innerText || '').trim());
    if (first && !opts.includes(first) && first !== own.trim()) return first;
  }
  return '';
}"""

# question -> which options to tick (".*" = all of them). profile.yaml checkbox_answers go first.
CHECK_GROUPS = [
    (r"type of (employment|position|work)|employment (type|desired)|position type|desired (employment|position)", r"summer|intern"),
    (r"days.{0,40}available|available.{0,40}days|days of the week", r".*"),
    (r"shifts?.{0,30}available|available.{0,30}shifts?", r".*"),
]


# Which employment-type boxes to tick, by the job_kind column (eligibility settings fill it in).
# No job_kind (default settings) = the internship answer, as before.
KIND_OPTIONS = {"full_time": r"full[- ]?time|permanent|regular", "rotational": r"full[- ]?time|permanent|regular",
                "part_time": r"part[- ]?time", "off_cycle": r"intern|co-?op|temporary"}


def box_source(qpat, opat, profile):
    """Where a ticked box in a group came from: the person's checkbox_answers rule, else the built-in group list."""
    for i, r in enumerate(profile.get("checkbox_answers", [])):
        if r["match"] == qpat and r["answer"] == opat:
            return f"checkbox_answers:{i + 1}"
    for i, (q, o) in enumerate(CHECK_GROUPS):
        if q == qpat:
            return f"builtin:group {i + 1}"
    return "default"


def fill_checkbox_groups(page, profile):
    groups = [(r["match"], r["answer"]) for r in profile.get("checkbox_answers", [])] + CHECK_GROUPS
    kind = KIND_OPTIONS.get(profile.get("_job_kind") or "")
    if kind:  # replace only the employment-type pattern; profile checkbox_answers still win
        groups = [(q, kind if (q, o) == CHECK_GROUPS[0] else o) for q, o in groups]
    for cb in page.locator('input[type="checkbox"]').all():
        try:
            if cb.is_checked():
                continue
            q = cb.evaluate(GROUP_Q_JS)
            if not q:
                continue
            opt = cb.evaluate(LABEL_JS).strip()
            for qpat, opat in groups:
                if re.search(qpat, q, re.I):
                    if re.search(opat, opt, re.I) and tick(page, cb):
                        print(f"  ticked: {opt[:40]}  ({q[:50]})")
                        note(q or opt, opt, "checkbox", box_source(qpat, opat, profile))
                    break
        except Exception:
            pass


def fill_checkboxes(page, profile):
    fill_checkbox_groups(page, profile)
    if not profile.get("accept_terms"):
        return
    for cb in page.locator('input[type="checkbox"]').all():
        try:
            if cb.is_checked():
                continue
            label = cb.evaluate(LABEL_JS)
            if re.search(r"text message|sms|marketing|newsletter|email updates|talent community|job alert|receive (updates|communications|emails|news)|promotional", label, re.I):
                continue
            if re.search(r"agree|certify|acknowledge|attest|terms and conditions|disclaimer", label, re.I):
                if tick(page, cb):
                    print("  agreed:", label.strip().splitlines()[0][:60])
                    note(label.strip().splitlines()[0][:120] if label.strip() else "Agreement", "checked", "checkbox", "profile:accept_terms")
        except Exception:
            pass

FILE_KIND_JS = """el => {
  let n = el;
  for (let i = 0; i < 15; i++) {
    n = n.parentElement; if (!n) break;
    const t = (n.innerText || '').toLowerCase();
    const hits = [t.includes('transcript') && 'transcript', t.includes('cover letter') && 'cover',
                  (t.includes('resum') || /\bcv\b/.test(t)) && 'resume'].filter(Boolean);
    if (hits.length === 1) {
      // widen to this upload's own section: stop before it would include another upload box, or the rest of
      // the form (Greenhouse's "Autofill my application" button sits outside a form with only one upload box)
      const other = 'input:not([type=file]):not([type=hidden]):not([type=submit]):not([type=button]), select, textarea';
      let m = n;
      while (m.parentElement && m.parentElement.querySelectorAll('input[type=file]').length === 1
             && !m.parentElement.querySelector(other)) m = m.parentElement;
      if (/import (your )?profile|import profile|autofill/i.test(m.innerText || '')) return 'import';
      return n.getClientRects().length ? hits[0] : 'hidden';
    }
    if (hits.length > 1) return 'unclear';
  }
  return 'unknown';
}"""

KIND_PATH = {"transcript": "transcript_path", "cover": "cover_letter_path", "resume": "resume_path"}
# the words of this upload's own section ("PDF only, max 1MB"), stopping before it would take in another upload box
FILE_NEAR_JS = """el => {
  let n = el;
  while (n.parentElement && n.parentElement.querySelectorAll('input[type=file]').length === 1
         && (n.parentElement.innerText || '').length < 1500) n = n.parentElement;
  return (n.innerText || '').slice(0, 1500);
}"""


def desk_resume(profile, done, page=None):
    """R16: the resume for this job's desk (resumes_by_desk), or None. Looked up once per application;
    the answer is kept in `done` as "resume-pick:<path>" ("resume-pick:" = none).
    M5: when the desk and title match nothing, the posting words on the page (first 20,000 characters, read once) are tried."""
    for item in done:
        if isinstance(item, str) and item.startswith("resume-pick:"):
            return item[len("resume-pick:"):] or None
    first = None
    try:
        job = dict(placeholders.current() or {})
        if page is not None and resume_pick.settings(profile):
            try:
                job["desc"] = page.locator("body").inner_text(timeout=3000)[:20000]
            except Exception:
                pass
        first, why = resume_pick.choose(profile, job, paths.ACTIVE.dir)
        if why:
            print(f"  note: {why}")
    except Exception:
        pass
    done.add("resume-pick:" + (first or ""))
    return first


def upload_files(page, profile, done):
    """Uploads each kind of file at most once per application (re-uploading a resume makes some sites wipe answers)."""
    # handles, not .all(): Greenhouse removes a file input once its upload lands, which would shift the others
    for inp in page.locator('input[type="file"]').element_handles():
        try:
            kind = inp.evaluate(FILE_KIND_JS)
            if kind == "import" and "import-noted" not in done:
                done.add("import-noted")
                print("  left an 'import / autofill from file' upload box alone")
            if kind not in KIND_PATH or kind in done:
                continue
            allowed, max_bytes = file_limits.limits(inp.evaluate(FILE_NEAR_JS), inp.get_attribute("accept"))
            first = desk_resume(profile, done, page) if kind == "resume" else None
            path, why = file_limits.pick(kind, profile, allowed, max_bytes, first)
            if why:  # "PDF only" / "1MB max" and none of her files fit: leave it to her
                print(f"  can't upload: {why}")
                file_limits.hold(why)
                done.add(kind)
                continue
            if not path:
                continue
            done.add(kind)
            widget = greenhouse_upload.widget_of(inp)
            if widget:  # T44: only the form taking the file counts; fill_all pauses if it didn't
                done.add("gh:" + widget)
                if greenhouse_upload.send(page, inp, widget, path):
                    print(f"  uploaded {Path(path).name} ({kind}), the form has it")
                    note(kind.capitalize(), Path(path).name, "file", f"upload:{kind}" + (" (desk resume)" if first and path == first else ""))
                else:
                    print(f"  {kind} did NOT register: {Path(path).name}")
                continue
            inp.set_input_files(path)
            print(f"  uploaded {Path(path).name} ({kind})")
            note(kind.capitalize(), Path(path).name, "file", f"upload:{kind}" + (" (desk resume)" if first and path == first else ""))
            page.wait_for_timeout(7000)  # sites parse the file / prefill
        except Exception:
            pass


def safe_click(page, el):
    """Click even if a popup/overlay is in the way. Returns True if a click went through."""
    clear_confidence(page)  # R15: never click while the review outlines show
    try:
        el.click(timeout=5000)
        return True
    except Exception:
        pass
    try:
        page.keyboard.press("Escape")
        for close in page.get_by_role("button", name=re.compile(r"^\s*(close|dismiss|no thanks|×|x)\s*$", re.I)).all():
            if close.is_visible():
                close.click(timeout=2000)
        page.wait_for_timeout(800)
        el.click(timeout=5000)
        return True
    except Exception:
        pass
    try:
        el.click(force=True, timeout=3000)
        return True
    except Exception:
        pass
    try:
        el.evaluate("e => e.click()")
        return True
    except Exception:
        return False


FIND_BTN_JS = r"""([src, tag]) => {
  const re = new RegExp(src, 'i');
  const els = [...document.querySelectorAll('button, [role=button], input[type=submit], input[type=button], a.button, a[class*=btn], a[class*=button]')];
  const el = els.find(e => e.getClientRects().length && !e.disabled && e.getAttribute('aria-disabled') !== 'true'
                           && re.test((e.innerText || e.value || '').trim()));
  if (!el) return false;
  el.setAttribute('data-autoapply-btn', tag);
  return true;
}"""
_btn_counter = [0]


def find_button(page, pattern):
    """Finds a visible, enabled button by its accessible name, or failing that by the text you see on it."""
    loc = page.get_by_role("button", name=re.compile(pattern + r"\s*$", re.I))
    try:
        for i in range(loc.count()):
            b = loc.nth(i)
            if b.is_visible() and b.is_enabled():
                return b
    except Exception:
        pass
    _btn_counter[0] += 1
    tag = str(_btn_counter[0])
    try:
        if page.evaluate(FIND_BTN_JS, [pattern + r"\s*$", tag]):
            return page.locator(f'[data-autoapply-btn="{tag}"]').first
    except Exception:
        pass
    return None

def error_count(page):
    """How many error messages are showing. Compared before/after Next, so permanent hint text doesn't count."""
    try:
        return (page.locator('[aria-invalid="true"]:visible').count()
                + page.get_by_text(ERROR_TEXT).filter(visible=True).count())
    except Exception:
        return 0


def form_signature(page):
    """Which step we're on: URL plus the visible field names. Same after Next = didn't advance."""
    try:
        names = page.evaluate("""() => [...document.querySelectorAll('input,select,textarea')]
            .filter(e => e.offsetParent !== null && (e.name || e.id)).map(e => e.name || e.id).sort().join('|')""")
    except Exception:
        names = ""
    return page.url + "#" + names


def snapshot(page):
    """What the script sees on the page: url, buttons, every field with label/value/options, file inputs."""
    data = page.evaluate("""(LABEL) => {
      const lab = eval(LABEL);
      // password, passcode and PIN boxes: only whether they hold something is saved, never what
      const secret = e => e.type === 'password' || /pass ?word|pass ?code|pass ?phrase|passwd|\\bpwd\\b|\\bpin\\b|\\bpin ?code\\b/i.test(
        [lab(e), ...[...(e.labels || [])].map(l => l.innerText), e.name, e.id,
         ...['autocomplete', 'placeholder', 'aria-label'].map(a => e.getAttribute(a))]
          .join(' | ').replace(/([a-z0-9])([A-Z])/g, '$1 $2').replace(/[_\\-\\[\\].]+/g, ' '));
      return [...document.querySelectorAll('input,select,textarea')].filter(e => e.offsetParent !== null && e.type !== 'hidden')
        .map(e => ({tag: e.tagName, type: e.type, name: e.name, id: e.id, role: e.getAttribute('role'),
                    label: (lab(e) || '').slice(0, 120), value: secret(e) ? (e.value ? '(hidden)' : '') : (e.value || '').slice(0, 60),
                    options: e.tagName === 'SELECT' ? [...e.options].slice(0, 15).map(o => o.text) : undefined}));
    }""", LABEL_JS)
    files = page.evaluate("""() => [...document.querySelectorAll('input[type=file]')].map(e => {
        let n = e, ctx = ''; for (let i = 0; i < 10; i++) { n = n.parentElement; if (!n) break;
          if ((n.innerText || '').trim().length > 15) { ctx = n.innerText.slice(0, 200); break; } }
        return {id: e.id, name: e.name, accept: e.accept, hidden: e.offsetParent === null, ctx}; })""")
    buttons = page.evaluate("""() => [...document.querySelectorAll('button,a,label,span,div')]
        .filter(e => e.offsetParent && /select file|upload|attach|choose file/i.test(e.innerText || '') && (e.innerText || '').length < 40)
        .map(e => ({tag: e.tagName, text: e.innerText.trim(), cls: e.className.toString().slice(0, 60)}))""")
    all_buttons = page.evaluate("""() => [...document.querySelectorAll('button,a[role=button],input[type=submit],input[type=button]')]
        .filter(e => e.getClientRects().length).map(e => (e.innerText || e.value || e.getAttribute('aria-label') || '').trim().slice(0, 40))
        .filter(Boolean)""")
    return {"url": page.url, "buttons": all_buttons[:40], "fields": data, "file_inputs": files,
            "upload_buttons": buttons[:20], "blank_required": blank_fields.find(page, LABEL_JS)}


def dump_fields(page):
    """Writes what the script sees on the page to debug_fields.json, for troubleshooting."""
    import json
    try:
        paths.ACTIVE.debug.write_text(json.dumps(snapshot(page), indent=1))
    except Exception as e:
        paths.ACTIVE.debug.write_text(f"dump failed: {e}")


def pause(page, msg):
    before = learn.capture(page)
    dump_fields(page)
    live_thumb.snap(page, paths.ACTIVE.dir, force=True)  # R24: the picture shows the page that needs the person
    ask_human(msg)  # a SubmittedByHand raised here goes straight up: nothing below runs
    try:  # learning from the person's own answers must never break a run
        learn.note_changes(paths.ACTIVE.dir, before, learn.capture(page), page.url)
    except Exception:
        pass


def wait_until_stable(page, max_s=12):
    """Some sites load questions a few seconds after the page appears. Wait until the field list stops changing."""
    last, same = None, 0
    for _ in range(max_s * 2):
        page.wait_for_timeout(500)
        sig = form_signature(page)
        same = same + 1 if sig == last else 0
        last = sig
        if same >= 3 and "#" in sig and sig.split("#", 1)[1]:
            return


def upload_via_button(page, profile, done):
    """Sites like Truist hide the file input behind a 'Select File' button. Use the file chooser instead."""
    tp = profile.get("transcript_path")
    if "transcript" in done or not tp or not Path(tp).exists():
        return
    blocks = page.get_by_text(re.compile(r"transcript", re.I)).filter(visible=True)
    if not blocks.count() or page.get_by_text(Path(tp).name).count():
        return
    btn = page.get_by_text(re.compile(r"^\s*(select|choose|upload|attach) file\s*$", re.I)).filter(visible=True)
    for i in range(btn.count()):
        b = btn.nth(i)
        near = b.evaluate("""el => { let n = el; for (let i = 0; i < 10; i++) { n = n.parentElement; if (!n) break;
            if (/transcript/i.test(n.innerText || '')) return true; } return false; }""")
        if not near:
            continue
        try:
            with page.expect_file_chooser(timeout=5000) as fc:
                b.click()
            fc.value.set_files(tp)
            done.add("transcript")
            page.wait_for_timeout(5000)
            print(f"  uploaded {Path(tp).name} via Select File")
            note("Transcript", Path(tp).name, "file", "upload:transcript")
        except Exception:
            pass
        return


AGREE_BTN = re.compile(r"^\s*(i\s+)?(agree|accept)(\s+(and\s+continue|terms.*|&\s*continue))?\s*$", re.I)


def click_agree_popups(page, profile):
    """Terms popups with an AGREE / I Accept button (Oracle etc.). Never touches cookie banners."""
    if not profile.get("accept_terms"):
        return
    btns = page.get_by_role("button", name=AGREE_BTN).or_(page.get_by_role("link", name=AGREE_BTN))
    for i in range(btns.count()):
        b = btns.nth(i)
        try:
            if not b.is_visible():
                continue
            ctx = b.evaluate("""el => { let n = el, t = ''; for (let i = 0; i < 8 && n; i++) { n = n.parentElement;
                if (n) t = n.innerText || ''; if (t.length > 300) break; } return t.slice(0, 3000); }""")
            if re.search(r"cookie", ctx, re.I) or not re.search(r"terms|conditions|policy|disclosure|consent|agreement", ctx, re.I):
                continue
            b.scroll_into_view_if_needed()
            b.click(timeout=5000)
            print("  clicked", b.inner_text().strip(), "on a terms popup")
            page.wait_for_timeout(1500)
        except Exception:
            pass


def fix_bad_prefills(page):
    """Sites remember old answers. Clear a phone extension that's really a full phone number."""
    for el in page.locator(TEXT_INPUTS).all():
        try:
            key = (el.get_attribute("id") or "") + (el.get_attribute("name") or "") + el.evaluate(LABEL_JS)
            if re.search(r"exten", key, re.I) and len(re.sub(r"\D", "", el.input_value())) > 6:
                el.fill("")
                print("  cleared bad phone extension")
        except Exception:
            pass


DECLINE_COOKIES = re.compile(r"^\s*(i\s+)?(decline|reject( all)?|deny|refuse|only (necessary|essential)|necessary only|essential only|use necessary cookies only|continue without accepting)\s*$", re.I)
ACCEPT_COOKIES = re.compile(r"^\s*(i\s+)?(consent|accept( all)?( cookies)?|agree|allow( all)?|ok|got it)\s*$", re.I)


COOKIE_JS = r"""(mode) => {
  const decline = /^\s*(i\s+)?(decline|reject( all)?|deny|refuse|only (necessary|essential)|necessary only|essential only|use necessary cookies only|continue without accepting)\s*$/i;
  const accept = /^\s*(i\s+)?(consent|accept( all)?( cookies)?|agree|allow( all)?|ok|got it)\s*$/i;
  const re = mode === 'decline' ? decline : accept;
  const vis = e => e.getClientRects().length > 0;
  const inCookie = e => { let n = e; for (let i = 0; i < 16 && n; i++) { if (/cookie|consent/i.test((n.className && n.className.toString()) || '') || /cookie/i.test(n.id || '')) return true; n = n.parentElement; if (n && i < 8 && /cookie/i.test(n.innerText || '')) return true; } return false; };
  const el = [...document.querySelectorAll('button, a, [role=button], input[type=button], input[type=submit]')]
    .find(e => vis(e) && re.test((e.innerText || e.value || '').trim()) && inCookie(e));
  if (!el) return null;
  el.setAttribute('data-autoapply-cookie', '1');
  return (el.innerText || el.value || '').trim();
}"""


def handle_cookie_banner(page, wait_s=0):
    """Cookie banners can cover buttons. Click Accept; decline only if there's no accept option.
    Matches the text you see on the button (not hidden labels). wait_s: keep looking that long for a late banner."""
    for _ in range(max(1, wait_s * 2)):
        if _cookie_once(page):
            return True
        if wait_s:
            page.wait_for_timeout(500)
    return False


KNOWN_COOKIE_BTNS = ("#onetrust-accept-btn-handler, #truste-consent-button, #accept-recommended-btn-handler, "
                     "#CybotCookiebotDialogBodyLevelButtonLevelOptinAllowAll, #CybotCookiebotDialogBodyButtonAccept, "
                     ".cky-btn-accept, .cc-allow, .cc-btn.cc-dismiss, #didomi-notice-agree-button, "
                     "button[data-testid='uc-accept-all-button'], #hs-eu-confirmation-button")


def _cookie_once(page):
    try:
        b = page.locator(KNOWN_COOKIE_BTNS).filter(visible=True).first
        if b.count():
            safe_click(page, b)
            print("  cookie banner: accepted")
            page.wait_for_timeout(800)
            return True
    except Exception:
        pass
    for mode in ("accept", "decline"):
        try:
            label = page.evaluate(COOKIE_JS, mode)
            if not label:
                continue
            safe_click(page, page.locator('[data-autoapply-cookie="1"]').first)
            print("  cookie banner:", label)
            page.wait_for_timeout(800)
            return True
        except Exception:
            pass
    return False


CHOICE_JS = r"""() => {
  const vis = e => e.getClientRects().length > 0;
  const short = t => t && t.length <= 40;
  const isOn = b => b.getAttribute('aria-pressed') === 'true' || b.getAttribute('aria-checked') === 'true'
                   || b.getAttribute('aria-selected') === 'true' || /\b(selected|active|checked|is-on)\b/i.test(b.className.toString());
  const btns = [...document.querySelectorAll('button, [role=radio], [role=option][aria-selected], label.pill, [class*=pill]')]
      .filter(b => vis(b) && short((b.innerText || '').trim()) && !/drop-down|remove value|add another|import|submit|next|cancel|back/i.test((b.innerText || '') + ' ' + (b.getAttribute('aria-label') || '')))
      .filter((b, _, all) => !all.some(o => o !== b && b.contains(o)));  // keep the actual buttons, not their wrappers
  const groups = new Map();
  for (const b of btns) {
    let n = b.parentElement, box = null;
    for (let i = 0; i < 6 && n; i++, n = n.parentElement) {
      const own = [...n.querySelectorAll('button, [role=radio], [class*=pill]')].filter(x => btns.includes(x));
      const text = (n.innerText || '').trim();
      const btnText = own.map(x => x.innerText.trim()).join(' ');
      if (own.length >= 2 && text.length > btnText.length + 8) { box = n; break; }
    }
    if (!box) continue;
    if (!groups.has(box)) groups.set(box, []);
    groups.get(box).push(b);
  }
  const out = [];
  let gi = 0;
  for (const [box, list] of groups) {
    if (list.some(isOn)) continue;
    const opts = list.map(x => x.innerText.trim());
    let q = box.innerText;
    for (const o of opts) q = q.split(o).join(' ');
    list.forEach((x, i) => x.setAttribute('data-autoapply-choice', gi + '-' + i));
    out.push({g: gi, q: q.trim().slice(0, 400), opts});
    gi++;
  }
  return out;
}"""


def fill_choice_buttons(page, rules, profile=None):
    """Pill-style answers (Yes / No, Bachelor's Degree, 2028 ...) that are buttons instead of dropdowns."""
    try:
        groups = page.evaluate(CHOICE_JS)
    except Exception:
        return
    for g in groups:
        ans = answer_for(g["q"], rules)
        if not ans:
            if answers.needs_person(g["q"], rules):
                answers.hold(g["q"])
            continue
        idx = pick_option([(None, "")] + [(i, t) for i, t in enumerate(g["opts"])], ans)
        if idx is None:
            idx = next((i for i, t in enumerate(g["opts"]) if t.strip().lower() == ans.strip().lower()), None)
        if idx is None:
            continue
        try:
            safe_click(page, page.locator(f'[data-autoapply-choice="{g["g"]}-{idx}"]').first)
            page.wait_for_timeout(300)
            note_rule(g["q"], ans, "button", rules, profile, shown=g["opts"][idx])
        except Exception:
            pass


def watched(page, fn, source_for, kind="text"):
    """Run fn(), then record every box whose value changed because of it. source_for(label) -> source."""
    before = filled.snapshot(page, LABEL_JS)
    fn()
    for c in filled.changed(before, filled.snapshot(page, LABEL_JS)):
        note(c["label"], c["value"], c["kind"] if c["kind"] in ("select", "date", "textarea") else kind,
             source_for(c["label"]))


def date_source(label):
    if re.search(r"grad", label, re.I):
        return "date:graduation"
    return "date:available_from" if re.search(r"start|avail|begin", label, re.I) else "date:profile dates"


def experience_source():
    """experience:<n>: the n-th entry, counted by how often a label (Job title...) has come round."""
    seen = {}
    def source(label):
        seen[label] = seen.get(label, 0) + 1
        return f"experience:{seen[label]}"
    return source


def radio_fill(page, rules, profile):
    """workday.fill_radios, then record the radios it checked (read from the page: the function stays untouched)."""
    before = filled.checked_radios(page)
    fill_radios(page, rules)
    for r in filled.newly_checked(before, filled.checked_radios(page)):
        q = " ".join(r["q"].split())
        for text in r["labels"]:
            q = q.replace(" ".join(text.split()), " ") if text.strip() else q
        q = " ".join(q.split()) or r["q"]
        m = filled.which_rule(r["q"], rules, profile) or filled.which_rule(
            " ".join([r["ids"][0] if r["ids"] else ""] + r["labels"]), rules, profile)
        if m:
            note(q, r["label"].strip(), "radio", m.source, None if filled.exact(m.answer, r["label"]) else "low")
        else:
            note(q, r["label"].strip(), "radio", "default")


def note_tags(page, profile):
    """Tag boxes (type and press Enter): one line with the values typed."""
    for el in page.locator("[data-aa-tags]").all():
        try:
            label = clean(el.evaluate(LABEL_JS))
            many, key = richtext.multi_values(label, profile)
            if many:
                note(label, ", ".join(many), "text", f"profile:{key}")
        except Exception:
            pass


def fill_all(page, profile, rules, done):
    filled.begin_pass(profile)
    handle_cookie_banner(page)
    fix_bad_prefills(page)
    upload_files(page, profile, done)
    upload_via_button(page, profile, done)
    fill_react_selects(page, profile, rules)
    richtext.fill_tag_inputs(page, profile, LABEL_JS)  # T22: "type and press Enter" tag boxes, before fill_text
    note_tags(page, profile)
    watched(page, lambda: experience.fill_experience(page, profile, LABEL_JS, done),  # T12: work history entries, before the text fillers
            experience_source())
    fill_text(page, profile)
    fill_years(page, profile)
    watched(page, lambda: dates.fill_dates(page, profile, LABEL_JS), date_source)  # T11: date boxes and month/day/year dropdowns
    fill_selects(page, rules, profile)
    fill_textareas(page, profile)
    def rich(label, near):
        ans = rich_answer(label, near, profile)
        if ans:
            note_rule(label, ans, "textarea", profile.get("text_answers", []), profile, origin="text_answers",
                      source=None if answer_for(label, profile.get("text_answers", [])) else (
                          "profile:work_history" if re.search(r"employment history|reason for leaving|(companies|employers)", label, re.I)
                          and profile.get("work_history") else f"essay:{essay_name(f'{label} {near}', profile)}"))
        return ans
    richtext.fill_rich(page, rich)  # T22: editors that aren't textareas
    radio_fill(page, rules, profile)
    fill_choice_buttons(page, rules, profile)
    fill_checkboxes(page, profile)
    check_current_roles(page)
    fill_missing_start_dates(page)
    click_agree_popups(page, profile)
    filled.save(paths.ACTIVE.dir, page.url)  # before any pause below, so the sheet shows what is filled so far
    # held: previously applied / referral (only with profile_answers_first) and the R1 always-pause subjects (always)
    answers.ask_held(page, pause, lambda: (page.url, step_heading(page)))
    essays.ask_held(page, pause, lambda: (page.url, step_heading(page)))  # only with essays: in profile.yaml
    file_limits.ask_held(page, pause, lambda: (page.url, step_heading(page)))  # an upload box none of her files fit
    greenhouse_upload.ask(page, pause, uploads_sent(done))  # T44: a Greenhouse upload the form doesn't have
    filled.save(paths.ACTIVE.dir, page.url)
    clear_markers(page)


def uploads_sent(done):
    return {d[3:] for d in done if d.startswith("gh:")}


# Working markers set by dates.py, experience.py and richtext.py. Removed after each fill_all so the page
# is left as the site built it, plus the values typed (test_answers compares pages byte for byte).
MARKERS = ("data-aa-date", "data-aa-exp", "data-aa-add", "data-aa-rich", "data-aa-tags", "data-aa-conf")
CLEAR_JS = r"""names => names.forEach(n => document.querySelectorAll('[' + n + ']').forEach(e => e.removeAttribute(n)))"""


def clear_markers(page):
    try:
        page.evaluate(CLEAR_JS, list(MARKERS))
    except Exception:
        pass


CODE_PAGE = re.compile(r"verification code|confirm your identity|enter the code|one.?time (pass)?(code|password)|\botp\b|passcode|security code|we sent (you )?a code", re.I)
SEND_CODE_BTN = re.compile(r"^\s*(get|send|request|email me)( a| the| my)? (one.?time (password|code|passcode)|code|otp|verification code|passcode)\s*$", re.I)
CODE_INPUTS = ('input[autocomplete="one-time-code"], input[maxlength="1"], input[maxlength="4"], input[maxlength="6"], '
               'input[maxlength="8"], input[inputmode="numeric"], input[name*="otp" i], input[id*="otp" i], '
               'input[name*="code" i]:not([name*="zip" i]):not([name*="postal" i]), input[id*="passcode" i], input[placeholder*="code" i]')


def is_code_page(page):
    try:
        if not CODE_PAGE.search(page.inner_text("body")[:5000]):
            return False
        boxes = page.locator(CODE_INPUTS)
        return any(boxes.nth(i).is_visible() for i in range(min(boxes.count(), 10)))
    except Exception:
        return False


def handle_code_page(page, profile):
    """Gets the code from the inbox and enters it. Falls back to asking the person."""
    import time
    from codes import fetch_code
    started = time.time() - 240  # the email was triggered a moment before this page appeared
    code = fetch_code(started, profile.get("email"))
    if not code:
        pause(page, "Enter the verification code from your email in the browser, click Verify, then press Enter here.")
        return
    singles = page.locator('input[maxlength="1"]').filter(visible=True)
    if singles.count() >= len(code):
        for d, box in zip(code, singles.all()):
            box.fill(d)
    else:
        box = page.locator(CODE_INPUTS).filter(visible=True).first
        box.click()
        page.keyboard.type(code, delay=80)
    page.wait_for_timeout(800)
    btn = find_button(page, r"^\s*(verify|confirm|submit|continue|next)")
    if btn:
        btn.click(timeout=8000)
    print("  entered verification code")
    page.wait_for_timeout(4000)


LINK_PAGE = re.compile(r"(check|verify|confirm) your (email|inbox|e-mail)|we('ve| have)? (just )?(sent|emailed) (you )?(a|an) "
                       r"(verification|confirmation|activation|validation|sign.?in|magic) (link|email|e-mail)|"
                       r"click (on )?the link (in|we sent)|(activate|verify|confirm) your account", re.I)


def is_link_page(page):
    """T13: the site emailed a verification LINK (not a code) and waits for it."""
    try:
        return bool(LINK_PAGE.search(page.inner_text("body")[:5000])) and not is_code_page(page) and real_fields(page) <= 1
    except Exception:
        return False


def handle_link_page(real, profile):
    """Opens the newest verification link from the inbox in this tab. Falls back to asking the person."""
    import time
    from codes import fetch_link
    link = fetch_link(time.time() - 240, profile.get("email"))
    if not link:
        pause(real, "Open the verification link from your email IN THIS BROWSER (paste it in this tab), "
                    "then press Enter here.")
        return
    print("  opening the verification link from the email")
    real.goto(link, wait_until="domcontentloaded", timeout=45000)
    real.wait_for_timeout(4000)


CAPTCHA_JS = r"""() => [...document.querySelectorAll('iframe')].some(f =>
   /hcaptcha\.com.*challenge|recaptcha\/(api2|enterprise)\/bframe|challenges\.cloudflare\.com/i.test(f.src || '')
   && f.getBoundingClientRect().height > 100 && getComputedStyle(f).visibility !== 'hidden')"""


def captcha_showing(page):
    try:
        return page.evaluate(CAPTCHA_JS)
    except Exception:
        return False


EMBED_HOSTS = re.compile(r"icims\.com|taleo\.net|successfactors\.|jobvite\.com|greenhouse\.io/embed|myworkdayjobs\.com|"
                         r"ultipro\.com|ukg\.net|paylocity\.com|adp\.com|smartrecruiters\.com", re.I)


class FramePage:
    """Lets the form code work inside an iframe: page-style calls go to the frame,
    keyboard / file chooser / popups still go to the real tab."""
    def __init__(self, page, frame):
        self._page, self._frame = page, frame

    def __getattr__(self, name):
        if name in ("keyboard", "mouse", "expect_file_chooser", "on", "context", "wait_for_timeout", "bring_to_front"):
            return getattr(self._page, name)
        try:
            return getattr(self._frame, name)
        except AttributeError:
            return getattr(self._page, name)


def embedded_form(page):
    """iCIMS (and some others) put the whole application inside an iframe. Returns that frame, or None.
    (Loading the frame on its own doesn't work: iCIMS bounces it back to the outer page.)"""
    best = None
    for fr in page.frames:
        if fr is page.main_frame or not EMBED_HOSTS.search(fr.url or ""):
            continue
        try:
            el = fr.frame_element()
            box = el.bounding_box()
            if box and box["height"] > 150 and (best is None or box["height"] > best[1]):
                best = (fr, box["height"])
        except Exception:
            pass
    return best[0] if best else None


def pick_country_code(page, country="United States"):
    """Custom 'Phone Country Code' dropdowns (iCIMS style): open, search, click the country."""
    try:
        box = page.locator('#dropdown.dropdown-select, [role=combobox][aria-label*="Country Code" i]').first
        if not box.count() or not box.is_visible():
            return False
        if re.search(re.escape(country), box.inner_text(), re.I):
            return True
        box.click(timeout=3000)
        page.wait_for_timeout(500)
        search = page.locator('#countryCode, input.dropdown-search').first
        if search.count() and search.is_visible():
            search.fill(country)
            page.wait_for_timeout(500)
        opt = page.locator('li[dropdown-result="US"]').first if country == "United States" else \
              page.locator('li[role=option]').filter(has_text=re.compile(re.escape(country), re.I)).first
        opt.click(timeout=3000)
        page.wait_for_timeout(400)
        ok = bool(re.search(re.escape(country), box.inner_text(), re.I))
        print("  phone country code:", country if ok else "FAILED")
        return ok
    except Exception as e:
        print("  country code error:", str(e)[:80])
        return False


# Final buttons. "Apply" is only final once we're inside the form (see looks_final), never a Next.
SUBMIT_BTN = r"^\s*(submit|send( my)? application|complete( my)? application|finish( my)?( application)?)"
APPLY_BTN = r"^\s*apply( now| for this job)?"
NEXT_BTN = r"^\s*(next( step)?|continue|save (and|&) continue|proceed|get started|start( application)?|let.?s go|i acknowledge.*)"
REVIEW_TEXT = re.compile(r"review (your |my |the )?application|review (and|&) submit|application (summary|review)|"
                         r"please review|review your (answers|information)", re.I)
CLOSED_TEXT = re.compile(r"no longer (accepting applications|available|open|active)|"
                         r"(job|position|posting|requisition|opening) (is |has been )?(closed|filled|expired|no longer)|"
                         r"(job|posting|requisition) (has )?expired|not (currently )?accepting applications|"
                         r"this (job|position|posting) (is )?(not|no longer) available", re.I)
ALREADY_TEXT = re.compile(r"(you('ve| have)|you) already applied|already (submitted|applied)|"
                          r"you have (previously )?applied (to|for) this", re.I)
CONFIRM_TEXT = re.compile(r"thank you for (applying|your application|submitting)|"
                          r"application (has been |was )?(successfully )?(submitted|received)|"
                          r"we('ve| have) received your application|successfully submitted", re.I)


def page_text(page, n=4000):
    try:
        return page.inner_text("body")[:n]
    except Exception:
        return ""


def real_fields(page):
    """Visible form fields, not counting site search / newsletter boxes on a job description page."""
    try:
        return page.evaluate(r"""() => [...document.querySelectorAll('input,select,textarea')]
          .filter(e => e.offsetParent !== null && !/^(hidden|search|submit|button|image|reset)$/.test(e.type)
                  && !/search|keyword|^q$|query|newsletter/i.test((e.name || '') + ' ' + (e.id || '') + ' ' + (e.placeholder || '')))
          .length""")
    except Exception:
        return 0


def page_outcome(page):
    """'closed' / 'already' / 'confirmed' when the page says so, else None."""
    t = page_text(page)
    if CONFIRM_TEXT.search(t) and not real_fields(page):
        return "confirmed"
    if ALREADY_TEXT.search(t) and not real_fields(page):  # not a form question like "Have you already applied...?"
        return "already"
    if CLOSED_TEXT.search(t) and not real_fields(page):
        return "closed"
    return None


OUTCOME_STATUS = {"confirmed": "submitted", "already": "skipped:already applied",
                  "closed": "skipped:posting closed"}


REVIEW_WORDS = "Review page. Check everything, then click Submit in the browser yourself."
LAST_REVIEW = {"message": ""}  # R20: the message of the review page a queued job stopped at


def review_message(page, done):
    """The words of the review pause. The normal path and the queue's review pass print the same ones."""
    return greenhouse_upload.warning(page, uploads_sent(done)) + REVIEW_WORDS


def review_result(page):
    """Status of a job whose review pause just ended: 'reviewed', or the confirmed note."""
    return assessments.submitted_note(page_text(page)) if page_outcome(page) == "confirmed" else "reviewed"


_ALIVE_JS = r"""() => {
  const fields = [...document.querySelectorAll('input,select,textarea')].filter(e => e.offsetParent !== null
    && !/^(hidden|search|submit|button|image|reset)$/.test(e.type)
    && !/search|keyword|^q$|query|newsletter/i.test((e.name || '') + ' ' + (e.id || '') + ' ' + (e.placeholder || ''))).length;
  const btn = [...document.querySelectorAll('button,input[type=submit],input[type=button],[role=button],a')].some(b =>
    b.offsetParent !== null && /^\s*(submit|send( my)? application|complete( my)? application|finish( my)?( application)?)/i.test(b.innerText || b.value || ''));
  return fields > 0 || btn;
}"""


def review_alive(page):
    """R20: is a queued tab still on its form (a field or a Submit button, in the page or an application frame)?"""
    try:
        if page.is_closed():
            return False
        for fr in page.frames:
            try:
                if fr.evaluate(_ALIVE_JS):
                    return True
            except Exception:
                pass
    except Exception:
        pass
    return False


# R15: colored outlines on filled fields at a review pause. Paint = one data-aa-conf attribute per box (plus one
# style tag and a legend that only shows while a box is marked), so removing the attribute undoes everything.
CONF_CSS = ('[data-aa-conf="high"]{outline:2px solid #2e9d5b!important;outline-offset:2px}'
            '[data-aa-conf="medium"]{outline:2px solid #d49a1f!important;outline-offset:2px}'
            '[data-aa-conf="low"]{outline:2px solid #d64545!important;outline-offset:2px}'
            '[data-aa-conf="legend"]{display:block!important;position:fixed;right:12px;bottom:12px;z-index:2147483647;'
            'background:#fff;color:#222;border:1px solid #bbb;border-radius:6px;padding:4px 8px;font:12px/1.4 sans-serif;'
            'pointer-events:none;outline:none!important}')

PAINT_JS = """([rows, css]) => {
  const LABEL = %s;
  const norm = t => String(t || '').toLowerCase().replace(/[^a-z0-9]+/g, '');
  const seen = new Set();
  const visible = e => { const r = e.getBoundingClientRect(); const cs = getComputedStyle(e);
    return r.width > 0 && r.height > 0 && cs.visibility !== 'hidden' && cs.display !== 'none'; };
  const boxes = [];
  for (const el of document.querySelectorAll('input, select, textarea, [contenteditable=""], [contenteditable="true"]')) {
    const type = (el.type || '').toLowerCase();
    if (['hidden', 'submit', 'button', 'reset', 'image'].includes(type)) continue;
    const isFile = type === 'file', isGroup = type === 'radio' || type === 'checkbox';
    if (!isFile && !visible(el)) continue;
    let target = el, labels = [];
    try { labels.push(norm(LABEL(el))); } catch (e) {}
    if (isFile) { if (!visible(el)) target = el.closest('label') || el.parentElement || el; }
    if (isGroup) {
      target = el.closest('fieldset, [role=radiogroup], [role=group]') || (el.parentElement && el.parentElement.parentElement) || el;
      if (seen.has(target)) continue;
      seen.add(target);
      const lg = target.querySelector('legend, [class*="label"], label');
      if (lg && !lg.contains(el)) labels.push(norm(lg.innerText));
    }
    boxes.push({target, labels, group: isGroup});
  }
  const used = [], taken = new Set();
  rows.forEach(r => {
    const key = norm(r.label); if (!key) return;
    const group = r.kind === 'radio' || r.kind === 'checkbox';
    for (let i = 0; i < boxes.length; i++) {
      if (taken.has(i) || boxes[i].group !== group || !boxes[i].labels.includes(key)) continue;
      taken.add(i); used.push(r.idx);
      boxes[i].target.setAttribute('data-aa-conf', r.confidence);
      break;
    }
  });
  if (used.length) {
    if (!document.querySelector('style[data-aa-conf="style"]')) {
      const st = document.createElement('style'); st.setAttribute('data-aa-conf', 'style'); st.textContent = css;
      (document.head || document.documentElement).appendChild(st);
    }
    let lg = document.querySelector('div[data-aa-conf="legend"]');
    if (!lg) {
      lg = document.createElement('div'); lg.setAttribute('data-aa-conf', 'legend'); lg.style.display = 'none';
      const dot = (c, t) => '<span style="color:' + c + '">\u25cf</span> ' + t;
      lg.innerHTML = 'HandsOff filled: ' + dot('#2e9d5b', 'sure') + ' &nbsp;' + dot('#d49a1f', 'check') + ' &nbsp;' + dot('#d64545', 'guess');
      (document.body || document.documentElement).appendChild(lg);
    }
  }
  return used;
}""" % LABEL_JS

def _conf_frames(page):
    try:
        frames = list(page.frames)
        return frames or [page]
    except Exception:
        return [page]


def paint_confidence(page, rows):
    """Outline each filled box: green high, amber medium, red low. Never raises."""
    try:
        todo = [{"idx": i, "label": r.get("label", ""), "kind": r.get("kind", ""), "confidence": r.get("confidence")}
                for i, r in enumerate(rows or []) if r.get("confidence") in ("high", "medium", "low")]
        for fr in _conf_frames(page):
            if not todo:
                break
            try:
                used = fr.evaluate(PAINT_JS, [todo, CONF_CSS])
            except Exception:
                continue
            todo = [t for t in todo if t["idx"] not in set(used or [])]
    except Exception:
        pass


def clear_confidence(page):
    """Remove every outline, the legend and the style tag, in every frame. Never raises."""
    for fr in _conf_frames(page):
        try:
            fr.evaluate("() => document.querySelectorAll('style[data-aa-conf],div[data-aa-conf=\"legend\"]')"
                        ".forEach(e => e.remove())")  # first, while they still carry the attribute
            fr.evaluate(CLEAR_JS, ["data-aa-conf"])
        except Exception:
            pass


def review_pause(page, msg, profile, rows=None):
    """R15: the review pause, with outlines first when confidence_outlines is on. Always cleared after."""
    on = False
    try:
        on = filled.outline_setting(profile)
    except ValueError:
        pass
    if not on:
        pause(page, msg)
        return
    try:
        paint_confidence(page, filled.current() if rows is None else rows)
        pause(page, msg)
    finally:
        clear_confidence(page)


def apply_generic(page, profile, auto_submit=False, job=None, queue=False):
    progress.emit("opening")
    placeholders.set_job(job)  # R10: {firm} {desk} {location} {title} in saved answers
    try:
        return _apply_generic(page, profile, auto_submit, queue)
    finally:
        placeholders.clear()
        progress.emit("done")


STEP_JS = """() => {
  const out = [], sel = '[class*="step" i],[class*="progress" i],[class*="wizard" i],[aria-label*="step" i],[aria-label*="progress" i],[role="progressbar"]';
  for (const e of document.querySelectorAll(sel)) {
    if (!e.offsetParent && e.tagName !== 'BODY') continue;
    const t = (e.innerText || '').trim();
    if (t && t.length < 120) out.push(t);
    const n = e.getAttribute('aria-valuenow'), m = e.getAttribute('aria-valuemax');
    if (n && m) out.push(n + ' of ' + m);
    if (out.length > 40) break;
  }
  return out;
}"""


def page_step(page):
    try:
        return progress.step_of(page.evaluate(STEP_JS))
    except Exception:
        return None, None


def _apply_generic(page, profile, auto_submit=False, queue=False):
    answers.reset()
    essays.reset()
    file_limits.reset()
    greenhouse_upload.reset()
    filled.start(profile.get("_job_url") or "")  # apply.py doesn't set _job_url yet: "job" stays "" until it does
    filled.save(paths.ACTIVE.dir)  # forget the last job's list on disk, too
    rules = rules_for(profile)
    if not profile.get("full_name"):
        profile["full_name"] = f"{profile.get('first_name', '')} {profile.get('last_name', '')}".strip()
    visited = set()
    done = set()  # file kinds already uploaded in this application
    apply_clicks = 0
    seen_form = False  # once we've been inside the form, an "Apply" button means submit, not start
    real = page
    told = False
    for _ in range(15):
        page = real
        wait_until_stable(page)
        _pg, _tot = page_step(page)
        progress.emit("filling", _pg or len(visited) + 1, _tot)
        fr = embedded_form(real)
        if fr is not None:
            if not told:
                print("  form is inside a frame, filling it there")
                told = True
            page = FramePage(real, fr)
            wait_until_stable(page)
        if captcha_showing(page):
            ask_human("CAPTCHA on screen. Solve it in the browser (don't click anything else).")
            page.wait_for_timeout(2000)
        if icims_auth.handle(page, profile, pause):
            progress.emit("signing_in")
            continue
        out = page_outcome(page)
        if out:
            print(f"  page says: {out}")
            return assessments.submitted_note(page_text(page)) if out == "confirmed" else OUTCOME_STATUS[out]
        asmt = assessments.on_assessment(real.url, page_text(page), real_fields(page),
                                         find_button(page, assessments.START_BTN) is not None)
        if asmt:
            print(f"  assessment page ({asmt}): leaving it for you, marked manual")
            return assessments.manual_result(asmt)
        pick_country_code(page, profile.get("phone_country", "United States"))
        for tel in page.locator('input[autocomplete="tel-national"], input[autocomplete="tel"], input[type="tel"], #phoneNumber').all():
            try:
                if tel.is_visible() and not tel.input_value() and profile.get("phone"):
                    tel.fill(str(profile["phone"]))
            except Exception:
                pass
        try:
            if re.search(r"too many attempts|maximum number of attempts|try again (later|in \d+)", page.inner_text("body")[:3000], re.I):
                print("  site says too many attempts, skipping for now")
                return "retry_later"
        except Exception:
            pass
        send = find_button(page, SEND_CODE_BTN.pattern)
        if send is not None and "send_code" not in done:
            fill_all(page, profile, rules, done)  # email box first
            safe_click(page, send)
            done.add("send_code")
            print("  asked the site to email a code:", send.inner_text().strip())
            page.wait_for_timeout(3000)
        if is_code_page(page):
            progress.emit("signing_in")
            handle_code_page(page, profile)
            continue
        if "email_link" not in done and is_link_page(page):
            done.add("email_link")  # once per application, so a page that keeps saying it can't loop
            progress.emit("signing_in")
            handle_link_page(real, profile)
            continue
        fill_all(page, profile, rules, done)
        page.wait_for_timeout(1500)
        fill_all(page, profile, rules, done)  # second pass catches fields revealed by the first
        live_thumb.snap(page, paths.ACTIVE.dir)  # R24: throttled

        if real_fields(page):
            seen_form = True
        submit = find_button(page, SUBMIT_BTN)
        nxt = find_button(page, NEXT_BTN)
        looks_final = seen_form or bool(REVIEW_TEXT.search(page_text(page)))
        if not submit and not nxt and looks_final:
            submit = find_button(page, APPLY_BTN)  # e.g. SuccessFactors: the final button just says "Apply"
        if submit and not nxt:
            if not auto_submit:
                msg = review_message(page, done)
                if queue:  # R20: apply.py walks the queued tabs later; the queue emits its own progress
                    LAST_REVIEW["message"] = msg
                    filled.save(paths.ACTIVE.dir, page.url)
                    live_thumb.snap(page, paths.ACTIVE.dir, force=True)
                    return "queued"
                progress.emit("review")
                review_pause(page, msg, profile)  # R15: optional outlines while the person looks
                return review_result(page)
            safe_click(page, submit)
            page.wait_for_timeout(5000)
            return "submitted"
        if not nxt and apply_clicks < 2 and not looks_final:
            ap = find_button(page, APPLY_BTN) or next(
                (l for l in page.get_by_role("link", name=re.compile(r"^\s*apply( now)?\s*$", re.I)).all() if l.is_visible()), None)
            if ap:
                apply_clicks += 1
                print("  back on the job page, clicking Apply again")
                ap.click(timeout=8000)
                page.wait_for_timeout(4000)
                continue
        if not nxt:
            # the page may still be switching steps (e.g. right after a code is accepted): wait and look again
            def snap():
                try:
                    return page.url + form_signature(page)
                except Exception:
                    return None
            before, moved = snap(), False
            for _ in range(10):
                page.wait_for_timeout(1500)
                if snap() != before:
                    moved = True
                    break
                nxt = find_button(page, NEXT_BTN)
                if nxt:
                    break
            if moved:
                print("  page changed, filling the new step")
                continue
        if not nxt:
            pause(page, "Can't find a Next button. Fill what's left and get to the next step yourself.")
            continue
        handle_cookie_banner(page)
        before = form_signature(page)
        errs_before = error_count(page)
        if not safe_click(page, nxt):
            pause(page, "Couldn't click Next (something is covering it). Close any popup, DON'T click Next, then press Enter.")
            continue
        moved = False
        for _ in range(12):  # give the next step up to ~12s to load
            page.wait_for_timeout(1000)
            sig = form_signature(page)
            if sig != before and sig not in visited:
                moved = True
                break
            if error_count(page) > errs_before:
                break
        visited.add(before)
        if moved:
            page.wait_for_timeout(1500)
        else:
            pause(page, "This page has required fields it couldn't fill (see the red messages).\n"
                      "    Fill them in the browser, DON'T click Next, then press Enter and the script will.")
    return "error:stuck after 15 rounds"
