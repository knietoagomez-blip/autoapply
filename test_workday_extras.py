"""T34: the optional profile fields in the Workday flow, on a mock Workday page with made-up values.
Runs headless with its own browser. Run: python test_workday_extras.py"""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import sync_playwright

import workday
from test_profile_fields import EXAMPLE, PROFILE

MOCK = (Path(__file__).parent / "mocks" / "workday_extras.html").resolve().as_uri()
BOXES = ("mn", "pr", "mi", "am", "sat", "act", "fcra", "sk", "sks", "loc", "av", "sd", "segm", "segy",
         "coc", "hon", "cw", "g1", "g2", "g3", "pre")
BASE = dict(first_name="Test", last_name="Person", resume_path="made_up_resume.pdf")


class WorkdayExtras(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def run_steps(self, profile):
        """The real run_steps and fill_page, up to the mock's Submit button (never clicked)."""
        page = self.browser.new_page()
        page.goto(MOCK)
        page.evaluate("""() => document.querySelector('[data-automation-id=pageFooterNextButton]')
            .addEventListener('click', () => document.body.dataset.submitted = '1')""")
        with (patch.object(workday, "start_application"), patch.object(workday, "authenticate"),
              patch.object(workday, "check_review"), patch.object(workday, "pause"),
              patch.object(workday, "dump_page"), tempfile.TemporaryDirectory() as folder,
              patch.object(workday.paths.ACTIVE, "dir", Path(folder))):
            workday.run_steps(page, "https://example.com/job", profile, False)
        self.assertIsNone(page.evaluate("() => document.body.dataset.submitted || null"))
        values = {i: page.locator(f"#{i}").input_value() for i in BOXES}
        values.update({i: page.locator(f"#{i}").inner_text() for i in ("cy", "cs", "amd")})
        values["radio"] = page.locator("input[type=radio]:checked").count()
        page.close()
        return values

    def test_filled(self):
        v = self.run_steps(dict(PROFILE, **BASE))
        for box, want in dict(mn="Q", pr="They/Them", mi="Economics", sat="1400", act="31", sk="Excel, Python",
                              loc="New York, NY; Jersey City, NJ", av="06/01/2027", hon="Dean's List",
                              cw="Corporate Finance, Accounting", cy="Junior", cs="U.S. Citizen").items():
            self.assertEqual(v[box], want, box)

    def test_left_alone(self):
        v = self.run_steps(dict(PROFILE, **BASE))
        # minor question, bare Start Date, date widget, search box, boxes under a shared heading
        for box in ("am", "sd", "fcra", "coc", "sks", "g1", "g2", "g3"):
            self.assertEqual(v[box], "", box)
        # "When can you start?" is a date question: the whole run answers it from available_from
        self.assertEqual((v["segm"], v["segy"]), ("06", "2027"))
        self.assertEqual(v["amd"], "Select One")
        self.assertEqual(v["radio"], 0)
        self.assertEqual(v["pre"], "typed by hand")

    def test_profile_first(self):
        v = self.run_steps(dict(PROFILE, profile_answers_first=True, **BASE))
        self.assertEqual((v["cy"], v["cs"], v["pr"], v["amd"]), ("Junior", "U.S. Citizen", "They/Them", "Select One"))

    def test_blank_profile_fills_none_of_it(self):
        v = self.run_steps(dict(EXAMPLE, **BASE))
        for box in BOXES:
            if box != "pre":
                self.assertEqual(v[box], "", box)
        self.assertEqual((v["cy"], v["cs"], v["amd"], v["radio"]), ("Select One", "Select One", "Select One", 0))

    def test_text_filler_never_types_into_date_boxes(self):
        page = self.browser.new_page()
        self.addCleanup(page.close)
        page.goto(MOCK)
        workday.fill_extra_text(page, PROFILE, set())
        for box in ("sd", "segm", "segy"):
            self.assertEqual(page.locator(f"#{box}").input_value(), "", box)

    def test_cleared_box_is_not_refilled_on_the_same_step(self):
        page = self.browser.new_page()
        page.goto(MOCK)
        tried = set()
        workday.fill_extra_text(page, PROFILE, tried)
        page.locator("#pr").fill("")
        workday.fill_extra_text(page, PROFILE, tried)
        self.assertEqual(page.locator("#pr").input_value(), "")
        page.close()


if __name__ == "__main__":
    unittest.main()
