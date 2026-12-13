"""R16: a resume per desk (resume_pick.py, file_limits `first`, generic.upload_files, doctor row). Made-up files."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from playwright.sync_api import sync_playwright

import doctor
import file_limits as fl
import generic
import placeholders
import resume_pick
from test_doctor import Fake, pdf

HERE = Path(__file__).parent
MOCK = (HERE / "mocks" / "resume_only.html").resolve().as_uri()
MOCK_PDF_ONLY = (HERE / "mocks" / "upload_limits.html").resolve().as_uri()  # resume box: PDF only, 1 MB
RULES = {"IB|investment banking": "resume-ib.pdf", "S&T|sales|trading": "resume-st.pdf"}


class Pick(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        for n in ("resume-ib.pdf", "resume-st.pdf"):
            pdf(self.dir / n)

    def choose(self, job, rules=RULES):
        return resume_pick.choose({"resumes_by_desk": rules}, job, self.dir)

    def test_desk_match_case_insensitive(self):
        self.assertEqual(self.choose({"desk": "investment BANKING"}), (str(self.dir / "resume-ib.pdf"), None))
        self.assertEqual(self.choose({"desk": "Sales & Trading"})[0], str(self.dir / "resume-st.pdf"))

    def test_title_fallback_and_desk_first(self):
        self.assertEqual(self.choose({"desk": "", "title": "Summer 2027 Trading Analyst"})[0], str(self.dir / "resume-st.pdf"))
        self.assertEqual(self.choose({"desk": "Trading", "title": "IB Analyst"})[0], str(self.dir / "resume-st.pdf"))

    def test_first_match_wins(self):
        rules = {"bank": "resume-ib.pdf", "banking": "resume-st.pdf"}
        self.assertEqual(self.choose({"desk": "Banking"}, rules)[0], str(self.dir / "resume-ib.pdf"))

    def test_missing_file_gives_note(self):
        p, why = self.choose({"desk": "IB"}, {"IB": "nope.pdf"})
        self.assertIsNone(p)
        self.assertEqual(why, "resume for IB not found: nope.pdf, used resume_path")

    def test_nothing_to_do(self):
        self.assertEqual(self.choose({"desk": "Research"}), (None, None))
        self.assertEqual(self.choose(None), (None, None))
        self.assertEqual(self.choose({}), (None, None))
        self.assertEqual(resume_pick.choose({}, {"desk": "IB"}, self.dir), (None, None))
        self.assertEqual(resume_pick.choose({"resumes_by_desk": {}}, {"desk": "IB"}, self.dir), (None, None))

    def test_absolute_path_stays(self):
        other = tempfile.TemporaryDirectory()
        self.addCleanup(other.cleanup)
        f = Path(other.name) / "abs.pdf"
        pdf(f)
        self.assertEqual(self.choose({"desk": "IB"}, {"IB": str(f)}), (str(f), None))

    def test_posting_text_is_the_last_fallback(self):  # M5
        self.assertEqual(self.choose({"desk": "", "title": "Summer Analyst", "desc": "Join our investment banking team"})[0],
                         str(self.dir / "resume-ib.pdf"))
        # desk and title win over the posting text
        self.assertEqual(self.choose({"desk": "Trading", "title": "", "desc": "investment banking"})[0], str(self.dir / "resume-st.pdf"))
        self.assertEqual(self.choose({"desk": "Research", "desc": "Nothing relevant here"}), (None, None))
        self.assertEqual(self.choose({"desk": "Research", "desc": ""}), (None, None))

    def test_suggest_role_and_file(self):  # M5
        prof = {"resumes_by_desk": RULES}
        self.assertEqual(resume_pick.suggest(prof, "We are hiring summer interns in Investment Banking"), ("IB", "resume-ib.pdf"))
        self.assertEqual(resume_pick.suggest(prof, "Sales and trading analyst, global markets"), ("S&T", "resume-st.pdf"))
        self.assertEqual(resume_pick.suggest(prof, "Equity research associate intern"), ("Research", None))
        self.assertEqual(resume_pick.suggest({}, "private equity internship"), ("PE", None))
        self.assertEqual(resume_pick.suggest(prof, "Front desk receptionist"), (None, None))
        self.assertEqual(resume_pick.suggest(prof, ""), (None, None))
        self.assertEqual(resume_pick.suggest({"resumes_by_desk": {"(bad": "a.pdf"}}, "software engineer"), ("SWE", None))

    def test_every_pattern_role_is_a_known_role(self):  # M5
        from job_labels import ROLES
        self.assertTrue(set(resume_pick.ROLE_PATTERNS) <= set(ROLES))

    def test_bad_settings(self):
        with self.assertRaises(ValueError) as cm:
            resume_pick.settings({"resumes_by_desk": {"(IB": "a.pdf"}})
        self.assertIn("(IB", str(cm.exception))
        for bad in (["IB"], {"IB": 3}, {"IB": ""}):
            with self.assertRaises(ValueError):
                resume_pick.settings({"resumes_by_desk": bad})
        self.assertEqual(resume_pick.settings({}), [])


class Limits(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        d = Path(self.tmp.name)
        self.main, self.desk, self.docx = (str(d / n) for n in ("main.pdf", "desk.pdf", "desk.docx"))
        for p in (self.main, self.desk, self.docx):
            Path(p).write_bytes(b"x" * 100)
        self.profile = {"resume_path": self.main, "resume_alt_paths": [self.desk]}

    def test_first_goes_first_without_duplicates(self):
        self.assertEqual(fl.candidates("resume", self.profile, self.desk), [self.desk, self.main])
        self.assertEqual(fl.pick("resume", self.profile, None, None, self.desk)[0], self.desk)

    def test_default_is_old_behavior(self):
        self.assertEqual(fl.candidates("resume", self.profile), [self.main, self.desk])
        self.assertEqual(fl.pick("resume", self.profile, None, None)[0], self.main)
        self.assertEqual(fl.candidates("cover", {"cover_letter_path": self.main}, self.desk), [self.main])

    def test_first_that_does_not_fit_falls_back(self):
        self.assertEqual(fl.pick("resume", self.profile, {"pdf"}, None, self.docx)[0], self.main)


class Upload(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.tmp.name)
        for n in ("resume-ib.pdf", "resume-st.pdf", "resume.pdf"):
            pdf(cls.dir / n)
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()
        cls.tmp.cleanup()

    def upload(self, job, rules=RULES, url=MOCK):
        profile = {"resume_path": str(self.dir / "resume.pdf"), "resumes_by_desk": rules}
        done = set()
        page = self.browser.new_page()
        real = page.wait_for_timeout
        page.wait_for_timeout = lambda ms: real(min(ms, 50))
        try:
            page.goto(url)
            placeholders.set_job(job)
            with mock.patch.object(generic.paths.ACTIVE, "dir", self.dir, create=True):
                generic.upload_files(page, profile, done)
                generic.upload_files(page, profile, done)  # second round must not re-pick or re-upload
            return page.evaluate("window.got").get("resume")
        finally:
            placeholders.clear()
            page.close()

    def test_desk_picks_file(self):
        self.assertEqual(self.upload({"desk": "Investment Banking", "title": "Analyst"}), "resume-ib.pdf")
        self.assertEqual(self.upload({"desk": "Sales & Trading"}), "resume-st.pdf")

    def test_posting_text_on_the_page_picks_file_once(self):  # M5
        page_html = "data:text/html,<body><h1>Summer Analyst</h1><p>Our investment banking group</p><label>Resume</label><input type=file id=resume name=resume></body>"
        profile = {"resume_path": str(self.dir / "resume.pdf"), "resumes_by_desk": RULES}
        page = self.browser.new_page()
        real = page.wait_for_timeout
        page.wait_for_timeout = lambda ms: real(min(ms, 50))
        try:
            page.goto(page_html)
            page.evaluate("window.got={};document.querySelector('input').addEventListener('change',i=>{window.got.resume=i.target.files[0].name})")
            placeholders.set_job({"desk": "", "title": "Summer Analyst"})
            done = set()
            with mock.patch.object(generic.paths.ACTIVE, "dir", self.dir, create=True):
                generic.upload_files(page, profile, done)
            self.assertEqual(page.evaluate("window.got").get("resume"), "resume-ib.pdf")
            self.assertIn("resume-pick:" + str(self.dir / "resume-ib.pdf"), done)
        finally:
            placeholders.clear()
            page.close()

    def test_no_match_uses_resume_path(self):
        self.assertEqual(self.upload({"desk": "Research", "title": "Analyst"}), "resume.pdf")

    def test_no_job_uses_resume_path(self):
        self.assertEqual(self.upload(None), "resume.pdf")

    def test_missing_file_uses_resume_path(self):
        self.assertEqual(self.upload({"desk": "IB"}, {"IB": "gone.pdf"}), "resume.pdf")

    def test_box_limit_falls_back(self):
        # the mock's resume box takes PDF only; a .docx desk resume must not be sent
        d = self.dir / "resume-ib.docx"
        d.write_bytes(b"x" * 50)
        self.assertEqual(self.upload({"desk": "IB"}, {"IB": "resume-ib.docx"}, MOCK_PDF_ONLY), "resume.pdf")


class DoctorRow(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def checks(self, profile):
        f = Fake(self.tmp.name, profile=profile)
        pdf(f.person / "resume.pdf")
        pdf(f.person / "resume-ib.pdf")
        return {c["id"]: c for c in doctor.run_checks(f, "ann")}

    def test_absent_means_no_row(self):
        res = self.checks({"resume_path": "resume.pdf"})
        self.assertFalse([k for k in res if "resumes_by_desk" in k])

    def test_ok_and_missing(self):
        res = self.checks({"resume_path": "resume.pdf",
                           "resumes_by_desk": {"IB": "resume-ib.pdf", "S&T": "resume-st.pdf"}})
        self.assertEqual(res["profile.resumes_by_desk.1"]["status"], "ok")
        self.assertEqual(res["profile.resumes_by_desk.2"]["status"], "fail")
        self.assertIn("resume-st.pdf", res["profile.resumes_by_desk.2"]["detail"])

    def test_bad_setting_is_a_fail_row(self):
        res = self.checks({"resume_path": "resume.pdf", "resumes_by_desk": {"(": "a.pdf"}})
        self.assertEqual(res["profile.resumes_by_desk"]["status"], "fail")


if __name__ == "__main__":
    unittest.main()
