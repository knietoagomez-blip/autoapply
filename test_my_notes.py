"""The person's own Interviewing flag and note on each job (csvstore.USER_COLS, /api/annotate, the page)."""
import tempfile
import unittest
from pathlib import Path

from playwright.sync_api import sync_playwright

import csvstore
from test_approval import Base, row
from test_csvstore import OLD, ROWS, old_bytes


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.f = Path(self.tmp.name) / "tracker.csv"

    def test_old_tracker_gets_no_new_columns_until_used(self):
        self.f.write_bytes(old_bytes(ROWS))
        rows = csvstore.load_rows(self.f)
        rows[0]["status"] = "reviewed"
        csvstore.save_rows(rows, self.f)
        self.assertEqual(self.f.read_text().splitlines()[0].split(","), OLD)

    def test_stale_save_keeps_flag_and_note_from_disk(self):
        self.f.write_bytes(old_bytes(ROWS))
        stale = csvstore.load_rows(self.f)  # a run loads the tracker...
        fresh = csvstore.load_rows(self.f)  # ...then the web app writes a note
        fresh[1].update(interviewing="yes", my_notes="Superday Dec 4\nask about desk")
        csvstore.save_rows(fresh, self.f, user_cols=True)
        stale[1]["status"] = "submitted"  # the run finishes and saves what it loaded
        stale.append({"url": "https://x/3", "status": "new"})
        csvstore.save_rows(stale, self.f)
        got = {r["url"]: r for r in csvstore.load_rows(self.f)}
        self.assertEqual((got["https://x/2"]["status"], got["https://x/2"]["interviewing"],
                          got["https://x/2"]["my_notes"]), ("submitted", "yes", "Superday Dec 4\nask about desk"))
        self.assertEqual((got["https://x/1"]["my_notes"], got["https://x/3"]["interviewing"]), ("", ""))

    def test_only_user_save_can_clear(self):
        self.f.write_bytes(old_bytes(ROWS))
        rows = csvstore.load_rows(self.f)
        rows[0]["my_notes"] = "x"
        csvstore.save_rows(rows, self.f, user_cols=True)
        rows = csvstore.load_rows(self.f)
        rows[0]["my_notes"] = ""
        csvstore.save_rows(rows, self.f)  # not the web app's note save: disk value wins
        self.assertEqual(csvstore.load_rows(self.f)[0]["my_notes"], "x")
        rows[0]["my_notes"] = ""
        csvstore.save_rows(rows, self.f, user_cols=True)
        self.assertEqual(csvstore.load_rows(self.f)[0]["my_notes"], "")


class ApiTests(Base):
    def test_annotate(self):
        for setting in ("require_approval: true\n", ""):
            box = self.box([row("a", "submitted"), row("b", "new")], setting=setting)
            web = self.web(box)
            u = box.rows()[0]["url"]
            code, j = web.call("/api/tracker")
            self.assertEqual((code, "interviewing" in j["rows"][0]), (200, False))  # old tracker: reply unchanged
            code, j = web.call("/api/annotate", {"url": u, "interviewing": True, "my_notes": " Recruiter: Pat\r\n"})
            self.assertEqual(code, 200, j)
            r = box.rows()[0]
            self.assertEqual((r["status"], r["interviewing"], r["my_notes"]), ("submitted", "yes", "Recruiter: Pat"))
            web.call("/api/annotate", {"url": u, "interviewing": False})
            self.assertEqual((box.rows()[0]["interviewing"], box.rows()[0]["my_notes"]), ("", "Recruiter: Pat"))
            for bad in ({"url": u}, {"url": u, "interviewing": "yes"}, {"url": u, "my_notes": 5},
                        {"url": u, "my_notes": "x" * 4001}, {"url": "https://nope", "my_notes": "x"}):
                code, j = web.call("/api/annotate", bad)
                self.assertEqual(code, 400, bad)

    def test_status_change_keeps_note(self):
        box = self.box([row("a", "review")])
        web = self.web(box)
        u = box.rows()[0]["url"]
        web.call("/api/annotate", {"url": u, "my_notes": "referral from Sam"})
        code, j = web.call("/api/status", {"url": u, "status": "skipped"})
        self.assertEqual(code, 200, j)
        self.assertEqual((box.rows()[0]["status"], box.rows()[0]["my_notes"]), ("skipped", "referral from Sam"))


class UiTests(Base):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def test_flag_filter_and_note(self):
        box = self.box([row("a", "submitted"), row("b", "submitted"), row("c", "new", "")], setting="")
        web = self.web(box)
        page = self.browser.new_page()
        self.addCleanup(page.close)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(web.base)
        page.locator('.stat[data-f="interviewing"]').wait_for()
        self.assertIn("0", page.locator('.stat[data-f="interviewing"] .n').inner_text())
        page.locator('#nav [data-s="apps"]').click()
        tr = page.locator("tbody tr", has_text="Role b")
        tr.locator("summary").click()
        tr.locator("[data-int]").click()
        tr.locator(".p-int").wait_for()
        self.assertEqual({r["firm"]: r["interviewing"] for r in box.rows()}, {"a": "", "b": "yes", "c": ""})
        page.locator('.tab[data-f="interviewing"]').click()
        self.assertEqual(page.locator("tbody tr").count(), 1)
        self.assertIn("1", page.locator('.tab[data-f="interviewing"] .c').inner_text())
        tr = page.locator("tbody tr", has_text="Role b")
        tr.locator("summary").click()
        tr.locator("[data-note]").click()
        page.locator("#noteText").fill("Superday Dec 4 <b>bring</b> transcript")
        page.locator("#noteSave").click()
        note = page.locator("tbody .mynote")
        note.wait_for()
        self.assertEqual(note.inner_text(), "Superday Dec 4 <b>bring</b> transcript")
        self.assertFalse(page.locator("#noteDlg").is_visible())
        self.assertEqual(box.rows()[1]["my_notes"], "Superday Dec 4 <b>bring</b> transcript")
        page.locator('.tab[data-f="all"]').click()
        page.locator("#q").fill("superday")
        self.assertEqual(page.locator("tbody tr").count(), 1)
        page.locator("#q").fill("")
        page.locator("tbody .mynote").click()  # clicking the note opens it again
        page.locator("#noteText").fill("")
        page.locator("#noteSave").click()
        page.locator("tbody .mynote").wait_for(state="detached")
        self.assertEqual(box.rows()[1]["my_notes"], "")
        self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()
