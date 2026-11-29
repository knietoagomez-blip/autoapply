"""R9: Settings preview, confirmation, and in-run protection."""
import csv
from pathlib import Path

from playwright.sync_api import sync_playwright

from test_approval import Base, row


class WebSeason(Base):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def open(self):
        box = self.box([row("Example Firm", "new")], setting="")
        profile = box.person
        (profile / "firms.yaml").write_text('search:\n  year: "2027"\n  search_queries:\n    - "2027 summer analyst"\n', encoding="utf-8")
        web = self.web(box)
        web.m.DATA_ROOT = box.root
        web.m.PROFILES = box.root / "profiles"
        page = self.browser.new_page()
        self.addCleanup(page.close)
        errors = []
        page.on("pageerror", lambda err: errors.append(str(err)))
        page.goto(web.base)
        page.locator("#nav").wait_for()
        page.evaluate("()=>openSettings()")
        page.locator("#seasonYear").fill("2028")
        return box, web, page, errors

    def test_preview_and_confirm_archives_tracker(self):
        box, _, page, errors = self.open()
        page.locator("[data-season-preview]").click()
        page.locator("[data-season-apply]").wait_for()
        self.assertIn("tracker.season-2027.csv", page.locator("#seasonPreview").inner_text())
        page.on("dialog", lambda dialog: dialog.accept())
        page.locator("[data-season-apply]").click()
        page.wait_for_function("document.querySelector('#seasonPreview').textContent.includes('New season started')")
        person = box.person
        self.assertTrue((person / "tracker.season-2027.csv").exists())
        with (person / "tracker.csv").open(newline="", encoding="utf-8") as f:
            self.assertEqual(next(csv.reader(f)),
                             ["firm", "desk", "title", "location", "posted", "url", "status", "notes", "found", "approved_at"])
        self.assertIn('"2028"', (person / "firms.yaml").read_text(encoding="utf-8"))
        self.assertEqual(errors, [])

    def test_active_run_blocks_apply(self):
        box, web, page, _ = self.open()
        page.evaluate("()=>{S.run={kind:'apply',done:false};}")
        web.m.RUNS["tester"] = type("Run", (), {"done": False})()
        status, payload = web.call("/api/season", {"year": 2028, "confirm_shared": False})
        self.assertEqual(status, 400)
        self.assertIn("run is going", payload["error"])
        self.assertTrue((box.person / "tracker.csv").exists())

    def test_changed_settings_require_a_new_preview(self):
        box, web, _, _ = self.open()
        firms = box.person / "firms.yaml"
        firms.write_text('search:\n  year: "2026"\n  search_queries:\n    - "2026 summer analyst"\n', encoding="utf-8")
        status, payload = web.call("/api/season", {"year": 2028, "expected_old_year": 2027})
        self.assertEqual(status, 400)
        self.assertIn("changed since the preview", payload["error"])
        self.assertTrue((box.person / "tracker.csv").exists())


if __name__ == "__main__":
    import unittest
    unittest.main()
