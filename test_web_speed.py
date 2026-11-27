"""T25: long trackers page in 150 rows at a time, the live log reconnects from where it stopped,
and web.py names missing setup. Throwaway copy of the app (see test_approval.py)."""
import sys
import unittest
from pathlib import Path
from unittest import mock

from playwright.sync_api import sync_playwright

import web
from test_approval import Base, row

HERE = Path(__file__).parent


class Paging(Base):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def test_400_rows_show_150_then_more(self):
        rows = [row(f"Firm{i:03d}", "new") for i in range(400)]
        box = self.box(rows, setting="")
        w = self.web(box)
        page = self.browser.new_page()
        self.addCleanup(page.close)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(w.base)
        page.locator('#nav [data-s="apps"]').click()
        page.locator("tbody tr").first.wait_for()
        self.assertEqual(page.locator("tbody tr").count(), 150)
        more = page.locator("#moreRows")
        self.assertIn("250 not shown", more.inner_text())
        more.click()
        self.assertEqual(page.locator("tbody tr").count(), 300)
        page.locator("#moreRows").click()
        self.assertEqual(page.locator("tbody tr").count(), 400)
        self.assertEqual(page.locator("#moreRows").count(), 0)
        self.assertEqual(errors, [])


class Source(unittest.TestCase):
    def test_reconnect_resumes_from_seen_events(self):
        src = (HERE / "webapp" / "index.html").read_text()
        self.assertIn("since=${S.seen||0}", src)
        self.assertIn("es.onerror", src)
        self.assertIn('addEventListener("visibilitychange"', src)
        self.assertNotIn("&since=0`", src)

    def test_launchers_exist(self):
        self.assertIn("python web.py", (HERE / "start.command").read_text())
        self.assertIn("python web.py", (HERE / "start.bat").read_text())


class Setup(unittest.TestCase):
    def test_missing_package_and_no_venv_are_named(self):
        real = __import__

        def fake(name, *a, **k):
            if name == "playwright":
                raise ImportError(name)
            return real(name, *a, **k)
        with mock.patch("builtins.__import__", side_effect=fake), \
                mock.patch.object(sys, "prefix", sys.base_prefix), mock.patch.dict("os.environ", {"VIRTUAL_ENV": ""}):
            msgs = web.setup_problems()
        self.assertTrue(any("venv" in m for m in msgs), msgs)
        self.assertTrue(any("'playwright' is missing" in m for m in msgs), msgs)

    def test_all_fine(self):
        with mock.patch.dict("os.environ", {"VIRTUAL_ENV": "/x/venv"}):
            self.assertEqual(web.setup_problems(), [])


if __name__ == "__main__":
    unittest.main()
