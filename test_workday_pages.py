"""Workday pages and boxes that needed a person: "already applied" and closed postings, upload limits, date
questions, plus two past fixes that had no test. Mock pages only, nothing goes online, made-up data.
Run: python test_workday_pages.py"""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import sync_playwright

import workday

NEXT = '<button data-automation-id="pageFooterNextButton">Save and Continue</button>'
ALREADY = ('<h2>Summer Analyst</h2><p>You\'ve already applied for this job.</p>'
           '<button>Back to Job Posting</button>')
CLOSED = "<p>The page you are looking for doesn't exist.</p><a href='#'>Search for Jobs</a>"
FILLED = "<h2>Summer Analyst</h2><p>This job posting is no longer available.</p>"
QUESTION = (f'<div data-automation-id="formField-prior"><fieldset><legend>Have you already applied for this job?*</legend>'
            f'<label><input type="radio" name="p">Yes</label><label><input type="radio" name="p">No</label></fieldset></div>{NEXT}')
POSTING = ('<h2>Summer Analyst</h2><p>Interview slots are no longer available once filled.</p>'
           '<p>If you already applied for this job, sign in to check on it.</p>'
           '<a data-automation-id="adventureButton" href="#">Apply</a>')
REVIEW = '<h2>Review</h2><p>You have already applied for this job before: No</p><button>Submit</button>'
SIGN_IN = ('<p>You have already applied for this job? Sign in.</p><input data-automation-id="email">'
           '<input data-automation-id="password" type="password"><button data-automation-id="signInSubmitButton">Sign In</button>')


def setUpModule():
    """Nothing these tests write (live picture, filled sheet) goes into a real profile folder."""
    folder = tempfile.TemporaryDirectory()
    unittest.addModuleCleanup(folder.cleanup)
    moved = patch.object(workday.paths.ACTIVE, "dir", Path(folder.name))
    moved.start()
    unittest.addModuleCleanup(moved.stop)


class Pages(unittest.TestCase):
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
        workday.UNSURE.clear()
        self.page = self.browser.new_page()
        self.addCleanup(self.page.close)
        self.page.route("**/*", lambda route: route.abort())  # offline: no request leaves the machine
        for name in ("pause", "dump_page"):
            p = patch.object(workday, name)
            setattr(self, name, p.start())
            self.addCleanup(p.stop)


class UnavailableJobs(Pages):
    def steps(self, html):
        self.page.set_content(html)
        with (patch.object(workday, "start_application"), patch.object(workday, "authenticate"),
              patch.object(workday, "fill_page"), patch.object(workday, "check_review")):
            return workday.run_steps(self.page, "https://example.com/job", {}, False)

    def test_already_applied_is_marked_and_does_not_pause(self):
        self.assertEqual(self.steps(ALREADY), "skipped:already applied")  # apply.py splits status:note
        self.pause.assert_not_called()

    def test_removed_posting_is_marked_closed(self):
        for html in (CLOSED, FILLED):
            self.assertEqual(self.steps(html), "skipped:posting closed", html)
        self.pause.assert_not_called()

    def test_seen_while_signing_in(self):
        self.page.set_content(ALREADY)
        with self.assertRaises(workday.JobUnavailable):
            workday.on_application(self.page, 600)

    def test_real_pages_are_never_skipped(self):
        rolling = "<p>Applications are reviewed until the position is filled. Apply early.</p>"
        waiting = "<p>We interview until this position has been filled.</p>"
        long = "<p>" + "About the team. " * 150 + "this job is no longer available</p>"
        for html in (QUESTION, POSTING, REVIEW, SIGN_IN, rolling, waiting, long):
            self.page.set_content(html)
            self.assertIsNone(workday.unavailable(self.page), html)

    def test_removed_posting_at_the_start(self):
        with (patch.object(self.page, "goto", lambda *a, **k: self.page.set_content(CLOSED)),
              patch.object(workday, "job_location", return_value=""),
              patch.object(workday, "visible", return_value=False),
              self.assertRaises(workday.JobUnavailable)):
            workday.start_application(self.page, "https://example.com/job")
        self.pause.assert_not_called()


class UploadLimits(Pages):
    def setUp(self):
        super().setUp()
        self.dir = Path(tempfile.mkdtemp())
        self.big = self.dir / "resume.pdf"
        self.big.write_bytes(b"0" * (2 * 1024 * 1024))
        self.small = self.dir / "resume-small.pdf"
        self.small.write_bytes(b"0" * 1000)
        wait = self.page.wait_for_timeout
        p = patch.object(self.page, "wait_for_timeout", lambda ms: wait(50))
        p.start()
        self.addCleanup(p.stop)

    def upload(self, words, accept="", **profile):
        self.page.set_content(f'<div data-automation-id="formField-resume"><h4>Resume/CV</h4><p>{words}</p>'
                              f'<input type="file" data-automation-id="file-upload-input-ref" {accept}></div>')
        workday.upload_resume(self.page, str(self.big), {"resume_path": str(self.big), **profile})
        return self.page.evaluate("() => [...document.querySelector('input').files].map(f => f.name)")

    def test_no_limits_uploads_as_before(self):
        self.assertEqual(self.upload("Drop file here"), ["resume.pdf"])
        self.pause.assert_not_called()

    def test_too_big_pauses_once_and_uploads_nothing(self):
        self.assertEqual(self.upload("Upload a file (1MB max)"), [])
        self.assertEqual(self.upload("Upload a file (1MB max)"), [])
        self.pause.assert_called_once()
        self.assertIn("max 1.0 MB", self.pause.call_args.args[1])

    def test_a_smaller_alternative_is_used(self):
        self.assertEqual(self.upload("Upload a file (1MB max)", resume_alt_paths=[str(self.small)]), ["resume-small.pdf"])
        self.pause.assert_not_called()

    def test_wrong_type_pauses(self):
        self.assertEqual(self.upload("Drop file here", accept='accept=".docx"'), [])
        self.pause.assert_called_once()

    def test_within_the_limit_uploads(self):
        self.assertEqual(self.upload("Upload a file (5MB max)"), ["resume.pdf"])


def date_field(label, parts=("Month", "Year"), values=()):
    boxes = "".join(f'<input data-automation-id="dateSection{p}-input" aria-label="{p}" '
                    f'value="{dict(zip(parts, values)).get(p, "")}">' for p in parts)
    return (f'<div data-automation-id="formField-q"><fieldset><legend>{label}</legend>'
            f'<div data-automation-id="dateInputWrapper">{boxes}</div></fieldset></div>')


class DateQuestions(Pages):
    PROFILE = {"resume_path": "unused.pdf", "grad_month": "May", "grad_year": 2028, "available_from": "06/01/2027"}
    FULL = ("Month", "Day", "Year")

    def fill(self, html, **changes):
        self.page.set_content(html)
        workday.fill_page(self.page, {**self.PROFILE, **changes}, [], set())
        return self.page.evaluate("() => [...document.querySelectorAll('input')].map(i => i.value)")

    def test_graduation_month_and_year(self):
        self.assertEqual(self.fill(date_field("What is your expected graduation date?*")), ["05", "2028"])

    def test_start_date_with_a_day_the_profile_states(self):
        self.assertEqual(self.fill(date_field("What is your earliest available start date?*", self.FULL)),
                         ["06", "01", "2027"])

    def test_questions_that_ask_when_the_person_can_start(self):
        for label in ("When can you start?", "What date are you available to start?", "Availability Date*"):
            self.assertEqual(self.fill(date_field(label)), ["06", "2027"], label)

    def test_a_bare_start_date_stays_blank(self):
        for label in ("Start Date", "Start Date*"):
            self.assertEqual(self.fill(date_field(label)), ["", ""], label)

    def test_a_day_is_never_made_up(self):
        self.assertEqual(self.fill(date_field("What is your expected graduation date?*", self.FULL)), ["", "", ""])
        self.assertEqual(self.fill(date_field("When can you start?*", self.FULL), available_from="June 2027"),
                         ["", "", ""])
        self.assertTrue(any("date" in note.lower() for note in workday.UNSURE))

    def test_other_dates_are_left_alone(self):
        for label in ("Date of Birth", "Signature date*", "Today's Date*", "End date of employment"):
            self.assertEqual(self.fill(date_field(label, self.FULL)), ["", "", ""], label)

    def test_filled_dates_are_kept(self):
        self.assertEqual(self.fill(date_field("Expected graduation date*", values=("12", "2027"))), ["12", "2027"])


class PastFixes(Pages):
    """Hyperion, Nov 26: the run clicked Save and Continue over and over. Both fixes had no test."""

    def test_errors_found_box_is_noticed(self):
        self.page.set_content(f"<div><button>Errors Found</button></div><h2>My Information</h2>{NEXT}")
        self.assertTrue(workday.has_errors(self.page))
        self.page.set_content(f"<h2>My Information</h2>{NEXT}")
        self.assertFalse(workday.has_errors(self.page))

    def test_postal_code_is_found_by_its_label(self):
        self.page.set_content('<div data-automation-id="formField-x"><label for="z">Postal Code*</label>'
                              '<input id="z" type="text"></div>')
        workday.fill_text(self.page, {"zip": "00000", "postal_code": "00000"})
        self.assertEqual(self.page.locator("#z").input_value(), "00000")


class DebugSecrets(unittest.TestCase):
    """The Workday debug file must never hold what is in a password, passcode or PIN box."""

    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def dump(self, html):
        page = self.browser.new_page()
        self.addCleanup(page.close)
        page.route("**/*", lambda route: route.abort())
        page.set_content(html)
        out = Path(tempfile.mkdtemp()) / "debug_fields.json"
        workday.NOTES.clear()
        workday.DUMPS.clear()
        with patch.object(workday.paths.ACTIVE, "debug", out):
            workday.dump_page(page, "test")
        text = out.read_text()
        return text, json.loads(text)

    def test_secret_values_are_nowhere_in_the_file(self):
        secret = "made-up-4821937"
        boxes = ('<label for="a">Password</label><input id="a" type="text" value="{v}">',
                 '<label for="b">Enter your passcode</label><input id="b" type="text" value="{v}">',
                 '<label for="c">PIN</label><input id="c" type="tel" value="{v}" data-value="{v}">',
                 '<input data-automation-id="userPin" type="text" value="{v}" aria-valuenow="{v}">',
                 '<div data-automation-id="formField-x"><label>4-digit PIN code</label><input type="text" value="{v}"></div>',
                 '<span id="lbl">Pass code</span><input aria-labelledby="lbl" type="text" value="{v}">',
                 '<input type="password" value="{v}">')
        for box in boxes:
            text, data = self.dump(f'<div role="alert"><form>{box.format(v=secret)}</form></div>')
            self.assertNotIn(secret, text, box)  # fields, page_html, form_fields and error markup
            self.assertEqual([f["value"] for f in data["fields"]], ["(hidden)"], box)

    def test_ordinary_boxes_stay_readable(self):
        text, data = self.dump(
            '<fieldset><legend>Sign in with your email and password</legend>'
            '<label for="e">Email Address</label><input id="e" type="text" value="reader@example.com">'
            '<label for="p">Password</label><input id="p" type="password" value="made-up-secret"></fieldset>'
            '<label for="s">Shipping address</label><input id="s" type="text" value="1 Example Road">'
            '<label for="o">Your opinion</label><input id="o" type="text">')
        self.assertEqual([f["value"] for f in data["fields"]],
                         ["reader@example.com", "(hidden)", "1 Example Road", ""])
        self.assertNotIn("made-up-secret", text)


if __name__ == "__main__":
    unittest.main()
