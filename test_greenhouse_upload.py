"""T44: the resume on the Greenhouse job board (greenhouse_upload.py), on a mock of its upload widget with
made-up files. A pass needs the FORM'S state to hold the file, not a name on screen or a file in the input.
Runs headless with its own browser. Run: python test_greenhouse_upload.py"""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import sync_playwright

import generic
import greenhouse_upload

HERE = Path(__file__).parent
MOCK = (HERE / "mocks" / "greenhouse_upload.html").resolve().as_uri()


class Upload(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.resume = Path(cls.tmp.name) / "Made_Up_Resume.docx.pdf"  # the double ending is fine: it's a .pdf
        cls.resume.write_bytes(b"%PDF-1.4 made up")
        cls.cover = Path(cls.tmp.name) / "cover.pdf"
        cls.cover.write_bytes(b"%PDF-1.4 made up")
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()
        cls.tmp.cleanup()

    def setUp(self):
        greenhouse_upload.reset()
        self.page = self.browser.new_page()
        self.addCleanup(self.page.close)
        self.pauses, self.done = [], set()

    def upload(self, query="", **profile):
        self.page.goto(MOCK + query)
        generic.upload_files(self.page, {"resume_path": str(self.resume), **profile}, self.done)
        self.ask()

    def ask(self):
        return greenhouse_upload.ask(self.page, lambda page, msg: self.pauses.append(msg),
                                     generic.uploads_sent(self.done))

    def assert_form_has_resume(self):
        held = self.page.evaluate("() => window.formState.resume")
        self.assertIsNotNone(held, "the form's own state has no resume")
        self.assertEqual(held["name"], self.resume.name)
        self.assertTrue(held["url"])
        self.page.click("#check")  # the form's required check (the mock sends nothing)
        self.assertEqual(self.page.get_by_text("Resume/CV is required").count(), 0)
        self.assertEqual(self.pauses, [])

    def assert_paused_for_resume(self, *words):
        self.assertIsNone(self.page.evaluate("() => window.formState.resume"))
        self.assertEqual(len(self.pauses), 1)
        for w in ("Resume/CV", "DON'T click Next or Submit", *words):
            self.assertIn(w, self.pauses[0])

    def test_attaches_although_autofill_button_is_on_the_page(self):
        self.upload()
        self.assert_form_has_resume()

    def test_a_file_in_the_input_alone_does_not_count(self):
        self.page.goto(MOCK + "?live=60000")  # the page isn't listening
        self.page.locator("#resume").set_input_files(str(self.resume))
        self.assertEqual(self.page.evaluate("() => document.querySelector('#resume').files.length"), 1)
        self.assertFalse(greenhouse_upload.registered(greenhouse_upload.state(self.page, "upload-label-resume")))
        self.assertIsNone(self.page.evaluate("() => window.formState.resume"))

    def test_tries_again_when_settings_were_not_there_yet(self):
        self.upload("?ready=3000")
        self.assertEqual(self.page.evaluate("() => window.attempts"), 2)
        self.assert_form_has_resume()

    def test_tries_again_when_the_page_was_not_listening(self):
        self.upload("?live=3000")
        self.assert_form_has_resume()

    def test_pauses_when_it_never_gets_ready(self):
        self.upload("?ready=600000")
        self.assert_paused_for_resume("uploadFile")

    def test_pauses_when_storage_refuses(self):
        with patch.object(greenhouse_upload, "MAX_SECONDS", 4):
            self.upload("?storage=403")
        self.assert_paused_for_resume("never finished")

    def test_pauses_when_the_form_loses_a_file_still_shown(self):
        self.upload()
        self.page.evaluate("() => window.loseResume()")
        self.assertIn(self.resume.name, self.page.inner_text(".file-upload__filename"))  # name on screen
        self.ask()  # the check fill_all runs after filling
        self.assert_paused_for_resume("is required")
        self.assertIn("WARNING, not attached: Resume/CV", greenhouse_upload.warning(self.page, generic.uploads_sent(self.done)))
        self.assertEqual(self.ask(), [])  # asked once

    def test_second_upload_box_still_filled_after_the_first_input_goes(self):
        self.upload("?cover=1", cover_letter_path=str(self.cover))
        self.assertEqual(self.page.evaluate("() => window.formState.cover_letter.name"), "cover.pdf")
        self.assert_form_has_resume()

    def test_an_import_profile_box_is_still_left_alone(self):
        self.page.set_content('<form><div><h3>Autofill with resume</h3><div><label>Resume</label>'
                              '<input type="file"></div></div></form>')
        generic.upload_files(self.page, {"resume_path": str(self.resume)}, self.done)
        self.assertEqual(self.page.evaluate("() => document.querySelector('input').files.length"), 0)


class NumberOptions(unittest.TestCase):
    def pick(self, options, answer):
        return generic.pick_option([(None, "")] + [(o, o) for o in options], answer)

    def test_a_year_that_is_an_option_is_picked(self):
        self.assertEqual(self.pick(["Before 2021", "2021", "2023", "2024", "2025"], "2024"), "2024")

    def test_numbers_still_fall_into_ranges(self):
        self.assertEqual(self.pick(["Below 3.2", "3.41 - 3.5", "3.51 - 3.6"], "3.543"), "3.51 - 3.6")
        self.assertEqual(self.pick([">4.0", "4.0+", "3.7+", "3.5+", "3.2+"], "3.543"), "3.5+")
        self.assertIsNone(self.pick(["2021", "2022"], "2024"))


if __name__ == "__main__":
    unittest.main()
