"""R24 on Workday: the live picture for the web app's Live run. Mock pages, headless.
Run: python test_workday_thumb.py"""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import sync_playwright

import live_thumb
import manual_submit
import workday

MOCK = (Path(__file__).parent / "mocks" / "workday_progress.html").resolve().as_uri()
SIGN_IN = ('<label for="p">Password</label><input id="p" type="password">'
           '<button data-automation-id="signInSubmitButton">Sign In</button>')


class WorkdayLivePicture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        for target, name, value in ((workday.paths.ACTIVE, "dir", self.folder),
                                    (workday.paths.ACTIVE, "debug", self.folder / "debug_fields.json")):
            p = patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)
        live_thumb.configure(True)
        self.addCleanup(live_thumb.configure, True)
        self.page = self.browser.new_page()
        self.addCleanup(self.page.close)
        self.page.goto(MOCK)
        self.seen = []

    def picture(self):
        info = self.folder / live_thumb.INFO
        return (self.folder / live_thumb.JPG).exists(), json.loads(info.read_text()) if info.exists() else None

    def pause(self):
        with patch.object(workday, "ask_human", lambda msg: self.seen.append(self.picture())):
            workday.pause(self.page, "made-up pause")

    def test_the_picture_is_taken_before_the_run_waits(self):
        live_thumb.snap(self.page, self.folder)  # just taken: a pause must not be throttled away
        (self.folder / live_thumb.JPG).unlink()
        self.pause()
        self.assertTrue(self.seen[0][0])

    def test_no_picture_while_a_password_box_shows(self):
        self.pause()
        self.page.evaluate("h => document.body.insertAdjacentHTML('beforeend', h)", SIGN_IN)
        self.pause()
        has_jpg, info = self.seen[1]
        self.assertEqual((has_jpg, info["hidden"]), (False, "password"))

    def test_switched_off_in_the_profile(self):
        live_thumb.configure(False)
        self.pause()
        self.assertEqual(self.seen[0], (False, None))

    def run_steps(self):
        calls = []
        real = live_thumb.snap

        def snap(page, folder, force=False):
            calls.append((str(folder) == str(self.folder), force))
            real(page, folder, force)
        with patch.object(workday, "start_application"), patch.object(workday, "authenticate"), \
                patch.object(workday, "check_review"), patch.object(workday, "fill_page"), \
                patch.object(workday, "ask_human"), patch.object(workday.live_thumb, "snap", snap):
            result = workday.apply_workday(self.page, "https://example.com/job", {"resume_path": "x.pdf"})
        self.assertIsNone(self.page.evaluate("() => document.body.dataset.submitted || null"))
        return result, calls

    def test_once_per_round_and_forced_at_the_review_pause(self):
        result, calls = self.run_steps()
        self.assertEqual(result, "reviewed")
        self.assertEqual(calls, [(True, False), (True, False), (True, True)])
        self.assertTrue((self.folder / live_thumb.JPG).exists())

    def test_a_failing_screenshot_never_stops_the_run(self):
        with patch.object(self.page, "screenshot", side_effect=RuntimeError("boom")):
            result, _ = self.run_steps()
        self.assertEqual(result, "reviewed")
        self.assertFalse((self.folder / live_thumb.JPG).exists())

    def test_submitted_by_hand_still_comes_through(self):
        def submitted(msg):
            raise manual_submit.SubmittedByHand("made up")
        with patch.object(workday, "ask_human", submitted):
            with self.assertRaises(manual_submit.SubmittedByHand):
                workday.pause(self.page, "x")


if __name__ == "__main__":
    unittest.main()
