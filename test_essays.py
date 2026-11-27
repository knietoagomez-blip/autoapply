"""T6: saved essay answers (essays.py) on a mock form, with made-up essays.
Runs headless with its own browser. Run: python test_essays.py"""
import unittest
from pathlib import Path

import yaml
from playwright.sync_api import sync_playwright

import essays
import generic

HERE = Path(__file__).parent
MOCK = (HERE / "mocks" / "essays.html").resolve().as_uri()
EXAMPLE = yaml.safe_load((HERE / "profile.example.yaml").read_text())
WHY = ("I have wanted to work in markets since my first finance class. "
       "Your training program and the desk rotation are the reasons I applied. "
       "I bring strong Excel skills and a habit of reading the tape every morning.")
ME = " ".join(["word"] * 150) + "."
CHALLENGE = "I rebuilt a club budget after we lost our sponsor. It taught me to plan for the worst case early."
ESSAYS = [{"keywords": ["why", "interest"], "answer": WHY, "short": "Markets have been my goal since my first finance class."},
          {"keywords": ["tell us about yourself"], "answer": ME},
          {"match": "challenge|obstacle", "answer": CHALLENGE}]
PROFILE = dict(EXAMPLE, first_name="Test", essays=ESSAYS)


class Unit(unittest.TestCase):
    def test_example_has_no_essays(self):
        self.assertEqual(EXAMPLE["essays"], [])
        self.assertEqual(essays.configured(EXAMPLE), [])

    def test_all_keywords_must_match(self):
        self.assertIs(essays.find("Why are you interested in us?", PROFILE), ESSAYS[0])
        self.assertIsNone(essays.find("Why this city?", PROFILE))  # "interest" missing

    def test_most_keywords_win(self):
        p = dict(EXAMPLE, essays=[{"keywords": ["why"], "answer": "a"},
                                  {"keywords": ["why", "firm"], "answer": "b"}])
        self.assertEqual(essays.answer_for("Why our firm?", p), "b")
        self.assertEqual(essays.answer_for("Why finance?", p), "a")

    def test_limits(self):
        self.assertEqual(essays.limits("In 250 words or less, why us?"), (None, 250))
        self.assertEqual(essays.limits("Max 1,000 characters", "800"), (800, None))
        self.assertEqual(essays.limits("Tell us 0/500 characters", None), (500, None))

    def test_trim_ends_on_sentence(self):
        out = essays.trim(WHY, chars=140)
        self.assertLessEqual(len(out), 140)
        self.assertTrue(out.endswith("."), out)

    def test_trim_words(self):
        self.assertEqual(len(essays.trim(ME, words=100).split()), 100)

    def test_short_used_when_full_too_long(self):
        self.assertEqual(essays.answer_for("Why are you interested? (100 characters)", PROFILE),
                         ESSAYS[0]["short"])

    def test_looks_like_essay(self):
        self.assertTrue(essays.looks_like_essay("What would you change about our industry?"))
        self.assertFalse(essays.looks_like_essay("Comments"))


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
        paused = []
        real_pause = generic.pause
        generic.pause = lambda page, msg: paused.append(msg)
        try:
            essays.reset()
            page = self.browser.new_page()
            page.goto(MOCK)
            for _ in range(2):  # apply_generic calls fill_all twice
                generic.fill_all(page, profile, generic.rules_for(profile), set())
            values = page.evaluate("() => Object.fromEntries([...document.querySelectorAll('textarea')].map(e => [e.id, e.value]))")
            page.close()
        finally:
            generic.pause = real_pause
        return values, paused

    def test_essays_filled_and_trimmed(self):
        v, _ = self.run_form(PROFILE)
        self.assertEqual(v["why"], WHY)
        self.assertEqual(len(v["me"].split()), 100)
        self.assertLessEqual(len(v["lim"]), 60)
        self.assertEqual(v["lim"], ESSAYS[0]["short"])  # the full answer is over 60 characters
        self.assertLessEqual(len(v["cnt"]), 80)
        self.assertTrue(v["cnt"].startswith("I rebuilt a club budget"))
        self.assertTrue(v["hrs"])  # built-in job hours still wins over essays
        self.assertEqual(v["cmt"], "")

    def test_unmatched_essay_pauses_once(self):
        v, paused = self.run_form(PROFILE)
        self.assertEqual(v["none"], "")
        self.assertEqual(len(paused), 1)
        self.assertIn("What would you change about our industry?", paused[0])
        self.assertNotIn("Comments", paused[0])

    def test_no_essays_means_no_pause_and_no_change(self):
        v, paused = self.run_form(dict(EXAMPLE, first_name="Test"))
        self.assertEqual(paused, [])
        for box in ("why", "me", "lim", "cnt", "none", "cmt"):
            self.assertEqual(v[box], "", box)


if __name__ == "__main__":
    unittest.main()
