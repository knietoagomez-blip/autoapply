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
    try:
        page.locator(sel).first.wait_for(state="visible", timeout=timeout)
        return True
    except PWTimeout:
        return False


def press(page, aid):
    """Workday often covers buttons with an invisible 'click_filter' div."""
    btn = page.locator(A(aid)).first
    try:
        btn.click(timeout=3000)
        return
    except Exception:
        pass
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


def on_application(page, timeout):
    end = time.time() + timeout / 1000
    while time.time() < end:
        if page.locator(A("bottom-navigation-next-button")).count() or page.locator(A("file-upload-input-ref")).count():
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
        ask_human("Couldn't find the Apply button. Click Apply yourself.")
    for aid in ("autofillWithResume", "applyManually"):
        if visible(page, A(aid), 5000):
            page.click(A(aid))
            break


def sign_in(page, email, pw):
    if not visible(page, A("signInSubmitButton"), 1000) and visible(page, A("signInLink"), 3000):
        page.click(A("signInLink"))
    if visible(page, A("email"), 5000):
        page.fill(A("email"), email)
        page.fill(A("password"), pw)
        press(page, "signInSubmitButton")
        page.wait_for_timeout(4000)


def authenticate(page, profile, tenant):
    email = profile["email"]
    pw = os.environ.get("WORKDAY_PASSWORD")
    if not pw:
        raise SystemExit("Set WORKDAY_PASSWORD first (see README).")
    if on_application(page, 4000):  # still signed in from last time
        return
    accounts = load_accounts()
    if tenant not in accounts and visible(page, A("createAccountLink"), 8000):
        print("  creating Workday account")
        page.click(A("createAccountLink"))
        page.fill(A("email"), email)
        page.fill(A("password"), pw)
        page.fill(A("verifyPassword"), pw)
        cb = page.locator(A("createAccountCheckbox"))
        if cb.count() and not cb.first.is_checked():
            cb.first.check(force=True)
        press(page, "createAccountSubmitButton")
        page.wait_for_timeout(4000)
        if page.get_by_text(re.compile(r"already (exists|in use|registered)", re.I)).count():
            sign_in(page, email, pw)
    else:
        sign_in(page, email, pw)
    accounts[tenant] = email
    save_accounts(accounts)
    if not on_application(page, 15000):
        ask_human("Finish sign-in in the browser (CAPTCHA, email verification, etc.) until the application form shows.")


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


def fill_text(page, profile):
    fields = {
        "legalNameSection_firstName": profile.get("first_name"),
        "legalNameSection_lastName": profile.get("last_name"),
        "addressSection_addressLine1": profile.get("address1"),
        "addressSection_city": profile.get("city"),
        "addressSection_postalCode": profile.get("postal_code"),
        "phone-number": profile.get("phone"),
    }
    for aid, val in fields.items():
        loc = page.locator(A(aid))
        if val and loc.count() and loc.first.is_visible() and not loc.first.input_value():
            loc.first.fill(str(val))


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
            ans = answer_for(b.evaluate(QUESTION_JS), rules)
            if not ans:
                continue
            b.click()
            opt = page.locator('[role="option"]').filter(has_text=re.compile(re.escape(ans), re.I)).first
            opt.click(timeout=3000)
        except Exception:
            page.keyboard.press("Escape")


def fill_radios(page, rules):
    for g in page.evaluate(RADIO_JS):
        ans = answer_for(g["q"], rules)
        if not ans:
            # vague question ("Please check one of the boxes below"): read the field's id and the options instead
            ans = answer_for(" ".join([g["ids"][0] if g["ids"] else ""] + g["labels"]), rules)
        if not ans:
            continue
        for rid, label in zip(g["ids"], g["labels"]):
            if ans.lower() in label.lower():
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
                break


def upload_resume(page, resume):
    inp = page.locator(A("file-upload-input-ref"))
    if inp.count() and not page.get_by_text(Path(resume).name).count():
        inp.first.set_input_files(resume)
        page.wait_for_timeout(5000)  # Workday parses the resume


def fill_page(page, profile, rules):
    upload_resume(page, profile["resume_path"])
    fill_text(page, profile)
    fill_dropdowns(page, rules)
    fill_radios(page, rules)
    if profile.get("accept_terms"):
        for cb in page.locator(A("agreementCheckbox")).all():
            if cb.is_visible() and not cb.is_checked():
                cb.check(force=True)


def has_errors(page):
    return page.locator(f'{A("errorMessage")}, {A("errorBanner")}').count() > 0


# ---------- main flow ----------

def apply_workday(page, url, profile, auto_submit=False):
    rules = rules_for(profile)
    start_application(page, url)
    authenticate(page, profile, tenant_of(url))
    for _ in range(15):
        page.wait_for_timeout(2000)
        fill_page(page, profile, rules)
        nxt = page.locator(A("bottom-navigation-next-button"))
        if not nxt.count():
            ask_human("Can't find the Next button. Get the form to the next step yourself.")
            continue
        label = nxt.first.inner_text().strip().lower()
        if "submit" in label:
            if not auto_submit:
                ask_human("Review page. Check everything, then click Submit in the browser yourself.")
                return "submitted?" if not nxt.count() else "reviewed"
            nxt.first.click()
            page.wait_for_timeout(5000)
            ok = page.get_by_text(re.compile(r"submitted|thank you", re.I)).count()
            return "submitted" if ok else "check"
        nxt.first.click()
        page.wait_for_timeout(2500)
        if has_errors(page):
            ask_human("Some fields need her input (highlighted in red). Fill them in, DON'T click Next, the script will.")
    return "stuck"
