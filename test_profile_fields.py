"""T5: the optional profile fields (profile_fields.py) on a mock form, with made-up values.
Runs headless with its own browser. Run: python test_profile_fields.py"""
import unittest
from pathlib import Path

import yaml
from playwright.sync_api import sync_playwright

import generic
import profile_fields

HERE = Path(__file__).parent
MOCK = (HERE / "mocks" / "profile_extras.html").resolve().as_uri()
EXAMPLE = yaml.safe_load((HERE / "profile.example.yaml").read_text())
EXTRAS = dict(middle_name="Q", pronouns="They/Them", class_year="Junior", minor="Economics",
              honors="Dean's List", coursework="Corporate Finance, Accounting", sat_score="1400",
              act_score="31", skills="Excel, Python", locations_ranked=["New York, NY", "Jersey City, NJ"],
              available_from="06/01/2027", citizenship_status="U.S. Citizen")
PROFILE = dict(EXAMPLE, first_name="Test", last_name="Person", email="t@example.com", **EXTRAS)


class Unit(unittest.TestCase):
    def test_example_has_every_key_blank(self):
        for key in profile_fields.KEYS:
            self.assertIn(key, EXAMPLE, key)
            self.assertFalse(EXAMPLE[key], key)

    def test_blank_profile_adds_nothing(self):
        self.assertEqual(profile_fields.rules(EXAMPLE), [])
        for label in ("Middle Name", "Pronouns", "Skills", "Citizenship Status"):
            self.assertEqual(profile_fields.text_field(label, EXAMPLE), (None, None))

    def test_labels_that_must_not_match(self):
        for label in ("Are you a minor?", "Start Date", "Country of Citizenship",
                      "I have read the Fair Credit Reporting Act notice",
                      "Do you have skills in financial modeling? Describe them."):
            self.assertEqual(profile_fields.text_field(label, PROFILE), (None, None), label)

    def test_rules_come_after_builtins(self):
        rules = generic.rules_for(PROFILE)
        self.assertEqual(generic.answer_for("Class Standing", rules), "Junior")
        self.assertEqual(generic.answer_for("Preferred Location", rules), "New York, NY")
        self.assertEqual(generic.answer_for("What is your GPA?", rules), generic.answer_for(
            "What is your GPA?", generic.workday.rules_for(PROFILE)))

    def test_profile_first_profiles_too(self):
        on = dict(PROFILE, profile_answers_first=True)
        rules = generic.rules_for(on)
        self.assertEqual(generic.answer_for("Citizenship Status", rules), "U.S. Citizen")


class Form(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def run_form(self, profile):
        page = self.browser.new_page()
        page.goto(MOCK)
        for _ in range(2):
            generic.fill_all(page, profile, generic.rules_for(profile), set())
        values = page.evaluate("""() => Object.fromEntries([...document.querySelectorAll('input, textarea, select')]
            .map(e => [e.id, e.tagName === 'SELECT' ? (e.value ? e.options[e.selectedIndex].text : '') : e.value]))""")
        page.close()
        return values

    def test_filled(self):
        v = self.run_form(PROFILE)
        self.assertEqual(v["fn"], "Test")
        self.assertEqual(v["mn"], "Q")
        self.assertEqual(v["pr"], "They/Them")
        self.assertEqual(v["mi"], "Economics")
        self.assertEqual(v["sat"], "1400")
        self.assertEqual(v["act"], "31")
        self.assertEqual(v["sk"], "Excel, Python")
        self.assertEqual(v["loc"], "New York, NY; Jersey City, NJ")
        self.assertEqual(v["av"], "06/01/2027")
        self.assertEqual(v["hon"], "Dean's List")
        self.assertEqual(v["cw"], "Corporate Finance, Accounting")
        self.assertEqual(v["cy"], "Junior")
        self.assertEqual(v["cs"], "U.S. Citizen")
        self.assertEqual(v["ol"], "New York, NY")

    def test_left_alone(self):
        v = self.run_form(PROFILE)
        for box in ("am", "fcra", "coc"):
            self.assertEqual(v[box], "", box)

    def test_blank_profile_fills_none_of_it(self):
        v = self.run_form(dict(EXAMPLE, first_name="Test"))
        for box in ("mn", "pr", "mi", "sat", "act", "sk", "loc", "av", "hon", "cw", "cy", "cs", "ol"):
            self.assertEqual(v[box], "", box)


if __name__ == "__main__":
    unittest.main()
