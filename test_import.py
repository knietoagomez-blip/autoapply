"""Importing a person's own spreadsheet of applications (importer.py, /api/import, Import my sheet)."""
import base64
import csv
import io
import subprocess
import sys
import unittest
import zipfile
from datetime import date

from playwright.sync_api import sync_playwright

import csvstore
import importer
from test_approval import Base, row, url

TODAY = date(2026, 11, 26)
HOME = "https://acme.wd1.myworkdayjobs.com/en-US/careers/userHome"
SHEET = [
    ["Company", "Job title", "Location", "URL", "Date applied", "Status", "Comments"],
    ["Acme Bank", "Summer Analyst - Markets", "New York", "https://acme.example/jobs/1", "8/16/2026", "Assessment", ""],
    ["Acme Bank", "Summer Analyst - Research", "New York", HOME, "8/20/2026", "Ghosted 👻", ""],
    ["Acme Bank", "Summer Analyst - Risk", "New York", HOME, "8/20/2026", "Interviewing ", "Superday Dec 4"],
    ["Beta Capital", "Investment Intern\n", "Boston, MA", "", "8 Dec ", "Rejected", ""],
    ["Gamma", "Trading Intern", "Chicago", "referral from Sam", "8/26/2031", "Wait for reply", ""],
    ["GAMMA", "Trading Intern", "chicago", "", "9/1/2026", "Wait for reply", ""],
    ["Delta", "Credit Intern", "NY", "", "", "Moving forward?", ""],
    ["", "", "", "", "", "", ""],
    ["Epsilon", "", "NY", "", "", "Applied", ""],
    ["Zeta", "Sales Intern", "", "https://zeta.example/j/9", "", "Rejected", ""],
    ["Eta", "Ops Intern", "", "https://eta.example/j/3", "", "Applied", ""],
]


def csv_bytes(table):
    buf = io.StringIO(newline="")
    csv.writer(buf).writerows(table)
    return buf.getvalue().encode("utf-8-sig")


def xlsx_bytes(table, date_cells=()):
    """A minimal workbook like Excel writes: shared strings, inline numbers, a date style."""
    strings, cells_xml = [], []
    for r, line in enumerate(table, start=1):
        cs = []
        for c, v in enumerate(line):
            ref = f"{chr(65 + c)}{r}"
            if (r, c) in date_cells:
                cs.append(f'<c r="{ref}" s="1"><v>{v}</v></c>')
            elif isinstance(v, (int, float)):
                cs.append(f'<c r="{ref}"><v>{v}</v></c>')
            elif v:
                strings.append(v)
                cs.append(f'<c r="{ref}" t="s"><v>{len(strings) - 1}</v></c>')
        cells_xml.append(f'<row r="{r}">{"".join(cs)}</row>')
    esc = lambda t: t.replace("&", "&amp;").replace("<", "&lt;")
    m = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    files = {
        "[Content_Types].xml": "<Types/>",
        "xl/workbook.xml": f'<workbook {m} xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                           '<sheets><sheet name="Tracker" sheetId="1" r:id="rId1"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels": '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                                      '<Relationship Id="rId1" Target="worksheets/sheet1.xml"/></Relationships>',
        "xl/sharedStrings.xml": f"<sst {m}>" + "".join(f"<si><t>{esc(s)}</t></si>" for s in strings) + "</sst>",
        "xl/styles.xml": f'<styleSheet {m}><cellXfs><xf numFmtId="0"/><xf numFmtId="14"/></cellXfs></styleSheet>',
        "xl/worksheets/sheet1.xml": f"<worksheet {m}><sheetData>{''.join(cells_xml)}</sheetData></worksheet>",
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for k, v in files.items():
            z.writestr(k, v)
    return buf.getvalue()


def plan(table=SHEET, existing=(), **kw):
    header, rows = importer.read_table("s.csv", csv_bytes(table))
    return importer.plan(header, rows, existing=existing, source="mine.csv", today=TODAY, **kw)


class PlanTests(unittest.TestCase):
    def test_columns_statuses_and_results(self):
        p = plan()
        self.assertEqual(p["columns"], {"firm": 0, "title": 1, "location": 2, "url": 3, "date": 4, "status": 5,
                                        "notes": 6})
        acts = {s["value"]: (s["action"], s["known"]) for s in p["statuses"]}
        self.assertEqual(acts["Assessment"], ("submitted", True))
        self.assertEqual(acts["Ghosted 👻"], ("skip", True))
        self.assertEqual(acts["Interviewing"], ("interviewing", True))
        self.assertEqual(acts["Rejected"], ("skip", True))
        self.assertEqual(acts["Moving forward?"], ("submitted", False))  # added, but shown as a word to check
        res = {(i["firm"], i["title"]): (i["result"], i["why"]) for i in p["items"]}
        self.assertEqual(res[("GAMMA", "Trading Intern")], ("duplicate", "same job as line 6"))
        self.assertEqual(res[("Epsilon", "")], ("ignored", "no company or role"))
        self.assertEqual(p["counts"], {"add": 5, "update": 0, "unchanged": 0, "skip": 3, "duplicate": 1, "ignored": 1, "ambiguous": 0})
        self.assertEqual(p["interviewing"], 1)

    def test_rows_added(self):
        added = {r["firm"]: r for r in plan()["rows"]}
        self.assertNotIn("Beta Capital", added)  # rejected: left out
        self.assertNotIn("Zeta", added)
        a = next(r for r in plan()["rows"] if r["title"] == "Summer Analyst - Markets")
        self.assertEqual((a["status"], a["url"], a["found"], a["interviewing"]),
                         ("submitted", "https://acme.example/jobs/1", "2026-08-16", ""))
        self.assertEqual(a["notes"], "imported from mine.csv (status: Assessment; applied 8/16/2026)")
        risk = next(r for r in plan()["rows"] if r["title"].endswith("Risk"))
        # a careers home page pasted on several jobs: still opens, but one key per job
        self.assertTrue(risk["url"].startswith(HOME + "#import-"))
        self.assertEqual((risk["interviewing"], risk["my_notes"]), ("yes", "Superday Dec 4"))
        g = added["Gamma"]
        self.assertTrue(g["url"].startswith("import:"))
        self.assertEqual(g["my_notes"], "Link column said: referral from Sam")
        self.assertEqual(g["found"], TODAY.isoformat())  # 2031 is a typo: kept in notes only
        self.assertIn("applied 8/26/2031", g["notes"])

    def test_jobs_already_in_tracker_are_updated_not_added(self):
        def mk(firm, title, status, link, **kw):
            return {**row("x", status), "firm": firm, "title": title, "url": link, **kw}
        existing = [mk("Acme Bank", "Summer Analyst - Risk", "new", url("risk"), location="New York"),
                    mk("Zeta", "Sales Intern", "new", "https://zeta.example/j/9/"),
                    mk("Eta", "Ops Intern", "submitted", "https://eta.example/j/3", my_notes="mine")]
        p = plan(existing=existing)
        by = {r["firm"]: r for r in p["rows"][:3]}
        risk = by["Acme Bank"]
        self.assertEqual((risk["status"], risk["interviewing"], risk["url"], risk["my_notes"]),
                         ("submitted", "yes", url("risk"), "Superday Dec 4"))
        self.assertEqual(by["Zeta"]["status"], "skipped")  # rejected and not sent yet: never apply to it
        self.assertEqual((by["Eta"]["status"], by["Eta"]["my_notes"]), ("submitted", "mine"))
        self.assertEqual(sum(1 for r in p["rows"] if r["title"] == "Summer Analyst - Risk"), 1)
        self.assertEqual((p["counts"]["update"], p["counts"]["unchanged"]), (2, 1))
        again = plan(existing=p["rows"])  # importing the same sheet twice changes nothing
        self.assertEqual((again["counts"]["add"], again["counts"]["update"]), (0, 0))
        self.assertEqual(again["rows"], p["rows"])
        self.assertEqual(existing[0]["status"], "new")  # planning changes nothing it was given

    def test_choices_override(self):
        p = plan(actions={"Ghosted 👻": "submitted", "Assessment": "interviewing"}, columns={"notes": None})
        titles = {r["title"]: r for r in p["rows"]}
        self.assertIn("Summer Analyst - Research", titles)
        self.assertEqual(titles["Summer Analyst - Markets"]["interviewing"], "yes")
        self.assertEqual(next(r for r in p["rows"] if r["title"].endswith("Risk"))["my_notes"], "")
        with self.assertRaises(ValueError):
            plan(actions={"Rejected": "delete"})
        with self.assertRaises(ValueError):
            plan(columns={"firm": None})

    def test_xlsx_and_other_headers(self):
        table = [["Firm", "Position", "Applied on", "Stage"],
                 ["Acme", "Analyst Intern", 46250, "Phone screen"],
                 ["Beta", "Quant Intern", "", "No offer - declined"]]
        header, rows = importer.read_table("t.xlsx", xlsx_bytes(table, date_cells={(2, 2)}))
        self.assertEqual(rows[0], ["Acme", "Analyst Intern", "2026-08-16", "Phone screen"])
        p = importer.plan(header, rows, today=TODAY)
        self.assertEqual([(r["firm"], r["found"], r["interviewing"]) for r in p["rows"]],
                         [("Acme", "2026-08-16", "yes")])

    def test_bad_files(self):
        for data in (b"", b"PK\x03\x04junk", b"x" * (importer.MAX_BYTES + 1)):
            with self.assertRaises(ValueError):
                importer.read_table("a.xlsx", data)
        header, rows = importer.read_table("a.csv", "Firma;Puesto\nAcme;Intern\n".encode("cp1252"))
        with self.assertRaises(ValueError):  # neither column recognised: the person picks them
            importer.plan(header, rows)
        self.assertEqual(importer.plan(header, rows, {"firm": 0, "title": 1})["counts"]["add"], 1)


class WebTests(Base):
    def body(self, table=SHEET, **kw):
        return {"filename": "mine.csv", "data": base64.b64encode(csv_bytes(table)).decode(), **kw}

    def test_preview_then_import_keeps_a_copy(self):
        box = self.box([row("a", "new")], setting="")
        web = self.web(box)
        before = box.tracker.read_bytes()
        code, p = web.call("/api/import/preview", self.body())
        self.assertEqual((code, p["counts"]["add"], "rows" in p), (200, 5, False))
        self.assertEqual(box.tracker.read_bytes(), before)
        code, j = web.call("/api/import", self.body(actions={"Moving forward?": "skip"}))
        self.assertEqual(code, 200, j)
        self.assertEqual(j["imported"]["add"], 4)
        copies = list(box.person.glob("tracker.before-import-*.csv"))
        self.assertEqual(len(copies), 1)
        self.assertEqual(copies[0].read_bytes(), before)
        rows = box.rows()
        self.assertEqual(len(rows), 5)
        self.assertEqual(sum(1 for r in rows if r.get("interviewing") == "yes"), 1)
        again = self.body(actions={"Moving forward?": "skip"})
        self.assertEqual(web.call("/api/import", again)[0], 400)  # the same sheet again: nothing new

    def test_refused_during_runs_and_bad_input(self):
        box = self.box([row("a", "new")], setting="")
        web = self.web(box)
        (box.person / ".run.lock").write_text(str(subprocess.Popen([sys.executable, "-c", "import time;time.sleep(30)"]).pid))
        code, j = web.call("/api/import", self.body())
        self.assertEqual(code, 400)
        self.assertIn("Terminal", j["error"])
        for bad in ({"data": "%%%"}, {"data": ""}, self.body(columns={"firm": 99})):
            self.assertEqual(web.call("/api/import/preview", bad)[0], 400, bad)


class UiTests(Base):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def test_import_dialog(self):
        box = self.box([row("a", "new")], setting="")
        web = self.web(box)
        page = self.browser.new_page()
        self.addCleanup(page.close)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(web.base)
        page.locator('#nav [data-s="apps"]').click()
        page.locator("#importBtn").click()
        page.locator("#impFile").set_input_files(files=[{"name": "mine.csv", "mimeType": "text/csv",
                                                         "buffer": csv_bytes(SHEET)}])
        page.locator(".imp .sum").wait_for()
        self.assertEqual(page.locator("#impGo").inner_text(), "Import 5 jobs")
        self.assertEqual(page.locator(".imp .unk").count(), 1)
        ghost = page.locator("[data-act]").nth(
            [s.inner_text() for s in page.locator(".imp tbody tr td:first-child").all()].index("Ghosted 👻"))
        ghost.select_option("submitted")
        page.wait_for_function("document.querySelector('#impGo').textContent==='Import 6 jobs'")
        page.locator("#impGo").click()
        page.locator("#importDlg").wait_for(state="hidden")
        page.locator("tbody tr", has_text="Summer Analyst - Risk").locator(".p-int").wait_for()
        self.assertEqual(len(box.rows()), 7)
        # no link for jobs the sheet had no link for
        self.assertEqual(page.locator("tbody tr", has_text="Credit Intern").locator(".t a").count(), 0)
        self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()
