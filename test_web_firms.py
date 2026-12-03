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

    ROWS = staticmethod(lambda: [row("Example Capital", "submitted"), row("Example Capital LLC", "new"), row("Other Bank", "new")])

    def open(self, dark=False):
        self.b = self.box([row("Example Capital", "submitted"), row("Example Capital LLC", "new"), row("Other Bank", "new")])
        return self._open(dark)

    def _open(self, dark):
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
        items = page.locator("#firmList [data-firm-key]")
        self.assertEqual(items.count(), 2)
        self.assertIn("2 jobs, 1 sent", items.first.inner_text())
        page.locator("#firmQ").fill("other")
        self.assertEqual(page.locator("#firmList [data-firm-key]").count(), 1)
        page.locator("#firmQ").fill("")
        page.locator('#firmList [data-firm-key="example capital"]').click()
        page.locator("#firmTitle", has_text="Example Capital").wait_for()
        self.assertEqual(page.locator(".firm-detail section", has=page.locator("h3", has_text="Applications")).locator("li").count(), 2)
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
        page.locator('[data-fc="0:follow_up"]').fill("2027-02-01")  # T3: shows on the Calendar
        page.locator("[data-firm-save]").click()
        page.locator("#firmStatus", has_text="Saved.").wait_for()
        data = json.loads((self.b.person / "firm_notes.json").read_text())["firms"]["example capital"]
        self.assertEqual(data["contacts"][0]["follow_up"], "2027-02-01")
        self.assertEqual(data["interviews"], [{"date": "2027-02-10", "note": "First round"}])
        self.assertEqual(data["notes"], "Met at the info session.")
        self.assertIn("1 contact", page.locator('#firmList [data-firm-key="example capital"]').inner_text())
        page.locator("[data-fi-add]").click()
        self.assertEqual(page.locator("#firmStatus").inner_text(), "Unsaved changes")
        self.assertEqual(self.errors, [])

    def test_summary_logo_and_about(self):
        import time
        # a cached Wikipedia answer for one firm (tests never go online); the other firm has none yet
        self.b = self.box(self.ROWS())
        (self.b.root / "firm-info.json").write_text(json.dumps({"example capital": {
            "found": True, "at": time.time(), "title": "Example Capital", "extract": "Example Capital is a made-up bank.",
            "page": "https://en.wikipedia.org/wiki/Example_Capital", "website": "https://www.example.com"}}))
        page = self._open(False)
        page.locator("#firmSumTitle").wait_for()
        text = page.locator(".firm-summary").inner_text()
        self.assertIn("Most jobs", text)
        self.assertIn("Next interview", text)
        self.assertEqual(page.locator(".firm-stat b").first.inner_text(), "2")
        self.assertEqual(page.locator("#firmList .flogo[data-firm]").count(), 2)
        page.locator('.firm-summary [data-firm-key="example capital"]').first.click()
        page.locator(".firm-desc", has_text="made-up bank").wait_for()
        self.assertIn("Wikipedia", page.locator(".firm-meta").inner_text())
        self.assertIn("example.com", page.locator(".firm-meta").inner_text())
        page.locator("[data-about-edit]").click()
        page.locator("#firmAbout").fill("My own words.")
        page.locator("[data-about-save]").click()
        page.locator(".firm-desc", has_text="My own words.").wait_for()
        self.assertIn("Your description", page.locator(".firm-meta").inner_text())
        self.assertEqual(json.loads((self.b.person / "firm_about.json").read_text()), {"example capital": "My own words."})
        page.locator("[data-about-edit]").click()
        page.locator("[data-about-reset]").click()
        page.locator(".firm-desc", has_text="made-up bank").wait_for()
        page.locator("[data-firm-all]").click()
        page.locator("#firmSumTitle").wait_for()
        page.locator('#firmList [data-firm-key="other bank"]').click()
        page.locator(".firm-about", has_text="Add a description").wait_for()  # offline: no description, can add one
        self.assertIn("Couldn't reach Wikipedia", page.locator(".firm-about").inner_text())
        self.assertEqual(self.errors, [])

    def test_bad_date_shows_error_dark(self):
        page = self.open(dark=True)
        page.locator('#firmList [data-firm-key="other bank"]').click()
        page.locator("[data-fi-add]").click()
        page.locator('[data-fi="0:note"]').fill("No date yet")
        page.locator("[data-firm-save]").click()
        page.locator("#firmStatus", has_text="valid date").wait_for()
        self.assertFalse((self.b.person / "firm_notes.json").exists())
        self.assertEqual(self.errors, [])


if __name__ == "__main__":
    unittest.main()
