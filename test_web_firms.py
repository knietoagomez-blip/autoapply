"""R21: the Firms screen lists firms, shows one firm's jobs, and saves contacts, notes and interviews."""
import json
import unittest

from playwright.sync_api import sync_playwright

from test_approval import Base, row


class FirmsScreenTests(Base):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def open(self, dark=False):
        self.b = self.box([row("Example Capital", "submitted"), row("Example Capital LLC", "new"), row("Other Bank", "new")])
        w = self.web(self.b)
        page = self.browser.new_page(color_scheme="dark" if dark else "light")
        self.addCleanup(page.close)
        self.errors = []
        page.on("pageerror", lambda e: self.errors.append(str(e)))
        page.goto(w.base)
        page.locator('#nav [data-s="firms"]').click()
        page.locator("#firmList").wait_for()
        return page

    def test_pick_firm_add_contact_interview_and_notes(self):
        page = self.open()
        nav = page.locator("#nav [data-s]").evaluate_all("items => items.map(item => item.dataset.s)")
        self.assertEqual(nav[:5], ["overview", "apps", "programs", "scholarships", "firms"])
        items = page.locator("[data-firm]")
        self.assertEqual(items.count(), 2)
        self.assertIn("2 jobs, 1 sent", items.first.inner_text())
        page.locator("#firmQ").fill("other")
        self.assertEqual(page.locator("[data-firm]").count(), 1)
        page.locator("#firmQ").fill("")
        page.locator('[data-firm="example capital"]').click()
        page.locator("#firmTitle", has_text="Example Capital").wait_for()
        self.assertEqual(page.locator(".firm-detail section").first.locator("li").count(), 2)
        self.assertIn("No programs", page.locator(".firm-detail").inner_text())
        page.locator("[data-fc-add]").click()
        self.assertTrue(page.locator('[data-fc="0:name"]').evaluate("el => el === document.activeElement"))
        page.keyboard.type("Test Contact")
        page.locator('[data-fc="0:role"]').fill("Associate")
        page.locator("[data-fi-add]").click()
        page.locator('[data-fi="0:date"]').fill("2027-02-10")
        page.locator('[data-fi="0:note"]').fill("First round")
        page.locator("#firmNotes").fill("Met at the info session.")
        page.locator("[data-firm-save]").click()
        page.locator("#firmStatus", has_text="Saved.").wait_for()
        data = json.loads((self.b.person / "firm_notes.json").read_text())["firms"]["example capital"]
        self.assertEqual(data["contacts"], [{"name": "Test Contact", "role": "Associate", "how": ""}])
        self.assertEqual(data["interviews"], [{"date": "2027-02-10", "note": "First round"}])
        self.assertEqual(data["notes"], "Met at the info session.")
        self.assertIn("1 contact", page.locator('[data-firm="example capital"]').inner_text())
        page.locator("[data-fi-add]").click()
        self.assertEqual(page.locator("#firmStatus").inner_text(), "Unsaved changes")
        self.assertEqual(self.errors, [])

    def test_bad_date_shows_error_dark(self):
        page = self.open(dark=True)
        page.locator('[data-firm="other bank"]').click()
        page.locator("[data-fi-add]").click()
        page.locator('[data-fi="0:note"]').fill("No date yet")
        page.locator("[data-firm-save]").click()
        page.locator("#firmStatus", has_text="valid date").wait_for()
        self.assertFalse((self.b.person / "firm_notes.json").exists())
        self.assertEqual(self.errors, [])


if __name__ == "__main__":
    unittest.main()
