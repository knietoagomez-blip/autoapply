"""Settings window (Dec 2, option B): side menu, one section at a time, search, close, no Disk use."""
import unittest

from playwright.sync_api import sync_playwright

from test_approval import Base, row


class SettingsWindowTests(Base):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def open(self):
        web = self.web(self.box([row("A", "new")]))
        page = self.browser.new_page(viewport={"width": 1280, "height": 860})
        self.addCleanup(page.close)
        self.errors = []
        page.on("pageerror", lambda e: self.errors.append(str(e)))
        page.goto(web.base)
        page.locator("#nav button").first.wait_for()
        page.locator("#settings").click()
        page.locator("#setNav .sw-item").first.wait_for()
        return page

    def visible_legends(self, page):
        return page.locator("#settingsBody > fieldset:not([hidden]) > legend").evaluate_all("ls=>ls.map(l=>l.textContent.trim())")

    def test_menu_groups_and_one_section_at_a_time(self):
        page = self.open()
        items = page.locator("#setNav .sw-item").evaluate_all("bs=>bs.map(b=>b.textContent.trim())")
        self.assertEqual(items, ["Appearance", "Notifications", "Goals & runs", "Email", "Passwords", "Keys", "Job filters",
                                 "Recruiting season", "Move to a new Mac", "Privacy", "Report a problem"])
        self.assertNotIn("Disk use", page.locator("#settingsBody").text_content())
        self.assertEqual(page.locator("#setSection").inner_text(), "Appearance")
        self.assertEqual(self.visible_legends(page), ["Appearance", "Application list", "Celebrations", "Firm logos"])
        page.locator('[data-set-nav="Notifications"]').click()
        self.assertEqual(page.locator("#setSection").inner_text(), "Notifications")
        self.assertEqual(self.visible_legends(page), ["Desktop alerts", "Follow-up nudges"])
        self.assertEqual(page.locator('[data-set-nav="Notifications"][aria-current="page"]').count(), 1)
        self.assertEqual(self.errors, [])

    def test_search_finds_settings_across_sections_and_escape_clears(self):
        page = self.open()
        page.locator("#setFind").fill("confetti")
        self.assertEqual(self.visible_legends(page), ["Celebrations"])
        self.assertIn("Results for", page.locator("#setSection").inner_text())
        page.locator("#setFind").fill("zzzz")
        self.assertEqual(page.locator("#setSection").inner_text(), "No settings match")
        page.locator("#setFind").press("Escape")
        self.assertTrue(page.locator("#settingsDlg").evaluate("d=>d.open"))  # first Escape only clears the search
        self.assertEqual(page.locator("#setSection").inner_text(), "Appearance")
        self.assertEqual(self.errors, [])

    def test_open_at_a_section_and_close(self):
        page = self.open()
        page.locator("#setClose").click()
        self.assertTrue(page.locator("#settingsDlg").evaluate("d=>!d.open"))
        page.evaluate("openSettings('Passwords')")
        self.assertEqual(page.locator("#setSection").inner_text(), "Passwords")
        self.assertTrue(page.locator("#secMove").is_visible())
        self.assertEqual(page.locator("#setSave").count(), 0)  # settings save on change
        page.locator('[data-set-nav="Appearance"]').click()
        page.locator("#themeSet label", has_text="Dark").click()
        self.assertEqual(page.evaluate("document.documentElement.dataset.theme"), "dark")
        self.assertEqual(self.errors, [])


if __name__ == "__main__":
    unittest.main()
