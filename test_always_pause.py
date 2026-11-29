"""R1 always-pause: criminal, disability, salary and relatives questions (and the profile's never_answer
list) are never answered by a built-in rule, with profile_answers_first on or off. A profile rule written
about the subject still answers (except never_answer). Made-up data, mock page, no network."""
import re
import unittest
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import sync_playwright

import answers
import filled
import generic
import workday
from test_answers import CONSENT_YES, WORK_YES, SPONSOR_NEEDED

MOCK = Path(__file__).parent / "mocks" / "always_pause.html"

BASE = {"first_name": "Testy", "last_name": "Person", "email": "testy@example.com", "major": "Testing",
        "relocate": "Yes",
        "answers": [{"match": r"authori[sz]ed to work", "answer": "Yes"},
                    {"match": r"sponsorship", "answer": "No"}],
        "text_answers": [{"match": r"hobbies", "answer": "Chess"}]}


def rules(profile):
    return generic.rules_for(profile)


CRIMINAL = ["Have you ever been convicted of a felony?", "Have you been arrested or charged with a crime?",
            "Do you have a criminal record?", "Have you ever pleaded guilty to an offense?"]
DISABILITY = ["Do you have a disability?", "Voluntary self-identification of disability",
              "Please indicate if you have a disability or a handicap", "Do you have a hearing impairment?"]
SALARY = ["What are your salary expectations?", "Desired salary", "Expected compensation", "Desired hourly rate",
          "What is your expected pay rate?", "Minimum hourly wage you would accept"]
RELATIVES = ["Do you have any relatives currently employed by Example Bank?",
             "Are you related to anyone who works here?",
             "Do you have a family member working for the firm?",
             "Is your spouse or domestic partner employed by our company?"]
NOT_PAUSED = ["How did you hear about us?", "With or without reasonable accommodation, can you perform the essential functions of this job?",
              "Who referred you?", "Last name / family name", "Family name", "Background check consent",
              "Are you seeking a paid internship?", "Are you willing to relocate?", "Will you need sponsorship?",
              "What is your GPA?", "Preferred name", "School", "Do you consent to a background check?",
              "Are you legally authorized to work in the United States?"]


class Categories(unittest.TestCase):
    def test_each_category_matches(self):
        for kind, qs in (("criminal", CRIMINAL), ("disability", DISABILITY), ("salary", SALARY),
                         ("relatives", RELATIVES)):
            for q in qs:
                with self.subTest(q=q):
                    self.assertEqual(answers.pause_kind(q), kind)

    def test_false_positives(self):
        for q in NOT_PAUSED + WORK_YES + SPONSOR_NEEDED + CONSENT_YES:
            with self.subTest(q=q):
                self.assertIsNone(answers.pause_kind(q, answers.guard([], {})))

    def test_wrapped_question_reads_as_one_line(self):
        self.assertEqual(answers.pause_kind("Do you have\n a  disability?"), "disability")

    def test_never_answer_and_allow_auto(self):
        profile = {"never_answer": ["security clearance"], "allow_auto": ["salary"]}
        rs = answers.guard([], profile)
        self.assertEqual(answers.pause_kind("Do you hold a Security Clearance?", rs), "never_answer")
        self.assertIsNone(answers.pause_kind("Desired salary", rs))
        self.assertEqual(answers.pause_kind("Do you have a disability?", rs), "disability")

    def test_settings_validation(self):
        for bad in ({"never_answer": ["(unclosed"]}, {"never_answer": "clearance"}, {"never_answer": [3]},
                    {"never_answer": [""]}, {"allow_auto": ["pay"]}, {"allow_auto": "salary"}):
            with self.subTest(bad=bad), self.assertRaises(ValueError) as cm:
                answers.guard_settings(bad)
            self.assertIn("profile.yaml", str(cm.exception))
        self.assertEqual(answers.guard_settings({}), ([], set()))
        self.assertEqual(answers.guard_settings({"never_answer": None, "allow_auto": None}), ([], set()))

    def test_guard_types(self):
        self.assertIsInstance(answers.guard([], {}), answers.Classic)
        on = answers.guard([], {"profile_answers_first": True})
        self.assertIsInstance(on, answers.ProfileFirst)
        self.assertNotIsInstance(on, answers.Classic)
        self.assertTrue(answers.profile_first(on))
        self.assertFalse(answers.profile_first(answers.guard([], {})))


class Finding(unittest.TestCase):
    def profile(self, on, **extra):
        return {**BASE, **({"profile_answers_first": True} if on else {}), **extra}

    def test_no_builtin_or_broad_rule_answers_a_category(self):
        for on in (False, True):
            broad = {"match": r"have you ever|do you have|are you|what is|what are",
                     "answer": "No"}
            rs = rules(self.profile(on, answers=[broad] + BASE["answers"]))
            for q in CRIMINAL[:1] + DISABILITY[:1] + SALARY[:2] + RELATIVES[:1]:
                with self.subTest(on=on, q=q):
                    self.assertIsNone(answers.find(q, rs))
                    self.assertTrue(answers.needs_person(q, rs))

    def test_a_rule_about_the_subject_answers(self):
        mine = [{"match": "salary", "answer": "Open"}, {"match": "disabilit", "answer": "No"},
                {"match": "relative", "answer": "No"}, {"match": "convicted", "answer": "No"}]
        for on in (False, True):
            rs = rules(self.profile(on, answers=mine))
            for q, a in (("What are your salary expectations?", "Open"), ("Do you have a disability?", "No"),
                         (RELATIVES[0], "No"), (CRIMINAL[0], "No")):
                with self.subTest(on=on, q=q):
                    self.assertEqual(workday.answer_for(q, rs), a)
                    self.assertFalse(answers.needs_person(q, rs))

    def test_never_answer_beats_a_matching_rule(self):
        for on in (False, True):
            rs = rules(self.profile(on, never_answer=["security clearance"],
                                    answers=[{"match": "clearance", "answer": "No"}]))
            q = "Do you hold a security clearance?"
            self.assertIsNone(answers.find(q, rs))
            self.assertTrue(answers.needs_person(q, rs))

    def test_allow_auto_lets_a_rule_answer_again(self):
        broad = {"match": r"what are your", "answer": "Open"}
        for on in (False, True):
            q = "What are your salary expectations?"
            held = rules(self.profile(on, answers=[broad]))
            self.assertIsNone(answers.find(q, held))
            free = rules(self.profile(on, answers=[broad], allow_auto=["salary"]))
            self.assertEqual(workday.answer_for(q, free), "Open")

    def test_classic_equals_plain_first_match_for_ordinary_questions(self):
        questions = (WORK_YES + SPONSOR_NEEDED + CONSENT_YES + [
            "Are you willing to relocate?", "Preferred name", "How did you hear about us?",
            "Have you previously applied to our company?", "Were you referred by a current employee?",
            "Expected graduation year", "School", "Undergraduate major", "What is your GPA?",
            "Do you have a PwC independent accounting firm relationship?", "Last name", "Phone",
            "Are you 18 years of age or older?", "Gender", "Veteran status", "Pronouns"])
        self.assertGreaterEqual(len(questions), 20)
        profile = {**BASE, "gpa": "3.5", "grad_year": 2028}
        plain = workday.rules_for(profile)
        classic = answers.guard(list(plain), profile)
        for q in questions:
            expected = next((r for r in plain if re.search(r["match"], q, re.I | re.M)), None)
            with self.subTest(q=q):
                self.assertIs(answers.find(q, classic), expected)
                self.assertEqual(workday.answer_for(q, classic), None if expected is None else str(expected["answer"]))
                self.assertFalse(answers.needs_person(q, classic))

    def test_which_rule_mirrors_answer_for_in_classic(self):
        profile = {**BASE, "answers": BASE["answers"] + [{"match": "salary", "answer": "Open"}]}
        rs = rules(profile)
        for q in ("Are you authorized to work in the United States?", "Will you require sponsorship?",
                  "What are your salary expectations?", "Do you have a disability?", "Are you willing to relocate?",
                  "Do you hold a quantum license?"):
            with self.subTest(q=q):
                m = filled.which_rule(q, rs, profile)
                ans = workday.answer_for(q, rs)
                self.assertEqual(None if m is None else m.answer, ans)
        self.assertTrue(filled.which_rule("What are your salary expectations?", rs, profile).source.startswith("answers:"))
        self.assertTrue(filled.which_rule("Are you willing to relocate?", rs, profile).source.startswith("builtin:"))

    def test_hold_reasons(self):
        answers.reset()
        rs = rules(self.profile(False, never_answer=["clearance"]))
        asked = []
        for q in ("Do you hold a clearance?", "Do you have a disability?", "Desired salary", RELATIVES[0], CRIMINAL[0]):
            self.assertTrue(answers.needs_person(q, rs))
            answers.hold(q)
        answers.ask_held(None, lambda pg, msg: asked.append(msg), lambda: "s")
        msg = asked[0]
        self.assertIn("These questions need your own answer:", msg)
        for reason in ("on your never-answer list", "disability", "salary", "relatives at the firm", "criminal history"):
            self.assertIn(f"({reason})", msg)
        self.assertIn("DON'T click Next or Submit", msg)
        answers.reset()


Q_FIELDS = ("s", "r", "t", "a")  # select, radio, text, textarea


class Page(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def run_page(self, on, **extra):
        answers.reset()
        profile = {**BASE, **({"profile_answers_first": True} if on else {}), **extra}
        page = self.browser.new_page()
        page.set_default_timeout(5000)
        self.addCleanup(page.close)
        page.goto(MOCK.as_uri())
        pauses = []
        rs = rules(profile)
        with patch.object(generic, "pause", lambda pg, msg: pauses.append(msg)), \
                patch.object(workday, "pause", lambda pg, msg: pauses.append(msg)):
            for _ in range(2):
                generic.fill_all(page, profile, rs, set())
        return self.read(page), pauses

    def read(self, page):
        return page.evaluate("""() => {
          const out = {};
          document.querySelectorAll('.group').forEach(g => { const k = g.dataset.kind;
            out[k] = {s: g.querySelector('select').value,
                      r: (g.querySelector('input[type=radio]:checked') || {}).value || '',
                      t: g.querySelector('input[type=text]').value, a: g.querySelector('textarea').value}; });
          return out; }""")

    def assertEmpty(self, vals, kind):
        self.assertEqual(vals[kind], {"s": "", "r": "", "t": "", "a": ""}, kind)

    def test_categories_held_in_one_pause_ordinary_filled(self):
        for on in (False, True):
            with self.subTest(on=on):
                vals, pauses = self.run_page(on, never_answer=["security clearance"])
                self.assertEqual(vals["ordinary"], {"s": "Yes", "r": "No", "t": "Testing", "a": "Chess"})
                for kind in ("criminal", "disability", "salary", "relatives", "never"):
                    self.assertEmpty(vals, kind)
                own = [p for p in pauses if "need your own answer" in p]
                self.assertEqual(len(own), 1, pauses)
                for text in ("convicted of a felony", "have a disability", "salary expectations", "relatives currently",
                             "security clearance"):
                    self.assertIn(text, own[0])
                for reason in ("criminal history", "disability", "salary", "relatives at the firm",
                               "on your never-answer list"):
                    self.assertIn(f"({reason})", own[0])

    def test_profile_rule_about_the_subject_fills_it(self):
        rule = {"match": "salary", "answer": "Open"}
        for on in (False, True):
            with self.subTest(on=on):
                vals, pauses = self.run_page(on, answers=BASE["answers"] + [rule],
                                             text_answers=BASE["text_answers"] + [rule])
                self.assertEqual(vals["salary"], {"s": "Open", "r": "Open", "t": "Open", "a": "Open"})
                self.assertEmpty(vals, "criminal")
                self.assertFalse(any("salary" in p for p in pauses), pauses)

    def test_broad_rule_does_not_answer_criminal(self):
        rule = {"match": "have you ever", "answer": "No"}
        for on in (False, True):
            with self.subTest(on=on):
                vals, pauses = self.run_page(on, answers=BASE["answers"] + [rule],
                                             text_answers=BASE["text_answers"] + [rule])
                self.assertEmpty(vals, "criminal")
                self.assertTrue(any("convicted of a felony" in p for p in pauses))

    def test_never_answer_held_even_with_a_matching_rule(self):
        rule = {"match": "clearance", "answer": "No"}
        for on in (False, True):
            with self.subTest(on=on):
                vals, pauses = self.run_page(on, never_answer=["security clearance"],
                                             answers=BASE["answers"] + [rule],
                                             text_answers=BASE["text_answers"] + [rule])
                self.assertEmpty(vals, "never")
                self.assertTrue(any("security clearance" in p for p in pauses))

    def test_allow_auto_salary(self):
        rule = {"match": "salary", "answer": "Open"}
        for on in (False, True):
            with self.subTest(on=on):
                vals, pauses = self.run_page(on, allow_auto=["salary", "criminal", "disability", "relatives"],
                                             answers=BASE["answers"] + [{"match": r"what are your", "answer": "Open"}])
                self.assertEqual(vals["salary"]["s"], "Open")
                self.assertFalse(any("salary" in p for p in pauses))


if __name__ == "__main__":
    unittest.main()
