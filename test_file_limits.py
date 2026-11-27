"""T15: file size and type limits on upload boxes (file_limits.py), on a mock form with made-up files.
Runs headless with its own browser. Run: python test_file_limits.py"""
import tempfile
import unittest
from pathlib import Path

from playwright.sync_api import sync_playwright

import file_limits as fl
import generic

HERE = Path(__file__).parent
MOCK = (HERE / "mocks" / "upload_limits.html").resolve().as_uri()
MB = 1024 * 1024


class Limits(unittest.TestCase):
    def test_words(self):
        self.assertEqual(fl.limits("PDF only. Maximum file size 1 MB."), ({"pdf"}, MB))
        self.assertEqual(fl.limits("Accepted formats: DOC, DOCX, PDF (max 2MB)"), ({"doc", "docx", "pdf"}, 2 * MB))
        self.assertEqual(fl.limits("Files up to 500 KB"), (None, 500 * 1024))

    def test_accept_attribute(self):
        self.assertEqual(fl.limits("", ".pdf,.docx"), ({"pdf", "docx"}, None))
        self.assertEqual(fl.limits("", "application/pdf"), ({"pdf"}, None))

    def test_no_limits_in_plain_text(self):
        self.assertEqual(fl.limits("Upload your resume. We review every application."), (None, None))
        self.assertEqual(fl.limits("Our 2 MB office is open"), (None, None))  # a number without a limit word


class Form(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = Path(cls.tmp.name)
        def make(name, size):
            p = d / name
            p.write_bytes(b"x" * size)
            return str(p)
        cls.big_pdf = make("resume.pdf", 2 * MB)        # too big for the 1 MB resume box
        cls.small_pdf = make("resume_small.pdf", 200 * 1024)
        cls.docx = make("resume.docx", 100 * 1024)       # wrong type for "PDF only"
        cls.transcript_pdf = make("transcript.pdf", 100 * 1024)  # the transcript box takes .doc/.docx only
        cls.cover = make("cover.pdf", 100 * 1024)
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()
        cls.tmp.cleanup()

    def run_form(self, profile):
        paused = []
        real_pause = generic.pause
        generic.pause = lambda page, msg: paused.append(msg)
        real_wait = None
        try:
            fl.reset()
            page = self.browser.new_page()
            real_wait = page.wait_for_timeout
            page.wait_for_timeout = lambda ms: real_wait(min(ms, 50))  # uploads wait 7 s for the site to parse
            page.goto(MOCK)
            done = set()
            for _ in range(2):
                generic.upload_files(page, profile, done)
                fl.ask_held(page, generic.pause, lambda: (page.url, "step"))
            got = page.evaluate("window.got")
            page.close()
        finally:
            generic.pause = real_pause
        return got, paused

    def test_picks_the_file_that_fits(self):
        got, paused = self.run_form({"resume_path": self.big_pdf, "resume_alt_paths": [self.docx, self.small_pdf],
                                     "transcript_path": self.transcript_pdf, "cover_letter_path": self.cover})
        self.assertEqual(got.get("resume"), "resume_small.pdf")
        self.assertEqual(got.get("cover"), "cover.pdf")
        self.assertNotIn("transcript", got)  # no .doc/.docx transcript: left empty, one pause
        self.assertEqual(len(paused), 1)
        self.assertIn("transcript", paused[0])
        self.assertIn("DOC / DOCX only", paused[0])

    def test_nothing_fits_pauses_once(self):
        got, paused = self.run_form({"resume_path": self.big_pdf})
        self.assertNotIn("resume", got)
        self.assertEqual(len(paused), 1)
        self.assertIn("max 1.0 MB", paused[0])
        self.assertIn("resume.pdf (2.0 MB)", paused[0])

    def test_no_limits_uploads_as_before(self):
        got, paused = self.run_form({"cover_letter_path": self.big_pdf})  # the cover box allows 5 MB
        self.assertEqual(got.get("cover"), "resume.pdf")
        self.assertEqual(paused, [])


if __name__ == "__main__":
    unittest.main()
