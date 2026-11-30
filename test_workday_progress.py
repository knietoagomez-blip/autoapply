"""R23 on Workday: the progress lines for the web app's Live run strip. Mock page, headless.
Run: python test_workday_progress.py"""
import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import sync_playwright

import workday

MOCK = (Path(__file__).parent / "mocks" / "workday_progress.html").resolve().as_uri()


class WorkdayProgress(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def run_steps(self, web=True, change=""):
        """The real apply_workday to the mock's Submit button (never clicked). Returns (result, events)."""
        page = self.browser.new_page()
        self.addCleanup(page.close)
        page.goto(MOCK)
        if change:
            page.evaluate(change)
        out, order = io.StringIO(), []

        def mark(name):
            return lambda *a, **k: (order.append(name), print(f"<{name}>"))

        env = {"HANDSOFF_WEB": "1" if web else ""}
        with tempfile.TemporaryDirectory() as folder, patch.object(workday.paths.ACTIVE, "dir", Path(folder)), \
                patch.dict(os.environ, env), patch.object(workday, "start_application", mark("start")), \
                patch.object(workday, "authenticate", mark("authenticate")), patch.object(workday, "check_review"), \
                patch.object(workday, "dump_page"), patch.object(workday, "fill_page"), \
                patch.object(workday, "pause", mark("pause")), contextlib.redirect_stdout(out):
            result = workday.apply_workday(page, "https://example.com/job", {"resume_path": "x.pdf"})
        self.assertIsNone(page.evaluate("() => document.body.dataset.submitted || null"))
        lines = []
        for line in out.getvalue().splitlines():
            if line.startswith("@@progress "):
                lines.append(json.loads(line.split(" ", 1)[1]))
            elif line.startswith("<"):
                lines.append(line)
        return result, lines, out.getvalue()

    def test_stages_in_order_with_workdays_own_step_numbers(self):
        result, lines, _ = self.run_steps()
        self.assertEqual(result, "reviewed")  # the review page is still there, nothing was submitted
        self.assertEqual(lines, [
            "<start>", {"stage": "signing_in"}, "<authenticate>",
            {"stage": "filling", "page": 2, "total": 4},
            {"stage": "filling", "page": 3, "total": 4},
            {"stage": "review"}, "<pause>"])

    def test_without_a_step_indicator_it_counts_the_steps(self):
        _, lines, _ = self.run_steps(change="() => document.querySelector('ol').remove()")
        self.assertEqual([x for x in lines if isinstance(x, dict) and x["stage"] == "filling"],
                         [{"stage": "filling", "page": 1}, {"stage": "filling", "page": 2}])

    def test_the_command_line_prints_nothing_new(self):
        _, _, text = self.run_steps(web=False)
        self.assertNotIn("@@progress", text)

    def test_a_broken_reading_never_stops_the_run(self):
        good = self.run_steps()[0]
        with patch.object(workday.progress, "step_of", side_effect=RuntimeError("boom")):
            result, lines, _ = self.run_steps()
        self.assertEqual(result, good)
        self.assertIn({"stage": "review"}, lines)


if __name__ == "__main__":
    unittest.main()
