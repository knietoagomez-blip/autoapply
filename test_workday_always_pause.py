"""R1 on Workday: criminal history, disability, salary, relatives and the never_answer list are only ever the
person's own answer. Mock page, made-up values, headless. Run: python test_workday_always_pause.py"""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import sync_playwright

import workday

MOCK = (Path(__file__).parent / "mocks" / "workday_pause.html").resolve().as_uri()
# broad rules that would answer the sensitive questions if nothing guarded them
BROAD = [{"match": r"widgets|travel|felony\b|employed|expectations|visa|commuting", "answer": "No"}]
PROFILE = {"first_name": "Test", "last_name": "Person", "city": "Newark", "state": "New Jersey", "grad_year": 2028,
           "grad_month": "May", "pronouns": "They/Them", "never_answer": ["visa"],
           "answers": [{"match": "enjoy building widgets", "answer": "Yes"}, {"match": "willing to travel", "answer": "Yes"}]}
HELD = ("salary expectations", "convicted of a felony", "relatives currently employed", "visa sponsorship")


class WorkdayAlwaysPause(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def run_steps(self, profile):
        """The real apply_workday and fill_page up to the mock's Submit button, which is never clicked."""
        page = self.browser.new_page()
        self.addCleanup(page.close)
        page.goto(MOCK)
        pauses = []

        def start(page, url):
            workday.JOB["location"] = "Newark, NJ"  # as start_application sets it

        with tempfile.TemporaryDirectory() as folder, patch.object(workday.paths.ACTIVE, "dir", Path(folder)), \
                patch.object(workday, "start_application", start), patch.object(workday, "authenticate"), \
                patch.object(workday, "check_review"), patch.object(workday, "dump_page"), \
                patch.object(workday, "pause", lambda page, msg: pauses.append(msg)):
            workday.apply_workday(page, "https://example.com/job",
                                  {**profile, "resume_path": str(Path(folder) / "none.pdf")})
        self.assertIsNone(page.evaluate("() => document.body.dataset.submitted || null"))
        got = {i: page.locator(f"#{i}").inner_text() for i in ("salary", "visa", "widgets", "commute")}
        got.update({n: page.evaluate("n => (document.querySelector(`input[name=${n}]:checked`) || {}).id || ''", n)
                    for n in ("crime", "rel", "travel")})
        got.update({i: page.locator(f"#{i}").input_value() for i in ("gm", "gy", "pronouns", "referral")})
        asked = [m for m in pauses if m.startswith("These questions need your own answer")]
        return got, asked, pauses

    def test_held_in_one_pause_and_everything_else_filled(self):
        for on in (False, True):
            with self.subTest(profile_answers_first=on):
                got, asked, _ = self.run_steps({**PROFILE, "profile_answers_first": on,
                                                "answers": PROFILE["answers"] + BROAD})
                self.assertEqual((got["salary"], got["visa"], got["rel"]), ("Select One", "Select One", ""), got)
                self.assertEqual((got["widgets"], got["travel"], got["pronouns"], got["gm"], got["gy"]),
                                 ("Yes", "travel-yes", "They/Them", "05", "2028"), got)
                self.assertEqual(len(asked), 1, asked)
                for words in ("salary expectations", "relatives currently employed", "visa sponsorship"):
                    self.assertIn(words, asked[0])

    def test_all_held_without_a_rule_about_the_subject(self):
        for on in (False, True):
            with self.subTest(profile_answers_first=on):
                got, asked, _ = self.run_steps({**PROFILE, "profile_answers_first": on})
                self.assertEqual((got["salary"], got["visa"], got["crime"], got["rel"]),
                                 ("Select One", "Select One", "", ""), got)
                self.assertEqual(len(asked), 1, asked)
                for words in HELD:
                    self.assertIn(words, asked[0])

    def test_a_rule_about_the_subject_answers_it(self):
        mine = PROFILE["answers"] + [{"match": "salary", "answer": "Negotiable"}]
        for on in (False, True):
            with self.subTest(profile_answers_first=on):
                got, asked, _ = self.run_steps({**PROFILE, "profile_answers_first": on, "answers": mine})
                self.assertEqual(got["salary"], "Negotiable")
                self.assertNotIn("salary", asked[0])

    def test_allow_auto_switches_a_category_off(self):
        got, asked, _ = self.run_steps({**PROFILE, "allow_auto": ["salary"],
                                        "answers": PROFILE["answers"] + [{"match": "expectations", "answer": "Negotiable"}]})
        self.assertEqual(got["salary"], "Negotiable")

    def test_never_answer_covers_the_fillers_that_dont_use_rules(self):
        got, asked, _ = self.run_steps({**PROFILE, "never_answer": ["commuting", "graduate", "pronouns"]})
        self.assertEqual((got["commute"], got["gm"], got["gy"], got["pronouns"]), ("Select One", "", "", ""), got)
        self.assertEqual(len(asked), 1, asked)
        for words in ("commuting distance", "expect to graduate", "Pronouns"):
            self.assertIn(words, asked[0])

    def test_without_never_answer_those_fillers_work_as_before(self):
        got, _, _ = self.run_steps({**PROFILE, "never_answer": []})
        self.assertEqual((got["commute"], got["gm"], got["pronouns"]), ("Yes", "05", "They/Them"), got)

    def test_referral_boxes_are_held_only_with_profile_answers_first(self):
        for on, held in ((False, False), (True, True)):
            with self.subTest(profile_answers_first=on):
                got, asked, _ = self.run_steps({**PROFILE, "profile_answers_first": on})
                self.assertEqual(got["referral"], "")
                self.assertEqual("who referred you" in asked[0], held, asked[0])


if __name__ == "__main__":
    unittest.main()
