"""R14: version and release channel in the sidebar."""
from playwright.sync_api import sync_playwright

from test_approval import Base, row


class VersionFooter(Base):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def open(self, ping):
        box = self.box([row("Example Firm", "new")], setting="")
        web = self.web(box)
        web.m.DATA_ROOT = box.root
        web.m.PROFILES = box.root / "profiles"
        page = self.browser.new_page()
        self.addCleanup(page.close)
        page.route("**/api/ping", lambda route: route.fulfill(json=ping))
        page.goto(web.base)
        page.locator("#nav").wait_for()
        return page

    def test_release_version_is_shown_and_copied(self):
        page = self.open({"version": "648ee42", "release": True})
        card = page.locator(".version-card")
        card.wait_for()
        self.assertEqual(card.inner_text().strip(), "beta 648ee42\nCopy")
        page.evaluate("window.copiedVersion=null; Object.defineProperty(navigator,'clipboard',{configurable:true,value:{writeText:t=>{window.copiedVersion=t;return Promise.resolve()}}})")
        card.click()
        page.wait_for_function("window.copiedVersion==='HandsOff beta 648ee42'")

    def test_development_version_and_dev_fallback(self):
        page = self.open({"version": "abc1234", "release": False})
        page.locator(".version-card").wait_for()
        self.assertIn("dev abc1234", page.locator(".version-card").inner_text())
        self.assertEqual(page.evaluate("HO.versionInfo({version:'dev',release:false})"),
                         {"label": "dev", "copy": "HandsOff dev"})

    def test_unknown_version_is_hidden(self):
        page = self.open({"release": False})
        page.wait_for_timeout(100)
        self.assertEqual(page.locator(".version-card").count(), 0)
        self.assertEqual(page.evaluate("HO.versionInfo({version:'',release:true})"), None)


if __name__ == "__main__":
    import unittest
    unittest.main()
