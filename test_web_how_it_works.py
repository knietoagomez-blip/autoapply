"""How it works screen (Dec 2, option A): banner, 4-step track, promises, and the help slot as cards."""
import unittest

from playwright.sync_api import sync_playwright

from test_approval import Base, row


class HowItWorksTests(Base):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def open(self, width=1280):
        web = self.web(self.box([row("A", "new")]))
        page = self.browser.new_page(viewport={"width": width, "height": 900})
        self.addCleanup(page.close)
        self.errors = []
        page.on("pageerror", lambda e: self.errors.append(str(e)))
        page.goto(web.base)
        page.locator('.sidelink:has-text("How it works")').click()
        page.locator(".hiw-hero").wait_for()
        return page

    def test_steps_mark_who_does_each_one(self):
        page = self.open()
        steps = page.locator(".hiw-step")
        self.assertEqual(steps.locator("h3").all_inner_texts(), ["Find", "Fill", "Help when asked", "Check and submit"])
        self.assertEqual(steps.locator(".hiw-who").all_inner_texts(), ["Automatic", "Automatic", "You", "You"])
        self.assertEqual(page.locator(".hiw-step.you").count(), 2)
        self.assertEqual(self.errors, [])

    def test_plain_words_only(self):
        text = self.open().locator("#view").inner_text()
        for word in ("Terminal", "find_jobs.py", "apply.py", "web.py", "Chrome"):
            self.assertNotIn(word, text)
        self.assertIn("Never submits for you", text)
        self.assertIn("Stays on this computer", text)

    def test_help_cards_keep_shortcuts_report_and_add_health_check(self):
        page = self.open()
        cards = page.locator(".hiw-help > .panel")
        self.assertEqual(cards.locator("h3").all_inner_texts(), ["Keyboard shortcuts", "Health check", "Something went wrong?"])
        self.assertEqual(cards.locator(".hiw-ic").count(), 3)
        page.locator("#keysOpen").click()
        self.assertTrue(page.evaluate("document.querySelector('#keysDlg').open"))
        page.keyboard.press("Escape")
        page.locator(".hiw-help .report-open").click()
        self.assertTrue(page.evaluate("document.querySelector('#reportDlg').open"))
        page.keyboard.press("Escape")
        page.locator("#hiwDoctor").click()
        self.assertEqual(page.evaluate("S.screen"), "doctor")
        self.assertEqual(self.errors, [])

    def test_phone_width_has_no_sideways_scroll(self):
        page = self.open(width=400)
        self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), 400)
        cols = page.evaluate("getComputedStyle(document.querySelector('.hiw-track')).gridTemplateColumns.split(' ').length")
        self.assertEqual(cols, 1)


if __name__ == "__main__":
    unittest.main()
