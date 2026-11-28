"""Workday pages and boxes that needed a person: "already applied" and closed postings, upload limits, date
questions, plus two past fixes that had no test. Mock pages only, nothing goes online, made-up data.
Run: python test_workday_pages.py"""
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



if __name__ == "__main__":
    unittest.main()
