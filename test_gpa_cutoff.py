"""Yes/No GPA cutoff answers (gpa_cutoff.py) and the "required and still blank" list (blank_fields.py).
Run: python test_gpa_cutoff.py"""
import unittest
from decimal import Decimal
from pathlib import Path

from playwright.sync_api import sync_playwright

import answers
import filled
import generic
import gpa_cutoff
import profile_fields
import workday

# an old-style fixed rule: the cutoff in the question must beat it
FIXED = {"match": r"gpa.{0,60}above\W+(a\W+)?3\.0", "answer": "No"}
BASE = {"gpa": "3.543", "answers": [FIXED]}
WORDINGS = ["Is your cumulative GPA above a {}? *", "Is your GPA at least {}?", "Do you have a minimum {} GPA?",
            "Is your GPA over {}?", "Is your GPA greater than {}?", "Do you have a minimum GPA of {}?",
            "Please confirm your GPA is at least {}.", "Do you have a GPA of {} or higher?",
            "Is your GPA greater than or equal to {}?", "Is your GPA {}+?", "Is your GPA {} and above?"]
STRICT = ("Is your GPA above {}?", "Is your GPA over {}?", "Is your GPA greater than {}?")
INCLUSIVE = ("Is your GPA at least {}?", "Do you have a minimum {} GPA?", "Do you have a minimum GPA of {}?",
             "Is your GPA greater than or equal to {}?", "Is your GPA {}+?", "Is your GPA {} or higher?",
             "Is your GPA {} or above?", "Is your GPA {} or better?", "Is your GPA {} or greater?",
             "Is your GPA {} and above?")


def rule_sets(**extra):
    """The three kinds of rule list a run can use."""
    for first in (False, True):
        profile = dict(BASE, profile_answers_first=first, **extra)
        yield profile, generic.rules_for(profile)
    profile = dict(BASE, **extra)  # Workday's own list, as application_steps builds it
    yield profile, answers.guard(profile_fields.add_rules(workday.rules_for(profile), profile), profile)


class Cutoffs(unittest.TestCase):
    def test_compare_every_wording(self):
        for profile, rules in rule_sets():
            for wording in WORDINGS:
                for x, want in [("3.0", "Yes"), ("3.25", "Yes"), ("3.5", "Yes"), ("3.6", "No"), ("3.75", "No")]:
                    q = wording.format(x)
                    with self.subTest(q=q, rules=type(rules).__name__):
                        self.assertEqual(workday.answer_for(q, rules), want)

    def test_inclusive_equal_is_yes_and_other_cutoffs_work(self):
        _, rules = next(rule_sets())
        for x, want in [("3.543", "Yes"), ("3.4", "Yes"), ("3.544", "No"), ("3.9", "No")]:
            self.assertEqual(workday.answer_for(f"Is your GPA at least {x}?", rules), want)
        self.assertEqual(workday.answer_for("Is your GPA above 3.543?", rules), "No")
        self.assertEqual(workday.answer_for("Is your GPA greater than 3.543?", rules), "No")

    def test_operator_boundaries(self):
        cases = [(STRICT, "No"), (INCLUSIVE, "Yes")]
        for phrasings, equal in cases:
            for wording in phrasings:
                for mine, want in [("3.49", "No"), ("3.5", equal), ("3.51", "Yes")]:
                    with self.subTest(wording=wording, mine=mine):
                        profile = {"gpa": mine}
                        rules = generic.rules_for(profile)
                        self.assertEqual(workday.answer_for(wording.format("3.5"), rules), want)

    def test_decimal_comparison_does_not_round_through_float(self):
        rules = generic.rules_for({"gpa": "3.5000000000000001"})
        self.assertEqual(workday.answer_for("Is your GPA above 3.5?", rules), "Yes")
        self.assertEqual(workday.answer_for("Is your GPA at least 3.500?", rules), "Yes")

    def test_identical_comparisons_are_ok_but_ambiguous_ones_fall_back(self):
        self.assertEqual(gpa_cutoff.comparison("Is your GPA at least 3.5 and at least 3.5?"),
                         (">=", Decimal("3.5")))
        for q in ("Is your GPA above 3.5 or at least 3.5?", "Is your GPA at least 3.5 and over 3.6?"):
            with self.subTest(q=q):
                self.assertIsNone(gpa_cutoff.comparison(q))
        self.assertIsNone(gpa_cutoff.comparison("Is your GPA above 3.5 and above 3.6?"))
        cut = gpa_cutoff.cutoff("Is your GPA above 3.5?")
        self.assertIsInstance(cut, float)
        self.assertEqual(cut, 3.5)

    def test_no_number_falls_back(self):
        for profile, rules in rule_sets():
            for q in ("GPA", "What is your cumulative GPA?", "Is your GPA above the minimum?"):
                with self.subTest(q=q):
                    self.assertEqual(workday.answer_for(q, rules), "3.543")

    def test_unclear_questions_are_left_to_the_rules(self):
        for q in ("What is your GPA? (minimum 3.0 required)", "Is your GPA below 3.0?",
                  "Is your GPA above 3.0 and your SAT above 1300?", "Was your high school GPA above 3.0?",
                  "Is your GPA at least 3.0 overall and over 3.5 in your major?", "Minimum 3.0 GPA",
                  "Is your GPA above 3.0 and are you graduating in May?"):
            with self.subTest(q=q):
                self.assertIsNone(gpa_cutoff.cutoff(q))

    def test_major_gpa_and_no_gpa(self):
        _, rules = next(rule_sets(major_gpa="3.9"))
        self.assertEqual(workday.answer_for("Is your major GPA above 3.75?", rules), "Yes")
        self.assertEqual(workday.answer_for("Is your major GPA above 3.9?", rules), "No")
        self.assertEqual(workday.answer_for("Is your major GPA at least 3.9?", rules), "Yes")
        self.assertIsNone(gpa_cutoff.rule("Is your GPA above 3.0?", generic.rules_for({})))

    def test_invalid_gpa_falls_back(self):
        q = "Is your GPA above 3.5?"
        for mine in ("not-a-gpa", "NaN", "Infinity", "-0.1"):
            with self.subTest(mine=mine):
                self.assertIsNone(gpa_cutoff.rule(q, generic.rules_for({"gpa": mine})))

    def test_typed_text_rules_keep_the_number(self):
        text_rules = [{"match": "gpa", "answer": "3.54"}]
        self.assertEqual(workday.answer_for("Is your GPA above 3.0?", text_rules), "3.54")

    def test_workday_application_guard_keeps_never_answer_ahead_of_gpa(self):
        question = "Is your GPA above 3.0?"
        for profile_first in (False, True):
            profile = {"gpa": "3.9", "profile_answers_first": profile_first,
                       "never_answer": [r"GPA above"],
                       "answers": [{"match": r"GPA", "answer": "Yes"}]}
            rules = workday.application_rules(profile)
            with self.subTest(profile_answers_first=profile_first):
                self.assertIsNone(workday.answer_for(question, rules))
                self.assertIsNone(filled.which_rule(question, rules, profile))

    def test_what_i_filled_names_the_gpa(self):
        for profile, rules in rule_sets():
            m = filled.which_rule("Is your GPA above 3.0?", rules, profile)
            self.assertEqual((m.source, m.answer), ("profile:gpa", "Yes"))


class OnAPage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()
        cls.page = cls.browser.new_page()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def test_dropdown_gets_yes_no_and_text_box_gets_the_number(self):
        self.page.set_content('<label for="a">Is your GPA above 3.6?</label><select id="a"><option value="">Select'
                              '</option><option>Yes</option><option>No</option></select>'
                              '<label for="b">GPA</label><input id="b">')
        profile = dict(BASE)
        generic.fill_selects(self.page, generic.rules_for(profile), profile)
        generic.fill_text(self.page, profile)
        self.assertEqual(self.page.input_value("#a"), "No")
        self.assertEqual(self.page.input_value("#b"), "3.543")

    def test_required_blank_fields_have_their_full_question(self):
        self.page.goto((Path(__file__).parent / "mocks" / "blank_required.html").resolve().as_uri())
        got = generic.snapshot(self.page)["blank_required"]
        self.assertEqual([g["question"] for g in got], [
            "Please choose your preferred product group for the internship.*",
            "Are you available for the full program, which runs for ten weeks over the summer, and can you attend "
            "every day of the orientation week in person at our office? *",
            "Can you start in June? *", "Preferred name *", "Degree *"])

    def test_react_select_mock(self):
        self.page.goto((Path(__file__).parent / "mocks" / "greenhouse_react_select.html").resolve().as_uri())
        self.page.wait_for_selector("#question_4")
        got = {g["question"].rstrip("*") for g in generic.snapshot(self.page)["blank_required"]}
        self.assertIn("Have you ever previously worked for Secretariat?", got)
        self.assertNotIn("Gender", got)  # optional


if __name__ == "__main__":
    unittest.main()
