"""Drives a Workday application: account, resume, standard questions, review."""
import json
import os
import re
import time
from pathlib import Path
from urllib.parse import urlparse

from playwright.sync_api import TimeoutError as PWTimeout

import paths

ACCOUNTS = paths.ACTIVE.accounts  # one file per person: Workday tenants they already have an account on


def A(aid):
    return f'[data-automation-id="{aid}"]'


def ask_human(msg):
    input(f"\n>>> {msg}\n    Press Enter here when done... ")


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
    if "myworkdaysite.com" in u.netloc:
        parts = [p for p in u.path.split("/") if p]
        return parts[1] if len(parts) > 1 else u.netloc
    return u.netloc.split(".")[0]


def load_accounts():
    return json.loads(ACCOUNTS.read_text()) if ACCOUNTS.exists() else {}


def save_accounts(a):
    ACCOUNTS.write_text(json.dumps(a, indent=2))


DUMP_JS = r"""() => {
  const shown = e => e.getClientRects().length > 0;
  const aidOf = e => e.getAttribute('data-automation-id') || '';
  const label = e => { const f = e.closest('[data-automation-id^="formField"]') || e.closest('fieldset');
                       return ((f && f.innerText) || e.getAttribute('aria-label') || '').trim().slice(0, 120); };
  const secret = e => e.type === 'password' || /password/i.test(aidOf(e) + ' ' + e.id + ' ' + (e.name || ''));
  // real markup, without scripts/styles/icons and without anything typed into password boxes
  const html = (e, max) => {
    const c = e.cloneNode(true);
    c.querySelectorAll('script,style,svg,noscript').forEach(x => x.remove());
    [c, ...c.querySelectorAll('input')].forEach(x => { if (x.tagName === 'INPUT' && secret(x)) x.removeAttribute('value'); });
    return c.outerHTML.slice(0, max);
  };
  const buttons = [...document.querySelectorAll('button,a,[role=button],input[type=submit],input[type=button]')]
    .filter(shown).map(e => ({text: (e.innerText || e.value || e.getAttribute('aria-label') || '').trim().slice(0, 40), aid: aidOf(e)}))
    .filter(b => b.text || b.aid);
  const fields = [...document.querySelectorAll('input,select,textarea,button[aria-haspopup],[role=combobox],[role=listbox]')]
    .filter(e => e.type !== 'hidden' && (shown(e) || e.type === 'file'))
    .map(e => ({tag: e.tagName, type: e.type || e.getAttribute('role'), id: e.id, name: e.getAttribute('name') || '',
                aid: aidOf(e), label: label(e), value: secret(e) ? '(hidden)' : (e.value || '').slice(0, 60),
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
    """Writes what the script sees on the Workday page to debug_fields.json, for troubleshooting."""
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
        Path("debug_fields.json").write_text(text)
        DUMPS.append(json.loads(json.dumps(entry)))
    except Exception as e:
        print("  couldn't write debug_fields.json:", str(e)[:100])


def pause(page, msg):
    dump_page(page, msg)
    ask_human(msg)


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


def on_application(page, timeout):
    end = time.time() + timeout / 1000
    while time.time() < end:
        if not page.locator(AUTH_FORM).locator("visible=true").count() and (
                find_next(page) or page.locator(A("file-upload-input-ref")).count()):
            return True
        page.wait_for_timeout(500)
    return False


# ---------- start + sign in ----------

def start_application(page, url):
    page.goto(url, wait_until="domcontentloaded")
    already = f'{A("autofillWithResume")}, {A("applyManually")}, {A("createAccountLink")}, {A("signInLink")}, {A("email")}'
    if visible(page, A("adventureButton"), 15000):
        page.click(A("adventureButton"))
    elif not visible(page, already, 3000):
        pause(page, "Couldn't find the Apply button. Click Apply yourself.")
    for aid in ("autofillWithResume", "applyManually"):
        if visible(page, A(aid), 5000):
            page.click(A(aid))
            break


CREATE_TEXT = re.compile(r"^\s*create account\s*$", re.I)
CREATE_FORM = f'{A("verifyPassword")}, {A("createAccountSubmitButton")}'
SIGNIN_FAIL = re.compile(r"wrong email|incorrect|invalid (email|password|credentials|user)|"
                         r"(does not|doesn't) exist|not recognized|no account", re.I)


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
    if page.get_by_text(re.compile(r"already (exists|in use|registered)", re.I)).count():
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
    if page.get_by_text(SIGNIN_FAIL).count() or (has_errors(page) and visible(page, A("signInSubmitButton"), 500)):
        print("  sign-in failed")
        return False
    return True


def authenticate(page, profile, tenant):
    email = profile["email"]
    pw = os.environ.get("WORKDAY_PASSWORD")
    if not pw:
        raise SystemExit("Set WORKDAY_PASSWORD first (see README).")
    accounts = load_accounts()
    if on_application(page, 4000):  # still signed in from last time
        accounts[tenant] = email
        save_accounts(accounts)
        return
    result = create_account(page, email, pw) if tenant not in accounts else None
    if result != "created":
        if not sign_in(page, email, pw) and result is None:
            # no account yet, or accounts.json was wrong: try creating one from the sign-in page
            result = create_account(page, email, pw)
            if result == "exists":
                sign_in(page, email, pw)
    if result == "created":  # the account exists now, even if email verification is still pending
        accounts[tenant] = email
        save_accounts(accounts)
    if not on_application(page, 15000):
        pause(page, "Finish sign-in in the browser (CAPTCHA, email verification, etc.) until the application form shows.")
        if not on_application(page, 3000):
            print("  still not on the application form, so not saving this account")
            return
    accounts[tenant] = email
    save_accounts(accounts)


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
    out.push({q: legend, ids: radios.map(x => x.id),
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
    return [r for r in extra if r["answer"]] + profile.get("answers", [])


def answer_for(question, rules):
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


def fill_text(page, profile):
    for aid, label, key, name in TEXT_BOXES:
        val = profile.get(key)
        if not val:
            continue
        try:
            box = find_box(page, aid, label)
            if box and not box.input_value() and box.is_editable():
                box.fill(str(val))
                box.press("Tab")  # Workday saves a text box when you leave it
                print("  filled:", name)
        except Exception as e:
            print(f"  couldn't fill {name}:", str(e).splitlines()[0][:100])


# ---------- warnings ----------

WARNINGS = []  # things to check by hand; printed when found and repeated at the review page
DELETED = []   # work entries removed, also listed at the review page


def warn(msg):
    if msg not in WARNINGS:
        WARNINGS.append(msg)
        print("  WARNING:", msg)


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


def fill_names(page, profile, tried):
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
                    warn(f"Middle Name says {have!r} but profile.yaml has none. Left it alone.")
                    continue
            box.fill(want)
            box.press("Tab")
            failed = box.input_value().strip() != want
            if not failed:
                print(f"  set: {name} = {want!r}" + (f" (was {have!r})" if have else ""))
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


def set_date(page, field, month, year):
    """Sets one date field. Returns 'same' (already right), 'failed', or what it typed. month=None leaves it."""
    months, years = field.locator(MONTH_INPUT), field.locator(YEAR_INPUT)
    if years.count():
        boxes = [(years.first, str(year))]
        if months.count():
            if month:
                boxes.insert(0, (months.first, f"{month:02d}"))
            elif not months.first.evaluate(SEGMENT_VALUE):
                return "failed"  # a month is required and the profile only has the year
    else:  # one ordinary box: MM/YYYY or YYYY
        box = field.locator('input:not([type=checkbox]):not([type=hidden])').first
        if not box.count():
            return "failed"
        hint = (box.get_attribute("placeholder") or "") + " " + box.input_value()
        if "MM" in hint.upper() or "/" in hint:
            if not month:
                return "failed"
            boxes = [(box, f"{month:02d}/{year}")]
        else:
            boxes = [(box, str(year))]

    def right(box, text):
        have = box.evaluate(SEGMENT_VALUE)
        if "/" in text:
            return month_year(have) == month_year(text)
        return have.isdigit() and int(have) == int(text)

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


def fix_entry(page, entry, label, dates, current, tried, problems):
    """dates: {'from': (month, year), 'to': (month, year)}. current: True/False, or None to leave the box alone."""
    def failed(what):
        tried.add(("entry", label, what))
        problems.append(f"{label}: {what}")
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
                failed(f"couldn't set the {what}")
                continue
            result = (set_current(page, field(kind), current) if kind == "current"
                      else set_date(page, field(kind), *value))
        except Exception as e:
            print("  ", str(e).splitlines()[0][:100])
            result = "failed"
        if result == "failed":
            failed(f"couldn't set the {what}")
        elif result != "same":
            shown = ("ticked" if current else "unticked") if kind == "current" else result
            print(f"  fixed: {label}: {what} = {shown}")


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


def delete_entry(page, entry):
    """Clicks that entry's own Delete button. True once exactly that entry is gone."""
    before = [e["key"] for e in page.evaluate(ENTRIES_JS)["work"]]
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


def remove_unlisted(page, jobs, tried, problems):
    """Deletes work entries that match no job in the profile. Returns the entries now on the page."""
    for _ in range(20):
        entries = page.evaluate(ENTRIES_JS)["work"]
        matches = match_jobs(entries, jobs)
        if not any(matches):  # more likely we're reading the page wrong than that every entry is junk
            if ("delete", "all") not in tried:
                tried.add(("delete", "all"))
                problems.append("none of the work entries match profile.yaml, so nothing was deleted")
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
            doomed = entry
            break
        if not doomed:
            return entries
        try:
            gone = delete_entry(page, doomed)
        except Exception as e:
            print("  ", str(e).splitlines()[0][:100])
            gone = False
        if gone:
            print(f"  deleted: work entry {entry_name(doomed)!r} (not in profile.yaml)")
            DELETED.append(entry_name(doomed))
        else:
            tried.add(("delete", doomed["key"]))
            problems.append(f"couldn't delete work entry {entry_name(doomed)!r}")
            NOTES.append({"experience": f"couldn't delete {entry_name(doomed)}", "entry_markup": doomed["markup"]})
    return page.evaluate(ENTRIES_JS)["work"]


def fill_work(page, entries, jobs, tried, problems):
    matches = match_jobs(entries, jobs)
    for entry, found in zip(entries, matches):
        seen = entry_name(entry)
        if len(found) != 1:
            warn(f"work entry {seen!r} doesn't match one job in profile.yaml. Left it as is, check it.")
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
                warn(f"profile.yaml has no valid '{kind}' (MM/YYYY) for {label}.")
        fix_entry(page, entry, label, dates, current, tried, problems)
    for j, job in enumerate(jobs):
        if not any(j in m for m in matches):
            warn(f"'{job['title']}' ({job.get('company', '')}) from profile.yaml isn't on the page. Add it if you want it.")


def fill_education(page, entries, profile, tried, problems):
    school = profile.get("school", "")
    mine = [e for e in entries if same_school(e["school"], school)]
    if not mine and len(entries) == 1 and not entries[0]["school"]:
        mine = entries
    for entry in entries:
        if entry not in mine:
            warn(f"education entry {entry['school'] or '(no school)'!r} isn't {school!r}. Left it as is, check it.")
    if len(mine) > 1:
        warn(f"more than one {school!r} education entry. Left them as they are, check their dates.")
        return
    if not mine:
        return
    if profile.get("degree_full"):
        fix_degree(page, mine[0], profile["degree_full"], tried, problems)
    if not mine[0]["dates"] and not {"from", "to"} & set(mine[0]["parts"]):
        return  # this firm doesn't ask for education dates
    dates = {}
    if profile.get("school_start"):
        dates["from"] = (None, int(profile["school_start"]))
    if profile.get("grad_year"):
        month = str(profile.get("grad_month", "")).strip().lower()
        dates["to"] = (MONTHS.index(month) + 1 if month in MONTHS else None, int(profile["grad_year"]))
    fix_entry(page, mine[0], f"Education ({school})", dates, None, tried, problems)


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


def set_by_rule(page, button_id, label, choose, tried, problems):
    key = ("dropdown", button_id)
    if key in tried:  # looked at once on this step: leave any fix made by hand
        return
    tried.add(key)
    button = page.locator(f'[id="{button_id}"]')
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
    elif result != "same":
        problems.append(f"couldn't choose {label}")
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


def fix_degree(page, entry, want, tried, problems):
    around = ('xpath=ancestor::*[@role="group" and contains(@aria-labelledby, "-panel")][1]' if entry["panel"] else
              'xpath=ancestor::*[.//button[@name="degree"] or .//*[@data-automation-id="formField-degree"]][1]')
    button = page.locator(f'[data-aa-part="{entry["id"]}-school"]').locator(around).locator(
        'button[name="degree"], [data-automation-id="formField-degree"] button[aria-haspopup="listbox"]')
    if button.count() != 1:
        return  # no degree dropdown (or can't tell which is this entry's)
    have = button.inner_text().strip()
    if best_degree([have], want) and norm_text(have) == norm_text(want):
        return
    set_by_rule(page, button.get_attribute("id"), "Degree", lambda opts: best_degree(opts, want), tried, problems)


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


def add_language(page, name, tried, problems):
    """Uses an empty language entry, or clicks Add, then picks the language. Returns its entry or None."""
    panels = page.evaluate(LANGUAGES_JS)
    empty = [p for p in panels if not p["language"]]
    if not empty:
        add = page.locator(LANGUAGE_SECTION).get_by_role("button", name=re.compile(r"^\s*add( another)?\s*$", re.I))
        add.click(timeout=3000)
        for _ in range(10):
            page.wait_for_timeout(500)
            empty = [p for p in page.evaluate(LANGUAGES_JS) if p["id"] not in {q["id"] for q in panels}]
            if empty:
                break
    if not empty:
        return None
    button = page.locator(f'[id="{empty[0]["id"]}"]')

    def choose(options):
        k = best_option(options, name)
        return None if k is None else options[k]

    result, options, _ = dropdown_set(page, button, choose)
    if result not in ("changed", "same"):
        NOTES.append({"experience": f"couldn't add {name}", "result": result, "options_seen": options[:300]})
        return None
    print(f"  added language: {name}")
    return next((p for p in page.evaluate(LANGUAGES_JS) if p["id"] == empty[0]["id"]), None)


def fill_languages(page, languages, tried, problems):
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
                entry = add_language(page, name, tried, problems)
            except Exception as e:
                print("  ", str(e).splitlines()[0][:100])
            if not entry:
                problems.append(f"couldn't add the language {name}")
                continue

        if level == "highest" and entry["fluent"] and ("fluent", entry["id"]) not in tried:
            tried.add(("fluent", entry["id"]))
            box = page.locator(f'[id="{entry["fluent"]}"]')
            try:
                result = set_current(page, box.locator(
                    'xpath=ancestor::*[starts-with(@data-automation-id, "formField")][1]'), True)
            except Exception as e:
                print("  ", str(e).splitlines()[0][:100])
                result = "failed"
            if result == "changed":
                print(f"  ticked: I am fluent in this language ({name})")
            elif result == "failed":
                problems.append(f"couldn't tick 'I am fluent' for {name}")
                NOTES.append({"experience": f"fluent box {name}", "entry_markup": entry["markup"]})
            entry = next((p for p in page.evaluate(LANGUAGES_JS) if p["id"] == entry["id"]), entry)

        def choose(options, level=level):
            if level == "highest":
                return highest_level(options)
            k = best_option(options, level)
            return None if k is None else options[k]

        for drop in entry["levels"]:
            set_by_rule(page, drop["id"], f"{name} {drop['label']}", choose, tried, problems)


def fill_experience(page, profile, tried):
    jobs = [j for j in profile.get("experience") or [] if j.get("title")]
    wants_school = bool(profile.get("school_start"))
    languages = profile.get("languages") or []
    if not jobs and not wants_school and not languages and not profile.get("degree_full"):
        return
    found, problems = page.evaluate(ENTRIES_JS), []

    def heading(pattern):
        loc = page.locator("h1, h2, h3, h4, h5, legend").filter(has_text=re.compile(pattern, re.I))
        return bool(loc.locator("visible=true").count())

    on_step = heading(r"^\s*my experience\s*$")
    if jobs and found["work"]:
        if profile.get("remove_unlisted_experience") is True:
            remove_unlisted(page, jobs, tried, problems)
        found = page.evaluate(ENTRIES_JS)
        fill_work(page, found["work"], jobs, tried, problems)
        found = page.evaluate(ENTRIES_JS)
    if found["education"] and (wants_school or profile.get("grad_year") or profile.get("degree_full")):
        fill_education(page, found["education"], profile, tried, problems)
    # on My Experience but nothing readable: say so (and dump the page) instead of clicking past it
    for wanted, kind, pattern in ((jobs, "work", r"^\s*work experience"), (wants_school, "education", r"^\s*education")):
        if on_step and wanted and not found[kind] and heading(pattern) and ("empty", kind) not in tried:
            tried.add(("empty", kind))
            problems.append(f"couldn't read any {kind} entries, so none of their dates were checked")
    fill_languages(page, languages, tried, problems)
    if problems:
        pause(page, "Check My Experience: " + "; ".join(problems) + ". Fix it, DON'T click Next, the script will.")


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


def fill_dropdowns(page, rules):
    btns = page.locator('button[aria-haspopup="listbox"]')
    for i in range(btns.count()):
        b = btns.nth(i)
        try:
            if not b.is_visible():
                continue
            current = b.inner_text().strip().lower()
            if current and current != "select one":
                continue
            question = b.evaluate(QUESTION_JS)
            ans = answer_for(question, rules)
            if not ans:
                continue
            mark_old_options(page)
            b.click()
            opts, k = wait_for_option(page, b, ans)
            if k is not None:
                opts[k][0].click(timeout=3000)
                continue
        except Exception:
            page.keyboard.press("Escape")
            continue
        page.keyboard.press("Escape")
        pause(page, f"Choose the answer for {question.strip()!r}. Expected {ans!r}.")


def fill_radios(page, rules):
    for g in page.evaluate(RADIO_JS):
        ans = answer_for(g["q"], rules)
        if not ans:
            # vague question ("Please check one of the boxes below"): read the field's id and the options instead
            ans = answer_for(" ".join([g["ids"][0] if g["ids"] else ""] + g["labels"]), rules)
        if not ans:
            continue
        k = best_option(g["labels"], ans)
        if k is None:
            pause(page, f"Choose the answer for {g['q'].strip()!r}. Expected {ans!r}.")
            continue
        rid, label = g["ids"][k], g["labels"][k]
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
                    break
            except Exception:
                pass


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
    out.push({n, q, chosen});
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
                return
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
    pause(page, f"Choose the answer for {name!r}. Expected {ans!r}.")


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
                    return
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
        pause(page, f"Choose the answer for {name!r}. DON'T click Next, the script will.")


def fill_prompts(page, rules, tried, sources=None):
    """Fills only EMPTY prompt boxes whose question matches a rule. Each is tried once per step."""
    for _ in range(10):
        todo = None
        for g in page.evaluate(PROMPT_JS):
            if not g["chosen"] and (g["n"], g["q"]) not in tried:
                by_list = bool(sources) and bool(SOURCE_QUESTION.search(g["q"]))
                ans = sources if by_list else answer_for(g["q"], rules)
                if ans:
                    todo = (g, ans, pick_source if by_list else pick_prompt)
                    break
        if not todo:
            return
        tried.add((todo[0]["n"], todo[0]["q"]))
        g, ans, picker = todo
        picker(page, g, ans)


def upload_resume(page, resume):
    inp = page.locator(A("file-upload-input-ref"))
    if inp.count() and not page.get_by_text(Path(resume).name).count():
        inp.first.set_input_files(resume)
        page.wait_for_timeout(5000)  # Workday parses the resume


def fill_page(page, profile, rules, tried):
    upload_resume(page, profile["resume_path"])
    fill_names(page, profile, tried)
    fill_text(page, profile)
    fill_experience(page, profile, tried)
    fill_dropdowns(page, rules)
    fill_radios(page, rules)
    fill_prompts(page, rules, tried, profile.get("how_did_you_hear"))
    if profile.get("accept_terms"):
        for cb in page.locator(A("agreementCheckbox")).all():
            if cb.is_visible() and not cb.is_checked():
                cb.check(force=True)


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
    try:
        return run_steps(page, url, profile, auto_submit)
    except Exception as e:
        dump_page(page, f"error: {e}")
        raise


def run_steps(page, url, profile, auto_submit):
    rules = rules_for(profile)
    start_application(page, url)
    authenticate(page, profile, tenant_of(url))
    tried, stalled_clicks = set(), 0
    for _ in range(15):
        page.wait_for_timeout(2000)
        fill_page(page, profile, rules, tried)
        nxt = find_next(page)
        if not nxt:
            pause(page, "Can't find the Next button. Get the form to the next step yourself.")
            continue
        if is_submit(page, nxt):
            if not auto_submit:
                pause(page, "Review page. Check everything, then click Submit in the browser yourself."
                      + "".join(f"\n    DELETED work entry: {d}" for d in DELETED)
                      + "".join(f"\n    WARNING: {w}" for w in WARNINGS))
                return "submitted?" if not find_next(page) else "reviewed"
            press_loc(nxt)
            page.wait_for_timeout(5000)
            ok = page.get_by_text(re.compile(r"submitted|thank you", re.I)).count()
            return "submitted" if ok else "check"
        before = signature(page)
        print("  clicking Next")
        press_loc(nxt.element_handle(timeout=3000), use_click_filter=False)
        result = after_click(page, before)
        if result == "moved":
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
    return "stuck"
