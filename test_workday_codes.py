"""T7: emailed verification codes and "too many attempts" in the Workday flow, on mock pages.
No inbox, no real site: fetch_code is replaced, or run with no app password. Run: python test_workday_codes.py"""
import tempfile
import os
import unittest
from unittest.mock import patch

from playwright.sync_api import sync_playwright

from pathlib import Path
import workday

CLICK = "onclick=\"document.body.dataset.clicked = (document.body.dataset.clicked || '') + this.id + ';'\""
CODE_PAGE = f"""<h1>Verify your email</h1><p>We sent a code. Enter your verification code.</p>
<input id="code" type="text" autocomplete="one-time-code"><button id="back" {CLICK}>Back</button>
<button id="verify" {CLICK}>Verify</button>"""
SINGLE_BOXES = ("<h1>Enter the code</h1>" + "".join(f'<input id="d{i}" type="text" maxlength="1">' for i in range(6))
                + f'<button id="continue" {CLICK}>Continue</button>')
SUBMIT_ONLY = f"""<h1>Security code</h1><input id="code" type="text" inputmode="numeric">
<button id="submit" {CLICK}>Submit</button><button id="confirm" {CLICK}>Confirm and Submit</button>
<button id="aria" aria-label="Submit application" {CLICK}>Continue</button>"""
APPLICATION = """<h1>My Information</h1><p>Your security code and passcode are never asked here.</p>
<label>Phone Code<input type="text" name="countryPhoneCode"></label><label>City<input type="text" name="city"></label>"""
TOO_MANY = "<h1>Sign In</h1><p>Too many attempts. Please try again later.</p>"
SIGN_IN = f"""<input data-automation-id="email" type="text"><input data-automation-id="password" type="password">
<button data-automation-id="signInSubmitButton" onclick="document.body.insertAdjacentHTML('afterbegin',
'<p role=alert>You have made too many attempts. Try again in 15 minutes.</p>')">Sign In</button>"""
PAUSE_MSG = "Enter the verification code"


def setUpModule():
    """Nothing these tests write (live picture, filled sheet) goes into a real profile folder."""
    folder = tempfile.TemporaryDirectory()
    unittest.addModuleCleanup(folder.cleanup)
    moved = patch.object(workday.paths.ACTIVE, "dir", Path(folder.name))
    moved.start()
    unittest.addModuleCleanup(moved.stop)


class WorkdayCodes(unittest.TestCase):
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
        self.page = self.browser.new_page()
        self.addCleanup(self.page.close)
        for name in ("pause", "dump_page"):
            p = patch.object(workday, name)
            setattr(self, name, p.start())
            self.addCleanup(p.stop)

    def clicked(self):
        return self.page.evaluate("() => document.body.dataset.clicked || ''")

    def test_code_from_inbox_is_typed_and_verified(self):
        self.page.set_content(CODE_PAGE)
        self.assertTrue(workday.is_code_page(self.page))
        with patch("codes.fetch_code", return_value="482913") as fetch:
            workday.handle_code_page(self.page, {"email": "t@example.com"})
        self.assertEqual(fetch.call_args.args[1], "t@example.com")
        self.assertEqual(self.page.locator("#code").input_value(), "482913")
        self.assertEqual(self.clicked(), "verify;")
        self.pause.assert_not_called()

    def test_one_box_per_digit(self):
        self.page.set_content(SINGLE_BOXES)
        with patch("codes.fetch_code", return_value="482913"):
            workday.handle_code_page(self.page, {})
        self.assertEqual("".join(self.page.locator(f"#d{i}").input_value() for i in range(6)), "482913")
        self.assertEqual(self.clicked(), "continue;")

    def test_no_app_password_pauses_for_the_person(self):
        self.page.set_content(CODE_PAGE)
        with patch.dict(os.environ, {}, clear=True), patch("imaplib.IMAP4_SSL") as imap:
            workday.handle_code_page(self.page, {"email": "t@example.com"})
        imap.assert_not_called()
        self.assertIn(PAUSE_MSG, self.pause.call_args.args[1])
        self.assertEqual(self.clicked(), "")

    def test_second_code_page_pauses_without_trying_again(self):
        self.page.set_content(CODE_PAGE)
        with patch("codes.fetch_code", return_value="482913") as fetch:
            workday.handle_code_page(self.page, {})
            workday.handle_code_page(self.page, {})
        fetch.assert_called_once()
        self.pause.assert_called_once()
        self.assertEqual(self.clicked(), "verify;")

    def test_never_clicks_submit(self):
        self.page.set_content(SUBMIT_ONLY)
        with patch("codes.fetch_code", return_value="482913"):
            workday.handle_code_page(self.page, {})
        self.assertEqual(self.clicked(), "")
        self.pause.assert_called_once()

    def test_application_step_is_not_a_code_page(self):
        self.page.set_content(APPLICATION)
        self.assertFalse(workday.is_code_page(self.page))

    def test_too_many_attempts_wording(self):
        self.page.set_content(TOO_MANY)
        with self.assertRaises(workday.TooManyAttempts):
            workday.check_too_many(self.page)
        self.page.set_content(APPLICATION)
        workday.check_too_many(self.page)

    def test_sign_in_stops_before_creating_an_account(self):
        self.page.set_content(SIGN_IN)
        with (patch.dict(os.environ, {"WORKDAY_PASSWORD": "made-up"}),
              patch.object(workday, "on_application", return_value=False),
              patch.object(workday, "load_accounts", return_value={"tenant": "t@example.com"}),
              patch.object(workday, "save_accounts") as save,
              patch.object(workday, "create_account") as create,
              self.assertRaises(workday.TooManyAttempts)):
            workday.authenticate(self.page, {"email": "t@example.com"}, "tenant")
        create.assert_not_called()
        save.assert_not_called()

    def run_steps(self, html):
        self.page.set_content(html)
        with (patch.object(workday, "start_application"), patch.object(workday, "authenticate"),
              patch.object(workday, "fill_page") as fill):
            result = workday.run_steps(self.page, "https://example.com/job", {}, False)
        return result, fill

    def test_too_many_attempts_is_retry_later(self):
        result, fill = self.run_steps(TOO_MANY)
        self.assertEqual(result, "retry_later")
        fill.assert_not_called()
        self.pause.assert_not_called()

    def test_code_page_mid_application_then_review(self):
        after = '<h1>Review</h1><button data-automation-id="pageFooterNextButton" id="final">Submit</button>'
        html = CODE_PAGE.replace(CLICK + ">Verify", f'onclick="document.body.innerHTML = this.dataset.next">Verify')
        html = html.replace('id="verify" ', "id=\"verify\" data-next='" + after + "' ")
        with patch("codes.fetch_code", return_value="482913"), patch.object(workday, "check_review"):
            result, fill = self.run_steps(html)
        self.assertEqual(result, "reviewed")
        fill.assert_called_once()
        self.assertEqual(self.clicked(), "")  # the final Submit was never clicked


if __name__ == "__main__":
    unittest.main()
