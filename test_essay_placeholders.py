"""R10: {firm} {desk} {location} {title} in saved answers. Headless, mock page, made-up data.
Run: python test_essay_placeholders.py"""
import unittest
from pathlib import Path

import yaml
from playwright.sync_api import sync_playwright

import essays
import generic
import placeholders

HERE = Path(__file__).parent
MOCK = (HERE / "mocks" / "placeholders.html").resolve().as_uri()
EXAMPLE = yaml.safe_load((HERE / "profile.example.yaml").read_text())
JOB = {"firm": " Acme Capital ", "desk": "Leveraged Finance", "location": "Chicago, IL", "title": "Summer Analyst"}


class Unit(unittest.TestCase):
    def setUp(self):
        placeholders.set_job(JOB)

    def tearDown(self):
        placeholders.clear()

    def test_all_four_names(self):
        t, why = placeholders.fill("{title} at {firm}, {desk}, {location}")
        self.assertEqual((t, why), ("Summer Analyst at Acme Capital, Leveraged Finance, Chicago, IL", None))

    def test_unknown_name(self):
        t, why = placeholders.fill("Salary {salary}")
        self.assertIsNone(t)
        self.assertIn("salary", why)

    def test_blank_value(self):
        placeholders.set_job(dict(JOB, desk="  "))
        t, why = placeholders.fill("The {desk} team")
        self.assertIsNone(t)
        self.assertIn("desk", why)

    def test_no_job(self):
        placeholders.clear()
        t, why = placeholders.fill("Join {firm}")
        self.assertIsNone(t)
        self.assertIsNotNone(why)

    def test_escapes(self):
        self.assertEqual(placeholders.fill("Type {{firm}} for {firm}")[0], "Type {firm} for Acme Capital")
        self.assertEqual(placeholders.fill("{{firm}}")[0], "{firm}")

    def test_no_placeholder_untouched(self):
        for text in ("Plain answer.", "json {{\"a\": 1}} here", "a { b } c", "{}", "}}{{"):
            self.assertFalse(placeholders.has(text), text)
            self.assertEqual(placeholders.fill(text), (text, None))

    def test_value_is_not_rescanned(self):
        placeholders.set_job(dict(JOB, firm="{desk} Co"))
        self.assertEqual(placeholders.fill("{firm}")[0], "{desk} Co")


class EssayUnit(unittest.TestCase):
    def tearDown(self):
        placeholders.clear()
        essays.reset()

    def profile(self, **kw):
        e = {"keywords": ["why", "team"], "answer": "I want to join {firm} and the {desk} desk because markets are my goal.",
             "short": "Excited about {firm}."}
        e.update(kw)
        return dict(EXAMPLE, essays=[e])

    def test_substituted(self):
        placeholders.set_job(JOB)
        self.assertEqual(essays.answer_for("Why this team?", self.profile()),
                         "I want to join Acme Capital and the Leveraged Finance desk because markets are my goal.")

    def test_short_chosen_after_substitution(self):
        # raw text is 60 chars, filled text is longer than the box: short must win
        p = self.profile(answer="Join {firm} {desk}. Yes.", short="Hi {firm}.")
        placeholders.set_job(dict(JOB, firm="A Very Long Firm Name Holdings Limited"))
        self.assertLessEqual(len("Join {firm} {desk}. Yes."), 30)
        self.assertEqual(essays.answer_for("Why this team? (30 characters)", p), "Hi A Very Long Firm Name")
        self.assertLessEqual(len(essays.answer_for("Why this team? (30 characters)", p)), 30)

    def test_failure_returns_none_with_reason(self):
        placeholders.set_job(dict(JOB, desk=""))
        self.assertIsNone(essays.answer_for("Why this team?", self.profile()))
        self.assertIn("desk", essays.problem("Why this team?"))

    def test_no_placeholder_unchanged(self):
        p = dict(EXAMPLE, essays=[{"keywords": ["why"], "answer": "Plain {{x}} text."}])
        self.assertEqual(essays.answer_for("Why?", p), "Plain {{x}} text.")


PROFILE = dict(EXAMPLE, first_name="Test",
               text_answers=[{"match": "salary", "answer": "Open for the {firm} program."}],
               essays=[{"keywords": ["why", "team"], "answer": "The {desk} desk in {location} fits me."},
                       {"keywords": ["fit", "desk"], "answer": "My {title} plan: {{firm}} first, then {desk}."}])


class Form(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def run_form(self, job, profile=PROFILE):
        paused = []
        real_pause = generic.pause
        generic.pause = lambda page, msg: paused.append(msg)
        try:
            essays.reset()
            placeholders.set_job(job)
            page = self.browser.new_page()
            page.goto(MOCK)
            for _ in range(2):
                generic.fill_all(page, profile, generic.rules_for(profile), set())
            v = page.evaluate("() => ({text: document.getElementById('why_us').value, area: document.getElementById('team').value,"
                              " now: document.getElementById('now').value, rich: document.getElementById('rich').innerText.trim()})")
            page.close()
        finally:
            generic.pause = real_pause
            placeholders.clear()
        return v, paused

    def test_filled(self):
        v, paused = self.run_form(JOB)
        self.assertEqual(v["text"], "Open for the Acme Capital program.")
        self.assertEqual(v["area"], "The Leveraged Finance desk in Chicago, IL fits me.")
        self.assertEqual(v["rich"], "My Summer Analyst plan: {firm} first, then Leveraged Finance.")
        self.assertNotIn("{desk}", v["area"])
        self.assertEqual(paused, [])

    def test_missing_desk_held_once(self):
        v, paused = self.run_form(dict(JOB, desk=""))
        self.assertEqual(v["area"], "")
        self.assertEqual(v["rich"], "")
        self.assertEqual(v["text"], "Open for the Acme Capital program.")
        self.assertEqual(len(paused), 1, paused)
        self.assertIn("Why do you want to join this team", paused[0])
        self.assertIn("desk", paused[0])

    def test_held_text_answer_gets_no_fallback(self):
        # a text_answers rule with {desk} matches; the essay for "why ... team" would also fit the box,
        # but a held box must stay empty (never filled by a later fallback)
        prof = dict(PROFILE, text_answers=PROFILE["text_answers"] + [{"match": "why now", "answer": "The {desk} desk, now."}],
                    essays=[{"keywords": ["why", "now"], "answer": "A plain saved essay."}] + PROFILE["essays"])
        v, _ = self.run_form(JOB, prof)
        self.assertEqual(v["now"], "The Leveraged Finance desk, now.")
        v, paused = self.run_form(dict(JOB, desk=""), prof)
        self.assertEqual(v["now"], "")
        self.assertTrue(any("why now" in m.lower() for m in paused), paused)


if __name__ == "__main__":
    unittest.main()
