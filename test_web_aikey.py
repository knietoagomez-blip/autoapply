"""M0: Settings > Keys has an "AI drafts" box; the key is saved through /api/secrets and never shown again.
Also the firm-news route, and that web.py still does not import paths.py."""
import subprocess
import sys
import unittest
from pathlib import Path

from playwright.sync_api import sync_playwright

from test_approval import Base, row


class AiKeyTests(Base):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def test_box_saves_and_removes_the_key(self):
        b = self.box([row("A", "new")])
        web = self.web(b)
        page = self.browser.new_page(viewport={"width": 1280, "height": 860})
        self.addCleanup(page.close)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(web.base)
        page.locator("#nav button").first.wait_for()
        page.locator("#settings").click()
        page.locator('[data-set-nav="Keys"]').click()
        self.assertIn("AI drafts", page.locator("#settingsBody > fieldset:not([hidden]) > legend").all_inner_texts())
        self.assertIn("Nothing is sent or filled by itself", page.locator(".aikey").inner_text())
        self.assertEqual(page.locator("#aiKeyValue").get_attribute("type"), "password")
        page.locator("#aiKeyValue").fill("sk-ant-test-value-123")
        page.locator("#aiKeySave").click()
        page.locator("#aiKeyState", has_text="Key set").wait_for()
        self.assertEqual(page.locator("#aiKeyValue").input_value(), "")
        self.assertNotIn("sk-ant-test-value-123", page.content())
        self.assertIn("ANTHROPIC_API_KEY=sk-ant-test-value-123", (b.root / "secrets.env").read_text(encoding="utf-8"))
        self.assertTrue(web.call("/api/profile")[1]["secrets"]["ANTHROPIC_API_KEY"])
        page.locator("#aiKeyRemove").click()
        page.locator("#aiKeyState", has_text="No key yet").wait_for()
        self.assertNotIn("ANTHROPIC_API_KEY", (b.root / "secrets.env").read_text(encoding="utf-8"))
        self.assertEqual(errors, [])

    def test_firm_news_route_is_offline_in_tests(self):
        web = self.web(self.box([row("A", "new")]))
        code, out = web.call("/api/firm-news?firm=Example+Capital")
        self.assertEqual((code, out), (200, {"status": "offline", "items": []}))
        self.assertEqual(web.call("/api/firm-news")[0], 400)


class ImportTests(unittest.TestCase):
    def test_web_does_not_import_paths_or_tracker(self):
        out = subprocess.run([sys.executable, "-c", "import sys, web; print('paths' in sys.modules, 'tracker' in sys.modules)"],
                             cwd=Path(__file__).parent, capture_output=True, text=True, timeout=60)
        self.assertEqual(out.stdout.split()[-2:], ["False", "False"], out.stderr)


if __name__ == "__main__":
    unittest.main()
