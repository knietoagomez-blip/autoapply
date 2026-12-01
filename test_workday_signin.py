"""Workday sign-in when the account may already exist: one try per firm per run, never a second one, never
Create Account as a fallback, and firms the person signs in to by hand. Mock pages only, made-up password.
Run: python test_workday_signin.py"""
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import sync_playwright

import web
import workday

PW = "made-up-password"
PROFILE = {"email": "t@example.com"}
WRONG = "You may have entered the wrong email address or password or your account might be locked."
LOCKED = "Your account has been locked."
TAKEN = "This email address is already in use."

# One page with both forms. Buttons count their clicks; what Submit does is set by each test.
MOCK = """<div id="root"></div><script>
const OUTCOME = __OUTCOME__;
window.clicks = {signIn: 0, create: 0, createLink: 0};
const box = (aid, type) => `<input data-automation-id="${aid}" type="${type || 'text'}">`;
function showForm(kind) {
  const root = document.getElementById('root');
  if (kind === 'signin') root.innerHTML = box('email') + box('password', 'password')
    + `<button data-automation-id="signInSubmitButton" onclick="send('signIn')">Sign In</button>`
    + (OUTCOME.noCreateLink ? '' : `<button data-automation-id="createAccountLink"
        onclick="clicks.createLink++; showForm('create')">Create Account</button>`);
  else root.innerHTML = box('email') + box('password', 'password') + box('verifyPassword', 'password')
    + `<button data-automation-id="createAccountSubmitButton" onclick="send('create')">Create Account</button>`
    + `<button data-automation-id="signInLink" onclick="showForm('signin')">Sign In</button>`;
}
function app() { document.getElementById('root').innerHTML =
  '<h1>My Information</h1><button data-automation-id="pageFooterNextButton">Next</button>'; }
function send(what) {
  clicks[what]++;
  const result = OUTCOME[what];
  if (result === 'app') return app();
  document.getElementById('root').insertAdjacentHTML('afterbegin', `<p role="alert">${result}</p>`);
}
showForm(OUTCOME.start || 'signin');
</script>"""


def setUpModule():
    """Nothing these tests write (live picture, filled sheet) goes into a real profile folder."""
    folder = tempfile.TemporaryDirectory()
    unittest.addModuleCleanup(folder.cleanup)
    moved = patch.object(workday.paths.ACTIVE, "dir", Path(folder.name))
    moved.start()
    unittest.addModuleCleanup(moved.stop)


class WorkdaySignIn(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def setUp(self):
        workday.RUN.clear()
        workday.SIGNIN_TRIED.clear()
        self.addCleanup(workday.SIGNIN_TRIED.clear)
        self.dir = Path(tempfile.mkdtemp())
        self.accounts = self.dir / "accounts.json"
        self.page = self.browser.new_page()
        self.addCleanup(self.page.close)
        self.pauses, self.hand_signs_in = [], True
        on_application = workday.on_application

        def pause(page, msg):
            self.pauses.append(msg)
            self.at_pause = dict(page.evaluate("() => window.clicks"))
            self.typed = page.evaluate("() => [...document.querySelectorAll('input')].map(i => i.value).join('')")
            if self.hand_signs_in:
                page.evaluate("() => app()")

        for patcher in (patch.object(workday, "ACCOUNTS", self.accounts),
                        patch.object(workday, "pause", pause),
                        patch.object(workday, "on_application", lambda page, timeout: on_application(page, 600)),
                        patch.dict(os.environ, {"WORKDAY_PASSWORD": PW})):
            patcher.start()
            self.addCleanup(patcher.stop)

    def known(self, *tenants):
        self.accounts.write_text(json.dumps({t: PROFILE["email"] for t in tenants}))

    def saved(self):
        return sorted(json.loads(self.accounts.read_text())) if self.accounts.exists() else []

    def lists(self, text):
        (self.dir / "workday_firms.yaml").write_text(text)

    def auth(self, tenant="acme", url="", **outcome):
        self.page = self.browser.new_page()  # a new tab per job: reloading one keeps the old page's script state
        self.addCleanup(self.page.close)
        self.page_errors = []
        self.page.on("pageerror", lambda e: self.page_errors.append(str(e)))
        self.page.set_content(MOCK.replace("__OUTCOME__", json.dumps(outcome)))
        out = io.StringIO()
        with redirect_stdout(out):
            workday.authenticate(self.page, PROFILE, tenant, url)
        self.assertNotIn(PW, out.getvalue() + " ".join(self.pauses))
        self.assertEqual(self.page_errors, [])  # a broken mock button must not pass as "nothing was clicked"
        return self.page.evaluate("() => window.clicks")

    def assert_by_hand(self):
        self.assertEqual(len(self.pauses), 1)
        self.assertIn("Sign in by hand, then press Continue", self.pauses[0])
        self.assertEqual(web.pause_kind(self.pauses[0]), "code")  # the web app's sign-in card

    # ---------- wrong password / locked ----------

    def test_wrong_password_one_try_then_by_hand(self):
        self.known("acme")
        clicks = self.auth(signIn=WRONG)
        self.assertEqual(clicks, {"signIn": 1, "create": 0, "createLink": 0})
        self.assert_by_hand()
        self.assertEqual(self.saved(), ["acme"])

    def test_locked_account_one_try_then_by_hand(self):
        self.known("acme")
        self.assertEqual(self.auth(signIn=LOCKED), {"signIn": 1, "create": 0, "createLink": 0})
        self.assert_by_hand()

    def test_unknown_firm_without_create_link_never_creates_after_failing(self):
        clicks = self.auth(signIn=WRONG, noCreateLink=True)
        self.assertEqual(clicks, {"signIn": 1, "create": 0, "createLink": 0})
        self.assert_by_hand()

    def test_nothing_saved_when_the_person_does_not_get_in(self):
        self.hand_signs_in = False
        self.auth(signIn=WRONG, noCreateLink=True)
        self.assertEqual(self.saved(), [])

    def test_second_job_at_the_firm_gets_no_second_try(self):
        self.known("acme")
        self.hand_signs_in = False
        self.auth(signIn=WRONG)
        self.pauses.clear()
        self.assertEqual(self.auth(signIn="app"), {"signIn": 0, "create": 0, "createLink": 0})
        self.assert_by_hand()
        self.assertEqual(self.typed, "")

    def test_second_job_at_an_unsaved_firm_never_creates(self):
        self.hand_signs_in = False
        self.auth(signIn=WRONG, noCreateLink=True)
        self.assertEqual(self.auth(create="app"), {"signIn": 0, "create": 0, "createLink": 0})

    def test_another_firm_still_gets_its_try(self):
        self.known("acme", "other")
        self.auth(signIn="app")
        self.assertEqual(self.auth("other", signIn="app")["signIn"], 1)

    def test_a_new_job_does_not_reset_the_count(self):
        workday.SIGNIN_TRIED.add("acme")
        with patch.object(workday, "run_steps", return_value="reviewed"):
            workday.apply_workday(self.page, "https://acme.wd1.myworkdayjobs.com/x", PROFILE)
        self.assertIn("acme", workday.SIGNIN_TRIED)

    # ---------- email already in use ----------

    def test_email_in_use_switches_to_sign_in(self):
        clicks = self.auth(start="create", create=TAKEN, signIn="app")
        self.assertEqual((clicks["create"], clicks["signIn"], clicks["createLink"]), (1, 1, 0))
        self.assertEqual(self.pauses, [])
        self.assertEqual(self.saved(), ["acme"])

    def test_email_in_use_then_wrong_password_never_creates_again(self):
        clicks = self.auth(start="create", create=TAKEN, signIn=WRONG)
        self.assertEqual((clicks["create"], clicks["signIn"], clicks["createLink"]), (1, 1, 0))
        self.assert_by_hand()

    def test_new_account_still_works(self):
        clicks = self.auth(create="app")
        self.assertEqual((clicks["create"], clicks["signIn"]), (1, 0))
        self.assertEqual(self.pauses, [])
        self.assertEqual(self.saved(), ["acme"])

    # ---------- firms on the by-hand list ----------

    def test_listed_firm_is_never_signed_in(self):
        self.lists("pause_signin: [acme]\n")
        self.known("acme")
        self.assertEqual(self.auth("Acme", signIn="app"), {"signIn": 0, "create": 0, "createLink": 0})
        self.assert_by_hand()
        self.assertEqual(self.typed, "")
        self.assertIn("Acme", self.saved())

    def test_listed_firm_needs_no_password_and_creates_nothing(self):
        self.lists("pause_signin: [acme]\n")
        os.environ.pop("WORKDAY_PASSWORD")
        clicks = self.auth(start="create", create="app")
        self.assertEqual(clicks, {"signIn": 0, "create": 0, "createLink": 0})
        self.assert_by_hand()

    def test_listed_server(self):
        self.lists("pause_signin_hosts: [wd999]\n")
        clicks = self.auth(url="https://acme.wd999.myworkdayjobs.com/jobs/1", create="app")
        self.assertEqual(clicks, {"signIn": 0, "create": 0, "createLink": 0})
        self.assert_by_hand()

    def test_unlisted_firm_and_server_are_signed_in(self):
        self.lists("pause_signin: [someoneelse]\npause_signin_hosts: [wd999]\n")
        self.known("acme")
        self.assertEqual(self.auth(url="https://acme.wd5.myworkdayjobs.com/jobs/1", signIn="app")["signIn"], 1)
        self.assertEqual(self.pauses, [])

    def test_unreadable_list_signs_in_nowhere(self):
        self.lists("pause_signin: [acme\n")
        self.known("acme")
        self.assertEqual(self.auth(signIn="app")["signIn"], 0)
        self.assert_by_hand()

    def test_listed_firm_already_signed_in_goes_straight_on(self):
        self.lists("pause_signin: [acme]\n")
        self.page.set_content('<button data-automation-id="pageFooterNextButton">Next</button>')
        workday.authenticate(self.page, PROFILE, "acme")
        self.assertEqual(self.pauses, [])

    # ---------- tenant names ----------

    def test_tenant_names(self):
        for url, tenant in (("https://exampleco.wd1.myworkdayjobs.com/en-US/Early/job/x", "exampleco"),
                            ("https://wd5.myworkdaysite.com/recruiting/acme/Careers/job/x", "acme"),
                            ("https://wd5.myworkdaysite.com/en-US/recruiting/acme/Careers/job/x", "acme")):
            self.assertEqual(workday.tenant_of(url), tenant, url)


if __name__ == "__main__":
    unittest.main()
