"""M5: routes and page for the essay warning, resume per desk, essays export and the fill counts switch."""
import json
import shutil
import unittest
import urllib.error
import urllib.request

import yaml
from playwright.sync_api import sync_playwright

import essay_log
import prefs
from test_approval import Base, row, url

PROFILE = """first_name: Test
# my resumes
resumes_by_desk:
  # banking first
  "IB|investment banking": resume-ib.pdf
essays:
  - keywords: [why, firm]
    answer: "Because Acme Capital is a great firm."
    short: "Acme is great."
  - match: "(?i)leadership"
    answer: "I led a club."
"""
ESSAY = "Because Acme Capital is a great firm."


def sheet_for(u):
    return {"url": u, "job": u, "fields": [{"label": "Why us?", "value": ESSAY, "kind": "textarea", "source": "essay:why, firm",
                                            "confidence": "medium"}]}


class Routes(Base):
    def setUp(self):
        self.b = self.box([row("Acme Capital", "reviewed", desk="IB"), row("Acme Capital, Inc.", "new", desk="S&T")])
        self.b.person.joinpath("profile.yaml").write_text(PROFILE, encoding="utf-8")
        for n in ("resume-ib.pdf", "resume-st.pdf", "notes.txt"):
            (self.b.person / n).write_bytes(b"%PDF-1.4\n")
        self.w = self.web(self.b)

    def test_essays_export_is_the_v1_file(self):
        with urllib.request.urlopen(f"{self.w.base}/api/essays/export?person=tester&token={self.w.m.TOKEN}", timeout=10) as r:
            self.assertIn("attachment", r.headers["Content-Disposition"])
            data = json.loads(r.read())
        self.assertEqual(data, {"format": "handsoff-essays", "version": 1, "essays": [
            {"keywords": ["why", "firm"], "match": "", "answer": ESSAY, "short": "Acme is great."},
            {"keywords": [], "match": "(?i)leadership", "answer": "I led a club.", "short": ""}]})
        raw = json.dumps(data)
        self.assertNotIn("first_name", raw)
        with self.assertRaises(urllib.error.HTTPError):
            urllib.request.urlopen(f"{self.w.base}/api/essays/export?person=tester", timeout=10)

    def test_resumes_by_desk_get_and_save_keep_comments(self):
        code, j = self.w.call("/api/profile/resumes-by-desk")
        self.assertEqual(code, 200)
        self.assertEqual(j["rows"], [{"match": "IB|investment banking", "file": "resume-ib.pdf"}])
        self.assertEqual(j["files"], ["resume-ib.pdf", "resume-st.pdf"])  # no .txt
        code, j2 = self.w.call("/api/profile/resumes-by-desk", {"base": j["base"], "rows": [
            {"match": "IB|investment banking", "file": "resume-ib.pdf"}, {"match": "S&T|trading", "file": "resume-st.pdf"}]})
        self.assertEqual(code, 200, j2)
        text = (self.b.person / "profile.yaml").read_text(encoding="utf-8")
        self.assertIn("# banking first", text)
        self.assertIn("# my resumes", text)
        self.assertEqual(list(yaml.safe_load(text)["resumes_by_desk"]), ["IB|investment banking", "S&T|trading"])
        self.assertEqual(yaml.safe_load(text)["essays"][0]["answer"], ESSAY)

    def test_resumes_save_refuses_stale_page_missing_file_and_bad_pattern(self):
        _, j = self.w.call("/api/profile/resumes-by-desk")
        before = (self.b.person / "profile.yaml").read_bytes()
        self.assertEqual(self.w.call("/api/profile/resumes-by-desk", {"base": "stale", "rows": []})[0], 409)
        self.assertEqual(self.w.call("/api/profile/resumes-by-desk", {"base": j["base"], "rows": [{"match": "IB", "file": "gone.pdf"}]})[0], 400)
        self.assertEqual(self.w.call("/api/profile/resumes-by-desk", {"base": j["base"], "rows": [{"match": "(IB", "file": "resume-st.pdf"}]})[0], 400)
        self.assertEqual(self.w.call("/api/profile/resumes-by-desk", {"base": j["base"], "rows": [{"match": "IB", "file": "../x.pdf"}]})[0], 400)
        self.assertEqual((self.b.person / "profile.yaml").read_bytes(), before)

    def test_resumes_save_is_refused_during_a_run(self):
        _, j = self.w.call("/api/profile/resumes-by-desk")
        self.w.m.active = lambda name: True
        self.assertEqual(self.w.call("/api/profile/resumes-by-desk", {"base": j["base"], "rows": []})[0], 409)

    def test_essay_dupes_route(self):
        from urllib.parse import quote
        a, b = url("Acme Capital"), url("Acme Capital, Inc.")
        (self.b.person / "filled_fields.json").write_text(json.dumps(sheet_for(a)), encoding="utf-8")
        essay_log.on_job_end(self.b.person, {"url": a, "firm": "Acme Capital", "desk": "IB", "title": "Analyst", "status": "reviewed"})
        code, j = self.w.call("/api/essay-dupes")
        self.assertEqual((code, j["warnings"], j["urls"]), (200, [], []))
        (self.b.person / "filled_fields.json").write_text(json.dumps(sheet_for(b)), encoding="utf-8")
        req = urllib.request.Request(f"{self.w.base}/api/essay-dupes?person=tester&url={quote(b, safe='')}", headers={"X-Token": self.w.m.TOKEN})
        with urllib.request.urlopen(req, timeout=10) as r:
            j = json.loads(r.read())
        self.assertEqual([(w["desk"], w["firm_label"]) for w in j["warnings"]], [("IB", "Acme Capital")])
        essay_log.on_job_end(self.b.person, {"url": b, "firm": "Acme Capital, Inc.", "desk": "S&T", "title": "Markets", "status": "reviewed"})
        code, j = self.w.call("/api/essay-dupes")
        self.assertEqual(sorted(j["urls"]), sorted([a, b]))


class Page(Base):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def setUp(self):
        self.b = self.box([row("Acme Capital", "reviewed", desk="IB"), row("Birch", "new")])
        (self.b.person / "profile.yaml").write_text(PROFILE, encoding="utf-8")
        (self.b.person / "resume-ib.pdf").write_bytes(b"%PDF-1.4\n")
        (self.b.person / "resume-st.pdf").write_bytes(b"%PDF-1.4\n")

    def open(self):
        self.w = self.web(self.b)
        page = self.browser.new_page(viewport={"width": 1280, "height": 1000})
        self.addCleanup(page.close)
        self.errors = []
        page.on("pageerror", lambda e: self.errors.append(str(e)))
        page.goto(self.w.base)
        page.locator("#nav button").first.wait_for()
        return page

    def test_profile_cards_save_a_resume_row(self):
        page = self.open()
        page.locator('#nav [data-s="profile"]').click()
        page.locator("#abResumes").wait_for()
        self.assertIn("Use your essays in Chrome", page.locator("#view").inner_text())
        href = page.locator("#abExport").get_attribute("href")
        self.assertTrue(href.startswith("/api/essays/export?person=tester&token="))
        page.locator("#abAdd").select_option("S&T")
        page.locator('[data-ab-file="1"]').select_option("resume-st.pdf")
        page.locator("#abSave").click()
        page.locator("#abResumes .ab-row").nth(1).wait_for()
        page.wait_for_function("document.querySelectorAll('#abResumes .ab-row').length===2")
        text = (self.b.person / "profile.yaml").read_text(encoding="utf-8")
        self.assertEqual(yaml.safe_load(text)["resumes_by_desk"]["S&T|sales|trading"], "resume-st.pdf")
        self.assertIn("# banking first", text)
        self.assertEqual(self.errors, [])

    def test_same_essay_badge_on_logged_duplicates(self):
        a, b = url("Acme Capital"), url("Birch")
        for u, desk, t in ((a, "IB", "Analyst"), (b, "S&T", "Markets")):
            (self.b.person / "filled_fields.json").write_text(json.dumps(sheet_for(u)), encoding="utf-8")
            essay_log.on_job_end(self.b.person, {"url": u, "firm": "Acme Capital", "desk": desk, "title": t, "status": "reviewed"})
        page = self.open()
        page.click('#nav [data-s="apps"]')
        page.wait_for_selector("#view table")
        page.wait_for_function("document.querySelectorAll('.ab-same').length>=1")
        self.assertEqual(self.errors, [])

    def test_fill_counts_switch_is_off_and_saves_to_prefs(self):
        page = self.open()
        page.locator("#settings").click()
        page.locator('[data-set-nav="Privacy"]').click()
        box = page.locator("#fillStatsOn")
        box.wait_for()
        page.wait_for_function("!document.getElementById('fillStatsOn').disabled")
        self.assertFalse(box.is_checked())
        self.assertIn("Never what you typed, never which jobs", page.locator("#settingsBody").inner_text())
        self.assertFalse(prefs.load(self.b.person)["fill_stats"])
        box.check()
        page.wait_for_function("true")
        for _ in range(50):
            if prefs.load(self.b.person)["fill_stats"]:
                break
            page.wait_for_timeout(100)
        self.assertTrue(prefs.load(self.b.person)["fill_stats"])
        self.assertEqual(self.errors, [])


if __name__ == "__main__":
    unittest.main()
