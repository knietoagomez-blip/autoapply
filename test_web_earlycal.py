"""M3: Suggested early programs card on Programs, the assessment due date dialog on Applications, and /api/assessments."""
import json
import tempfile
import unittest
from datetime import date
from pathlib import Path

from playwright.sync_api import sync_playwright

import assessment_dates
import opens_soon
import program_guard
import programs
from test_approval import Base, row


class EarlyScreens(Base):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def start(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        f = Path(tmp.name) / "early.json"
        f.write_text(json.dumps({"version": 1, "entries": [{
            "id": "acme-insight", "firm": "Acme Capital", "program": "Insight Day", "kind": "insight", "class_years": ["freshman"],
            "last_open": "2025-09-10", "last_open_month": "2025-09", "last_close": None,
            "url": "https://example.com/acme/insight", "source_url": "https://example.com/acme/source", "verified_on": "2026-12-11", "note": ""},
            {"id": "acme-intern", "firm": "Acme Capital", "program": "Summer Analyst", "kind": "internship", "class_years": ["junior"],
             "last_open": None, "last_open_month": None, "last_close": None, "url": "https://example.com/acme/intern",
             "source_url": "https://example.com/acme/source", "verified_on": "2026-12-11", "note": ""}]}))
        old = opens_soon.FILE
        opens_soon.FILE = f
        self.addCleanup(setattr, opens_soon, "FILE", old)
        self.b = self.box([row("Example Capital", "new")])
        self.w = self.web(self.b)
        page = self.browser.new_page()
        self.addCleanup(page.close)
        self.errors = []
        page.on("pageerror", lambda e: self.errors.append(str(e)))
        page.goto(self.w.base)
        return page

    def test_programs_card_adds_once_and_guards_the_link(self):
        page = self.start()
        page.locator('#nav [data-s="programs"]').click()
        card = page.locator(".earlyprog")
        card.wait_for()
        text = card.inner_text()
        self.assertIn("Suggested early programs", text)
        self.assertIn("Acme Capital: Insight Day", text)
        self.assertNotIn("Summer Analyst", text)  # internships are not Programs suggestions
        self.assertIn("estimated from last year", card.locator("li .s").first.inner_text())
        page.locator("[data-early='acme-insight']").click()
        page.locator(".earlyprog").wait_for(state="detached")
        self.assertIn("Insight Day", page.locator(".pgpanel").inner_text())
        rows = programs.list_rows(programs.db_path(self.b.root), "tester")
        self.assertEqual([(r["organization"], r["name"], r["status"]) for r in rows], [("Acme Capital", "Insight Day", "opening_soon")])
        self.assertTrue(program_guard.is_program("https://example.com/acme/insight", program_guard.links(programs.db_path(self.b.root))))
        self.assertEqual(self.errors, [])

    def test_assessment_dialog_saves_a_due_date(self):
        page = self.start()
        page.locator('#nav [data-s="apps"]').click()
        page.locator("tbody tr").first.wait_for()
        page.locator("[data-asmt]").first.evaluate("b => b.click()")
        page.locator("#asmtDlg[open]").wait_for()
        page.locator("#asmtDue").fill(date.today().replace(day=1).isoformat())
        page.locator("#asmtVendor").select_option("HireVue")
        page.locator("#asmtSave").click()
        page.locator("#asmtDlg[open]").wait_for(state="detached")
        items = assessment_dates.load(self.b.person)["items"]
        self.assertEqual([(i["firm"], i["vendor"], i["source"]) for i in items], [("Example Capital", "HireVue", "manual")])
        self.assertEqual(self.errors, [])


class AssessmentsApi(Base):
    def test_add_done_remove(self):
        w = self.web(self.box([row("Example Capital", "new")]))
        code, got = w.call("/api/assessments", {"action": "add", "firm": "Example Capital", "vendor": "SHL", "due": "2027-02-01"})
        self.assertEqual(code, 200, got)
        self.assertEqual(len(got["items"]), 1)
        self.assertIn("SHL", got["vendors"])
        i = got["items"][0]
        code, got = w.call("/api/assessments", {"action": "done", "id": i["id"]})
        self.assertTrue(got["items"][0]["done"])
        code, got = w.call("/api/assessments")
        self.assertEqual(got["items"][0]["id"], i["id"])
        code, got = w.call("/api/assessments", {"action": "remove", "id": i["id"]})
        self.assertEqual((code, got["items"]), (200, []))

    def test_bad_input_is_refused(self):
        w = self.web(self.box([row("Example Capital", "new")]))
        for body in ({"action": "add", "vendor": "Nope", "due": "2027-02-01"}, {"action": "add", "vendor": "SHL", "due": "soon"},
                     {"action": "remove", "id": "zzz"}, {"action": "boom"}):
            code, got = w.call("/api/assessments", body)
            self.assertEqual(code, 400, (body, got))
        self.assertEqual(w.call("/api/assessments")[1]["items"], [])

    def test_early_programs_routes(self):
        w = self.web(self.box([row("Example Capital", "new")]))
        code, got = w.call("/api/early-programs")
        self.assertEqual(code, 200)
        self.assertTrue(got["items"])
        code, got = w.call("/api/early-programs/add", {"id": "nope"})
        self.assertEqual(code, 400)


if __name__ == "__main__":
    unittest.main()
