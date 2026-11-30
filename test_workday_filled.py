"""Workday fills the "What I filled" sheet (filled.py), on a mock page with made-up values. Headless, no network.
Run: python test_workday_filled.py"""
import json
import os
import tempfile
import unittest
import unittest.mock
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import sync_playwright

import filled
import manual_submit
import workday

MOCK = (Path(__file__).parent / "mocks" / "workday_sheet.html").resolve().as_uri()
PROFILE = {
    "first_name": "Testfirst", "last_name": "Person", "address1": "1 Example Way", "city": "Sampleville",
    "state": "New Jersey", "pronouns": "They/Them", "grad_year": 2028, "grad_month": "May", "accept_terms": True,
    "profile_answers_first": True,
    "text_answers": [{"match": r"who referred you", "answer": "Nobody Example"}],
    "answers": [{"match": r"degree level", "answer": "Bachelor"}, {"match": r"willing to travel", "answer": "Yes"},
                {"match": r"favorite widget", "answer": "Triangle"}],
}


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.folder = Path(self._tmp.name)
        self.resume = self.folder / "made_up_resume.pdf"
        self.resume.write_bytes(b"%PDF-1.4 made up")
        for target, name, value in ((workday.paths.ACTIVE, "dir", self.folder),
                                    (workday.paths.ACTIVE, "debug", self.folder / "debug_fields.json")):
            p = patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)
        filled.start()
        self.pauses = []

    def page(self):
        page = self.browser.new_page()
        self.addCleanup(page.close)
        page.goto(MOCK)
        return page

    def sheet(self):
        return json.loads((self.folder / filled.NAME).read_text(encoding="utf-8"))

    def rows(self):
        return {r["label"]: r for r in self.sheet()["fields"]}

    def run_job(self, profile=PROFILE, ask=None, page=None):
        """The real apply_workday and fill_page up to the mock's Submit button, which is never clicked."""
        page = page or self.page()

        def asked(msg):
            self.pauses.append((msg, self.sheet()))  # what the web app would show during this pause
            if ask:
                ask(page, msg)

        with patch.object(workday, "start_application"), patch.object(workday, "authenticate"), \
                patch.object(workday, "check_review"), patch.object(workday, "ask_human", asked):
            result = workday.apply_workday(page, "https://example.com/job/1", {**profile, "resume_path": str(self.resume)})
        self.assertIsNone(page.evaluate("() => document.body.dataset.submitted || null"))
        return result, page

    def values(self, page):
        out = {i: page.locator(f"#{i}").input_value() for i in ("fn", "a1", "city", "pr", "rf", "gm", "gy")}
        out.update({i: page.locator(f"#{i}").inner_text() for i in ("st", "lv", "fw")})
        out["radio"] = page.evaluate("() => (document.querySelector('input[name=travel]:checked') || {}).id || ''")
        out["terms"] = page.locator("#terms").is_checked()
        return out


class Sheet(Base):
    def test_each_value_the_app_set_is_listed_once_with_its_source(self):
        self.run_job()
        rows = self.sheet()["fields"]
        self.assertEqual(len(rows), len({(r["kind"], r["label"]) for r in rows}), rows)
        got = {r["label"]: (r["value"], r["kind"], r["source"], r["confidence"]) for r in rows}
        for label, want in {
            "First Name": ("Testfirst", "text", "profile:first_name", "high"),
            "Address Line 1": ("1 Example Way", "text", "profile:address1", "high"),
            "Pronouns": ("They/Them", "text", "profile:pronouns", "high"),
            "Are you willing to travel?": ("Yes", "radio", "answers:2", "high"),
            "Degree level": ("Bachelor's Degree", "select", "answers:1", "low"),  # closest option, not the rule's words
            "If you were referred, who referred you?": ("Nobody Example", "text", "text_answers:1", "high"),
            "When do you expect to graduate?": ("05/2028", "date", "date:graduation", "high"),
            "Resume": ("made_up_resume.pdf", "file", "upload:resume", "high"),
            "Terms checkbox": ("checked", "checkbox", "profile:accept_terms", "high"),
        }.items():
            self.assertEqual(got.get(label), want, f"{label}: {got}")
        self.assertEqual(got["State"][0], "New Jersey")
        self.assertNotIn("City", got)             # it already had a value
        self.assertNotIn("Favorite widget", got)  # no option matched: nothing was set

    def test_the_sheet_is_on_disk_during_a_pause(self):
        self.run_job()
        during = {r["label"] for r in self.pauses[0][1]["fields"]}  # the required widget question
        self.assertIn("Favorite widget", self.pauses[0][0])
        self.assertIn("Address Line 1", during)
        self.assertIn("Review page", self.pauses[-1][0])
        self.assertIn("Terms checkbox", {r["label"] for r in self.pauses[-1][1]["fields"]})

    def test_what_the_person_fixes_in_a_pause_is_not_claimed(self):
        def fix(page, msg):
            if "Favorite widget" in msg:
                page.evaluate("() => document.getElementById('fw').textContent = 'Round'")
        self.run_job(ask=fix)
        self.assertNotIn("Favorite widget", self.rows())

    def test_recording_changes_nothing_the_filler_enters(self):
        with_sheet = self.values(self.run_job()[1])
        with patch.object(workday, "note"), patch.object(workday, "note_rule"):
            without = self.values(self.run_job()[1])
        self.assertEqual(with_sheet, without)
        self.assertEqual((with_sheet["lv"], with_sheet["radio"], with_sheet["rf"]),
                         ("Bachelor's Degree", "t-yes", "Nobody Example"))

    def test_a_broken_sheet_never_breaks_the_run(self):
        good_result, good = self.run_job()
        boom = {name: unittest.mock.DEFAULT for name in ("record", "_write", "save", "start", "begin_pass", "which_rule")}
        with patch.multiple(filled, **boom) as broken:
            for mocked in broken.values():
                mocked.side_effect = RuntimeError("boom")
            result, page = self.run_job()
        self.assertTrue(all(broken[n].called for n in ("record", "save", "start", "begin_pass", "which_rule")))
        self.assertEqual((result, self.values(page)), (good_result, self.values(good)))

    def test_a_new_job_clears_the_last_one(self):
        filled.record("Old job question", "old", "text", "profile:old")
        filled.save(self.folder)
        page = self.page()
        with patch.object(workday, "run_steps", return_value="reviewed"):
            workday.apply_workday(page, "https://example.com/job/2", {"resume_path": "x.pdf"})
        self.assertEqual((self.sheet()["fields"], self.sheet()["job"]), ([], "https://example.com/job/2"))
        self.assertFalse(workday.JOB.get("sheet"))

    def test_passwords_never_reach_the_sheet(self):
        page = self.page()
        page.set_content('<div data-automation-id="formField-pw"><label for="p">Password</label><input id="p" type="password"></div>'
                         '<button data-automation-id="signInSubmitButton">Sign In</button>')
        with patch.dict(os.environ, {"WORKDAY_PASSWORD": "made-up-secret-123"}), \
                patch.object(workday, "ask_human", lambda msg: page.fill("#p", "made-up-secret-123")):
            workday.JOB.update(sheet=True)
            self.addCleanup(workday.JOB.update, sheet=False)
            workday.pause(page, workday.BY_HAND)
        self.assertNotIn("made-up-secret-123", (self.folder / filled.NAME).read_text())

    def test_outside_a_workday_run_nothing_is_saved_or_recorded(self):
        page = self.page()
        workday.fill_radios(page, [{"match": "willing to travel", "answer": "Yes"}])  # as generic.py calls it
        self.assertEqual(filled.current(), [])
        with patch.object(workday, "ask_human"):
            workday.pause(page, "a generic pause")
        self.assertFalse((self.folder / filled.NAME).exists())

    def test_new_work_entries_keep_one_line_each(self):
        for n, title in enumerate(("Analyst", "Intern"), 1):
            workday.note_job(f"{title} (Example Co)", [("Job Title", "text", title), ("From", "date", (6, 2025)),
                                                       ("To", "date", (8, 2025)), ("I currently work here", "check", False)],
                             {"To"}, f"experience:{n}")
        got = {r["label"]: (r["value"], r["source"]) for r in filled.current()}
        self.assertEqual(got, {"Analyst (Example Co): Job Title": ("Analyst", "experience:1"),
                               "Analyst (Example Co): From": ("06/2025", "experience:1"),
                               "Intern (Example Co): Job Title": ("Intern", "experience:2"),
                               "Intern (Example Co): From": ("06/2025", "experience:2")})

    def outlines(self, page):
        return page.evaluate("() => document.querySelectorAll('[data-aa-conf]').length")

    def test_review_pause_outlines_only_when_asked_and_always_clears(self):
        for setting, expect in ((None, False), (False, False), (True, True)):
            with self.subTest(setting=setting):
                seen = {}

                def look(page, msg):
                    if "Review page" in msg:
                        seen["painted"] = self.outlines(page)
                profile = PROFILE if setting is None else {**PROFILE, "confidence_outlines": setting}
                _, page = self.run_job(profile, ask=look)
                self.assertEqual(seen["painted"] > 0, expect, seen)
                self.assertEqual(self.outlines(page), 0)

    def test_review_pause_clears_when_submitted_by_hand_and_survives_broken_outlines(self):
        import generic
        page = self.page()
        filled.record("Address Line 1", "1 Example Way", "text", "profile:address1")

        def submitted(msg):
            self.assertGreater(self.outlines(page), 0)
            raise manual_submit.SubmittedByHand("made up")
        with patch.object(workday, "ask_human", submitted):
            with self.assertRaises(manual_submit.SubmittedByHand):
                workday.review_pause(page, "Review page", {"confidence_outlines": True})
        self.assertEqual(self.outlines(page), 0)
        asked = []
        with patch.object(generic, "paint_confidence", side_effect=RuntimeError("boom")), \
                patch.object(generic, "clear_confidence", side_effect=RuntimeError("boom")), \
                patch.object(workday, "ask_human", asked.append):
            workday.review_pause(page, "Review page", {"confidence_outlines": True})
        self.assertEqual(asked, ["Review page"])

    def test_values_set_after_the_last_page_save_are_kept_when_the_job_ends(self):
        def steps(*a):
            filled.record("Late value", "x", "text", "profile:city")
            return "stuck"
        with patch.object(workday, "run_steps", steps):
            workday.apply_workday(self.page(), "https://example.com/job/3", {"resume_path": "x.pdf"})
        self.assertIn("Late value", self.rows())

    def test_submitted_by_hand_still_comes_through(self):
        def submitted(msg):
            raise manual_submit.SubmittedByHand("made up")
        workday.JOB.update(sheet=True)
        self.addCleanup(workday.JOB.update, sheet=False)
        with patch.object(workday, "ask_human", submitted):
            with self.assertRaises(manual_submit.SubmittedByHand):
                workday.pause(self.page(), "x")


if __name__ == "__main__":
    unittest.main()
