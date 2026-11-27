"""T22: rich-text essay boxes and multi-select tag boxes (richtext.py). Made-up values. Page: mocks/rich_tags.html
(react-select isMulti from mocks/rich_tags.jsx, a type-and-Enter tag box, contenteditable editors, a TinyMCE-style iframe)."""
import pathlib
import unittest

from playwright.sync_api import sync_playwright

import essays
import generic
import richtext

MOCK = (pathlib.Path(__file__).parent / "mocks" / "rich_tags.html").as_uri()
PROFILE = {
    "first_name": "Test", "last_name": "User",
    "skills": ["Excel", "Python", "Underwater Basket Weaving"],
    "languages": [{"language": "Spanish", "level": "highest"}, {"language": "French", "level": "highest"}],
    "locations_ranked": "New York; Chicago",
    "coursework": "Corporate Finance, Accounting I",
    "essays": [
        {"keywords": ["interested"], "answer": "I like markets.\n\nAnd I like people."},
        {"keywords": ["leadership"], "answer": "I led a club."},
        {"match": "cover letter", "answer": "Dear team, I am applying."},
    ],
}


class Values(unittest.TestCase):
    def test_split(self):
        self.assertEqual(richtext.split_values("A; B, C"), ["A", "B", "C"])
        self.assertEqual(richtext.split_values([{"language": "Spanish"}, "French", ""]), ["Spanish", "French"])
        self.assertEqual(richtext.split_values(None), [])

    def test_labels(self):
        self.assertEqual(richtext.multi_values("Skills*", PROFILE)[1], "skills")
        self.assertEqual(richtext.multi_values("Which offices are you interested in?", PROFILE)[0], ["New York", "Chicago"])
        self.assertEqual(richtext.multi_values("Hobbies", PROFILE), ([], None))
        self.assertEqual(richtext.multi_values("Do you have the skills to succeed here? Explain.", PROFILE), ([], None))
        self.assertEqual(richtext.multi_values("Skills", {}), ([], None))  # blank profile = no change


class Page(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def setUp(self):
        essays.reset()
        self.page = self.browser.new_page()
        self.page.goto(MOCK)
        self.page.wait_for_selector("#skills")

    def tearDown(self):
        self.page.close()

    def test_multi_select(self):
        p = dict(PROFILE)
        generic.fill_react_selects(self.page, p, generic.rules_for(p))
        chosen = self.page.evaluate("window.chosen")
        self.assertEqual(chosen.get("skills"), ["Excel", "Python"])  # the made-up skill isn't listed: skipped
        self.assertEqual(chosen.get("langs"), ["Spanish", "French"])
        self.assertEqual(chosen.get("offices"), ["New York", "Chicago"])

    def test_tag_box(self):
        richtext.fill_tag_inputs(self.page, PROFILE, generic.LABEL_JS)
        tags = self.page.eval_on_selector_all("#cw .tag", "els => els.map(e => e.textContent)")
        self.assertEqual(tags, ["Corporate Finance", "Accounting I"])
        self.assertEqual(self.page.eval_on_selector_all("#hb .tag", "els => els.length"), 0)  # no matching key
        generic.fill_text(self.page, PROFILE)  # must not type "Corporate Finance; Accounting I" into the emptied box
        self.assertEqual(self.page.input_value("#cw-input"), "")

    def test_plain_box_not_a_tag_box(self):
        self.page.set_content('<div class="stage-two"><label for="sk">Skills</label><input id="sk" name="sk"></div>')
        richtext.fill_tag_inputs(self.page, PROFILE, generic.LABEL_JS)
        self.assertEqual(self.page.input_value("#sk"), "")
        generic.fill_text(self.page, PROFILE)
        self.assertEqual(self.page.input_value("#sk"), "Excel; Python; Underwater Basket Weaving")

    def test_rich_text(self):
        filled = richtext.fill_rich(self.page, lambda l, n: generic.rich_answer(l, n, PROFILE))
        why = self.page.inner_text("#why")
        self.assertIn("I like markets.", why)
        self.assertIn("And I like people.", why)
        self.assertEqual(self.page.inner_text("#lead").strip(), "I led a club.")
        self.assertEqual(self.page.inner_text("#else").strip(), "I already wrote this.")  # filled boxes kept
        body = self.page.frame_locator("#mce").locator("body").inner_text()
        self.assertEqual(body.strip(), "Dear team, I am applying.")
        self.assertEqual(len(filled), 3)

    def test_unknown_essay_held(self):
        p = {**PROFILE, "essays": [{"keywords": ["nothing-matches"], "answer": "x"}]}
        richtext.fill_rich(self.page, lambda l, n: generic.rich_answer(l, n, p))
        self.assertEqual(self.page.inner_text("#why").strip(), "")
        self.assertTrue(any("interested in this internship" in q for q in essays.HELD))

    def test_no_essays_no_change(self):
        richtext.fill_rich(self.page, lambda l, n: generic.rich_answer(l, n, {"first_name": "Test"}))
        self.assertEqual(self.page.inner_text("#why").strip(), "")
        self.assertEqual(essays.HELD, [])


if __name__ == "__main__":
    unittest.main()
