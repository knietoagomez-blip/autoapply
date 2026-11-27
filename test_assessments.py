"""T18: assessment pages are left to the person (manual), confirmations that mention one get a note."""
import unittest
from unittest import mock

from playwright.sync_api import sync_playwright

import assessments
import generic


class Rules(unittest.TestCase):
    def test_vendor_hosts(self):
        self.assertEqual(assessments.vendor_from_url("https://app.hirevue.com/interviews/abc"), "HireVue")
        self.assertEqual(assessments.vendor_from_url("https://www.pymetrics.ai/x"), "Pymetrics")
        self.assertEqual(assessments.vendor_from_url("https://candidate.shl.com/a"), "SHL")
        self.assertIsNone(assessments.vendor_from_url("https://careers.example.com/job/1"))

    def test_words_need_a_start_button_and_no_fields(self):
        text = "Please complete the online assessment from SHL within 5 days."
        self.assertEqual(assessments.on_assessment("https://x.com", text, 0, True), "SHL")
        self.assertIsNone(assessments.on_assessment("https://x.com", text, 0, False))   # job description
        self.assertIsNone(assessments.on_assessment("https://x.com", text, 3, True))    # a form page

    def test_submitted_note(self):
        self.assertEqual(assessments.submitted_note("Thank you for applying."), "submitted")
        self.assertEqual(assessments.submitted_note("Thank you for applying. You'll get a HireVue invite."),
                         "submitted:assessment next (HireVue)")
        self.assertEqual(assessments.submitted_note("Thanks! Next, complete a video interview."),
                         "submitted:assessment next (check email)")


START_PAGE = """<h1>Next step</h1><p>Begin your Pymetrics games to continue your application.</p>
<button>Start assessment</button>"""
JOB_PAGE = """<h1>Summer Analyst</h1><p>Shortlisted candidates complete an online assessment.</p>
<button>Apply now</button>"""
CONFIRM_PAGE = """<h1>Thank you for applying!</h1><p>Watch your inbox for a HireVue video interview.</p>"""


class Flow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def run_on(self, html):
        page = self.browser.new_page()
        page.set_content(html)
        with mock.patch.object(generic, "pause"), mock.patch.object(generic, "ask_human"), \
                mock.patch.object(generic, "wait_until_stable"), mock.patch.object(page, "wait_for_timeout"):
            try:
                return generic.apply_generic(page, {"first_name": "Test", "last_name": "User"})
            finally:
                page.close()

    def test_start_assessment_page_is_manual(self):
        self.assertEqual(self.run_on(START_PAGE), "manual:assessment (Pymetrics), do it yourself")

    def test_confirmation_with_assessment_gets_note(self):
        self.assertEqual(self.run_on(CONFIRM_PAGE), "submitted:assessment next (HireVue)")

    def test_job_description_mentioning_assessment_is_not_manual(self):
        page = self.browser.new_page()
        page.set_content(JOB_PAGE)
        found = generic.find_button(page, assessments.START_BTN)
        self.assertIsNone(found)
        self.assertIsNone(assessments.on_assessment(page.url, generic.page_text(page), generic.real_fields(page),
                                                    found is not None))
        page.close()


if __name__ == "__main__":
    unittest.main()
