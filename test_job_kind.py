"""Employment-type checkboxes follow the row's job_kind (set by eligibility settings).
No job_kind = the old internship answer. Profile checkbox_answers still win."""
import unittest

from playwright.sync_api import sync_playwright

import generic

FORM = """<fieldset><legend>Type of employment desired</legend>
<input type=checkbox id=a><label for=a>Full-Time</label>
<input type=checkbox id=b><label for=b>Part-Time</label>
<input type=checkbox id=c><label for=c>Summer Internship</label></fieldset>"""
NAMES = ["Full-Time", "Part-Time", "Summer Internship"]


class JobKindCheckboxTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()
        cls.page = cls.browser.new_page()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def ticked(self, profile):
        self.page.set_content(FORM)
        generic.fill_checkbox_groups(self.page, profile)
        return [n for i, n in enumerate(NAMES) if self.page.locator("input").nth(i).is_checked()]

    def test_no_kind_is_internship(self):
        self.assertEqual(self.ticked({}), ["Summer Internship"])
        self.assertEqual(self.ticked({"_job_kind": ""}), ["Summer Internship"])

    def test_full_time_and_rotational(self):
        self.assertEqual(self.ticked({"_job_kind": "full_time"}), ["Full-Time"])
        self.assertEqual(self.ticked({"_job_kind": "rotational"}), ["Full-Time"])

    def test_other_kinds(self):
        self.assertEqual(self.ticked({"_job_kind": "part_time"}), ["Part-Time"])
        self.assertEqual(self.ticked({"_job_kind": "off_cycle"}), ["Summer Internship"])
        self.assertEqual(self.ticked({"_job_kind": "summer_internship"}), ["Summer Internship"])

    def test_profile_rule_wins(self):
        p = {"_job_kind": "full_time", "checkbox_answers": [{"match": "type of employment", "answer": "part"}]}
        self.assertEqual(self.ticked(p), ["Part-Time"])

    def test_apply_passes_job_kind(self):
        src = open(generic.__file__.replace("generic.py", "apply.py")).read()
        self.assertIn('profile["_job_kind"] = job.get("job_kind", "")', src)


if __name__ == "__main__":
    unittest.main()
