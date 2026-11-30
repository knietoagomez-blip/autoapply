"""Drives a Workday application: account, resume, standard questions, review."""
import json
import os
import re
import time
from pathlib import Path
from urllib.parse import urlparse

import yaml
from playwright.sync_api import TimeoutError as PWTimeout

import answers
import dates
import file_limits
import filled
import gpa_cutoff
import learn
import live_thumb
import manual_submit
import paths
import placeholders
import profile_fields
import progress

ACCOUNTS = paths.ACTIVE.accounts  # one file per person: Workday tenants they already have an account on


def short_path(path):
    """A person's file as printed in messages, e.g. profiles/maria/profile.yaml."""
    try:
        return str(path.relative_to(paths.ROOT))
    except ValueError:
        return str(path)


def A(aid):
    return f'[data-automation-id="{aid}"]'


def ask_human(msg):
    reply = input(f"\n>>> {msg}\n    Press Enter here when done... ")
    manual_submit.after_pause(reply)  # submitted by hand during the pause? raises, and apply.py records it


def visible(page, sel, timeout=500):
    # only visible matches count: Workday often keeps hidden copies of links/buttons in the page
    try:
        page.locator(sel).locator("visible=true").first.wait_for(state="visible", timeout=timeout)
        return True
    except PWTimeout:
        return False


def press(page, aid):
    btn = page.locator(A(aid)).locator("visible=true").first
    if not btn.count():
        btn = page.locator(A(aid)).first
    press_loc(btn)


def press_loc(btn, use_click_filter=True):
    """Workday often covers buttons with an invisible 'click_filter' div."""
    try:
        btn.click(timeout=3000)
        return
    except Exception:
        pass
    if use_click_filter:
        try:
            btn.locator("xpath=..").locator(A("click_filter")).first.click(timeout=3000)
            return
        except Exception:
            pass
    btn.dispatch_event("click")


def tenant_of(url):
    u = urlparse(url)
    if "myworkdaysite.com" in u.netloc:  # shared host: /recruiting/<tenant>/..., sometimes after /en-US
        parts = [p for p in u.path.split("/") if p]
        if "recruiting" in parts[:-1]:
            return parts[parts.index("recruiting") + 1]
        return parts[1] if len(parts) > 1 else u.netloc
    return u.netloc.split(".")[0]


def load_accounts():
    return json.loads(ACCOUNTS.read_text()) if ACCOUNTS.exists() else {}


def save_accounts(a):
    ACCOUNTS.write_text(json.dumps(a, indent=2))


# Optional, one per person, next to accounts.json: firms where the bot must not sign in. Names only.
#   pause_signin: [tenant, ...]      their password isn't WORKDAY_PASSWORD, or they use another email
#   pause_signin_hosts: [wd999, ...] same, for every tenant on that Workday server
SIGNIN_TRIED = set()  # tenants given their one sign-in (or account creation) this run. NOT cleared between jobs.
BY_HAND = "Sign in by hand, then press Continue"


def pause_reason(tenant, url=""):
    """Why the person has to sign in at this firm themselves, or None."""
    path = ACCOUNTS.parent / "workday_firms.yaml"
    if not path.exists():
        return None
    try:
        lists = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        names = {str(n).strip().lower() for n in lists.get("pause_signin") or []}
        hosts = {str(n).strip().lower() for n in lists.get("pause_signin_hosts") or []}
    except (OSError, UnicodeError, yaml.YAMLError, AttributeError, TypeError):
        return f"couldn't read {short_path(path)}"  # unsure which firms are safe: try none
    if tenant.lower() in names or hosts & set((urlparse(url).hostname or "").lower().split(".")):
        return "this firm is on your sign-in-by-hand list"
    return None


DUMP_JS = r"""() => {
  const shown = e => e.getClientRects().length > 0;
  const aidOf = e => e.getAttribute('data-automation-id') || '';
  const label = e => { const f = e.closest('[data-automation-id^="formField"]') || e.closest('fieldset');
                       return ((f && f.innerText) || e.getAttribute('aria-label') || '').trim().slice(0, 120); };
  // password, passcode and PIN boxes, judged by the box's OWN names and labels (a sign-in form's heading
  // mentions a password too, and its email box should stay readable)
  const SECRET = /pass ?word|pass ?code|pass ?phrase|passwd|\bpwd\b|\bpin\b|\bpin ?code\b/i;
  const ownWords = e => {
    const f = e.closest('[data-automation-id^="formField"]') || e.closest('fieldset');
    const heading = f && f.querySelectorAll('input:not([type=hidden]), textarea').length === 1
      ? ((f.querySelector('legend, label') || {}).innerText || '') : '';
    const by = (e.getAttribute('aria-labelledby') || '').split(/\s+/)
      .map(id => (document.getElementById(id) || {}).innerText || '');
    return [heading, ...by, ...[...(e.labels || [])].map(l => l.innerText), aidOf(e), e.id, e.getAttribute('name'),
            ...['autocomplete', 'placeholder', 'aria-label'].map(a => e.getAttribute(a))]
      .join(' | ').replace(/([a-z0-9])([A-Z])/g, '$1 $2').replace(/[_\-\[\].]+/g, ' ');
  };
  const secret = e => e.type === 'password' || SECRET.test(ownWords(e));
  // real markup, without scripts/styles/icons and without anything typed into password boxes
  const html = (e, max) => {
    const c = e.cloneNode(true);
    // judged on the page's own boxes (a copy has lost its labels), then removed from the matching copy
    const boxes = n => [n, ...n.querySelectorAll('input')];
    const copies = boxes(c);
    boxes(e).forEach((x, i) => {
      if (x.tagName === 'INPUT' && secret(x)) ['value', 'aria-valuenow', 'aria-valuetext', 'data-value'].forEach(a => copies[i].removeAttribute(a));
    });
    c.querySelectorAll('script,style,svg,noscript').forEach(x => x.remove());
    return c.outerHTML.slice(0, max);
  };
  const buttons = [...document.querySelectorAll('button,a,[role=button],input[type=submit],input[type=button]')]
    .filter(shown).map(e => ({text: (e.innerText || e.value || e.getAttribute('aria-label') || '').trim().slice(0, 40), aid: aidOf(e)}))
    .filter(b => b.text || b.aid);
  const fields = [...document.querySelectorAll('input,select,textarea,button[aria-haspopup],[role=combobox],[role=listbox]')]
    .filter(e => e.type !== 'hidden' && (shown(e) || e.type === 'file'))
    .map(e => ({tag: e.tagName, type: e.type || e.getAttribute('role'), id: e.id, name: e.getAttribute('name') || '',
                aid: aidOf(e), label: label(e), value: secret(e) ? (e.value ? '(hidden)' : '') : (e.value || '').slice(0, 60),
                required: e.required || e.getAttribute('aria-required') === 'true',
                invalid: e.getAttribute('aria-invalid') === 'true'}));
  const aids = [...new Set([...document.querySelectorAll('[data-automation-id]')].filter(shown).map(aidOf))];
  const errEls = [...document.querySelectorAll('body *')].filter(e => shown(e) && (
      /error|alert/i.test(aidOf(e)) || e.getAttribute('role') === 'alert' || e.getAttribute('aria-invalid') === 'true' ||
      [...e.childNodes].some(n => n.nodeType === 3 && /errors? found/i.test(n.textContent))));
  const errors = errEls.slice(0, 25).map(e => {
    let box = e;
    if (/errors? found/i.test(e.textContent)) for (let i = 0; i < 2 && box.parentElement; i++) box = box.parentElement;
    return {text: (e.innerText || '').trim().slice(0, 300), markup: html(box, 3000)};
  });
  const form_fields = [...document.querySelectorAll('[data-automation-id^="formField"]')]
    .filter(shown).slice(0, 60).map(e => html(e, 5000));
  return {headings: [...document.querySelectorAll('h1,h2,h3,h4')].filter(shown).map(e => e.innerText.trim()),
          errors, buttons: buttons.slice(0, 80), fields, automation_ids: aids.slice(0, 300),
          form_fields, page_html: html(document.body, 250000)};
}"""


NOTES = []    # things that didn't work (e.g. a prompt box choice), with the markup seen at that moment
DUMPS = []    # earlier pauses in this run, so a later pause doesn't erase the page that went wrong


def dump_page(page, reason=""):
    """Writes what the script sees on the Workday page to this person's debug file, for troubleshooting."""
    entry = {"time": time.strftime("%H:%M:%S"), "reason": reason}
    try:
        entry.update({"url": page.url, "notes": NOTES[-10:], **page.evaluate(DUMP_JS)})
    except Exception as e:
        entry.update({"dump_failed": str(e), "notes": NOTES[-10:]})
    try:
        text = json.dumps({**entry, "earlier_this_run": DUMPS[-5:]}, indent=1)
        pw = os.environ.get("WORKDAY_PASSWORD")
        if pw:
            text = text.replace(json.dumps(pw)[1:-1], "(hidden)")
        paths.ACTIVE.debug.write_text(text)
        DUMPS.append(json.loads(json.dumps(entry)))
    except Exception as e:
        print(f"  couldn't write {short_path(paths.ACTIVE.debug)}:", str(e)[:100])


# ---------- "What I filled" (filled.py): what the app set on this application, shown at each pause ----------
# Recorded only where a value was really set, never worked out by comparing the page: that would list what
# the person fixed during a pause as the app's own work. Nothing from sign-in or code pages.

def note(label, value, kind, source, confidence=None):
    try:
        filled.record(label, value, kind, source, confidence)
    except Exception:
        pass


OWN_QUESTION_JS = r"""el => {
  const clean = x => String(x || '').replace(/\*/g, '').trim();
  const labelled = (el.getAttribute('aria-labelledby') || '').split(/\s+/).map(id => document.getElementById(id))
    .filter(Boolean).map(x => x.innerText || x.textContent || '');
  const linked = labelled.map(clean).find(Boolean);
  if (linked) return linked;
  const direct = clean(el.getAttribute('aria-label'));
  if (direct) return direct;
  const associated = el.labels && [...el.labels].map(x => clean(x.innerText || x.textContent || '')).find(Boolean);
  if (associated) return associated;
  const field = el.closest('[data-automation-id^="formField"]');
  if (field && !field.querySelector('[data-automation-id^="formField"]')) {
    const ownLabel = [...field.querySelectorAll('label, legend')].map(x => clean(x.innerText || x.textContent || '')).find(Boolean);
    if (ownLabel) return ownLabel;
  }
  const group = el.closest('fieldset');
  const legend = group && group.querySelector(':scope > legend');
  if (!legend) return '';
  const controls = [...group.querySelectorAll('input:not([type="hidden"]):not([type="file"]), select, textarea, button[aria-haspopup="listbox"]')];
  const radioGroup = controls.length > 0 && controls.every(x => x.type === 'radio')
    && new Set(controls.map(x => x.name || x.id)).size === 1;
  const dateGroup = controls.length > 0 && controls.every(x =>
    /^dateSection/.test(x.getAttribute('data-automation-id') || '') ||
    ['MM', 'DD', 'YYYY'].includes(x.getAttribute('placeholder')) ||
    ['Month', 'Day', 'Year'].includes(x.getAttribute('aria-label')));
  if (controls.length === 1 || radioGroup || dateGroup)
    return clean(legend.innerText || legend.textContent);
  return '';
}"""


def own_question(field, fallback=""):
    """Return only this field's associated/dedicated label, never its value or entry text."""
    try:
        return " ".join(str(field.evaluate(OWN_QUESTION_JS) or fallback).split())
    except Exception:
        return " ".join(str(fallback).split())


def never_blocked(question, settings):
    """Hold and skip a direct write when this field's own label matches never_answer."""
    if not getattr(settings, "never", None):
        return False
    q = " ".join(str(question or "").split())
    if any(pattern.search(q) for pattern in settings.never):
        answers.hold(q, "never_answer")
        return True
    return False


def field_blocked(field, settings, fallback=""):
    """Read a field's label only when a profile actually has never_answer patterns."""
    if not getattr(settings, "never", None):
        return False
    return never_blocked(own_question(field, fallback), settings)


def protected_fields(container, settings):
    """Labeled fields in a container that must not be written or removed."""
    if not getattr(settings, "never", None):
        return []
    protected = []
    try:
        fields = container.locator('[data-automation-id^="formField"], input, textarea, select, button[aria-haspopup="listbox"]').all()
        for field in fields:
            q = " ".join(str(field.evaluate(OWN_QUESTION_JS) or "").split())
            if q and any(pattern.search(q) for pattern in settings.never):
                answers.hold(q, "never_answer")
                protected.append(field)
    except Exception:
        answers.hold("Could not verify protected fields before a Workday change", "never_answer")
        return [container]
    return protected


def section_question(page, section, selector=None):
    """Read a section's explicit accessible label without reading its neighboring fields."""
    selector = selector or ENTRY_SECTION.format(section)
    try:
        question = page.locator(selector).evaluate(r"""el => {
          const ids = (el.getAttribute('aria-labelledby') || '').split(/\s+/).filter(Boolean);
          return ids.map(id => document.getElementById(id)).filter(Boolean)
            .map(node => node.innerText || node.textContent || '').find(text => text.trim()) ||
            el.getAttribute('aria-label') || '';
        }""")
    except Exception:
        question = ""
    return " ".join(str(question or section.replace("-", " ")).split())


def section_blocked(page, section, settings, selector=None):
    """Check a section action without reading the DOM when no never_answer patterns exist."""
    if not getattr(settings, "never", None):
        return False
    return never_blocked(section_question(page, section, selector), settings)


def note_rule(label, value, kind, rules, shown=None, origin=None, fallback=None):
    """A box filled from a rule. shown = what the box ended up with: anything but the rule's own words (a
    closest-option pick) is marked low. fallback = the other text answer_for was tried on."""
    try:
        m = filled.which_rule(label, rules, None, origin)
        if m is None and fallback:
            m = filled.which_rule(fallback, rules, None, origin)
        ok = shown is None or filled.exact(value, shown)
        filled.record(label, shown if shown not in (None, "") else value, kind, m.source if m else "default",
                      None if ok else "low")
    except Exception:
        pass


def plain_question(question, options=()):
    """The question without the dropdown's own "Select One" or the radio options mixed into its text."""
    text = " ".join(str(question).split())
    for option in sorted((" ".join(str(o).split()) for o in options), key=len, reverse=True):
        if option:
            text = re.sub(r"(?<!\w)" + re.escape(option) + r"(?!\w)", " ", text)
    text = re.sub(r"\bselect one\b|\brequired\b|\*", " ", text, flags=re.I)
    return " ".join(text.split()) or " ".join(str(question).split())


def save_sheet(page):
    if JOB.get("sheet"):  # only a Workday application: generic.py also reaches pause() through fill_radios
        try:
            filled.save(paths.ACTIVE.dir, page.url)
        except Exception:
            pass


# ---------- learn the answers picked by hand at a pause (learn.py) ----------
# Only on the application steps (never sign-in, account or code pages), only choices (dropdowns and radios:
# Workday fills no typed box from text_answers), and only while the page stays on the same step. Workday keeps
# one address across steps, so learn.py's own same-page check isn't enough. Nothing is saved without a click.

# Workday's own dropdowns are buttons, which learn.capture doesn't read. The question is the field's label (the
# field's whole text includes the chosen answer). Degree and language rows are filled from the profile: left out.
# No eval(), and no list is ever opened.
LEARN_DROPDOWNS_JS = r"""() => {
  const out = [], seen = {};
  document.querySelectorAll('button[aria-haspopup="listbox"]').forEach(b => {
    if (!b.getClientRects().length) return;
    if (b.closest('[role=group][aria-labelledby$="-panel"], [role=group][aria-labelledby$="-section"]')) return;
    const f = b.closest('[data-automation-id^="formField"]') || b.closest('fieldset');
    const lab = f && f.querySelector('label, legend');
    if (!lab) return;
    const base = f.getAttribute('data-automation-id') || b.id;
    seen[base] = (seen[base] || 0) + 1;
    const label = lab.contains(b) ? lab.innerText.replace(b.innerText, ' ') : lab.innerText;
    const value = b.innerText.trim();
    out.push({key: 'workday:' + base + '#' + seen[base], kind: 'select', label: label.replace(/\s+/g, ' ').trim().slice(0, 300),
              value: /^select one$/i.test(value) ? '' : value, options: [], secret: false});
  });
  return out;
}"""
# Questions whose answer belongs to one firm or one job, so a saved rule would give it everywhere. learn.py
# already refuses previously-applied, referral, criminal, disability, salary and relatives questions.
ONE_JOB_ONLY = re.compile(
    r"\b(former|formerly|previous|previously|past|prior|current|currently|existing)\b.{0,40}"
    r"\b(employee|associate|team member|intern|employed|work(ed|ing)? (for|at|with))\b|"
    r"\b(worked|employed|interned)\b.{0,20}\b(for|at|with|by)\b|"
    r"\b(office|location|desk|division|department|business (unit|group|line)|team|role|position|city)s?\b"
    r".{0,40}\b(prefer|preference|interest|interested|applying)|"
    r"\b(prefer(red|ence)?|which|what)\b.{0,40}\b(office|location|desk|division|business (unit|group|line)|role|position)s?\b",
    re.I | re.S)


def workday_capture(page, guard=None):
    """The choices on the page now, in learn.capture's shape. Everything that mustn't be offered keeps its
    label (learn.py uses all labels to keep patterns narrow) and loses its value."""
    found = learn.capture(page)
    guard = guard if guard is not None else answers.settings(JOB.get("profile"))
    try:
        drops = page.evaluate(LEARN_DROPDOWNS_JS)
    except Exception:
        drops = []
    fields = list(found.get("fields") or []) + drops
    for f in fields:
        if never_blocked(f.get("label"), guard):
            f["value"] = ""
        # a typed box, or a search box reported as a dropdown (no option list), is not a choice
        choice = f.get("kind") == "radio" or (f.get("kind") == "select" and "options" in f)
        label = str(f.get("label") or "")
        if not choice or COMMUTE.search(label) or ONE_JOB_ONLY.search(label):
            f["value"] = ""
    return {"url": found.get("url") or page.url, "fields": fields}


def can_learn_here(page):
    return not page.locator(AUTH_FORM).locator("visible=true").count() and not is_code_page(page)


def learn_before(page):
    """What's on the page before the person touches it, or None when nothing may be learned. Never raises."""
    try:
        if not JOB.get("learn") or not can_learn_here(page):
            return None
        step = signature(page)
        return {"step": step, "found": workday_capture(page, answers.settings(JOB.get("profile")))} if step else None
    except Exception:
        return None


def learn_after(page, before):
    """Keeps what the person picked as suggestions. Never raises for its own mistakes; a stop (BaseException:
    SubmittedByHand, SystemExit, Ctrl-C) is not caught here or anywhere around the pause."""
    if not before:
        return
    try:
        if not can_learn_here(page) or signature(page) != before["step"]:
            return
        after = workday_capture(page, answers.settings(JOB.get("profile")))

        def shown(f):
            return learn.norm(learn.clean_label(f.get("label"), f.get("options"))), f.get("value")

        # Workday can redraw a step with new ids: a question that already showed this answer wasn't picked now
        had = {shown(f) for f in before["found"]["fields"] if f.get("value")}
        for f in after["fields"]:
            if shown(f) in had:
                f["value"] = ""
        learn.note_changes(paths.ACTIVE.dir, before["found"], after, page.url, profile=JOB.get("profile"))
    except Exception:
        pass


def pause(page, msg):
    before = learn_before(page)
    save_sheet(page)
    dump_page(page, msg)
    # the run waits in input() from here on, so this is the picture of the page that needs the person
    live_thumb.snap(page, paths.ACTIVE.dir, force=True)
    ask_human(msg)  # nothing around this: SubmittedByHand and a stop go straight up
    learn_after(page, before)


def review_pause(page, msg, profile):
    """R15: the review pause, with the fields HandsOff filled outlined when confidence_outlines is on.
    generic.review_pause goes through generic's own pause, so only its paint and clear are used. Outlines are
    decoration: if they fail it is a plain pause, and nothing the pause raises is caught."""
    paint = None
    try:
        if filled.outline_setting(profile):
            import generic as paint  # here: generic.py imports this file
            paint.paint_confidence(page, filled.current())
    except Exception:
        pass
    try:
        pause(page, msg)
    finally:
        if paint:
            try:
                paint.clear_confidence(page)
            except Exception:
                pass


NEXT_IDS = ("bottom-navigation-next-button", "pageFooterNextButton")
NEXT_TEXT = re.compile(r"^\s*(next|continue|save and continue|review|submit(?: application)?)\s*$", re.I)
SUBMIT_TEXT = re.compile(r"submit", re.I)
AUTH_FORM = f'{A("signInSubmitButton")}, {A("createAccountSubmitButton")}'


def find_next(page):
    """The visible Next/Continue/Review/Submit button, or None. Never matches Back, Save for later, Cancel."""
    for aid in NEXT_IDS:
        loc = page.locator(A(aid)).locator("visible=true")
        if loc.count():
            return loc.first
    for b in page.get_by_role("button", name=NEXT_TEXT).all():
        try:
            if b.is_visible():
                return b
        except Exception:
            pass
    return None


def is_submit(page, button):
    if button.and_(page.get_by_role("button", name=SUBMIT_TEXT)).count():
        return True
    names = button.evaluate(r"""el => [el.innerText, el.getAttribute('aria-label'), el.value,
      el.getAttribute('title'), ...(el.getAttribute('aria-labelledby') || '').split(/\s+/)
        .map(id => el.ownerDocument.getElementById(id)?.textContent)]""")
    return any(name and SUBMIT_TEXT.search(name) for name in names)


# ---------- "already applied" and removed postings ----------

# Narrower than generic.py's wording on purpose (and generic imports this file): a job marked skipped is never
# applied to, and descriptions say things like "until the position is filled".
ALREADY_APPLIED = re.compile(r"(?<!if )\byou(?:['’]ve| have) already (?:applied|submitted (?:an|your) application)\b", re.I)
POSTING_GONE = re.compile(r"page you are looking for (?:doesn['’]t|does not) exist|"
                          r"(?<!until )this (?:job|job posting|position|posting|requisition) (?:is no longer "
                          r"(?:available|open|active|posted|accepting applications)|has (?:been (?:closed|filled|removed)|expired))|"
                          r"no longer accepting applications for this (?:job|position|role)", re.I)
# anything that means there is still something to do here
STILL_OPEN = ", ".join(A(a) for a in ("adventureButton", "autofillWithResume", "applyManually", "createAccountLink",
                                       "signInLink", "signInSubmitButton", "createAccountSubmitButton",
                                       "file-upload-input-ref"))


class JobUnavailable(Exception):
    """The page says there is nothing to apply to. `status` is what the tracker gets."""

    def __init__(self, status, words):
        super().__init__(words)
        self.status, self.words = status, words


def unavailable(page):
    """(tracker status, the page's words) when it plainly says already applied or posting gone, else None.
    Only a short page with no fields, no Apply, sign-in or Next button counts."""
    try:
        text = page.inner_text("body")
        if len(text) > 1500:
            return None
        text = " ".join(text.split())
        for status, rx in (("skipped:already applied", ALREADY_APPLIED), ("skipped:posting closed", POSTING_GONE)):
            found = rx.search(text)
            if not found:
                continue
            fields = page.locator("input:not([type=hidden]):not([type=search]), select, textarea")
            apply_button = re.compile(r"^\s*apply\b", re.I)
            for loc in (fields, page.locator(STILL_OPEN), page.get_by_role("button", name=apply_button),
                        page.get_by_role("link", name=apply_button)):
                if loc.locator("visible=true").count():
                    return None
            if find_next(page):
                return None
            return status, found.group(0)
    except Exception:  # the page is changing under us: not a clear statement
        return None
    return None


def check_unavailable(page):
    found = unavailable(page)
    if found:
        raise JobUnavailable(*found)


def on_application(page, timeout):
    end = time.time() + timeout / 1000
    while time.time() < end:
        check_unavailable(page)
        if not page.locator(AUTH_FORM).locator("visible=true").count() and (
                find_next(page) or page.locator(A("file-upload-input-ref")).count()):
            return True
        page.wait_for_timeout(500)
    return False


# ---------- emailed codes and "too many attempts" (copied from generic.py, which imports this file) ----------

TOO_MANY = re.compile(r"too many attempts|maximum number of attempts|try again (later|in \d+)", re.I)


class TooManyAttempts(Exception):
    """The site is refusing more tries for now. The job becomes retry_later."""


def check_too_many(page):
    try:
        found = TOO_MANY.search(page.inner_text("body")[:3000])
    except Exception:
        return
    if found:
        raise TooManyAttempts(found.group(0))


CODE_PAGE = re.compile(r"verification code|confirm your identity|enter the code|one.?time (pass)?(code|password)|\botp\b|passcode|security code|we sent (you )?a code", re.I)
CODE_INPUTS = ('input[autocomplete="one-time-code"], input[maxlength="1"], input[maxlength="4"], input[maxlength="6"], '
               'input[maxlength="8"], input[inputmode="numeric"], input[name*="otp" i], input[id*="otp" i], '
               'input[name*="code" i]:not([name*="zip" i]):not([name*="postal" i]), input[id*="passcode" i], input[placeholder*="code" i]')
VERIFY_BTN = re.compile(r"^\s*(verify|confirm|continue|next)", re.I)
# every visible box you can type in is a code box. An application step with a "Phone Code" box isn't a code page.
ONLY_CODE_BOXES_JS = r"""sel => {
  const boxes = [...document.querySelectorAll('input, textarea')].filter(e => e.getClientRects().length
    && ['', 'text', 'tel', 'number', 'email', 'password', 'search', 'url', 'textarea'].includes(
         e.tagName === 'TEXTAREA' ? 'textarea' : (e.getAttribute('type') || '')));
  return boxes.length > 0 && boxes.every(e => e.matches(sel));
}"""


def is_code_page(page):
    try:
        if not CODE_PAGE.search(page.inner_text("body")[:5000]):
            return False
        return page.evaluate(ONLY_CODE_BOXES_JS, CODE_INPUTS) is True
    except Exception:
        return False


def verify_button(page):
    """The code page's Verify / Continue button. Never one that says Submit."""
    for b in page.get_by_role("button", name=VERIFY_BTN).locator("visible=true").all():
        if not is_submit(page, b):
            return b
    return None


def handle_code_page(page, profile):
    """Gets the code from the inbox and enters it, once per application. Otherwise asks the person:
    wrong codes tried again and again are how a site gets to "too many attempts"."""
    from codes import fetch_code
    code = None
    if "code-tried" not in RUN:
        RUN.add("code-tried")
        started = time.time() - 240  # the email was triggered a moment before this page appeared
        code = fetch_code(started, profile.get("email"))
    if code:
        try:
            singles = page.locator('input[maxlength="1"]').locator("visible=true")
            if singles.count() >= len(code):
                for d, box in zip(code, singles.all()):
                    box.fill(d)
            else:
                box = page.locator(CODE_INPUTS).locator("visible=true").first
                box.click(timeout=3000)
                box.fill("")
                page.keyboard.type(code, delay=80)
            page.wait_for_timeout(800)
            btn = verify_button(page)
            if btn:
                press_loc(btn, use_click_filter=True)
                print("  entered verification code")
                page.wait_for_timeout(4000)
                check_too_many(page)
                return
        except TooManyAttempts:
            raise
        except Exception as e:
            print("  couldn't enter the code:", str(e).splitlines()[0][:100])
    pause(page, "Enter the verification code from your email in the browser, click Verify, then press Enter here.")
    check_too_many(page)


# ---------- start + sign in ----------

def start_application(page, url):
    page.goto(url, wait_until="domcontentloaded")
    already = f'{A("autofillWithResume")}, {A("applyManually")}, {A("createAccountLink")}, {A("signInLink")}, {A("email")}'
    found = visible(page, A("adventureButton"), 15000)
    JOB["location"] = job_location(page, url)
    print("  job location:", " / ".join(JOB["location"].split("\n")) or "not found")
    if found:
        page.click(A("adventureButton"))
    elif not visible(page, already, 3000):
        check_unavailable(page)
        pause(page, "Couldn't find the Apply button. Click Apply yourself.")
    for aid in ("autofillWithResume", "applyManually"):
        if visible(page, A(aid), 5000):
            page.click(A(aid))
            break


CREATE_TEXT = re.compile(r"^\s*create account\s*$", re.I)
CREATE_FORM = f'{A("verifyPassword")}, {A("createAccountSubmitButton")}'
SIGNIN_FAIL = re.compile(r"wrong email|incorrect|invalid (email|password|credentials|user)|"
                         r"(does not|doesn't) exist|not recognized|no account|"
                         r"might be locked|account (is |has been |was )?(temporarily )?locked", re.I)
EMAIL_TAKEN = re.compile(r"already (exists|in use|been used|registered|taken)|already have an account (with|for) this", re.I)


def fill_visible(page, aid, value):
    page.locator(A(aid)).locator("visible=true").first.fill(value)


def find_create_link(page, timeout):
    """The visible 'Create Account' link/button (not the form's own submit button), or None."""
    end = time.time() + timeout / 1000
    while True:
        for loc in (page.locator(A("createAccountLink")),
                    page.get_by_role("button", name=CREATE_TEXT),
                    page.get_by_role("link", name=CREATE_TEXT)):
            for el in loc.locator("visible=true").all():
                if el.get_attribute("data-automation-id") != "createAccountSubmitButton":
                    return el
        if time.time() > end:
            return None
        page.wait_for_timeout(300)


def create_account(page, email, pw):
    """Returns 'created', 'exists' (Workday says the email is taken) or None (no create form found / it failed)."""
    if visible(page, CREATE_FORM, 1000):
        print("  create account form already open")
    else:
        link = find_create_link(page, 8000)
        if not link:
            print("  no Create Account link found")
            return None
        press_loc(link)
        if not visible(page, CREATE_FORM, 5000):
            print("  clicked Create Account but the form didn't open")
            return None
    print("  creating Workday account")
    fill_visible(page, "email", email)
    fill_visible(page, "password", pw)
    fill_visible(page, "verifyPassword", pw)
    cb = page.locator(A("createAccountCheckbox")).locator("visible=true")
    if cb.count() and not cb.first.is_checked():
        cb.first.check(force=True)
    press(page, "createAccountSubmitButton")
    page.wait_for_timeout(4000)
    check_too_many(page)
    if page.get_by_text(EMAIL_TAKEN).locator("visible=true").count():
        print("  account already exists, signing in instead")
        return "exists"
    if has_errors(page) and visible(page, CREATE_FORM, 500):
        print("  create account form shows an error")
        return None
    return "created"


def sign_in(page, email, pw):
    """Returns True when the sign-in was sent and no error showed, False otherwise."""
    if not visible(page, A("signInSubmitButton"), 1000) and visible(page, A("signInLink"), 3000):
        press(page, "signInLink")
    if not visible(page, A("signInSubmitButton"), 5000):
        print("  no sign-in form found")
        return False
    print("  signing in")
    fill_visible(page, "email", email)
    fill_visible(page, "password", pw)
    press(page, "signInSubmitButton")
    page.wait_for_timeout(4000)
    check_too_many(page)
    if page.get_by_text(SIGNIN_FAIL).count() or (has_errors(page) and visible(page, A("signInSubmitButton"), 500)):
        print("  sign-in failed")
        return False
    return True


def signed_in_by_hand(page, profile, why):
    """Pauses for the person to sign in. True once the application form shows."""
    # "sign-in" in the message gives the web app's sign-in pause card (web.pause_kind)
    pause(page, f"{BY_HAND}. No automatic sign-in: {why}. Finish sign-in until the application form shows.")
    check_too_many(page)
    if is_code_page(page):
        handle_code_page(page, profile)
    if on_application(page, 15000):
        return True
    print("  still not on the application form, so not saving this account")
    return False


def authenticate(page, profile, tenant, url=""):
    """At most one sign-in per firm per run, and never a second try: repeated wrong passwords lock accounts.
    After a failed sign-in the person takes over; Create Account is never clicked as a fallback."""
    email = profile["email"]
    accounts = load_accounts()

    def remember():
        accounts[tenant] = email
        save_accounts(accounts)

    if on_application(page, 4000):  # still signed in from last time
        remember()
        return
    why = pause_reason(tenant, url)
    if not why and tenant in SIGNIN_TRIED:
        why = "already tried once at this firm in this run"
    if why:
        print("  not signing in:", why)
        if signed_in_by_hand(page, profile, why):
            remember()
        return
    pw = os.environ.get("WORKDAY_PASSWORD")
    if not pw:
        raise SystemExit("Set WORKDAY_PASSWORD first (see README).")
    SIGNIN_TRIED.add(tenant)
    result = create_account(page, email, pw) if tenant not in accounts else None
    if result == "created":  # the account exists now, even if email verification is still pending
        remember()
    else:
        if result == "exists":
            remember()
        # no account on record and the create form failed or wasn't found: signing in is the one try left
        if not sign_in(page, email, pw):
            check_too_many(page)
            if signed_in_by_hand(page, profile, "the sign-in didn't go through"):
                remember()
            return
    check_too_many(page)
    if is_code_page(page):
        handle_code_page(page, profile)
    if not on_application(page, 15000):
        check_too_many(page)
        if is_code_page(page):  # it can show up late
            handle_code_page(page, profile)
            if on_application(page, 15000):
                remember()
                return
        if not signed_in_by_hand(page, profile, "the application form isn't showing yet; "
                                 "there may be a check to complete or an email to verify"):
            return
    remember()


# ---------- filling ----------

QUESTION_JS = """el => {
  const f = el.closest('[data-automation-id^="formField"]') || el.closest('fieldset');
  return f ? f.innerText : '';
}"""

RADIO_JS = r"""() => {
  const out = [], seen = new Set();
  document.querySelectorAll('input[type=radio]').forEach(r => {
    // group = fieldset / Workday field, else every radio sharing this name
    let g = r.closest('fieldset') || r.closest('[data-automation-id^="formField"]');
    let radios;
    if (g) radios = [...g.querySelectorAll('input[type=radio]')];
    else {
      radios = r.name ? [...document.querySelectorAll('input[type=radio]')].filter(x => x.name === r.name) : [r];
      g = r.parentElement;
      while (g && g.parentElement && !radios.every(x => g.contains(x))) g = g.parentElement;
      // climb a bit more so the question text above the options is included
      const optText = radios.map(x => (x.labels && x.labels[0] ? x.labels[0].innerText : '')).join('');
      const extra = n => (n.innerText || '').replace(/\s/g, '').length - optText.replace(/\s/g, '').length;
      for (let i = 0; i < 3 && g.parentElement && extra(g) < 5; i++) g = g.parentElement;
    }
    const key = r.name || g;
    if (seen.has(key)) return; seen.add(key);
    if (radios.some(x => x.checked)) return;
    if (!radios.some(x => x.getClientRects().length || (x.labels && x.labels[0] && x.labels[0].getClientRects().length))) return;
    const legend = (g.querySelector('legend') || g).innerText;
    const wrap = radios[0].closest('[data-automation-id^="formField"]') || radios[0].closest('fieldset');
    const required = !wrap ? true : (legend.includes('*') || !!wrap.querySelector('[required], [aria-required="true"]'));
    out.push({q: legend, required, ids: radios.map(x => x.id),
      labels: radios.map(x => { const l = x.labels && x.labels[0] || document.querySelector(`label[for="${x.id}"]`); return l ? l.innerText : ''; })});
  });
  return out;
}"""


def grad_status(profile):
    """Turns grad_year into answers like 'next academic year' (academic year = July to June)."""
    import datetime
    gy = profile.get("grad_year")
    if not gy:
        return ""
    t = datetime.date.today()
    current_end = t.year + (1 if t.month >= 7 else 0)
    diff = int(gy) - current_end
    return {0: "this academic year", 1: "next academic year", 2: "2 academic years",
            3: "3 academic years"}.get(diff, "4 or more")


def rules_for(profile):
    extra = [
        # "eligible to work WITHOUT sponsorship" is a Yes, unlike "will you require sponsorship"
        {"match": r"(eligible|authori[sz]ed|able|permitted).{0,60}without.{0,30}sponsor", "answer": "Yes"},
        {"match": r"read this information|read and understood|carefully read|read (the|this) statement", "answer": "I have read and understood"},
        {"match": r"high school (degree|diploma|education)|\bGED\b", "answer": "Yes"},
        {"match": r"(previous|former|past|prior).{0,40}employee", "answer": "No"},
        {"match": r"pre-?employment|with or without (a )?(reasonable )?accommodation", "answer": "Yes"},
        {"match": r"phone country|country code|country.{0,10}phone", "answer": profile.get("phone_country", "United States")},
        {"match": r"currently (enrolled|a student|pursuing)|enrolled (in|at) (a|an|your)", "answer": "Yes"},
        {"match": r"(work|be) (in|from) (the )?office|on-?site|in-?person|hybrid|commute", "answer": "Yes"},
        {"match": r"conflicts? of interest|outside (business|employment) activit", "answer": "No"},
        {"match": r"finra|series (7|63|65|79)|securities licen", "answer": "No"},
        {"match": r"(current|existing) (employee|associate|team member)|currently (work|employed) (for|at|with)", "answer": "No"},
        {"match": r"(previously|ever|before) (applied|interned)|interned (with|at) us", "answer": "No"},
        {"match": r"(government|political) (official|position)|public official|politically exposed", "answer": "No"},
        {"match": r"background (check|investigation)|drug (test|screen)|credit check", "answer": "Yes"},
        {"match": r"^\s*country", "answer": profile.get("country", "")},
        {"match": r"^\s*(state|province)", "answer": profile.get("state", "")},
        {"match": r"phone device type", "answer": "Mobile"},
        {"match": r"^\s*county", "answer": profile.get("county", "")},
        {"match": r"^\s*degree|degree are you|degree (type|level)|highest degree", "answer": profile.get("degree", "")},
        {"match": r"graduation year|year of graduation|grad(uation)? year", "answer": str(profile.get("grad_year", ""))},
        {"match": r"graduation month|month of graduation", "answer": profile.get("grad_month", "")},
        {"match": r"referred by|referral|refer(red)? you", "answer": "No"},
        {"match": r"contractual|restrict(s|ion|ed)? you|restrictive|non-?compete|non-?solicit", "answer": "No"},
        {"match": r"major gpa", "answer": profile.get("major_gpa", "") or profile.get("gpa", "")},
        {"match": r"\bgpa\b|grade point", "answer": profile.get("gpa", "")},
        {"match": r"completing (your )?bachelor", "answer": grad_status(profile)},
        {"match": r"completing (a |your )?master", "answer": "do not have a master"},
        {"match": r"undergraduate major|^\s*major|field of study", "answer": profile.get("major", "")},
        {"match": r"willing to relocate", "answer": profile.get("relocate", "")},
        {"match": r"pwc|pricewaterhouse|independent (public )?accounting firm", "answer": "No"},
    ]
    builtins = [r for r in extra if r["answer"]]
    if answers.enabled(profile):
        return answers.build(builtins, profile.get("answers", []))
    return builtins + profile.get("answers", [])


def answer_for(question, rules):
    if isinstance(rules, answers.ProfileFirst):
        rule = answers.find(question, rules)
        return None if rule is None else str(rule["answer"])
    cut = gpa_cutoff.rule(question, rules)
    if cut:
        return cut["answer"]
    for r in rules:
        if re.search(r["match"], question, re.I | re.M):
            return str(r["answer"])
    return None


def word_re(ans):
    """Matches ans as whole words, so 'Male' never matches 'Female'. Allows a plural/possessive ending (Bachelor's)."""
    body = re.escape(str(ans).strip()).replace("'", "['’]")
    return re.compile(r"(?<!\w)" + body + r"(?:['’]?s)?(?!\w)", re.I)


def best_option(texts, ans):
    """Exact option first. Gender words must be exact. Otherwise the only option that starts with
    ans, or the only one containing it as whole words. Never guesses between two."""
    want = " ".join(str(ans).split()).casefold()
    if not want:
        return None
    normalized = [" ".join(t.split()).casefold() for t in texts]
    exact = [i for i, text in enumerate(normalized) if text == want]
    if exact or want in {"male", "female", "man", "woman", "nonbinary", "non-binary"}:
        return exact[0] if len(exact) == 1 else None
    rx = word_re(want)
    hits = [i for i, text in enumerate(normalized) if rx.search(text)]
    starts = [i for i in hits if rx.match(normalized[i])]  # "Hispanic or Latino", not "Not Hispanic or Latino"
    if len(starts) == 1:
        return starts[0]
    return hits[0] if len(hits) == 1 else None


# ---------- text boxes ----------

def label_re(words):
    return re.compile(r"^\s*(?:" + words + r")\s*\*?\s*(?:required)?\s*$", re.I)


# (Workday id, visible label, profile key, name to print)
TEXT_BOXES = [
    ("addressSection_addressLine1", label_re(r"(?:street )?address line 1|street address"), "address1", "Address Line 1"),
    ("addressSection_city", label_re(r"city(?: or town)?"), "city", "City"),
    ("addressSection_postalCode", label_re(r"(?:zip\s*/\s*)?(?:postal|zip)(?:\s*code)?(?:\s*/\s*zip(?:\s*code)?)?"),
     "postal_code", "Postal Code"),
    ("phone-number", label_re(r"phone number"), "phone", "Phone Number"),
]
IS_TEXT_BOX = """e => e.tagName === 'INPUT' && ['', 'text', 'tel'].includes(e.getAttribute('type') || '')
  && !e.closest('[data-automation-id="multiSelectContainer"]')"""


def find_box(page, aid, label):
    """The visible text box, by Workday id first, then by its visible label."""
    for loc in (page.locator(f'input{A(aid)}, {A(aid)} input'),
                page.get_by_label(label),
                page.locator('[data-automation-id^="formField"]')
                    .filter(has=page.locator("label, legend").filter(has_text=label)).locator("input")):
        for el in loc.locator("visible=true").all():
            if el.evaluate(IS_TEXT_BOX):
                return el
    return None


def fill_text(page, profile, guard=None):
    guard = (guard if guard is not None else answers.settings(profile))
    for aid, label, key, name in TEXT_BOXES:
        val = profile.get(key)
        if not val:
            continue
        try:
            box = find_box(page, aid, label)
            if box and not box.input_value() and box.is_editable():
                if field_blocked(box, guard, name):
                    continue
                box.fill(str(val))
                box.press("Tab")  # Workday saves a text box when you leave it
                print("  filled:", name)
                note(name, val, "text", f"profile:{key}")
        except Exception as e:
            print(f"  couldn't fill {name}:", str(e).splitlines()[0][:100])


# ---------- warnings ----------

WARNINGS = []  # things to check by hand; printed when found and repeated at the review page
DELETED = []   # work entries removed, also listed at the review page


def warn(msg):
    if msg not in WARNINGS:
        WARNINGS.append(msg)
        print("  WARNING:", msg)


# ---------- what couldn't be filled ----------

UNSURE = []   # everything left unfilled or doubtful, listed at the review page
RUN = set()   # things done or seen once per application


def unsure(msg):
    if msg not in UNSURE:
        UNSURE.append(msg)
        print("  check later:", msg)


# True / False, or null when there's no way to tell (treated as required)
REQUIRED_JS = r"""el => {
  const own = el.required || el.getAttribute('aria-required') === 'true' || /\bRequired\b/.test(el.getAttribute('aria-label') || '');
  const f = el.closest('[data-automation-id^="formField"]') || el.closest('fieldset');
  if (!f) return own ? true : null;
  const lab = f.querySelector('label, legend');
  return !!(own || (lab && lab.innerText.includes('*')) || f.querySelector('[required], [aria-required="true"]'));
}"""


def is_required(loc):
    try:
        return loc.evaluate(REQUIRED_JS, timeout=1000) is not False
    except Exception:
        return True


def cannot_fill(page, what, required):
    """Pauses only for a required box. Otherwise notes it for the review page (and saves the page markup)."""
    unsure(what)
    if required:
        pause(page, f"{what}. It's required: fill it in, DON'T click Next, the script will.")
    else:
        dump_page(page, what)


def review_summary():
    items = ([f"Deleted work entry: {d}" for d in DELETED] + WARNINGS + UNSURE)
    if not items:
        return "\n    The script knows of nothing it left unfilled or was unsure about."
    return "\n    Couldn't fill or not sure about:" + "".join(f"\n      - {i}" for i in dict.fromkeys(items))


# questions with nothing chosen, and required boxes that are still empty
BLANKS_JS = r"""() => {
  const shown = e => e.getClientRects().length > 0;
  const out = [];
  document.querySelectorAll('[data-automation-id^="formField"]').forEach(f => {
    if (!shown(f) || f.querySelector('[data-automation-id^="formField"]')) return;
    const lab = f.querySelector('legend, label');
    const raw = ((lab && lab.innerText) || '').trim();
    const name = raw.replace(/\*/g, '').split('\n')[0].trim().slice(0, 90);
    if (!name) return;
    const required = raw.includes('*') || !!f.querySelector('[aria-required="true"], [required]');
    const drop = f.querySelector('button[aria-haspopup="listbox"]');
    const radios = [...f.querySelectorAll('input[type=radio]')];
    const search = f.querySelector('[data-automation-id="multiSelectContainer"]');
    const box = [...f.querySelectorAll('input, textarea')].find(i => shown(i) && !['checkbox', 'radio', 'hidden', 'file'].includes(i.type));
    let blank = false;
    if (drop) blank = /^select one$/i.test(drop.innerText.trim());
    else if (radios.length) blank = !radios.some(r => r.checked);
    else if (search) blank = required && !f.querySelector('[data-automation-id="selectedItem"]') && !/[1-9]\d* items? selected/i.test(f.innerText);
    else if (box) blank = required && !box.value && box.getAttribute('role') !== 'spinbutton';
    if (blank) out.push(name + (required ? ' (required)' : ''));
  });
  return out;
}"""


def blank_boxes(page):
    try:
        found = page.evaluate(BLANKS_JS)
    except Exception:
        return []
    return found if isinstance(found, list) else []


# ---------- "within commutable distance, or will you be relocating?" ----------

JOB = {"location": None}  # the posting's location while a Workday application runs
COMMUTE = re.compile(r"commutable|commuting distance|(will|would) you (be )?relocat|"
                     r"(live|reside)[^?]{0,60}(commut|distance of)", re.I)

# within about 60 miles of Linden, NJ
NEAR_TOWNS = """new york city|nyc|manhattan|brooklyn|queens|bronx|staten island|jersey city|hoboken|newark|linden|
elizabeth|new brunswick|princeton|morristown|parsippany|short hills|florham park|roseland|paramus|hackensack|secaucus|
weehawken|edison|iselin|woodbridge|piscataway|somerset|bridgewater|basking ridge|berkeley heights|holmdel|red bank|
freehold|fort lee|englewood cliffs|montvale|clifton|summit|whippany|white plains|yonkers|tarrytown|armonk|
new rochelle|pearl river|garden city|melville|jericho|uniondale|mineola|great neck|lake success"""
FAR_TOWNS = """buffalo|rochester|syracuse|albany|ithaca|binghamton|utica|plattsburgh|watertown|elmira|poughkeepsie|
atlantic city|cape may|camden|cherry hill|vineland|mount laurel|mt laurel|voorhees|marlton|pittsford|
chicago|boston|philadelphia|washington, d|atlanta|charlotte|dallas|houston|austin|san francisco|los angeles|miami|
denver|seattle|minneapolis|st\\. louis|pittsburgh|baltimore|stamford|greenwich|hartford|london|toronto|hong kong|
singapore|tokyo|dublin|paris|frankfurt|sydney|mumbai"""
OTHER_STATES = """AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NM NC ND OH
OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY""".split()
OTHER_STATE_NAMES = """alabama|alaska|arizona|arkansas|california|colorado|connecticut|delaware|florida|georgia|hawaii|
idaho|illinois|indiana|iowa|kansas|kentucky|louisiana|maine|maryland|massachusetts|michigan|minnesota|mississippi|
missouri|montana|nebraska|nevada|new hampshire|new mexico|north carolina|north dakota|ohio|oklahoma|oregon|
pennsylvania|rhode island|south carolina|south dakota|tennessee|texas|utah|vermont|virginia|west virginia|wisconsin|
wyoming|united kingdom|england|canada"""


def any_of(names, text):
    return re.search(r"(?<!\w)(?:" + names.replace("\n", "") + r")(?!\w)", text, re.I)


def place_kind(line):
    """'near', 'far' or None (can't tell) for one job location."""
    if any_of(FAR_TOWNS, line) or any_of(OTHER_STATE_NAMES, line) or any(
            code in OTHER_STATES for code in re.findall(r"(?:,|-|–)\s*([A-Z]{2})(?![\w])", line)):
        return "far"
    if any_of(NEAR_TOWNS, line):
        return "near"
    parts = [x for x in (x.strip().lower() for x in re.split(r"[,\-–|/()]", line)) if x]
    for i, part in enumerate(parts):  # "New York, NY" is the city; "Somewhere, New York" is only the state
        if part == "new york" and all(x in ("us", "usa", "united states", "ny", "new york") for x in parts[:i]):
            return "near"
    return None


def commute_kind(location):
    kinds = {place_kind(line) for line in str(location or "").split("\n")
             if line.strip() and not re.fullmatch(r"\s*locations?\s*:?\s*", line, re.I)}
    return kinds.pop() if len(kinds) == 1 else None


def commute_choice(question, options, kind, will_relocate):
    """Index of the right option, or None."""
    if kind not in ("near", "far") or (kind == "far" and not will_relocate):
        return None
    no = re.compile(r"\b(not|no|unable|cannot|can't|won't|unwilling)\b", re.I)
    if kind == "near":
        hits = [i for i, o in enumerate(options) if re.search(r"commut", o, re.I)
                and not re.search(r"relocat", o, re.I) and not re.search(r"\b(not|unable|cannot|can't)\b", o, re.I)]
    else:  # "No, I will be relocating" is a fine answer; "I will not relocate" isn't
        hits = [i for i, o in enumerate(options) if re.search(r"relocat", o, re.I) and not re.search(
            r"\b(not|unable|cannot|can't|won't|unwilling)\b[^,.;]{0,25}relocat", o, re.I)]
    if len(hits) == 1:
        return hits[0]
    plain = {norm_text(o).strip("."): i for i, o in enumerate(options)}
    if not hits and {"yes", "no"} <= set(plain) and not re.search(r"relocat", question, re.I):
        return plain["yes" if kind == "near" else "no"]  # a plain "do you live within commutable distance?"
    return None


def commute_answer(question, profile_relocate):
    """(choose(options) -> option text or None, description) for a commute question."""
    home_near = JOB.get("home_near", False)
    kind = commute_kind(JOB["location"]) if home_near else None

    def choose(options):
        k = commute_choice(question, options, kind, str(profile_relocate).strip().lower() == "yes")
        return None if k is None else options[k]
    return kind, choose


def job_location(page, url):
    """The posting's location: from the posting page, else the /job/<location>/ part of its address."""
    try:
        loc = page.locator(A("locations")).locator("visible=true")
        if loc.count():
            return loc.first.inner_text().strip()
    except Exception:
        pass
    for address in (page.url, url):
        m = re.search(r"/job/([^/?#]+)/[^/?#]+", str(address))
        if m:
            # "New-York---WeWork" means "New York - WeWork"
            return " - ".join(" ".join(x for x in piece.split("-") if x) for piece in m[1].split("---"))
    return ""


# ---------- legal name: always set from the profile, because resume autofill gets it wrong ----------

# (Workday's name for the box, visible label, profile key, name to print)
NAME_BOXES = [
    ("firstName", label_re(r"(?:legal )?first name|given name(?:\(s\))?"), "first_name", "First Name"),
    ("middleName", label_re(r"(?:legal )?middle name"), "middle_name", "Middle Name"),
    ("lastName", label_re(r"(?:legal )?(?:last|family) name"), "last_name", "Last Name"),
]


def find_name_box(page, part, label):
    """(box, is_legal_name). Only a legal name box may be overwritten: a plain 'First Name' elsewhere
    could belong to a reference or a referral."""
    sel = (f'input[name="legalName--{part}"], [data-automation-id="formField-legalName--{part}"] input, '
           f'input[data-automation-id="legalNameSection_{part}"], [data-automation-id="legalNameSection_{part}"] input')
    loc = page.locator(sel).locator("visible=true")
    if loc.count():
        return loc.first, True
    heading = page.locator("h1, h2, h3, h4, legend").filter(has_text=re.compile(r"^\s*(legal name|my information)\s*$", re.I))
    return find_box(page, f"legalNameSection_{part}", label), bool(heading.locator("visible=true").count())


def fill_names(page, profile, tried, guard=None):
    guard = (guard if guard is not None else answers.settings(profile))
    for part, label, key, name in NAME_BOXES:
        want = str(profile.get(key) or "").strip()
        if (key != "middle_name" and not want) or ("name", part) in tried:
            continue
        failed = False
        try:
            box, legal = find_name_box(page, part, label)
            if not box or not box.is_editable():
                continue
            have = box.input_value().strip()
            if have == want or (have and not legal):
                continue
            if not want:  # no middle name in the profile: only clear it if autofill put part of your name there
                if not have:
                    continue
                if not words(have) <= words(f"{profile.get('first_name', '')} {profile.get('last_name', '')}"):
                    warn(f"Middle Name says {have!r} but {short_path(paths.ACTIVE.profile)} has none. Left it alone.")
                    continue
            if field_blocked(box, guard, name):
                continue
            box.fill(want)
            box.press("Tab")
            failed = box.input_value().strip() != want
            if not failed:
                print(f"  set: {name} = {want!r}" + (f" (was {have!r})" if have else ""))
                if want:
                    note(name, want, "text", f"profile:{key}")
        except Exception as e:
            print(f"  couldn't set {name}:", str(e).splitlines()[0][:100])
            failed = True
        if failed:
            tried.add(("name", part))
            pause(page, f"Couldn't set {name} to {want!r}. Fix it, DON'T click Next, the script will.")


# ---------- My Experience: correct work and education dates ----------

# finds each work / education entry on the page and tags its fields, going by the field labels
ENTRIES_JS = r"""() => {
  const shown = e => e.getClientRects().length > 0;
  document.querySelectorAll('[data-aa-part]').forEach(e => e.removeAttribute('data-aa-part'));
  const kindOf = f => {
    const aid = (f.getAttribute('data-automation-id') || '').replace(/^formField-?/, '');
    const lab = ((f.querySelector('label, legend') || {}).innerText || '').replace(/\*/g, '').trim().toLowerCase();
    if (/^jobtitle$/i.test(aid) || lab === 'job title') return 'title';
    if (/^company(name)?$/i.test(aid) || lab === 'company') return 'company';
    if (/^school(name)?$/i.test(aid) || /^school( or university| name)?$/.test(lab)) return 'school';
    if (/currentlyworkhere/i.test(aid) || /i currently work here/i.test(f.innerText)) return 'current';
    if (/^(startDate|firstYearAttended)$/i.test(aid) || /^from\b/.test(lab)) return 'from';
    if (/^(endDate|lastYearAttended)$/i.test(aid) || /^to\b/.test(lab)) return 'to';
    return null;
  };
  const fields = [...document.querySelectorAll('[data-automation-id^="formField"]')].filter(shown)
    .map(el => ({el, kind: kindOf(el)})).filter(f => f.kind);
  const textOf = f => {
    if (!f) return '';
    const input = [...f.el.querySelectorAll('input, textarea')].find(i => !['checkbox', 'hidden'].includes(i.type) && i.value);
    const pill = f.el.querySelector('[data-automation-id="selectedItem"]');
    const button = f.el.querySelector('button[aria-haspopup]');
    return ((input && input.value) || (pill && pill.innerText) ||
            (button && !/select one/i.test(button.innerText) && button.innerText) || '').trim();
  };
  const entries = (anchor, other, prefix) => fields.filter(f => f.kind === anchor).map((a, i) => {
    // an entry = the smallest box around this title/school that also holds its dates, and no other entry
    // Workday wraps each entry in its own numbered panel. Without one, go by the fields.
    const panel = a.el.closest('[role=group][aria-labelledby$="-panel"]');
    const ownPanel = panel && fields.filter(f => panel.contains(f.el) && f.kind === anchor).length === 1 ? panel : null;
    let found = ownPanel, scope = ownPanel;
    for (let n = a.el.parentElement; !ownPanel && n && n !== document.body; n = n.parentElement) {
      const inside = fields.filter(f => n.contains(f.el));
      const has = k => inside.some(f => f.kind === k);
      if (inside.filter(f => f.kind === anchor).length > 1 || has(other)) break;
      scope = n;
      if (anchor === 'title' ? has('company') && has('from') : has('from') && has('to')) { found = n; break; }
      if (anchor === 'school' && (has('from') || has('to'))) found = n;
    }
    const inside = found ? fields.filter(f => found.contains(f.el)) : [a];
    const get = k => inside.find(f => f.kind === k);
    const id = prefix + i, parts = [];
    inside.forEach(f => { if (!f.el.hasAttribute('data-aa-part')) { f.el.setAttribute('data-aa-part', id + '-' + f.kind); parts.push(f.kind); } });
    const input = a.el.querySelector('input, button');
    const dates = !!(scope || a.el).querySelector(
      '[data-automation-id^="dateSection"], [data-automation-id="dateInputWrapper"], input[placeholder*="YYYY"]');
    return {id, parts, dates, panel: !!ownPanel, key: (input && input.id) || '',
            title: textOf(get('title')), company: textOf(get('company')), school: textOf(get('school')),
            markup: (found || a.el).outerHTML.replace(/<svg[\s\S]*?<\/svg>/g, '').slice(0, 8000)};
  });
  return {work: entries('title', 'school', 'w'), education: entries('school', 'title', 'e')};
}"""

MONTH_INPUT = '[data-automation-id="dateSectionMonth-input"], input[aria-label="Month"], input[placeholder="MM"]'
YEAR_INPUT = '[data-automation-id="dateSectionYear-input"], input[aria-label="Year"], input[placeholder="YYYY"]'
SEGMENT_VALUE = "e => (e.value || e.getAttribute('aria-valuenow') || '').trim()"
MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august",
          "september", "october", "november", "december"]


def words(text):
    return set(re.findall(r"[a-z0-9]+", str(text).lower().replace("&", " and ")))


def same_title(seen, mine):
    a, b = words(seen), words(mine)
    return bool(a and b) and (a == b or (min(len(a), len(b)) >= 2 and (a <= b or b <= a)))


def same_company(seen, mine):
    a, b = words(seen), words(mine)
    if not a or not b:
        return False
    if a == b or any(a == words(piece) for piece in str(mine).split("|")):  # "Org | Program": either half
        return True
    return min(len(a), len(b)) >= 2 and (a <= b or b <= a)


def same_school(seen, mine):
    generic_words = {"the", "of", "at", "university", "college", "state", "school", "institute"}
    a, key = words(seen), words(mine) - generic_words
    return bool(key) and key <= a and not ("high" in a and "high" not in words(mine))


def month_year(value):
    """'09/2024' -> (9, 2024), or None."""
    m = re.fullmatch(r"\s*(\d{1,2})\s*/\s*(\d{4})\s*", str(value or ""))
    return (int(m[1]), int(m[2])) if m and 1 <= int(m[1]) <= 12 else None


def type_into(box, text):
    """Types like a person: Workday's date boxes can ignore a value that's simply filled in."""
    box.focus(timeout=3000)
    box.press("ControlOrMeta+a", timeout=3000)
    box.press("Backspace", timeout=3000)
    box.press_sequentially(text, delay=60, timeout=3000)


def date_boxes(field, month, year):
    """[(input, text to type)] for one date field, or None if it can't be set from what we have."""
    months, years = field.locator(MONTH_INPUT), field.locator(YEAR_INPUT)
    if years.count():
        boxes = [(years.first, str(year))]
        if months.count():
            if month:
                boxes.insert(0, (months.first, f"{month:02d}"))
            elif not months.first.evaluate(SEGMENT_VALUE):
                return None  # a month is required and the profile only has the year
    else:  # one ordinary box: MM/YYYY or YYYY
        box = field.locator('input:not([type=checkbox]):not([type=hidden])').first
        if not box.count():
            return None
        hint = (box.get_attribute("placeholder") or "") + " " + box.input_value()
        if "MM" in hint.upper() or "/" in hint:
            if not month:
                return None
            boxes = [(box, f"{month:02d}/{year}")]
        else:
            boxes = [(box, str(year))]

    return boxes


def box_shows(box, text):
    have = box.evaluate(SEGMENT_VALUE)
    if "/" in text:
        return month_year(have) == month_year(text)
    return have.isdigit() and int(have) == int(text)


def date_is(field, month, year):
    boxes = date_boxes(field, month, year)
    return bool(boxes) and all(box_shows(b, t) for b, t in boxes)


def set_date(page, field, month, year):
    """Sets one date field. Returns 'same' (already right), 'failed', or what it typed. month=None leaves it."""
    boxes = date_boxes(field, month, year)
    if boxes is None:
        return "failed"
    right = box_shows
    wrong = [(b, t) for b, t in boxes if not right(b, t)]
    if not wrong:
        return "same"
    for box, text in wrong:
        type_into(box, text)
    boxes[-1][0].press("Tab", timeout=3000)
    page.wait_for_timeout(500)
    return "/".join(t for _, t in boxes) if all(right(b, t) for b, t in boxes) else "failed"


def set_current(page, field, want):
    """Makes the "I currently work here" box match. 'same', 'changed' or 'failed'."""
    box = field.locator('input[type=checkbox]').first
    if box.is_checked() == want:
        return "same"
    for click in (lambda: box.click(force=True, timeout=3000),
                  lambda: field.locator("label").first.click(timeout=3000)):
        try:
            click()
        except Exception:
            pass
        page.wait_for_timeout(700)  # the To date appears or disappears
        if box.is_checked() == want:
            return "changed"
    return "failed"


def fix_entry(page, entry, label, dates, current, tried, problems, sources=None, guard=None):
    """dates: {'from': (month, year), 'to': (month, year)}. current: True/False, or None to leave the box alone."""
    guard = guard if guard is not None else answers.settings(JOB.get("profile"))
    def failed(what, kind):
        tried.add(("entry", label, what))
        box = field(kind).locator("input").first
        required = kind != "current" and (not box.count() or is_required(box))
        problems.append((f"{label}: {what}", required))
        NOTES.append({"experience": f"{label}: {what}", "entry_markup": entry["markup"]})

    def field(kind):
        return page.locator(f'[data-aa-part="{entry["id"]}-{kind}"]')

    steps = ([("current", None)] if current is not None else []) + list(dates.items())
    for kind, value in steps:
        what = {"current": '"I currently work here" box', "from": "From date", "to": "To date"}[kind]
        if kind == "to" and current:
            continue  # a current job has no end date
        if ("entry", label, f"couldn't set the {what}") in tried:
            continue  # already paused about it once: don't type over a fix made by hand
        try:
            page.evaluate(ENTRIES_JS)  # re-tag: ticking the box redraws the entry
            if not field(kind).count():
                if kind == "current" and not current:
                    continue
                failed(f"couldn't set the {what}", kind)
                continue
            if kind == "current":
                end_field = field("to")
                toggle = field(kind).locator('input[type="checkbox"]').first
                changing = toggle.count() and toggle.is_checked() != current
                if changing and end_field.count() and field_blocked(end_field, guard, "To date"):
                    continue  # making the job current would hide the protected end date
            if field_blocked(field(kind), guard, what):
                continue
            result = (set_current(page, field(kind), current) if kind == "current"
                      else set_date(page, field(kind), *value))
        except Exception as e:
            print("  ", str(e).splitlines()[0][:100])
            result = "failed"
        if result == "failed":
            failed(f"couldn't set the {what}", kind)
        elif result != "same":
            shown = ("ticked" if current else "unticked") if kind == "current" else result
            print(f"  fixed: {label}: {what} = {shown}")
            note(f"{label}: {what}", shown, "checkbox" if kind == "current" else "date",
                 (sources or {}).get(kind, "experience"))


def match_jobs(entries, jobs):
    return [[j for j, job in enumerate(jobs) if same_title(e["title"], job["title"])
             and same_company(e["company"], job.get("company", ""))] for e in entries]


def entry_name(e):
    return f"{e['title'] or '(no title)'} at {e['company'] or '(no company)'}"


TAG_DELETE_JS = """el => {
  document.querySelectorAll('[data-aa-delete]').forEach(e => e.removeAttribute('data-aa-delete'));
  const panel = el.closest('[role=group][aria-labelledby$="-panel"]');
  const found = panel ? [...panel.querySelectorAll('button')].filter(b =>
    /^\\s*delete\\s*$/i.test(b.innerText) && !b.closest('[data-automation-id^="formField"]')) : [];
  if (found.length === 1) found[0].setAttribute('data-aa-delete', '1');
  return found.length === 1;
}"""


def delete_entry(page, entry, guard=None):
    """Clicks that entry's own Delete button. True once exactly that entry is gone."""
    before = [e["key"] for e in page.evaluate(ENTRIES_JS)["work"]]
    if protected_fields(entry_panel(page, entry["key"]), (guard if guard is not None else answers.settings(JOB.get("profile")))):
        return False
    title = page.locator(f'[data-aa-part="{entry["id"]}-title"]')
    if not entry["key"] or entry["key"] not in before or not title.evaluate(TAG_DELETE_JS):
        return False
    page.locator("[data-aa-delete]").click(timeout=3000)
    for _ in range(10):
        page.wait_for_timeout(500)
        confirm = page.locator("[role=dialog], [role=alertdialog]").locator("visible=true").get_by_role(
            "button", name=re.compile(r"^\s*(delete|ok|yes|remove)\s*$", re.I))
        if confirm.count() == 1:
            confirm.click(timeout=3000)
            continue
        after = [e["key"] for e in page.evaluate(ENTRIES_JS)["work"]]
        if after == [k for k in before if k != entry["key"]]:
            return True
    return False


def remove_unlisted(page, jobs, tried, problems, guard=None):
    """Deletes work entries that match no job in the profile. Returns the entries now on the page."""
    for _ in range(20):
        entries = page.evaluate(ENTRIES_JS)["work"]
        matches = match_jobs(entries, jobs)
        if not any(matches):  # more likely we're reading the page wrong than that every entry is junk
            if ("delete", "all") not in tried:
                tried.add(("delete", "all"))
                problems.append((f"none of the work entries match {short_path(paths.ACTIVE.profile)}, so nothing was deleted", False))
            return entries
        missing = [job for j, job in enumerate(jobs) if not any(j in m for m in matches)]
        doomed = None
        for entry, found in zip(entries, matches):
            if found or ("delete", entry["key"]) in tried:
                continue
            if any(same_title(entry["title"], job["title"]) or same_company(entry["company"], job.get("company", ""))
                   for job in missing):
                warn(f"kept {entry_name(entry)!r}: it may be one of your jobs filled in wrong. Check it.")
                tried.add(("delete", entry["key"]))
                continue
            if protected_fields(entry_panel(page, entry["key"]), (guard if guard is not None else answers.settings(JOB.get("profile")))):
                warn(f"kept {entry_name(entry)!r}: it contains a field reserved for your own answer.")
                tried.add(("delete", entry["key"]))
                continue
            doomed = entry
            break
        if not doomed:
            return entries
        try:
            gone = delete_entry(page, doomed, guard)
        except Exception as e:
            print("  ", str(e).splitlines()[0][:100])
            gone = False
        if gone:
            print(f"  deleted: work entry {entry_name(doomed)!r} (not in {short_path(paths.ACTIVE.profile)})")
            DELETED.append(entry_name(doomed))
        elif protected_fields(entry_panel(page, doomed["key"]), guard if guard is not None else answers.settings(JOB.get("profile"))):
            warn(f"kept {entry_name(doomed)!r}: it contains a field reserved for your own answer.")
            tried.add(("delete", doomed["key"]))
        else:
            tried.add(("delete", doomed["key"]))
            problems.append((f"couldn't delete work entry {entry_name(doomed)!r}", False))
            NOTES.append({"experience": f"couldn't delete {entry_name(doomed)}", "entry_markup": doomed["markup"]})
    return page.evaluate(ENTRIES_JS)["work"]


def fill_work(page, entries, jobs, tried, problems, guard=None):
    matches = match_jobs(entries, jobs)
    for entry, found in zip(entries, matches):
        seen = entry_name(entry)
        if len(found) != 1:
            warn(f"work entry {seen!r} doesn't match one job in {short_path(paths.ACTIVE.profile)}. Left it as is, check it.")
            continue
        if sum(m == found for m in matches) > 1:
            warn(f"work entry {seen!r} appears more than once. Left them as they are, check them.")
            continue
        job = jobs[found[0]]
        label = f"{job['title']} ({job.get('company', '')})"
        current, dates = bool(job.get("current")), {}
        for kind in ("from", "to"):
            if kind == "to" and current:
                continue
            value = month_year(job.get(kind))
            if value:
                dates[kind] = value
            else:
                warn(f"{short_path(paths.ACTIVE.profile)} has no valid '{kind}' (MM/YYYY) for {label}.")
        fix_entry(page, entry, label, dates, current, tried, problems,
                  {kind: f"experience:{found[0] + 1}" for kind in ("current", "from", "to")}, guard)


def fill_education(page, entries, profile, tried, problems, guard=None):
    school = profile.get("school", "")
    mine = [e for e in entries if same_school(e["school"], school)]
    if not mine and len(entries) == 1 and not entries[0]["school"]:
        mine = entries
    others = [e for e in entries if e not in mine and e["school"]]
    if not mine and school:
        new = education_to_fill(page, entries, mine, profile, tried, guard)
        if new is False:
            return
        if new is not None:
            fill_education_boxes(page, new, profile, tried, problems, guard)
            entries = page.evaluate(ENTRIES_JS)["education"]
            mine = [e for e in entries if e["key"] == new["key"]]
    for entry in others:
        if entry not in mine:
            warn(f"education entry {entry['school'] or '(no school)'!r} isn't {school!r}. Left it as is, check it.")
    if len(mine) > 1:
        warn(f"more than one {school!r} education entry. Left them as they are, check their dates.")
        return
    if not mine:
        return
    fill_education_boxes(page, mine[0], profile, tried, problems, guard)
    mine = [e for e in page.evaluate(ENTRIES_JS)["education"] if e["key"] == mine[0]["key"]] or mine
    if profile.get("degree_full"):
        fix_degree(page, mine[0], profile["degree_full"], tried, problems, guard)
    if not mine[0]["dates"] and not {"from", "to"} & set(mine[0]["parts"]):
        return  # this firm doesn't ask for education dates
    dates = {}
    if profile.get("school_start"):
        dates["from"] = (None, int(profile["school_start"]))
    if profile.get("grad_year"):
        month = str(profile.get("grad_month", "")).strip().lower()
        dates["to"] = (MONTHS.index(month) + 1 if month in MONTHS else None, int(profile["grad_year"]))
    fix_entry(page, mine[0], f"Education ({school})", dates, None, tried, problems,
              {"from": "profile:school_start", "to": "profile:grad_year"}, guard)


# ---------- dropdowns where the profile decides, even if autofill already chose something ----------

def dropdown_set(page, button, choose):
    """Opens a dropdown and picks choose(options). Returns (result, options, wanted). result: 'same',
    'changed', 'none' (nothing suitable offered) or 'failed'."""
    have = button.inner_text().strip()
    mark_old_options(page)
    button.click(timeout=3000)
    options = []
    for _ in range(10):
        page.wait_for_timeout(300)
        if shown_options(page, button):
            options = all_options(page, button)
            break
    wanted = choose(options) if options else None
    if wanted is None or norm_text(wanted) == norm_text(have):
        page.keyboard.press("Escape")
        return ("same" if wanted is not None else "none"), options, wanted
    for _ in range(60):
        match = [el for el, t in open_options(page, button) if t == wanted]
        if match or not scroll_list(page, button):
            break
    if match:
        match[0].click(timeout=3000)
        for _ in range(10):
            page.wait_for_timeout(300)
            if norm_text(button.inner_text()) == norm_text(wanted):
                return "changed", options, wanted
    page.keyboard.press("Escape")
    return "failed", options, wanted


def set_by_rule(page, button_id, label, choose, tried, problems, source="profile:languages", guard=None):
    key = ("dropdown", button_id)
    if key in tried:  # looked at once on this step: leave any fix made by hand
        return
    tried.add(key)
    button = page.locator(f'[id="{button_id}"]')
    if field_blocked(button, (guard if guard is not None else answers.settings(JOB.get("profile"))), label):
        return
    options = []
    try:
        have = button.inner_text().strip()
        result, options, wanted = dropdown_set(page, button, choose)
    except Exception as e:
        print("  ", str(e).splitlines()[0][:100])
        result = "failed"
        page.keyboard.press("Escape")
    if result == "changed":
        print(f"  set: {label} = {wanted!r} (was {have!r})")
        note(label, wanted, "select", source)
    elif result != "same":
        problems.append((f"couldn't choose {label}", is_required(button)))
        NOTES.append({"experience": f"couldn't choose {label}", "result": result, "options_seen": options[:200]})


DEGREE_SHORT = {"bachelor of science": ["bs", "bsc"], "bachelor of arts": ["ba"]}


def best_degree(options, want):
    """The option that means `want` (e.g. Bachelor of Science), or None. Never a mini, minor or associate
    degree, and never one that adds something (honours, a subject) the profile doesn't say."""
    def tokens(text):
        t = re.sub(r"['’.]", "", str(text).lower())
        return ["bachelor" if w == "bachelors" else w for w in re.findall(r"[a-z0-9]+", t)]

    full = tokens(want)
    short = DEGREE_SHORT.get(" ".join(full), [])
    ranked = []
    for n, option in enumerate(options):
        t = tokens(option)
        if not t or {"mini", "minor", "associate", "associates"} & set(t):
            continue
        core = [w for w in t if w != "degree" and w not in short]
        if t == full:
            ranked.append((0, 0, n, option))
        elif core == full:                      # "Bachelor of Science (BS)", "BS - Bachelor of Science"
            ranked.append((1, 0, n, option))
        elif not core and set(t) & set(short):  # "BS", "B.Sc."
            ranked.append((2, min(short.index(w) for w in t if w in short), n, option))
        elif full[:1] == ["bachelor"] and core == ["bachelor"]:  # plain "Bachelor's Degree"
            ranked.append((3, 0, n, option))
    if not ranked:
        return None
    ranked.sort()
    if len(ranked) > 1 and ranked[0][:2] == ranked[1][:2]:
        return None  # two equally good: don't guess
    return ranked[0][3]


def fix_degree(page, entry, want, tried, problems, guard=None):
    around = ('xpath=ancestor::*[@role="group" and contains(@aria-labelledby, "-panel")][1]' if entry["panel"] else
              'xpath=ancestor::*[.//button[@name="degree"] or .//*[@data-automation-id="formField-degree"]][1]')
    button = page.locator(f'[data-aa-part="{entry["id"]}-school"]').locator(around).locator(
        'button[name="degree"], [data-automation-id="formField-degree"] button[aria-haspopup="listbox"]')
    if button.count() != 1:
        return  # no degree dropdown (or can't tell which is this entry's)
    if field_blocked(button, (guard if guard is not None else answers.settings(JOB.get("profile"))), "Degree"):
        return
    have = button.inner_text().strip()
    if best_degree([have], want) and norm_text(have) == norm_text(want):
        return
    set_by_rule(page, button.get_attribute("id"), "Degree", lambda opts: best_degree(opts, want), tried, problems,
                source="profile:degree_full", guard=guard)


NOT_A_LEVEL = re.compile(r"^\W*$|select one|not applicable|\bn/?a\b|^none\b|no (proficiency|knowledge)", re.I)
TOP_LEVELS = ("native", "fluent", "expert", "advanced")


def highest_level(options):
    """The highest real proficiency offered: Native > Fluent > Expert > Advanced, else the biggest number
    on a numbered scale. None if it can't tell."""
    real = [o for o in options if not NOT_A_LEVEL.search(o.strip())]
    for word in TOP_LEVELS:
        found = [o for o in real if word_re(word).search(o)
                 and not re.search(r"\b(non|not)[\s-]*" + word, o, re.I)]
        if found:  # plain "Native" or "Native or Bilingual" beats "Near Native"
            return min(found, key=lambda o: (bool(re.search(r"\b(near|semi)\b", o, re.I)),
                                             norm_text(o) != word, len(o)))
    numbers = [re.match(r"\s*(\d+)\b", o) for o in real]
    if real and all(numbers):
        return max(zip(real, numbers), key=lambda pair: int(pair[1][1]))[0]
    return None


LANGUAGES_JS = r"""() => {
  const shown = e => e.getClientRects().length > 0;
  const picks = [...document.querySelectorAll('button[name="language"], [data-automation-id="formField-language"] button[aria-haspopup="listbox"]')];
  return [...new Set(picks)].filter(shown).map(pick => {
    const panel = pick.closest('[role=group][aria-labelledby$="-panel"]');
    const fluent = panel && [...panel.querySelectorAll('input[type=checkbox]')].find(c =>
      c.name === 'native' || /fluent/i.test((c.closest('[data-automation-id^="formField"]') || c.parentElement).innerText));
    const levels = !panel ? [] : [...panel.querySelectorAll('button[aria-haspopup="listbox"]')].filter(b => b !== pick).map(b => {
      const f = b.closest('[data-automation-id^="formField"]');
      const lab = f && f.querySelector('label, legend');
      return {id: b.id, label: ((lab && lab.innerText) || b.getAttribute('aria-label') || '').split('\n')[0].replace(/\*/g, '').replace(/select one.*/i, '').trim()};
    });
    return {id: pick.id, language: /select one/i.test(pick.innerText) ? '' : pick.innerText.trim(),
            fluent: (fluent && fluent.id) || '', levels, markup: panel ? panel.outerHTML.slice(0, 8000) : ''};
  });
}"""
LANGUAGE_SECTION = '[role=group][aria-labelledby="Languages-section"]'


def add_language(page, name, tried, problems, guard=None):
    """Uses an empty language entry, or clicks Add, then picks the language. Returns its entry or None."""
    guard = guard if guard is not None else answers.settings(JOB.get("profile"))
    panels = page.evaluate(LANGUAGES_JS)
    empty = [p for p in panels if not p["language"]]
    if not empty:
        add = page.locator(LANGUAGE_SECTION).get_by_role("button", name=re.compile(r"^\s*add( another)?\s*$", re.I))
        if section_blocked(page, "Languages", guard, LANGUAGE_SECTION):
            tried.add(("language-blocked", name))
            return False
        add.click(timeout=3000)
        for _ in range(10):
            page.wait_for_timeout(500)
            empty = [p for p in page.evaluate(LANGUAGES_JS) if p["id"] not in {q["id"] for q in panels}]
            if empty:
                break
    if not empty:
        return None
    button = page.locator(f'[id="{empty[0]["id"]}"]')
    if field_blocked(button, guard, "Language"):
        tried.add(("language-blocked", name))
        return False

    def choose(options):
        k = best_option(options, name)
        return None if k is None else options[k]

    result, options, _ = dropdown_set(page, button, choose)
    if result not in ("changed", "same"):
        NOTES.append({"experience": f"couldn't add {name}", "result": result, "options_seen": options[:300]})
        return None
    print(f"  added language: {name}")
    note(f"Language: {name}", name, "select", "profile:languages")
    return next((p for p in page.evaluate(LANGUAGES_JS) if p["id"] == empty[0]["id"]), None)


def fill_languages(page, languages, tried, problems, guard=None):
    guard = guard if guard is not None else answers.settings(JOB.get("profile"))
    wanted = [l for l in languages if l.get("language")]
    if not wanted or not (page.locator(LANGUAGE_SECTION).locator("visible=true").count()
                          or page.evaluate(LANGUAGES_JS)):
        return  # this firm doesn't ask about languages
    for item in wanted:
        name, level = item["language"], str(item.get("level") or "highest")
        has = [p for p in page.evaluate(LANGUAGES_JS) if p["language"] and word_re(name).match(p["language"])]
        entry = has[0] if has else None
        if not entry:
            if ("language", name) in tried:
                continue
            tried.add(("language", name))
            try:
                entry = add_language(page, name, tried, problems, guard)
            except Exception as e:
                print("  ", str(e).splitlines()[0][:100])
            if entry is False or ("language-blocked", name) in tried:
                continue
            if not entry:
                problems.append((f"couldn't add the language {name}", False))
                continue

        if level == "highest" and entry["fluent"] and ("fluent", entry["id"]) not in tried:
            tried.add(("fluent", entry["id"]))
            box = page.locator(f'[id="{entry["fluent"]}"]')
            if not field_blocked(box, guard, f"{name}: I am fluent in this language"):
                try:
                    result = set_current(page, box.locator(
                        'xpath=ancestor::*[starts-with(@data-automation-id, "formField")][1]'), True)
                except Exception as e:
                    print("  ", str(e).splitlines()[0][:100])
                    result = "failed"
                if result == "changed":
                    print(f"  ticked: I am fluent in this language ({name})")
                    note(f"{name}: I am fluent in this language", "ticked", "checkbox", "profile:languages")
                elif result == "failed":
                    problems.append((f"couldn't tick 'I am fluent' for {name}", False))
                    NOTES.append({"experience": f"fluent box {name}", "entry_markup": entry["markup"]})
            entry = next((p for p in page.evaluate(LANGUAGES_JS) if p["id"] == entry["id"]), entry)

        def choose(options, level=level):
            if level == "highest":
                return highest_level(options)
            k = best_option(options, level)
            return None if k is None else options[k]

        for drop in entry["levels"]:
            set_by_rule(page, drop["id"], f"{name} {drop['label']}", choose, tried, problems, guard=guard)


ENTRY_SECTION = '[role=group][aria-labelledby="{}-section"]'


def wait_for_entries(page, seconds=15):
    """True if work or education entries show up (resume parsing takes a moment)."""
    for _ in range(seconds):
        found = page.evaluate(ENTRIES_JS)
        if found["work"] or found["education"]:
            return True
        page.wait_for_timeout(1000)
    return False


def reparse_resume(page, profile, guard=None):
    """My Experience came up empty although the resume is attached: attach it again so Workday can read it.
    Tried once. If Workday doesn't fill anything in, the entries get added from the profile."""
    resume = Path(str(profile.get("resume_path") or ""))
    guard = (guard if guard is not None else answers.settings(profile))
    if "reparse" in RUN or not resume.is_file():
        return
    if not all(page.locator(ENTRY_SECTION.format(n)).locator("visible=true").count()
               for n in ("Work-Experience", "Education")):
        return
    found = page.evaluate(ENTRIES_JS)
    item = page.locator(A("file-upload-item")).filter(has_text=resume.name)
    if found["work"] or found["education"] or item.count() != 1:
        return
    attachment = page.locator(A("file-upload-item")).filter(has_text=resume.name)
    if field_blocked(attachment, guard, "Resume attachment"):
        return
    if section_blocked(page, "Work-Experience", guard) or section_blocked(page, "Education", guard):
        return
    if protected_fields(page.locator(ENTRY_SECTION.format("Work-Experience")), guard) \
            or protected_fields(page.locator(ENTRY_SECTION.format("Education")), guard):
        return
    RUN.add("reparse")
    print("  Work Experience and Education are empty but the resume is attached: uploading it again")
    try:
        item.locator(A("delete-file")).or_(page.locator(f'[data-automation-id="delete-file"][aria-label*="{resume.name}"]')).first.click(timeout=3000)
        confirm = page.locator("[role=dialog], [role=alertdialog]").locator("visible=true").get_by_role(
            "button", name=re.compile(r"^\s*(delete|ok|yes|remove)\s*$", re.I))
        for _ in range(20):
            if not item.count():
                break
            if confirm.count() == 1:
                confirm.click(timeout=3000)
            page.wait_for_timeout(500)
        if item.count():
            print("  couldn't remove the attached resume, leaving it as it is")
            return
        page.locator(A("file-upload-input-ref")).first.set_input_files(str(resume))
        item.first.wait_for(timeout=30000)
        print(f"  uploaded again: {resume.name}")
    except Exception as e:
        print("  re-upload problem:", str(e).splitlines()[0][:120])
        if not item.count():  # never leave the application without a resume
            cannot_fill(page, f"Attach your resume ({resume.name}); uploading it again failed", True)
        return
    if wait_for_entries(page):
        page.wait_for_timeout(3000)  # let the rest of the parsed entries arrive
        print("  Workday read the resume")
    else:
        print("  Workday didn't fill anything in from the resume: adding entries from the profile")


# =============== adding missing entries from the profile ===============

def entry_panel(page, key):
    return page.locator(f'[id="{key}"]').locator(
        'xpath=ancestor::*[@role="group" and contains(@aria-labelledby, "-panel")][1]')


def panel_field(panel, aids, words_re):
    """A field in one entry, by Workday's name for it or by its label. None if the entry doesn't have it."""
    loc = panel.locator(", ".join(f'[data-automation-id="formField-{a}"]' for a in aids))
    if not loc.count():
        loc = panel.locator('[data-automation-id^="formField"]').filter(
            has=panel.page.locator("label, legend").filter(has_text=re.compile(words_re, re.I)))
    return loc.first if loc.count() else None


def add_entry(page, section, kind, guard=None):
    """Clicks Add in a section and returns the new entry, or None."""
    add = page.locator(ENTRY_SECTION.format(section)).locator(A("add-button")).locator("visible=true")
    if add.count() != 1:
        return None
    settings = guard if guard is not None else answers.settings(JOB.get("profile"))
    if section_blocked(page, section, settings):
        return False
    before_keys = {e["key"] for e in page.evaluate(ENTRIES_JS)[kind]}
    add.click(timeout=3000)
    for _ in range(12):
        page.wait_for_timeout(500)
        new = [e for e in page.evaluate(ENTRIES_JS)[kind] if e["key"] and e["key"] not in before_keys]
        if len(new) == 1:
            return new[0]
    return None


def text_of(field):
    return field.locator("input:not([type=checkbox]):not([type=hidden]), textarea").first


def same_text(a, b):
    return " ".join(str(a).split()) == " ".join(str(b).split())


def put_text(field, value):
    box = text_of(field)
    if not same_text(box.input_value(), value):
        box.fill(str(value))
        box.press("Tab")


def job_boxes(job):
    """(name, Workday's field names, label words, kind, value) for each box of a work entry."""
    current = bool(job.get("current"))
    boxes = [("Job Title", ["jobTitle"], r"^\s*job title", "text", job["title"]),
             ("Company", ["companyName", "company"], r"^\s*company", "text", job.get("company", "")),
             ("Location", ["location"], r"^\s*location", "text", job.get("location", "")),
             ("I currently work here", ["currentlyWorkHere"], r"currently work here", "check", current),
             ("From", ["startDate"], r"^\s*from", "date", month_year(job.get("from")))]
    if not current:
        boxes.append(("To", ["endDate"], r"^\s*to\b", "date", month_year(job.get("to"))))
    boxes.append(("Role Description", ["roleDescription"], r"role description|description", "text",
                  str(job.get("description") or "").strip()))
    return boxes


def box_is_right(field, kind, value):
    if kind == "check":
        return field.locator("input[type=checkbox]").first.is_checked() == value
    if kind == "date":
        return bool(value) and date_is(field, *value)
    return same_text(text_of(field).input_value(), value)


def add_job(page, key, job, source="experience", guard=None, blocked_out=None):
    """Fills one new work entry, then reads every box back. Returns [(box name, required)] that didn't stick."""
    panel = entry_panel(page, key)
    guard = guard if guard is not None else answers.settings(JOB.get("profile"))
    boxes = job_boxes(job)
    typed = []  # (box name, kind, value) of the boxes found and written
    blocked = blocked_out if blocked_out is not None else set()
    for name, aids, label, kind, value in boxes:
        if kind != "check" and not value:
            continue
        try:
            field = panel_field(panel, aids, label)
            if field is None:
                continue
            if kind == "check":
                end_field = panel_field(panel, ["endDate"], r"^\s*to\b")
                toggle = field.locator('input[type="checkbox"]').first
                changing = toggle.count() and toggle.is_checked() != value
                if changing and end_field is not None and field_blocked(end_field, guard, "To date"):
                    blocked.add(name)
                    continue
            if field_blocked(field, guard, name):
                blocked.add(name)
                continue
            if kind == "check":
                set_current(page, field, value)
            elif kind == "date":
                set_date(page, field, *value)
            else:
                put_text(field, value)
            typed.append((name, kind, value))
        except Exception as e:
            print(f"   {name}:", str(e).splitlines()[0][:100])
    page.wait_for_timeout(1000)
    bad = unstuck(panel, boxes, blocked)
    note_job(f"{job['title']} ({job.get('company', '')})", typed, {n for n, _ in bad}, source)
    return bad


def note_job(label, typed, bad, source):
    """The boxes of a new work entry that hold what was written (not the ones the person then has to fix)."""
    try:
        for name, kind, value in typed:
            if name in bad or (kind == "check" and not value):
                continue
            if kind == "check":
                note(f"{label}: {name}", "ticked", "checkbox", source)
            elif kind == "date":
                if value:
                    note(f"{label}: {name}", f"{value[0]:02d}/{value[1]}" if value[0] else str(value[1]), "date", source)
            else:
                note(f"{label}: {name}", value, "textarea" if name == "Role Description" else "text", source)
    except Exception:
        pass


def unstuck(panel, boxes, skip=()):
    """The boxes that don't hold the wanted value: [(name, required)]."""
    bad = []
    for name, aids, label, kind, value in boxes:
        if name in skip:
            continue
        try:
            field = panel_field(panel, aids, label)
            if field is None:  # the To box is gone for a current job; optional boxes may not exist
                if name in ("Job Title", "Company", "From", "To"):
                    bad.append((name, True))
                continue
            if kind != "check" and not value:
                if kind == "date" and is_required(field.locator("input").first):
                    bad.append((name, True))  # required, and the profile has no usable date
                continue
            if not box_is_right(field, kind, value):
                required = is_required(field.locator("input, textarea").first) or (name == "I currently work here" and value)
                bad.append((name, required))
        except Exception:
            bad.append((name, True))
    return bad


def add_missing_jobs(page, jobs, tried, guard=None):
    guard = guard if guard is not None else answers.settings(JOB.get("profile"))
    blocked_jobs = set()
    if not page.locator(ENTRY_SECTION.format("Work-Experience")).locator("visible=true").count():
        entries = page.evaluate(ENTRIES_JS)["work"]
        on_page = {j for found in match_jobs(entries, jobs) for j in found}
        for j, job in enumerate(jobs):  # no section to add to: just say what's missing
            if entries and j not in on_page:
                unsure(f"'{job['title']}' ({job.get('company', '')}) isn't on the page")
        return
    entries = page.evaluate(ENTRIES_JS)["work"]
    matches = match_jobs(entries, jobs)
    filled = [(e, m) for e, m in zip(entries, matches) if e["title"] or e["company"]]
    missing = [job for j, job in enumerate(jobs) if not any(j in m for m in matches)]
    if filled and not any(m for _, m in filled):
        for job in missing:  # entries exist but none are recognised: adding more could duplicate everything
            unsure(f"didn't add '{job['title']}': none of the entries on the page match the profile")
        return
    for job in missing:
        label = f"{job['title']} ({job.get('company', '')})"
        if ("add", label) in tried:
            continue
        tried.add(("add", label))
        if any(same_title(e["title"], job["title"]) or same_company(e["company"], job.get("company", ""))
               for e, m in filled if not m):
            unsure(f"didn't add '{job['title']}': an entry on the page may be it, filled in wrong")
            continue
        blank = [e for e in page.evaluate(ENTRIES_JS)["work"] if not e["title"] and not e["company"] and e["key"]]
        entry = blank[0] if blank else add_entry(page, "Work-Experience", "work", guard)
        if entry is False:
            blocked_jobs.add(job.get("title", ""))
            continue
        if entry is None:
            cannot_fill(page, f"couldn't add the work entry {label}", False)
            break
        print(f"  adding work entry: {label}")
        blocked = set()
        bad = add_job(page, entry["key"], job, f"experience:{jobs.index(job) + 1}", guard, blocked)
        if blocked:
            blocked_jobs.add(job.get("title", ""))
        if any(required for _, required in bad):
            NOTES.append({"experience": f"adding {label}", "boxes": bad, "entry_markup": entry_panel(page, entry["key"]).evaluate("e => e.outerHTML.slice(0, 8000)")})
            pause(page, f"New work entry {label}: couldn't fill " + ", ".join(n for n, r in bad if r)
                  + ". Fill it in, DON'T click Next, the script will.")
            bad = unstuck(entry_panel(page, entry["key"]), job_boxes(job), blocked)
        for name, _ in bad:
            unsure(f"{label}: {name} didn't stick")
        if any(required for _, required in bad):
            for later in missing[missing.index(job) + 1:]:
                unsure(f"didn't add '{later['title']}' because the entry before it isn't complete")
            break
        if not bad:
            print("    every value stuck")
    entries = page.evaluate(ENTRIES_JS)["work"]
    on_page = {j for found in match_jobs(entries, jobs) for j in found}
    for j, job in enumerate(jobs):
        if j not in on_page and job.get("title") not in blocked_jobs and not any(job["title"] in item for item in UNSURE):
            unsure(f"'{job['title']}' ({job.get('company', '')}) isn't on the page")


# ---------- education boxes ----------

def pills(field):
    return [t.strip() for t in field.locator(A("selectedItem")).all_inner_texts() if t.strip()]


def pick_in_search(page, field, query, choose):
    """A search box inside one field: type, press Enter in that box, click the chosen result.
    choose(texts) -> one text or None. Returns (picked or None, options seen)."""
    box = field.locator("input").first
    seen = []
    try:
        mark_old_options(page)
        box.click(timeout=3000)
        box.fill(query, timeout=3000)
        box.press("Enter", timeout=3000)
        for _ in range(10):
            page.wait_for_timeout(500)
            have = pills(field)
            if have:  # Workday picks it by itself when there's only one result
                picked = choose(have)
                box.press("Escape", timeout=2000)
                return picked, have
            if shown_options(page, box):
                break
        seen = all_options(page, box) if shown_options(page, box) else []
        wanted = choose(seen) if seen else None
        if wanted is not None:
            scroll_list(page, box, to_top=True)
            for _ in range(60):
                match = [el for el, t in open_options(page, box) if t == wanted]
                if match or not scroll_list(page, box):
                    break
            for _ in range(2):  # sometimes a click needs a second one
                if not match:
                    break
                match[0].click(timeout=3000)
                page.wait_for_timeout(1000)
                if any(norm_text(wanted) == norm_text(t) for t in pills(field)):
                    box.press("Escape", timeout=2000)
                    return wanted, seen
    except Exception as e:
        print("  ", str(e).splitlines()[0][:100])
    try:
        page.keyboard.press("Escape")
        box.fill("", timeout=2000)
        box.press("Tab", timeout=2000)
    except Exception:
        pass
    return None, seen


def best_school(options, school):
    """The option closest to the profile's school, or None rather than guess between campuses."""
    ours = [o for o in options if same_school(o, school)]
    for test in (lambda o: norm_text(o) == norm_text(school),
                 lambda o: words(o) - words(school) <= {"the", "state", "university", "of", "new", "jersey"}
                           and "state" in words(o),
                 lambda o: {"new", "brunswick"} <= words(o)):
        hits = [o for o in ours if test(o)]
        if len(hits) == 1:
            return hits[0]
    return ours[0] if len(ours) == 1 else None


PROFILE_KEYS = {"School or University": "school", "Field of Study": "major", "GPA": "gpa"}


def fill_education_boxes(page, entry, profile, tried, problems, guard=None):
    """School (if empty), Field of Study and GPA (when the box exists and is empty)."""
    if not entry["panel"]:
        return
    guard = (guard if guard is not None else answers.settings(profile))
    panel = entry_panel(page, entry["key"])
    label = f"Education ({profile.get('school', '')})"

    def failed(name, field, seen=()):
        problems.append((f"{label}: couldn't fill {name}", is_required(field.locator("input").first)))
        NOTES.append({"experience": f"{label}: couldn't fill {name}", "options_seen": list(seen)[:80],
                      "entry_markup": entry["markup"]})

    plan = [("School or University", ["schoolName", "school"], r"^\s*school", profile.get("school")),
            ("Field of Study", ["fieldOfStudy"], r"field of study", profile.get("major")),
            ("GPA", ["gradeAverage", "gpa"], r"\bgpa\b|grade point|overall result", profile.get("gpa"))]
    for name, aids, words_re, value in plan:
        key = ("education", entry["key"], name)
        if not value or key in tried:
            continue
        try:
            field = panel_field(panel, aids, words_re)
            if field is None:
                continue
            if field_blocked(field, guard, name):
                continue
            search = field.locator(A("multiSelectContainer")).count()
            if search:
                tried.add(("prompt-id", text_of(field).get_attribute("id")))  # not for the general prompt filler
                if pills(field):
                    continue
                tried.add(key)
                if name == "School or University":
                    query = " ".join(w for w in str(value).split() if w.lower() not in ("university", "college", "the", "of"))
                    picked, seen = pick_in_search(page, field, query or value, lambda o: best_school(o, value))
                else:
                    def choose(o, value=value):
                        k = best_option(o, value)
                        return None if k is None else o[k]
                    picked, seen = pick_in_search(page, field, str(value), choose)
                if picked is None:
                    failed(name, field, seen)
                    continue
                print(f"  picked: {name} = {picked}")
                note(f"{label}: {name}", picked, "select", f"profile:{PROFILE_KEYS[name]}",
                     "low" if norm_text(picked) != norm_text(value) else None)
                if norm_text(picked) != norm_text(value):
                    unsure(f"{label}: {name} set to {picked!r} (profile says {str(value)!r}). Check it's right.")
            else:
                if text_of(field).input_value().strip():
                    continue
                tried.add(key)
                put_text(field, value)
                page.wait_for_timeout(300)
                if same_text(text_of(field).input_value(), value):
                    print(f"  filled: {name} = {value}")
                    note(f"{label}: {name}", value, "text", f"profile:{PROFILE_KEYS[name]}")
                else:
                    failed(name, field)
        except Exception as e:
            print(f"   {name}:", str(e).splitlines()[0][:100])
            unsure(f"{label}: couldn't fill {name}")


def education_to_fill(page, entries, mine, profile, tried, guard=None):
    """The profile school's entry: the one on the page, else a blank one, else a new one. None if none."""
    blank = [e for e in entries if not e["school"] and e["key"]]
    if blank:
        return blank[0]
    if ("add", "education") in tried or not page.locator(ENTRY_SECTION.format("Education")).locator("visible=true").count():
        return None
    tried.add(("add", "education"))
    entry = add_entry(page, "Education", "education", guard)
    if entry is None:
        cannot_fill(page, f"couldn't add an education entry for {profile.get('school')}", False)
    elif entry is False:
        return False
    else:
        print(f"  adding education entry: {profile.get('school')}")
    return entry


# =============== languages must still be there ===============

def missing_languages(page, profile, tried=None):
    tried = tried if tried is not None else set()
    wanted = [l["language"] for l in profile.get("languages") or [] if l.get("language")]
    if not wanted or not page.locator(ENTRY_SECTION.format("Languages")).locator("visible=true").count():
        return []
    have = [e["language"] for e in page.evaluate(LANGUAGES_JS) if e["language"]]
    RUN.add("languages-page")
    return [name for name in wanted if ("language-blocked", name) not in tried
            and not any(word_re(name).match(h) for h in have)]


def keep_languages(page, profile, tried, guard=None):
    """Just before Next: a language that was added and has disappeared gets added again."""
    if not profile.get("languages"):
        return
    gone = missing_languages(page, profile, tried)
    if not gone:
        return
    for name in gone:
        print(f"  language {name} is missing just before Next: adding it again")
        tried.discard(("language", name))
    problems = []
    guard = (guard if guard is not None else answers.settings(profile))
    fill_languages(page, profile["languages"], tried, problems, guard)
    for text, required in problems:
        cannot_fill(page, text, required)
    for name in missing_languages(page, profile, tried):
        cannot_fill(page, f"the language {name} isn't on the page", False)
    for question in answers.ask_held(page, pause, lambda: (page.url, signature(page))):
        unsure(f"you were asked to answer {question[:90]!r}: check it")


REVIEW_LANGUAGES_JS = r"""() => {
  const heads = [...document.querySelectorAll('h1,h2,h3,h4,h5,legend')]
    .filter(h => h.getClientRects().length && /^\s*languages\b/i.test(h.innerText));
  if (!heads.length) return null;
  const box = heads[0].closest('[role=group]') || heads[0].parentElement;
  return box.innerText;
}"""


def check_review(page, profile):
    """On the review page, confirm the languages are still listed."""
    if "languages-page" not in RUN:
        return
    text = page.evaluate(REVIEW_LANGUAGES_JS)
    if not isinstance(text, str):
        unsure("couldn't check the languages on the review page: look for each one yourself")
        return
    for item in profile.get("languages") or []:
        if item.get("language") and not word_re(item["language"]).search(text):
            unsure(f"the review page doesn't show the language {item['language']}")


def fill_experience(page, profile, tried, guard=None):
    guard = (guard if guard is not None else answers.settings(profile))
    jobs = [j for j in profile.get("experience") or [] if j.get("title")]
    wants_school = bool(profile.get("school_start"))
    languages = profile.get("languages") or []
    if not jobs and not wants_school and not languages and not profile.get("degree_full"):
        return
    def heading(pattern):
        loc = page.locator("h1, h2, h3, h4, h5, legend").filter(has_text=re.compile(pattern, re.I))
        return bool(loc.locator("visible=true").count())

    on_step = heading(r"^\s*my experience\s*$")
    if on_step:
        reparse_resume(page, profile, guard)
    problems = []
    found = page.evaluate(ENTRIES_JS)

    def has_section(name):
        return bool(page.locator(ENTRY_SECTION.format(name)).locator("visible=true").count())

    if jobs:
        if found["work"] and profile.get("remove_unlisted_experience") is True:
            remove_unlisted(page, jobs, tried, problems, guard)
        found = page.evaluate(ENTRIES_JS)
        if found["work"]:
            fill_work(page, found["work"], jobs, tried, problems, guard)
        add_missing_jobs(page, jobs, tried, guard)
    found = page.evaluate(ENTRIES_JS)
    if (found["education"] or (on_step and has_section("Education"))) and (
            wants_school or profile.get("grad_year") or profile.get("degree_full")):
        fill_education(page, found["education"], profile, tried, problems, guard)
    found = page.evaluate(ENTRIES_JS)
    # a section we can't read at all: note it (and save the page) rather than click past it silently
    for wanted, kind, name, pattern in ((jobs, "work", "Work-Experience", r"^\s*work experience"),
                                        (wants_school, "education", "Education", r"^\s*education")):
        if on_step and wanted and not found[kind] and heading(pattern) and not has_section(name) \
                and ("empty", kind) not in tried:
            tried.add(("empty", kind))
            problems.append((f"couldn't read any {kind} entries, so none of them were checked or added", False))
    fill_languages(page, languages, tried, problems, guard)
    for text, _ in problems:
        unsure(text)
    required = [text for text, needed in problems if needed]
    if required:
        pause(page, "Check My Experience: " + "; ".join(required) + ". Fix it, DON'T click Next, the script will.")
    elif problems:
        dump_page(page, "My Experience: " + "; ".join(text for text, _ in problems))


# options in an open list. Chosen "pills" use the same ids, so they are filtered out
OPTION_SEL = ('[data-automation-id="promptOption"], [data-automation-id="promptLeafNode"], '
              '[data-automation-id="menuItem"], [role="option"]')
# skip chosen pills, and wrappers: one option is often two nested elements, which must not count as two matches
NOT_AN_OPTION = """(e, sel) => !!e.closest('[data-automation-id="selectedItem"], [data-automation-id="selectedItemList"]')
  || [...e.querySelectorAll(sel)].some(c => c.getClientRects().length)"""


OPTION_OWNER_JS = r"""el => {
  const field = el.closest('[data-automation-id^="formField"], fieldset');
  const ids = new Set();
  for (let node = el; node && node !== el.ownerDocument.body; node = node.parentElement) {
    if (!field && node !== el) break;
    for (const attr of ['aria-controls', 'aria-owns']) {
      for (const id of (node.getAttribute(attr) || '').split(/\s+/).filter(Boolean)) ids.add(id);
    }
    if (node === field) break;
  }
  return [...ids].map(id => '#' + CSS.escape(id)).join(', ');
}"""


# marks options already on screen before a control is opened, so they can't be mistaken for its own
MARK_OLD_JS = """sel => {
  document.querySelectorAll('[data-aa-old]').forEach(e => e.removeAttribute('data-aa-old'));
  document.querySelectorAll(sel).forEach(e => { if (e.getClientRects().length) e.setAttribute('data-aa-old', '1'); });
}"""


def mark_old_options(page):
    page.evaluate(MARK_OLD_JS, OPTION_SEL)


def open_options(page, field):
    """Options belonging to this control. A linked list (aria-controls/owns) or one inside the field.
    If there's no link and nothing inside (popup drawn elsewhere on the page): only options that
    appeared after mark_old_options()."""
    owner = field.evaluate(OPTION_OWNER_JS)
    scope = (page.locator(owner) if owner else
             field.locator('xpath=ancestor::*[starts-with(@data-automation-id, "formField") or self::fieldset][1]'))
    out = real_options(scope.locator(OPTION_SEL))
    if not owner and not out:
        out = real_options(page.locator(f":is({OPTION_SEL}):not([data-aa-old])"))
    return out


def real_options(loc):
    out = []
    for el in loc.locator("visible=true").all()[:300]:
        try:
            # short timeouts: if the list is redrawn while we read it, don't wait 30s for a row that's gone
            if not el.evaluate(NOT_AN_OPTION, OPTION_SEL, timeout=1000):
                out.append((el, el.inner_text(timeout=1000).strip()))
        except Exception:
            pass
    return out


def wait_for_option(page, field, ans):
    for _ in range(10):
        page.wait_for_timeout(300)
        opts = open_options(page, field)
        k = best_option([t for _, t in opts], ans)
        if k is not None and " ".join(opts[k][1].split()).casefold() == " ".join(ans.split()).casefold():
            return opts, k
    return opts, k


def fill_dropdowns(page, rules, skip=None, relocate="Yes"):
    btns = page.locator('button[aria-haspopup="listbox"]')
    for i in range(btns.count()):
        b = btns.nth(i)
        try:
            if not b.is_visible():
                continue
            current = b.inner_text().strip().lower()
            if current and current != "select one":
                continue
            if skip and ("dropdown", b.get_attribute("id")) in skip:
                continue  # already dealt with from the profile
            question = b.evaluate(QUESTION_JS)
            if JOB["location"] is not None and COMMUTE.search(question) and not answers.pause_kind(question, rules):
                fill_commute_dropdown(page, b, question, relocate)
                continue
            ans = answer_for(question, rules)
            if not ans:
                if answers.needs_person(question, rules):
                    answers.hold(question)
                continue
            mark_old_options(page)
            b.click()
            opts, k = wait_for_option(page, b, ans)
            if k is not None:
                picked = opts[k][1]
                opts[k][0].click(timeout=3000)
                note_rule(plain_question(question), ans, "select", rules, shown=picked, fallback=question)
                continue
        except Exception:
            page.keyboard.press("Escape")
            continue
        page.keyboard.press("Escape")
        cannot_fill(page, f"Choose the answer for {question.strip()!r}. Expected {ans!r}", is_required(b))


def fill_commute_dropdown(page, button, question, relocate):
    kind, choose = commute_answer(question, relocate)
    name = " ".join(question.split())[:90]
    result, options = "none", []
    if kind:
        try:
            result, options, wanted = dropdown_set(page, button, choose)
        except Exception as e:
            print("  ", str(e).splitlines()[0][:100])
            page.keyboard.press("Escape")
    if result in ("changed", "same"):
        print(f"  picked: {wanted} ({name})")
        if result == "changed":
            note(plain_question(question), wanted, "select", "fallback:commute")
        return
    NOTES.append({"commute_question": name, "job_location": JOB["location"], "options_seen": options[:20]})
    cannot_fill(page, f"Answer the commute question {name!r} (job location: {JOB['location'] or 'unknown'!r})",
                is_required(button))


def without_options(question, labels):
    """Without a legend, a radio group's text includes the option labels: take them out."""
    for text in labels:
        question = question.replace(text.strip(), " ") if text.strip() else question
    return question


def fill_radios(page, rules, relocate="Yes", record=False):
    """record: list what gets ticked in "What I filled". Off for generic.py, which keeps its own list."""
    for g in page.evaluate(RADIO_JS):
        if JOB["location"] is not None and COMMUTE.search(g["q"]) \
                and not answers.pause_kind(without_options(g["q"], g["labels"]), rules):
            kind, choose = commute_answer(g["q"], relocate)
            wanted = choose(g["labels"]) if kind else None
            if wanted is None:
                cannot_fill(page, f"Answer the commute question {' '.join(g['q'].split())[:90]!r} "
                                  f"(job location: {JOB['location'] or 'unknown'!r})", g.get("required", True))
            elif check_radio(page, g["ids"][g["labels"].index(wanted)], wanted) and record:
                note(plain_question(g["q"], g["labels"]), wanted.strip(), "radio", "fallback:commute")
            continue
        if isinstance(rules, answers.ProfileFirst):
            asked = without_options(g["q"], g["labels"])
            if answers.needs_person(asked, rules):
                answers.hold(asked)
                continue
        ans = answer_for(g["q"], rules)
        vague = " ".join([g["ids"][0] if g["ids"] else ""] + g["labels"])
        if not ans:
            # vague question ("Please check one of the boxes below"): read the field's id and the options instead
            ans = answer_for(vague, rules)
        if not ans:
            continue
        k = best_option(g["labels"], ans)
        if k is None:
            cannot_fill(page, f"Choose the answer for {g['q'].strip()!r}. Expected {ans!r}", g.get("required", True))
            continue
        if check_radio(page, g["ids"][k], g["labels"][k]) and record:
            note_rule(plain_question(g["q"], g["labels"]), ans, "radio", rules, shown=g["labels"][k].strip(), fallback=vague)


def check_radio(page, rid, label):
    """True once the radio is really ticked."""
    el = page.locator(f'[id="{rid}"]')
    for how in ("check", "label", "js"):
        try:
            if how == "check":
                el.check(force=True, timeout=3000)
            elif how == "label":
                page.locator(f'label[for="{rid}"]').first.click(timeout=3000)
            else:
                el.evaluate("e => { e.checked = true; e.click(); e.dispatchEvent(new Event('change', {bubbles: true})); }")
            if el.is_checked():
                print("  picked:", label.strip()[:60])
                return True
        except Exception:
            pass
    unsure(f"couldn't tick {label.strip()[:60]!r}")
    return False


# ---------- prompt boxes ("How Did You Hear About Us?": a search box with a list icon) ----------

PROMPT_JS = r"""() => {
  const shown = e => e.getClientRects().length > 0;
  let next = Math.max(-1, ...[...document.querySelectorAll('[data-aa-prompt]')]
    .map(e => Number(e.getAttribute('data-aa-prompt')))) + 1;
  const found = new Set(document.querySelectorAll('input[data-automation-id="searchBox"], ' +
    '[data-automation-id="multiSelectContainer"] input, [data-automation-id="multiselectInputContainer"] input, ' +
    'input[data-uxi-widget-type="selectinput"], input[data-uxi-multiselect-id]'));
  document.querySelectorAll('[data-automation-id="promptIcon"]').forEach(icon => {
    const f = icon.closest('[data-automation-id^="formField"]') || icon.parentElement.parentElement;
    const i = f && f.querySelector('input');
    if (i) found.add(i);
  });
  const out = [];
  [...found].filter(i => shown(i) && !['checkbox', 'radio', 'hidden', 'file'].includes(i.type)).forEach(input => {
    const wrap = input.closest('[data-automation-id^="formField"]') || input.closest('fieldset');
    const box = wrap || input.closest('[data-automation-id="multiSelectContainer"]') || input.parentElement;
    const lab = (wrap && wrap.querySelector('label, legend')) || (input.id && document.querySelector(`label[for="${CSS.escape(input.id)}"]`));
    const q = ((lab && lab.innerText) || input.getAttribute('aria-label') || (wrap && wrap.innerText) || '').trim();
    const pills = [...box.querySelectorAll('[data-automation-id="selectedItem"], [data-automation-id="selectedItemList"] li')];
    const chosen = pills.filter(e => !pills.some(o => o !== e && e.contains(o)))  // a row and its pill count once
      .map(e => e.innerText.trim()).filter(Boolean);
    const count = box.innerText.match(/([1-9]\d*) items? selected[, ]*([^\n]*)/i);
    if (!chosen.length && count) chosen.push(count[2] || count[0]);
    if (!input.hasAttribute('data-aa-prompt')) input.setAttribute('data-aa-prompt', next++);
    const n = Number(input.getAttribute('data-aa-prompt'));
    const required = !wrap ? true : !!(((lab && lab.innerText) || '').includes('*') || wrap.querySelector('[required], [aria-required="true"]'));
    out.push({n, q, chosen, required, id: input.id});
  });
  return out;
}"""

LIST_HTML_JS = r"""() => [...document.querySelectorAll('[data-automation-id="activeListContainer"], [role=listbox], [data-automation-widget="wd-popup"]')]
  .filter(e => e.getClientRects().length).map(e => e.outerHTML.replace(/<svg[\s\S]*?<\/svg>/g, '').slice(0, 15000)).slice(0, 4)"""


def pick_prompt(page, g, ans):
    """Search the prompt box for ans and click the matching result. Leaves it blank if nothing matches."""
    name = " ".join(g["q"].split())[:60]
    box = page.locator(f'[data-aa-prompt="{g["n"]}"]').first
    seen, clicked, chosen = [], "", []
    try:
        mark_old_options(page)
        box.click(timeout=3000)
        box.fill(ans)
        opts, k = wait_for_option(page, box, ans)
        seen = [t for _, t in opts]
        if k is not None:
            opts[k][0].click(timeout=3000)
            clicked = seen[k]
            page.wait_for_timeout(1000)
            chosen = next((item["chosen"] for item in page.evaluate(PROMPT_JS)
                           if item["n"] == g["n"]), [])
            if best_option(chosen, ans) is not None:
                print(f"  picked: {clicked[:60]} ({name})")
                box.press("Escape", timeout=2000)
                return True
    except Exception as e:
        seen.append("error: " + str(e).splitlines()[0][:200])
        chosen = []
    # keep the open list's markup before closing it, so the next debug dump shows what Workday really offered
    try:
        markup = page.evaluate(LIST_HTML_JS)
    except Exception:
        markup = []
    NOTES.append({"prompt_box": name, "wanted": ans, "clicked": clicked, "chosen": chosen,
                  "options_seen": seen[:60], "list_markup": markup})
    print(f"  couldn't confirm '{ans}' in prompt box: {name}")
    try:
        page.keyboard.press("Escape")
        if not clicked:
            box.fill("", timeout=2000)
        box.press("Tab", timeout=2000)
    except Exception:
        pass
    cannot_fill(page, f"Choose the answer for {name!r}. Expected {ans!r}", g.get("required", True))


# ---------- "How did you hear about us?": a list of categories that open sub-lists ----------

SOURCE_QUESTION = re.compile(r"how did you (first )?(hear|learn|find out)", re.I)

# scrolls the open list (Workday only draws the rows near the screen). True if it moved
SCROLL_JS = """(el, toTop) => {
  const root = el.closest('[data-automation-id="activeListContainer"]') || el.closest('[role=listbox]');
  for (let n = el.parentElement; root && n && root.parentElement !== n; n = n.parentElement) {
    if (n.scrollHeight > n.clientHeight + 4 && n.clientHeight > 0) {
      const before = n.scrollTop;
      n.scrollTop = toTop ? 0 : before + Math.max(32, n.clientHeight - 32);
      return n.scrollTop !== before;
    }
  }
  return false;
}"""


def norm_text(t):
    return " ".join(str(t).split()).casefold()


def source_rank(text, prefs):
    """How good an option is (lower is better), or None. prefs: keyword lists, most wanted first."""
    best = None
    for i, words in enumerate(prefs):
        for word in [words] if isinstance(words, str) else words:
            m = word_re(word).search(text)
            if m:
                score = (i, norm_text(text) != norm_text(word), m.start() != 0)
                best = score if best is None else min(best, score)
    return best


def best_sources(texts, prefs):
    ranked = [(source_rank(t, prefs), n, t) for n, t in enumerate(texts)]
    return [t for score, n, t in sorted(r for r in ranked if r[0] is not None)]


def shown_options(page, box):
    return [t for _, t in open_options(page, box) if t]


def scroll_list(page, box, to_top=False):
    opts = open_options(page, box)
    if not opts:
        return False
    try:
        moved = opts[0][0].evaluate(SCROLL_JS, to_top, timeout=1000)
    except Exception:  # redrawn just now
        return False
    if moved:
        page.wait_for_timeout(300)
    return moved


def all_options(page, box):
    """Every option in the open list, scrolling through it if it's long."""
    scroll_list(page, box, to_top=True)
    seen = []
    for _ in range(60):
        seen += [t for t in shown_options(page, box) if t not in seen]
        if not scroll_list(page, box):
            break
    scroll_list(page, box, to_top=True)
    return seen


def open_list(page, box):
    """Opens the prompt's list (clicking once more if needed) and returns all its options."""
    mark_old_options(page)
    for _ in range(2):
        box.click(timeout=3000)
        for _ in range(6):
            page.wait_for_timeout(300)
            if shown_options(page, box):
                return all_options(page, box)
    return []


def chosen_in(page, g):
    boxes = page.evaluate(PROMPT_JS)
    same = [b for b in boxes if b["n"] == g["n"] and b["q"] == g["q"]]
    if not same:  # Workday redrew the box: go by the question, but only if one box asks it
        same = [b for b in boxes if b["q"] == g["q"]]
    return same[0]["chosen"] if len(same) == 1 else []


def click_option(page, box, g, text):
    """Clicks an option, and once more if nothing happens. Returns 'selected', 'opened' (a sub-list) or 'nothing'."""
    for attempt in range(2):
        scroll_list(page, box, to_top=True)
        for _ in range(60):
            match = [el for el, t in open_options(page, box) if t == text]
            if match or not scroll_list(page, box):
                break
        if not match:
            return "nothing"
        before = shown_options(page, box)
        try:
            match[0].click(timeout=3000)
        except Exception as e:
            print("  click failed:", str(e).splitlines()[0][:100])
        last = None
        for _ in range(10):
            page.wait_for_timeout(300)
            if chosen_in(page, g):
                return "selected"
            now = shown_options(page, box)
            if now and now != before and now == last:
                return "opened"
            last = now
    return "nothing"


def pick_source(page, g, prefs):
    """Works down the preference list: a matching option is picked; a matching category is opened and the
    best match inside (or its only option) is picked. Leaves the box blank and pauses if that fails."""
    name = " ".join(g["q"].split())[:60]
    box = page.locator(f'[data-aa-prompt="{g["n"]}"]').first
    levels, markup, chosen = [], [], []
    try:
        top = open_list(page, box)
        levels.append({"path": [], "options": top[:80]})
        for number, first in enumerate(best_sources(top, prefs)):
            if number:  # the last category was a dead end: start again from the top list
                box.press("Escape", timeout=2000)
                page.wait_for_timeout(500)
                if open_list(page, box) != top:
                    levels.append({"path": [], "options": shown_options(page, box)[:80], "problem": "top list didn't come back"})
                    break
            path = [first]
            result = click_option(page, box, g, first)
            while result == "opened" and len(path) < 4:
                inside = all_options(page, box)
                levels.append({"path": list(path), "options": inside[:80]})
                matches = best_sources(inside, prefs)
                pick = matches[0] if matches else inside[0] if len(inside) == 1 else None
                if pick is None:
                    break
                path.append(pick)
                result = click_option(page, box, g, pick)
            if result == "selected":
                chosen = chosen_in(page, g)
                if norm_text(path[-1]) in map(norm_text, chosen):
                    print(f"  picked: {' > '.join(path)} ({name})")
                    box.press("Escape", timeout=2000)
                    return True
                break  # something else got selected: don't click anything more
            if result == "nothing":  # something's off: don't click around, it could select two things
                levels.append({"path": list(path), "problem": "click didn't register after 2 tries"})
                break
        markup = page.evaluate(LIST_HTML_JS)
    except Exception as e:
        levels.append({"problem": "error: " + str(e).splitlines()[0][:200]})
    NOTES.append({"prompt_box": name, "wanted": prefs, "chosen": chosen, "levels": levels, "list_markup": markup})
    print(f"  couldn't pick a source in prompt box: {name}")
    try:
        page.keyboard.press("Escape")
        box.press("Tab", timeout=2000)
    except Exception:
        pass
    if chosen:
        pause(page, f"Check {name!r}: it shows {chosen[0]!r}. Fix it, DON'T click Next, the script will.")
    else:
        cannot_fill(page, f"Choose the answer for {name!r}", g.get("required", True))


def note_prompt(page, g, ans, rules, by_list):
    try:
        got = chosen_in(page, g)
        if not got:
            return
        if by_list:
            note(plain_question(g["q"]), got[0], "select", "profile:how_did_you_hear")
        else:
            note_rule(plain_question(g["q"]), ans, "select", rules, shown=got[0], fallback=g["q"])
    except Exception:
        pass


def fill_prompts(page, rules, tried, sources=None):
    """Fills only EMPTY prompt boxes whose question matches a rule. Each is tried once per step."""
    for _ in range(10):
        todo = None
        for g in page.evaluate(PROMPT_JS):
            if not g["chosen"] and (g["n"], g["q"]) not in tried and ("prompt-id", g.get("id")) not in tried:
                by_list = bool(sources) and bool(SOURCE_QUESTION.search(g["q"])) \
                    and not answers.pause_kind(g["q"], rules)
                ans = sources if by_list else answer_for(g["q"], rules)
                if ans:
                    todo = (g, ans, pick_source if by_list else pick_prompt)
                    break
                if not by_list and answers.needs_person(g["q"], rules):
                    answers.hold(g["q"])
        if not todo:
            return
        tried.add((todo[0]["n"], todo[0]["q"]))
        g, ans, picker = todo
        if picker(page, g, ans) is True:
            note_prompt(page, g, ans, rules, picker is pick_source)


# the words that belong to this upload box: its own section, never one that holds other questions too
UPLOAD_WORDS_JS = r"""el => {
  let n = el.parentElement, words = '';
  for (let i = 0; i < 5 && n && n !== document.body; i++, n = n.parentElement) {
    if ([...n.querySelectorAll('input, select, textarea')].some(x => x !== el && x.type !== 'hidden' && x.type !== 'file')) break;
    words = n.innerText || words;
  }
  return words.slice(0, 600);
}"""


def upload_resume(page, resume, profile=None, guard=None):
    inp = page.locator(A("file-upload-input-ref"))
    if not inp.count():
        return
    profile = {**(profile or {}), "resume_path": resume}
    if field_blocked(inp.first, (guard if guard is not None else answers.settings(profile)), "Resume attachment"):
        return
    for path in file_limits.candidates("resume", profile):  # resume_path or one of resume_alt_paths
        name = Path(path).name
        if page.get_by_text(name).count():
            if ("resume-seen", page.url) not in RUN:
                RUN.add(("resume-seen", page.url))
                print(f"  resume already attached, not uploading again: {name}")
            return
    allowed, biggest = file_limits.limits(inp.first.evaluate(UPLOAD_WORDS_JS), inp.first.get_attribute("accept"))
    if allowed or biggest:
        picked, why = file_limits.pick("resume", profile, allowed, biggest)
        if why:
            if "resume-limit" not in RUN:  # once per application
                RUN.add("resume-limit")
                unsure(why)
                pause(page, f"{why}. Upload a file that fits in the browser (or add one under resume_alt_paths "
                            "in profile.yaml), DON'T click Next, the script will.")
            return
        resume = picked or resume
    print(f"  uploading resume: {Path(resume).name}")
    inp.first.set_input_files(resume)
    note("Resume", Path(resume).name, "file", "upload:resume")
    page.wait_for_timeout(5000)  # Workday parses the resume


# empty typed boxes and what each one asks (not prompt/search boxes: fill_prompts handles those)
TYPED_BOXES_JS = r"""() => [...document.querySelectorAll('input, textarea')]
  .filter(e => e.getClientRects().length && !e.value && !e.disabled && !e.readOnly
    && (e.tagName === 'TEXTAREA' || ['', 'text', 'email', 'tel', 'search', 'url'].includes(e.getAttribute('type') || ''))
    && !e.closest('[data-automation-id="multiSelectContainer"], [data-automation-id="multiselectInputContainer"]')
    && e.getAttribute('data-automation-id') !== 'searchBox')
  .map((e, i) => {
    e.setAttribute('data-aa-typed', i);
    const f = e.closest('[data-automation-id^="formField"]') || e.closest('fieldset');
    const own = (e.labels && e.labels[0] && e.labels[0].innerText) || e.getAttribute('aria-label') || e.placeholder || '';
    const group = f ? ((f.querySelector('legend, label') || {}).innerText || '') : '';
    return {n: i, q: [...new Set([group.trim(), own.trim()])].filter(Boolean).join(' ')};
  })"""


def fill_guarded_text(page, profile, rules):
    """Typed previously-applied / referral boxes: filled only from a text_answers rule about that
    subject, otherwise held for the person. Does nothing unless profile_answers_first is on."""
    if not answers.profile_first(rules):
        return
    typed = answers.build([], profile.get("text_answers", []))
    guard = answers.settings(profile)
    for found in page.evaluate(TYPED_BOXES_JS):
        question = found["q"]
        box = page.locator(f'[data-aa-typed="{found["n"]}"]')
        if field_blocked(box, guard):
            continue
        if not answers.guarded(question):
            continue
        rule = answers.find(question, typed)
        if rule is None or rule["source"] != "profile":
            answers.hold(question)
            continue
        try:
            box.fill(str(rule["answer"]), timeout=3000)
            box.press("Tab")
            note_rule(question, str(rule["answer"]), "text", typed, origin="text_answers")
        except Exception:
            answers.hold(question)


# empty typed boxes for the optional profile fields, each with its own label. A formField / fieldset
# heading only counts when it holds this one box, so a shared heading can't fill all its boxes.
EXTRA_BOXES_JS = r"""() => {
  const typed = e => (e.tagName === 'TEXTAREA' || ['', 'text'].includes(e.getAttribute('type') || ''))
    && e.getClientRects().length && e.getAttribute('role') !== 'spinbutton' && e.getAttribute('role') !== 'combobox'
    && e.getAttribute('aria-haspopup') === null && e.getAttribute('data-automation-id') !== 'searchBox'
    && !/dateSection/.test(e.getAttribute('data-automation-id') || '')
    && !e.closest('[data-automation-id="multiSelectContainer"], [data-automation-id="multiselectInputContainer"]');
  const text = ids => (ids || '').split(/\s+/).map(id => (document.getElementById(id) || {}).innerText || '').join(' ').trim();
  document.querySelectorAll('[data-aa-extra]').forEach(e => e.removeAttribute('data-aa-extra'));
  return [...document.querySelectorAll('input, textarea')].filter(e => typed(e) && !e.value && !e.disabled && !e.readOnly)
    .map((e, i) => {
      e.setAttribute('data-aa-extra', i);
      let q = ((e.labels && e.labels[0] && e.labels[0].innerText) || text(e.getAttribute('aria-labelledby'))
               || e.getAttribute('aria-label') || '').trim();
      const f = e.closest('[data-automation-id^="formField"]') || e.closest('fieldset');
      if (!q && f && [...f.querySelectorAll('input, textarea')].filter(typed).length === 1)
        q = ((f.querySelector('legend, label') || {}).innerText || '').trim();
      return {n: i, q: q || e.placeholder || '', key: e.id || e.name || q};
    });
}"""


def fill_extra_text(page, profile, tried):
    """Optional profile fields (profile_fields.py) in text boxes nothing above fills. Blank = left alone.
    Middle name is not here: fill_names handles it. Each box is filled once per step."""
    if not any(profile_fields.value(profile, k) for k in profile_fields.KEYS if k != "middle_name"):
        return
    for found in page.evaluate(EXTRA_BOXES_JS):
        value, key = profile_fields.text_field(" ".join(found["q"].split()), profile)
        mark = ("extra", key, found["key"])
        box = page.locator(f'[data-aa-extra="{found["n"]}"]')
        if field_blocked(box, answers.settings(profile)):
            continue
        if not value or key == "middle_name" or mark in tried or answers.guarded(found["q"]):
            continue
        question = " ".join(found["q"].split())
        kind = answers.pause_kind(question, answers.settings(profile))
        if kind:  # like generic.pause_gate: only the person's own rule about the subject may answer
            value = answers.own_answer(question, list(profile.get("text_answers") or [])
                                       + list(profile.get("answers") or []), kind)
            if value is None or placeholders.has(value):  # Workday doesn't fill {firm} and the like yet
                answers.hold(question, kind)
                continue
        tried.add(mark)
        try:
            box.fill(value, timeout=3000)
            box.press("Tab", timeout=3000)  # Workday saves a text box when you leave it
            print("  filled:", key)
            note(plain_question(found["q"]) or key, value, "text", f"profile:{key}")
        except Exception as e:
            print(f"  couldn't fill {key}:", str(e).splitlines()[0][:100])


# ---------- date questions (graduation, start date) ----------

DAY_INPUT = '[data-automation-id="dateSectionDay-input"], input[aria-label="Day"], input[placeholder="DD"]'
# the innermost visible form fields built from Workday's date boxes, each with its question
DATE_QUESTIONS_JS = r"""() => {
  document.querySelectorAll('[data-aa-date-q]').forEach(f => f.removeAttribute('data-aa-date-q'));
  return [...document.querySelectorAll('[data-automation-id^="formField"]')]
    .filter(f => f.getClientRects().length && !f.querySelector('[data-automation-id^="formField"]')
              && f.querySelector('[data-automation-id^="dateSection"]'))
    .map((f, i) => {
      f.setAttribute('data-aa-date-q', i);
      return {n: i, q: ((f.querySelector('legend, label') || {}).innerText || '').trim()};
    });
}"""
FULL_DATE = re.compile(r"\d{1,2}[/.-]\d{1,2}[/.-]\d{4}|\d{4}-\d{1,2}-\d{1,2}|[A-Za-z]+\.?\s+\d{1,2},?\s+\d{4}")


def stated_date(question, profile):
    """(date, whether the profile states the day) for a date question we can answer, else (None, False).
    dates.py decides which questions count. Nothing here is made up: no May for a blank grad_month, and
    no 1st of the month for a date written without a day."""
    d = dates.wanted(question, profile)
    if d is None:
        return None, False
    if dates.GRAD_Q.search(question):
        if str(profile.get("grad_month") or "").strip().lower() not in dates.MONTHS:
            return None, False
        return d, False
    raw = profile.get("available_from")
    return d, not isinstance(raw, str) or bool(FULL_DATE.search(raw))


def fill_date_questions(page, profile, tried):
    """Empty Month / Day / Year questions. A box that already holds something is left as it is."""
    for found in page.evaluate(DATE_QUESTIONS_JS):
        question = " ".join(found["q"].split())
        d, has_day = stated_date(question, profile)
        mark = ("date question", question, page.url, signature(page))
        if d is None or mark in tried:
            continue
        kind = answers.pause_kind(question, answers.settings(profile))
        if kind:
            answers.hold(question, kind)
            continue
        tried.add(mark)
        field = page.locator(f'[data-aa-date-q="{found["n"]}"]')
        try:
            parts = [(field.locator(css), text) for css, text in
                     ((MONTH_INPUT, f"{d.month:02d}"), (DAY_INPUT, f"{d.day:02d}"), (YEAR_INPUT, str(d.year)))]
            parts = [(loc, text) for loc, text in parts if loc.count()]
            if not parts or any(loc.first.evaluate(SEGMENT_VALUE) for loc, _ in parts):
                continue
            if field.locator(DAY_INPUT).count() and not has_day:
                unsure(f"left this date for you, your profile doesn't give the day: {question[:80]!r}")
                continue
            for loc, text in parts:
                type_into(loc.first, text)
            parts[-1][0].first.press("Tab", timeout=3000)
            page.wait_for_timeout(500)
            if all(box_shows(loc.first, text) for loc, text in parts):
                print("  filled date:", question[:80])
                note(plain_question(question), "/".join(text for _, text in parts), "date",
                     "date:graduation" if dates.GRAD_Q.search(question) else "date:available_from")
            else:
                unsure(f"couldn't set this date: {question[:80]!r}")
        except Exception as e:
            unsure(f"couldn't set this date: {question[:80]!r}")
            print("   ", str(e).splitlines()[0][:100])


def fill_page(page, profile, rules, tried, guard=None):
    guard = (guard if guard is not None else answers.settings(profile))
    try:
        filled.begin_pass(profile)
    except Exception:
        pass
    upload_resume(page, profile["resume_path"], profile, guard)
    fill_names(page, profile, tried, guard)
    fill_text(page, profile, guard)
    fill_experience(page, profile, tried, guard)
    fill_date_questions(page, profile, tried)
    fill_dropdowns(page, rules, tried, profile.get("relocate", ""))
    fill_radios(page, rules, profile.get("relocate", ""), record=True)
    fill_prompts(page, rules, tried, profile.get("how_did_you_hear"))
    fill_guarded_text(page, profile, rules)
    fill_extra_text(page, profile, tried)
    if profile.get("accept_terms"):
        for cb in page.locator(A("agreementCheckbox")).all():
            if cb.is_visible() and not cb.is_checked():
                if field_blocked(cb, guard, "Terms and conditions"):
                    continue
                cb.check(force=True)
                note("Terms checkbox", "checked", "checkbox", "profile:accept_terms")
    for question in answers.ask_held(page, pause, lambda: (page.url, signature(page))):
        unsure(f"you were asked to answer {question[:90]!r}: check it")
    save_sheet(page)


ERROR_TEXT = re.compile(r"^\s*errors? found\b", re.I)


def has_errors(page):
    for loc in (page.locator(f'{A("errorMessage")}, {A("errorBanner")}, [aria-invalid="true"]'),
                page.get_by_text(ERROR_TEXT)):
        if loc.locator("visible=true").count():
            return True
    return False


SIGNATURE_JS = r"""() => {
  for (const selector of ['[data-automation-id="progressBarActiveStep"]', 'main h1, [role=main] h1', 'h1', 'h2']) {
    const labels = [...document.querySelectorAll(selector)]
      .filter(e => e.getClientRects().length)
      .map(e => e.innerText.trim()).filter(t => t && !/error/i.test(t));
    if (labels.length) return labels[0];
  }
  return null;
}"""


def signature(page):
    try:
        return page.evaluate(SIGNATURE_JS)
    except Exception:  # page is in the middle of loading
        return None


def after_click(page, before, wait_s=15):
    """After Next: 'errors', 'moved' (a different step, and it stayed that way) or 'same'."""
    page.wait_for_timeout(2500)
    end, last = time.time() + wait_s, None
    while True:
        if has_errors(page):
            return "errors"
        now = signature(page)
        if before and now and now != before and now == last:
            return "moved"
        last = now
        if time.time() > end:
            return "same"
        page.wait_for_timeout(1000)


# ---------- main flow ----------

def apply_workday(page, url, profile, auto_submit=False):
    NOTES.clear()
    DUMPS.clear()
    WARNINGS.clear()
    DELETED.clear()
    UNSURE.clear()
    RUN.clear()
    answers.reset()
    home = f"{profile.get('city', '')}, {profile.get('state', '')}"
    JOB.update(location="", home_near=place_kind(home) == "near", sheet=True, profile=profile)
    try:
        filled.start(url)  # forget the last job's list, on screen too
        filled.save(paths.ACTIVE.dir)
    except Exception:
        pass
    try:
        return run_steps(page, url, profile, auto_submit)
    except Exception as e:
        dump_page(page, f"error: {e}")
        raise
    finally:
        save_sheet(page)  # the end of the job, however it ended
        JOB["location"] = None  # other sites use these helpers too
        JOB.update(sheet=False, learn=False, profile=None)


def run_steps(page, url, profile, auto_submit):
    try:
        return application_steps(page, url, profile, auto_submit)
    except TooManyAttempts:
        print("  site says too many attempts, skipping for now")
        dump_page(page, "too many attempts")
        return "retry_later"
    except JobUnavailable as e:
        print(f"  the page says: {e.words!r}")
        dump_page(page, f"skipped: {e.words}")  # kept so a wrong skip can be checked
        return e.status


# ---------- the web app's progress strip (progress.py; silent on the command line) ----------

# Only the step that is current: the whole progress bar starts with step 1, whichever step is open.
ACTIVE_STEP_JS = r"""() => {
  const out = [];
  for (const e of document.querySelectorAll('[data-automation-id="progressBarActiveStep"], [role="progressbar"]')) {
    if (!e.getClientRects().length) continue;
    for (const t of [e.getAttribute('aria-valuetext'), e.getAttribute('aria-label'), e.innerText])
      if (t && t.trim() && t.trim().length < 200) out.push(t.trim());
  }
  return out;
}"""


def report_filling(page, seen):
    """"filling" with Workday's own "step N of M" when it shows one, else how many different steps there
    have been (seen: their headings). Never raises and never stops a run."""
    try:
        heading = page.evaluate(SIGNATURE_JS)
        if heading:
            seen.add(str(heading))
    except Exception:
        pass
    number, total = None, None
    try:
        number, total = progress.step_of(page.evaluate(ACTIVE_STEP_JS))
    except Exception:
        pass
    progress.emit("filling", number or max(len(seen), 1), total)


def application_rules(profile):
    """Build the Workday application rules with the never-answer guard outermost."""
    return answers.guard(profile_fields.add_rules(rules_for(profile), profile), profile)


def application_steps(page, url, profile, auto_submit):
    rules = application_rules(profile)
    start_application(page, url)
    progress.emit("signing_in")
    authenticate(page, profile, tenant_of(url), url)
    JOB["learn"] = bool(JOB.get("sheet"))  # signed in: from here on, hand-picked answers may be suggested
    tried, stalled_clicks = set(), 0
    steps_seen = set()
    guard = answers.settings(profile)
    for _ in range(15):
        page.wait_for_timeout(2000)
        live_thumb.snap(page, paths.ACTIVE.dir)  # throttled; refuses while a password box shows; never raises
        check_too_many(page)
        if is_code_page(page):
            handle_code_page(page, profile)
            continue
        report_filling(page, steps_seen)
        fill_page(page, profile, rules, tried, guard)
        nxt = find_next(page)
        if not nxt:
            check_unavailable(page)
            pause(page, "Can't find the Next button. Get the form to the next step yourself.")
            continue
        if is_submit(page, nxt):
            if not auto_submit:
                check_review(page, profile)
                progress.emit("review")
                review_pause(page, "Review page. Check everything, then click Submit in the browser yourself."
                             + review_summary(), profile)
                return "submitted?" if not find_next(page) else "reviewed"
            press_loc(nxt)
            page.wait_for_timeout(5000)
            ok = page.get_by_text(re.compile(r"submitted|thank you", re.I)).count()
            return "submitted" if ok else "check"
        keep_languages(page, profile, tried, guard)
        blanks, step = blank_boxes(page), signature(page)
        before = signature(page)
        print("  clicking Next")
        press_loc(nxt.element_handle(timeout=3000), use_click_filter=False)
        result = after_click(page, before)
        if result == "moved":
            for item in blanks:
                unsure(f"{step or 'a step'}: left blank: {item}")
            tried.clear()
            stalled_clicks = 0
            continue
        stalled_clicks += 1
        if result == "errors":
            stalled_clicks = 0
            pause(page, "The page shows errors. Fill in the fields it lists, DON'T click Next, the script will.")
        elif stalled_clicks == 2:
            stalled_clicks = 0
            pause(page, "Clicked Next twice and the step didn't change. Check for a missed field, "
                        "DON'T click Next, the script will.")
    dump_page(page, "stuck: used all 15 steps")
    print(review_summary())
    return "stuck"
