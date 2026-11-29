"""iCIMS job-specific questions: "— Make a Selection —" counts as empty, and the
"What year did you (or will you) graduate" dropdown gets grad_year. Made-up values."""
import unittest
from pathlib import Path

from playwright.sync_api import sync_playwright

import generic

MOCK = Path(__file__).parent / "mocks" / "icims_questions.html"
PROFILE = {"first_name": "Test", "last_name": "User", "email": "test@example.com", "grad_year": 2028,
           "answers": [{"match": r"sponsorship|visa", "answer": "No"},
                       {"match": r"authori[sz]ed to work", "answer": "Yes"}]}


class Placeholder(unittest.TestCase):
    def test_empty_texts(self):
        for t in ("", "Select...", "Please choose", "-- Select --", "— Make a Selection —", "– Make a choice –",
                  "Make a selection"):
            self.assertTrue(generic.PLACEHOLDER.match(t), t)
        for t in ("2028", "Yes", "No", "Other"):
            self.assertFalse(generic.PLACEHOLDER.match(t), t)

    def test_grad_year_rule(self):
        rules = generic.rules_for(PROFILE)
        q = "What year did you (or will you) graduate from your most recent degree program?*"
        self.assertEqual(generic.answer_for(q, rules), "2028")
        self.assertEqual(generic.answer_for("Expected graduation year", rules), "2028")
        self.assertIsNone(generic.answer_for("What year did you start working?", rules))
        self.assertNotIn(generic.GRAD_YEAR_Q, [r["match"] for r in generic.rules_for({"first_name": "A"})])


class Page(unittest.TestCase):
    def test_fills_selects(self):
        with sync_playwright() as p:
            b = p.chromium.launch()
            page = b.new_page()
            page.goto(MOCK.as_uri())
            generic.fill_selects(page, generic.rules_for(PROFILE), PROFILE)
            text = lambda i: page.eval_on_selector(f"#{i}", "s => s.options[s.selectedIndex].text")
            self.assertEqual(text("Q20"), "2028")
            self.assertEqual(text("Q15"), "Yes")
            self.assertEqual(text("Q19"), "No")
            b.close()


if __name__ == "__main__":
    unittest.main()
