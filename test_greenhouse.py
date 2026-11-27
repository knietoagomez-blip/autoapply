"""Browser test for Greenhouse job-boards forms (React dropdowns), on a mock of the Secretariat form.
mocks/greenhouse_react_select.html is built from mocks/greenhouse_react_select.jsx with the real react-select 5.8
(npm i react@18.3.1 react-dom@18.3.1 react-select@5.8.0 esbuild, then esbuild --bundle --minify).
Runs headless with its own browser. Run: python test_greenhouse.py"""
import unittest
from pathlib import Path

import yaml
from playwright.sync_api import sync_playwright

import generic
from workday import rules_for

MOCK = (Path(__file__).parent / "mocks" / "greenhouse_react_select.html").resolve().as_uri()

EXAMPLE = yaml.safe_load((Path(__file__).parent / "profile.example.yaml").read_text())  # its answer rules
PROFILE = dict(EXAMPLE, first_name="Test", last_name="Person", email="t@example.com", phone="5555550100",
               address1="1 Main St", city="New Brunswick", state="NJ", postal_code="08901",
               country="United States of America", school="Rutgers New Brunswick", major="Finance",
               degree="Bachelor", grad_year=2028, linkedin_url="")


class Greenhouse(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def run_form(self, **changes):
        profile = dict(PROFILE, **changes)
        page = self.browser.new_page()
        page.goto(MOCK)
        page.wait_for_selector("#question_8")
        for _ in range(2):  # apply_generic calls fill_all twice
            generic.fill_all(page, profile, rules_for(profile), set())
        chosen = page.evaluate("window.chosen")
        values = page.evaluate("""() => Object.fromEntries([...document.querySelectorAll('input[id], textarea')]
            .filter(e => e.getAttribute('role') !== 'combobox').map(e => [e.id, e.value]))""")
        page.close()
        return chosen, values

    def test_dropdowns_are_picked_not_typed(self):
        chosen, _ = self.run_form()
        self.assertEqual(chosen, {
            "country": "United States", "school--0": "Rutgers, the State University of New Jersey - New Brunswick",
            "degree--0": "Bachelor's Degree", "discipline--0": "Finance",
            "question_4": "No", "question_5": "Job Board", "question_6": "Yes", "question_7": "No",
            "question_8": "No", "gender": "Decline To Self Identify",
            "hispanic_ethnicity": "Decline To Self Identify", "veteran_status": "I don't wish to answer"})

    def test_text_boxes(self):
        _, values = self.run_form()
        self.assertEqual(values["question_3"], "1 Main St, New Brunswick, NJ 08901")  # full mailing address
        self.assertEqual(values["start-year--0"], "2024")
        self.assertEqual(values["end-year--0"], "2028")
        self.assertEqual(values["question_9"], "")  # F-1 follow-up is not the School box

    def test_no_match_leaves_it_empty(self):
        chosen, _ = self.run_form(major="Underwater Basket Weaving")
        self.assertNotIn("discipline--0", chosen)

    def test_ambiguous_school_is_left_for_the_person(self):
        chosen, _ = self.run_form(school="Rutgers")  # Camden, Newark and New Brunswick all match
        self.assertNotIn("school--0", chosen)

    def test_school_fallback_when_campus_not_listed(self):
        chosen, _ = self.run_form(school="Rutgers Piscataway", school_fallback="Rutgers")  # no such option
        self.assertTrue(chosen.get("school--0", "").startswith("Rutgers, the State University of New Jersey"))

    def test_school_fallback_not_used_when_campus_listed(self):
        chosen, _ = self.run_form(school_fallback="Rutgers")
        self.assertEqual(chosen["school--0"], "Rutgers, the State University of New Jersey - New Brunswick")

    def test_short_labels_only_for_school(self):
        p = dict(PROFILE)
        self.assertEqual(generic.profile_field("School*", p), (p["school"], "school"))
        self.assertEqual(generic.profile_field(
            "Did you attend or are you attending university on a F-1 student visa?*", p), (None, None))


if __name__ == "__main__":
    unittest.main()
