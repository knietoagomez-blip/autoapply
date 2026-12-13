"""M4: the Firms screen opens the interview prep dialog, a draft shows, Copy works; the Overview lists thank-you notes."""
import os
import shutil
import unittest
from datetime import date, timedelta

from playwright.sync_api import sync_playwright

import firm_notes
from test_approval import Base, REPO, row, echo_page_problems

os.environ["HANDSOFF_NO_NEWS"] = "1"
os.environ["HANDSOFF_NO_AI"] = "1"  # a fixed fake draft, never the network


class PrepScreen(Base):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def open(self, screen):
        self.b = self.box([row("Example Capital", "submitted", desk="Investment Banking")])
        shutil.copy(REPO / "prep_technicals.yaml", self.b.root / "prep_technicals.yaml")  # the sandbox copies *.py only
        yesterday = (date.today() - timedelta(days=1)).isoformat()
        firm_notes.save(self.b.person, "Example Capital", {"interviews": [{"date": yesterday, "note": "Round 1"}], "notes": "Ask about deal flow"})
        w = self.web(self.b)
        ctx = self.browser.new_context(permissions=["clipboard-read", "clipboard-write"])
        self.addCleanup(ctx.close)
        page = ctx.new_page()
        echo_page_problems(page, self)
        self.errors = []
        page.on("pageerror", lambda e: self.errors.append(str(e)))
        page.goto(w.base)
        if screen == "firms":
            page.locator('#nav [data-s="firms"]').click()
            page.locator("#firmList").wait_for()
        return page

    def test_dialog_opens_from_firms_and_draft_copies(self):
        page = self.open("firms")
        page.locator('#firmList [data-firm-key="example capital"]').click()
        page.locator("[data-prep-open]").click()
        dlg = page.locator("#prepDlg")
        dlg.locator("#prepTitle", has_text="Interview prep: Example Capital").wait_for()
        text = dlg.inner_text()
        for part in ("Technicals by desk", "Behavioral", "Ask about deal flow", "Review and edit before using. HandsOff never sends this."):
            self.assertIn(part, text)
        dlg.locator("[data-prep-check]").first.check()
        page.reload()
        self.assertIn("aa_prep_example capital", page.evaluate("Object.keys(localStorage).join('|')"))
        page.locator('#nav [data-s="firms"]').click()
        page.locator('#firmList [data-firm-key="example capital"]').click()
        page.locator("[data-prep-open]").click()
        dlg.locator("[data-prep-check]").first.wait_for()
        self.assertTrue(dlg.locator("[data-prep-check]").first.is_checked())
        dlg.locator("[data-prep-draft]").click()
        box = dlg.locator("#prepWhyText")
        page.wait_for_function("document.getElementById('prepWhyText').value.length > 0")
        self.assertEqual(box.input_value(), "This is a sample AI draft.")
        box.fill("My edited draft")
        dlg.locator('[data-prep-copy="why"]').click()
        dlg.locator("#prepMsg", has_text="Copied.").wait_for()
        self.assertEqual(page.evaluate("navigator.clipboard.readText()"), "My edited draft")
        self.assertEqual(self.errors, [])

    def test_thankyou_card_on_overview(self):
        page = self.open("overview")
        card = page.locator(".ty-card")
        card.wait_for()
        self.assertIn("Example Capital", card.inner_text())
        card.locator('[data-ty="draft"]').click()
        ta = page.locator("[data-ty-text]")
        ta.wait_for()
        self.assertIn("Thank you", ta.input_value())
        card.locator('[data-ty="copy"]').click()
        card.locator("text=Copied.").wait_for()
        card.locator('[data-ty="dismiss"]').click()
        page.locator(".ty-card").wait_for(state="detached")
        self.assertEqual(self.errors, [])


if __name__ == "__main__":
    unittest.main()
