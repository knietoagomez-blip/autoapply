"""Conservative iCIMS account creation and sign-in for one applicant."""
import os
import re
from urllib.parse import urlparse

import logins
import paths

TRIED = set()  # one account attempt per company in this apply process
AUTH_WORDS = re.compile(r"sign[ -]?in|log[ -]?in|create account|register", re.I)
FAIL_WORDS = re.compile(r"invalid (email|password|credentials)|incorrect password|account (is )?locked|too many attempts", re.I)
MFA_WORDS = re.compile(r"verification code|security code|multi.factor|authenticator|check your email", re.I)


def company_of(page, profile):
    return str(profile.get("_firm") or urlparse(page.url).hostname or "").strip()


def is_icims(page):
    return (urlparse(page.url).hostname or "").lower().endswith(".icims.com")


def visible_password(page):
    return page.locator('input[type="password"]:visible').count() > 0


def auth_page(page):
    """A password field and auth wording are required, avoiding job form questions."""
    if not is_icims(page) or not visible_password(page):
        return False
    try:
        return bool(AUTH_WORDS.search(page.inner_text("body")[:5000]))
    except Exception:
        return False


def _field(page, pattern):
    for sel in pattern:
        loc = page.locator(sel).locator("visible=true").first
        if loc.count():
            return loc
    return None


def _button(page, pattern):
    for role in ("button", "link"):
        loc = page.get_by_role(role, name=pattern).locator("visible=true").first
        if loc.count():
            return loc
    return None


def _password_for(company):
    """A per-company secret in the person's file overrides the shared iCIMS secret."""
    key = logins.override_key(company)
    try:
        for line in paths.ACTIVE.secrets.read_text(encoding="utf-8").splitlines():
            name, sep, value = line.partition("=")
            if sep and name.strip() == key:
                return value.strip().strip("'\"")
    except FileNotFoundError:
        pass
    # R12: a per-company secret moved to the keychain reaches us as an env var (paths.load_secrets)
    return os.environ.get(key) or os.environ.get("ICIMS_PASSWORD", "")


def _fill(page, email, password, profile):
    mail = _field(page, ['input[type="email"]', 'input[autocomplete="email"]',
                         'input[name*="email" i]', 'input[id*="email" i]',
                         'input[name*="username" i]'])
    pw = page.locator('input[type="password"]:visible:not([name*="confirm" i]):not([id*="confirm" i]):not([name*="verify" i])').first
    if not pw.count():
        pw = _field(page, ['input[type="password"]'])
    if not mail or not pw:
        return False
    mail.fill(email)
    pw.fill(password)
    for key, selectors in (("first_name", ['input[autocomplete="given-name"]', 'input[name*="firstName" i]',
                                            'input[id*="firstName" i]']),
                           ("last_name", ['input[autocomplete="family-name"]', 'input[name*="lastName" i]',
                                           'input[id*="lastName" i]'])):
        field = _field(page, selectors)
        if field and not field.input_value() and profile.get(key):
            field.fill(str(profile[key]))
    confirm_email = _field(page, ['input[name*="confirmEmail" i]', 'input[id*="confirmEmail" i]',
                                  'input[name*="verifyEmail" i]'])
    if confirm_email:
        confirm_email.fill(email)
    confirm = _field(page, ['input[type="password"][name*="confirm" i]',
                            'input[type="password"][id*="confirm" i]',
                            'input[type="password"][name*="verify" i]'])
    if confirm and confirm != pw:
        confirm.fill(password)
    return True


def handle(page, profile, pause):
    """Handle one iCIMS auth step. Return True when the caller should restart its form loop."""
    if not auth_page(page):
        return False
    try:
        return _attempt(page, profile, pause)
    except Exception:
        pause(page, "iCIMS sign-in could not be completed automatically. Finish it in the browser, then press Continue.")
        return True


def _attempt(page, profile, pause):
    company = company_of(page, profile)
    if not company:
        pause(page, "Sign in to iCIMS in the browser, then press Continue.")
        return True
    key = (paths.ACTIVE.dir, company.casefold())
    if key in TRIED:
        pause(page, "iCIMS sign-in was already tried for this company. Finish it in the browser, then press Continue.")
        return True
    TRIED.add(key)
    password = _password_for(company)
    if not password:
        pause(page, "Set ICIMS_PASSWORD for this person, or sign in to iCIMS in the browser, then press Continue.")
        return True
    accounts = logins.icims_accounts(paths.ACTIVE.accounts)
    known = company.casefold() in accounts
    email = str(accounts.get(company.casefold()) or profile.get("email") or "").strip()
    if not email:
        pause(page, "Add an email address to this profile, or sign in to iCIMS in the browser, then press Continue.")
        return True
    if not known and page.locator('input[type="password"]:visible').count() < 2:
        create = _button(page, re.compile(r"^\s*(create account|register|sign up)\s*$", re.I))
        if create:
            create.click(timeout=5000)
            page.wait_for_timeout(1000)
    if not _fill(page, email, password, profile):
        pause(page, "iCIMS account form was not recognized. Finish sign-in in the browser, then press Continue.")
        return True
    if page.locator('iframe[src*="captcha" i]:visible').count() or MFA_WORDS.search(page.inner_text("body")[:1500]):
        pause(page, "Complete the iCIMS verification in the browser, then press Continue.")
        return True
    submit = _button(page, re.compile(r"^\s*(create account|register|sign up|sign in|log in)\s*$", re.I))
    if not submit:
        pause(page, "Finish the iCIMS account form in the browser, then press Continue.")
        return True
    submit.click(timeout=5000)
    page.wait_for_timeout(2000)
    body = page.inner_text("body")[:1500]
    if FAIL_WORDS.search(body) or visible_password(page) or MFA_WORDS.search(body):
        pause(page, "Finish iCIMS sign-in or verification in the browser, then press Continue.")
        if auth_page(page):
            return True
    if not auth_page(page):
        logins.remember_icims(paths.ACTIVE.accounts, company.casefold(), email)
    return True
