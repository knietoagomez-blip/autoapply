"""Scholarships (Phase 1): the store, import / export, the 13-column converter, the apply.py guard, the
/api/scholarships routes, the screen in a headless browser, and that nothing in the apply pipeline can reach
these records. All data here is made up (example.com)."""
import ast
import csv
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from playwright.sync_api import sync_playwright

import convert_scholarships_v5 as convert
import program_guard
import programs
import scholarships
from test_approval import REPO, Base, row

PROGRAMS_CSV = REPO / "tests" / "fixtures" / "programs" / "sample_programs.csv"


def rec(n="A", year="2027", **kw):
    r = {"organization": f"Example Org {n}", "name": f"Example Scholarship {n}", "cycle_year": year,
         "url": f"https://example.com/s/{n.lower()}", "source_url": f"https://example.com/s/{n.lower()}/source",
         "award_min": "500", "award_max": "2000", "award_type": "cash", "renewable": "no", "need_based": "",
         "recommendations": "One letter.", "eligibility": "Made-up undergrads", "notes": 'Essay, "short" | one page',
         "deadline": "2027-02-01", "status": "open", "priority": "apply_soon", "last_verified": "2026-11-01"}
    r.update(kw)
    return r


def write(path, recs, header=None):
    header = header or scholarships.COLUMNS
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(header)
        w.writerows([[r.get(c, "") for c in header] for r in recs])
    return path


def dump(db, table):
    con = sqlite3.connect(str(db))
    try:
        return (con.execute("SELECT sql FROM sqlite_master WHERE name=?", (table,)).fetchone(),
                con.execute(f"SELECT * FROM {table} ORDER BY id").fetchall())
    finally:
        con.close()


def tables(db):
    con = sqlite3.connect(str(db))
    try:
        return {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")} - {"sqlite_sequence"}
    finally:
        con.close()


class Store(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)
        self.db = self.dir / "data" / "programs.db"

    def csv(self, *recs, name="s.csv"):
        return write(self.dir / name, recs)

    def imp(self, *recs, **kw):
        return scholarships.import_file(self.db, "tester", self.csv(*recs), **kw)

    def rows(self):
        return scholarships.list_rows(self.db, "tester")

    def one(self, n="A"):
        return next(r for r in self.rows() if r["name"] == f"Example Scholarship {n}")

    def cycle(self, year, n="A"):
        return next(c for c in self.one(n)["cycles"] if c["year"] == year)


class ImportTests(Store):
    def test_fresh_database(self):
        out = self.imp(rec("A"), rec("B"))
        self.assertEqual((out["inserted"], out["new_scholarships"], out["rejected_rows"]), (2, 2, 0))
        self.assertEqual(tables(self.db), {"scholarships", "scholarship_cycles"})
        self.assertEqual(self.one()["notes"], 'Essay, "short" | one page')
        self.assertEqual(self.cycle(2027)["my_status"], "not_started")
        # Programs can start in a database scholarships made
        programs.import_file(self.db, "tester", "program", PROGRAMS_CSV)
        self.assertEqual((len(programs.list_rows(self.db, "tester")), len(self.rows())), (5, 2))

    def test_existing_programs_database_is_left_alone(self):
        programs.import_file(self.db, "tester", "program", PROGRAMS_CSV)
        a = programs.list_rows(self.db, "tester")[0]
        programs.annotate(self.db, "tester", a["id"], my_status="submitted", my_notes="mine")
        before = dump(self.db, "programs")
        self.assertEqual(self.rows(), [])  # reading adds the new tables
        self.imp(rec("A"))
        self.imp(rec("B"))  # A is flagged
        scholarships.annotate(self.db, "tester", self.cycle(2027)["id"], my_status="in_progress")
        self.assertEqual(dump(self.db, "programs"), before)
        self.assertEqual(tables(self.db), {"programs", "scholarships", "scholarship_cycles"})

    def test_dry_run_changes_nothing_not_even_the_tables(self):
        out = self.imp(rec(), dry_run=True)
        self.assertEqual(out["inserted"], 1)
        self.assertFalse(self.db.exists())
        programs.import_file(self.db, "tester", "program", PROGRAMS_CSV)
        before = self.db.read_bytes()
        out = self.imp(rec(), dry_run=True)
        self.assertEqual(out["inserted"], 1)
        self.assertEqual(self.db.read_bytes(), before)
        self.assertEqual(tables(self.db), {"programs"})
        self.imp(rec())
        before = self.db.read_bytes()
        out = self.imp(rec(), rec("B"), dry_run=True)
        self.assertEqual((out["inserted"], out["unchanged"]), (1, 1))
        self.assertEqual(self.db.read_bytes(), before)

    def test_reimport_keeps_my_fields(self):
        self.imp(rec(), rec("B"))
        out = self.imp(rec(), rec("B"))
        self.assertEqual((out["inserted"], out["updated"], out["unchanged"]), (0, 0, 2))
        cid = self.cycle(2027)["id"]
        scholarships.annotate(self.db, "tester", cid, my_status="submitted", my_notes="sent", submitted_at="2026-11-20")
        out = self.imp(rec(award_max="3000", deadline="2027-03-01", notes="new"), rec("B"))
        self.assertEqual((out["updated"], out["unchanged"]), (1, 1))
        c = self.cycle(2027)
        self.assertEqual((c["id"], c["my_status"], c["my_notes"], c["submitted_at"], c["deadline"]),
                         (cid, "submitted", "sent", "2026-11-20", "2027-03-01"))
        self.assertEqual((self.one()["award_max"], self.one()["notes"]), ("3000", "new"))

    def test_missing_rows_are_flagged_never_deleted(self):
        self.imp(rec(), rec("B"))
        scholarships.annotate(self.db, "tester", self.cycle(2027, "B")["id"], my_notes="keep me")
        out = self.imp(rec())
        self.assertEqual(out["missing"], [{"organization": "Example Org B", "name": "Example Scholarship B", "year": None}])
        self.assertTrue(self.one("B")["missing_from_latest_import"])
        self.assertTrue(self.cycle(2027, "B")["missing_from_latest_import"])
        self.assertEqual(self.cycle(2027, "B")["my_notes"], "keep me")
        self.imp(rec(), rec("B"))
        self.assertFalse(self.one("B")["missing_from_latest_import"])
        self.assertFalse(self.cycle(2027, "B")["missing_from_latest_import"])
        out = self.imp()  # a header-only file flags everything and deletes nothing
        self.assertEqual((out["flagged_missing"], len(self.rows())), (2, 2))

    def test_cycles_are_kept_per_year(self):
        self.imp(rec())
        scholarships.annotate(self.db, "tester", self.cycle(2027)["id"], my_status="submitted", my_notes="2027 essay")
        out = self.imp(rec(year="2028", deadline="2028-02-01", status="opening_soon", url="https://example.com/s/a-2028"))
        self.assertEqual((out["inserted"], out["new_scholarships"], out["flagged_missing"]), (1, 0, 0))
        self.assertEqual(len(self.rows()), 1)
        self.assertEqual([c["year"] for c in self.one()["cycles"]], [2028, 2027])
        old, new = self.cycle(2027), self.cycle(2028)
        self.assertEqual((old["my_status"], old["my_notes"], old["deadline"], old["missing_from_latest_import"]),
                         ("submitted", "2027 essay", "2027-02-01", False))
        self.assertEqual((new["my_status"], new["my_notes"], new["deadline"]), ("not_started", "", "2028-02-01"))

    def test_both_years_in_one_file_and_a_year_dropped_from_it(self):
        out = self.imp(rec(year="2028", award_max="9000"), rec(year="2027"))
        self.assertEqual((out["inserted"], out["new_scholarships"]), (2, 1))
        self.assertEqual(self.one()["award_max"], "9000")  # the newest year's row, wherever it is in the file
        out = self.imp(rec(year="2028", award_max="9000"), rec("B", year="2027"))  # file covers 2027, without A
        self.assertEqual(out["missing"], [{"organization": "Example Org A", "name": "Example Scholarship A", "year": 2027}])
        self.assertTrue(self.cycle(2027)["missing_from_latest_import"])
        self.assertFalse(self.cycle(2028)["missing_from_latest_import"])
        self.assertFalse(self.one()["missing_from_latest_import"])

    def test_names_match_ignoring_case_and_duplicates_keep_the_first(self):
        out = self.imp(rec(), rec(organization="EXAMPLE ORG A", name="example scholarship a", notes="second"))
        self.assertEqual((out["inserted"], out["rejected_rows"]), (1, 1))
        self.assertIn("duplicate of row 2", out["rejected"][0]["reason"])
        self.assertNotEqual(self.one()["notes"], "second")

    def test_bad_rows_and_bad_header(self):
        bad = [("organization", ""), ("name", ""), ("cycle_year", "27"), ("url", "http://example.com/x"),
               ("source_url", "ftp://example.com"), ("award_min", "$500"), ("award_max", "1,000"), ("award_type", "money"),
               ("renewable", "maybe"), ("need_based", "Y"), ("deadline", "2027-02-30"), ("status", "pending"),
               ("priority", "urgent"), ("last_verified", "today")]
        out = self.imp(*[rec(str(i), **{f: v}) for i, (f, v) in enumerate(bad)], rec("OK"),
                       rec("R", award_min="900", award_max="100"),
                       rec("blank", award_min="", award_max="", source_url="", last_verified="", renewable="",
                           deadline="rolling"))
        self.assertEqual((out["inserted"], out["rejected_rows"]), (2, len(bad) + 1))
        self.assertEqual([r["field"] for r in out["rejected"]][:len(bad)], [f for f, _ in bad])
        before = self.db.read_bytes()
        wrong = write(self.dir / "wrong.csv", [rec()], header=programs.COLUMNS)
        with self.assertRaises(scholarships.HeaderError):
            scholarships.import_file(self.db, "tester", wrong)
        self.assertEqual(self.db.read_bytes(), before)

    def test_annotate_checks_values_and_profile(self):
        self.imp(rec())
        cid = self.cycle(2027)["id"]
        for kw in ({"my_status": "applied"}, {"submitted_at": "Nov 20"}, {"my_notes": "x" * 4001}, {}):
            with self.assertRaises(ValueError):
                scholarships.annotate(self.db, "tester", cid, **kw)
        with self.assertRaises(KeyError):
            scholarships.annotate(self.db, "someone_else", cid, my_status="submitted")
        self.assertEqual(scholarships.list_rows(self.db, "someone_else"), [])

    def test_summary_text_never_prints_notes_or_eligibility(self):
        text = scholarships.summary_text(self.imp(rec(), rec("B", status="x")))
        self.assertIn("1 inserted", text)
        self.assertNotIn("Made-up undergrads", text)
        self.assertNotIn("Essay", text)

    def test_export_round_trip_and_with_mine(self):
        self.imp(rec(), rec("B"))
        scholarships.annotate(self.db, "tester", self.cycle(2027)["id"], my_notes="private")
        self.imp(rec())  # B flagged
        out = self.dir / "out.csv"
        self.assertEqual(scholarships.export_file(self.db, "tester", out), 1)
        self.assertNotIn("private", out.read_text())
        again = scholarships.import_file(self.db, "tester", out)
        self.assertEqual((again["inserted"], again["updated"], again["unchanged"]), (0, 0, 1))
        full = self.dir / "full.csv"
        self.assertEqual(scholarships.export_file(self.db, "tester", full, with_mine=True), 2)
        with open(full, newline="") as fh:
            got = {r["name"]: r for r in csv.DictReader(fh)}
        self.assertEqual(got["Example Scholarship A"]["my_notes"], "private")
        self.assertEqual(got["Example Scholarship B"]["missing_from_latest_import"], "yes")
        with self.assertRaises(scholarships.HeaderError):
            scholarships.parse(full)
        with self.assertRaises(FileExistsError):
            scholarships.export_file(self.db, "tester", out)


class CliTests(unittest.TestCase):
    """The two CLIs in a copy of the repo, so the real data/ folder is never touched."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        for f in ("scholarships.py", "import_scholarships.py", "convert_scholarships_v5.py"):
            shutil.copy(REPO / f, self.root / f)
        (self.root / "profiles" / "tester").mkdir(parents=True)

    def run_py(self, *args):
        env = {"PATH": "/usr/bin:/bin"}
        return subprocess.run([sys.executable, "-B", *map(str, args)], cwd=self.root, env=env,
                              capture_output=True, text=True, timeout=60)

    def test_import_dry_run_export_and_exit_codes(self):
        f = write(self.root / "s.csv", [rec()])
        r = self.run_py("import_scholarships.py", "--profile", "tester", "--dry-run", f)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("DRY RUN", r.stdout)
        self.assertFalse((self.root / "data").exists())
        r = self.run_py("import_scholarships.py", "--profile", "tester", f)
        self.assertIn("1 inserted", r.stdout, r.stderr)
        r = self.run_py("import_scholarships.py", "--profile", "tester", "--export", "out.csv")
        self.assertIn("1 rows written", r.stdout, r.stderr)
        self.assertEqual(self.run_py("import_scholarships.py", "--profile", "tester", "--export", "out.csv").returncode, 2)
        write(f, [rec(status="x")])
        self.assertEqual(self.run_py("import_scholarships.py", "--profile", "tester", f).returncode, 1)
        self.assertEqual(self.run_py("import_scholarships.py", "--profile", "tester", PROGRAMS_CSV).returncode, 2)
        self.assertEqual(self.run_py("import_scholarships.py", "--profile", "nobody", f).returncode, 2)
        self.assertEqual(self.run_py("import_scholarships.py", "--profile", "tester").returncode, 2)


def old_row(name="Example Award", **kw):
    r = {"name": name, "organization": "Example Foundation", "type": "fellowship", "url": "https://example.com/aw",
         "application_platform": "Example portal", "deadline": "2027-01-15", "eligibility": "Made-up students",
         "paid": "$1,000", "hours_per_week": "n/a", "notes": "Plain note.", "status": "open",
         "source_url": "https://example.com/aw/source", "priority": "apply_now"}
    r.update(kw)
    return r


class ConverterTests(Store):
    def test_converts_a_13_column_file_that_then_imports(self):
        old = [old_row("Example Cash", paid="Up to $10,000 per year, renewable", eligibility="GPA 3.0+, financial need",
                       notes="Closes noon. Two essays; two recommendations (one academic, one other)."),
               old_row("Example Range", paid="$2,000-$5,000 (up to 15 awards)", notes="Financial need not considered."),
               old_row("Example Public Service Fellowship", paid="$500 one-time", hours_per_week="Mondays", deadline="Needs Verification"),
               old_row("Example Course", paid="Course fees for one diploma (not cash)", notes="Financial need considered."),
               old_row("Example Unknown", paid="Not stated", eligibility="Each award has its own merit or need rules")]
        src = write(self.dir / "old.csv", old, header=convert.OLD)
        before = src.read_bytes()
        out = self.dir / "new.csv"
        self.assertEqual(convert.convert(src, out, 2027), 5)
        self.assertEqual(src.read_bytes(), before)
        good, rejected = scholarships.parse(out)
        self.assertEqual((len(good), rejected), (5, []))
        got = {r["name"]: r for r in good}
        pick = lambda n: tuple(got[n][c] for c in ("award_min", "award_max", "award_type", "renewable", "need_based"))
        self.assertEqual(pick("Example Cash"), ("", "10000", "cash", "yes", "yes"))
        self.assertEqual(pick("Example Range"), ("2000", "5000", "cash", "", "no"))
        self.assertEqual(pick("Example Public Service Fellowship"), ("500", "500", "fellowship", "no", ""))
        self.assertEqual(pick("Example Course"), ("", "", "noncash", "", ""))
        self.assertEqual(pick("Example Unknown"), ("", "", "cash", "", ""))  # type "fellowship" isn't trusted
        self.assertEqual(got["Example Cash"]["recommendations"], "two recommendations (one academic, one other).")
        self.assertEqual({r["last_verified"] for r in good}, {""})
        self.assertEqual({r["cycle_year"] for r in good}, {"2027"})
        notes = got["Example Public Service Fellowship"]["notes"]
        for line in ("Plain note.", "Award: $500 one-time", "Apply through: Example portal", "Time: Mondays", "Listed as: fellowship"):
            self.assertIn(line, notes.split("\n"))
        self.assertNotIn("Time:", got["Example Cash"]["notes"])
        self.assertEqual(scholarships.import_file(self.db, "tester", out)["inserted"], 5)

    def test_wrong_header_and_no_overwrite(self):
        wrong = write(self.dir / "wrong.csv", [rec()])
        with self.assertRaises(ValueError):
            convert.convert(wrong, self.dir / "x.csv", 2027)
        self.assertFalse((self.dir / "x.csv").exists())
        src = write(self.dir / "old.csv", [old_row()], header=convert.OLD)
        keep = self.dir / "keep.csv"
        keep.write_text("mine")
        self.assertEqual(convert.main([str(src), "--out", str(keep)]), 2)
        self.assertEqual(keep.read_text(), "mine")
        self.assertEqual(convert.main([str(src)]), 0)
        self.assertTrue((self.dir / "old.scholarships.csv").exists())


class GuardTests(Store):
    def test_links_come_from_whichever_tables_exist(self):
        self.imp(rec())
        known = program_guard.links(self.db)  # no programs table: must not stop the run
        for u in ("https://example.com/s/a", "http://www.example.com/s/a/?utm_source=x", "https://example.com/s/a/source"):
            self.assertTrue(program_guard.is_program(u, known), u)
        self.assertFalse(program_guard.is_program("https://example.com/s/other", known))
        programs.import_file(self.db, "tester", "program", PROGRAMS_CSV)
        known = program_guard.links(self.db)
        for u in ("https://example.com/s/a", "https://example.com/a"):
            self.assertTrue(program_guard.is_program(u, known), u)

    def test_programs_only_database_still_works(self):
        programs.import_file(self.db, "tester", "program", PROGRAMS_CSV)
        before = self.db.read_bytes()
        self.assertTrue(program_guard.is_program("https://example.com/a", program_guard.links(self.db)))
        self.assertEqual(self.db.read_bytes(), before)


class ApplyGuardTests(Base):
    LINKS = ["https://example.com/s/a", "https://example.com/s/a/source/?utm_medium=y"]

    def sandbox(self, rows):
        b = self.box(rows, setting="")
        f = write(b.root / "s.csv", [rec()])
        scholarships.import_file(scholarships.db_path(b.root), "someone", f)
        return b

    def test_apply_refuses_scholarship_links(self):
        for extra in ([], ["--auto-submit"], ["--retry"]):
            with self.subTest(extra=extra):
                b = self.sandbox([row("ok-new", "new")])
                before = b.tracker.read_bytes()
                r = b.apply("--yes", *extra, *self.LINKS)
                self.assertNotEqual(r.returncode, 0)
                self.assertEqual(r.stdout.count("Not applying"), 2, r.stdout + r.stderr)
                self.assertFalse(b.browser_opened())
                self.assertEqual(b.calls(), [])
                self.assertEqual(b.tracker.read_bytes(), before)

    def test_batch_skips_a_scholarship_row_and_applies_the_rest(self):
        b = self.sandbox([row("ok-new", "new"), {**row("sch", "new"), "url": self.LINKS[0]}])
        b.apply("--yes")
        self.assertEqual(b.applied(), ["https://t.wd1.myworkdayjobs.com/job/ok-new"])
        self.assertEqual({x["url"]: x["status"] for x in b.rows()}[self.LINKS[0]], "new")


class ApiTests(Base):
    def setUp(self):
        self.sandbox = self.box([row("A", "new")], setting="")
        self.w = self.web(self.sandbox)
        self.db = scholarships.db_path(self.sandbox.root)

    def test_list_annotate_reimport(self):
        code, j = self.w.call("/api/scholarships")
        self.assertEqual((code, j["rows"], j["files"], j["folder"]), (200, [], [], "profiles/tester/scholarships/"))
        d = self.sandbox.person / "scholarships"
        d.mkdir()
        write(d / "mine.csv", [rec()])
        code, j = self.w.call("/api/scholarships/import", {"file": "mine.csv"})
        self.assertEqual((code, j["summary"]["inserted"]), (200, 1), j)
        for bad in ("../profile.yaml", "/etc/passwd", "missing.csv"):
            self.assertEqual(self.w.call("/api/scholarships/import", {"file": bad})[0], 400)
        r = self.w.call("/api/scholarships")[1]["rows"][0]
        self.assertNotIn("profile", r)
        cid = r["cycles"][0]["id"]
        code, j = self.w.call("/api/scholarships/annotate", {"cycle_id": cid, "my_status": "submitted", "deadline": "rolling"})
        self.assertEqual((code, j["cycle"]["my_status"], j["cycle"]["deadline"]), (200, "submitted", "2027-02-01"), j)
        self.assertEqual(self.w.call("/api/scholarships/annotate", {"cycle_id": cid, "my_status": "no"})[0], 400)
        self.assertEqual(self.w.call("/api/scholarships/annotate", {"my_status": "submitted"})[0], 400)
        self.assertEqual(self.w.call("/api/scholarships/annotate", {"cycle_id": 999, "my_status": "submitted"})[0], 404)

    def test_tracker_and_programs_untouched(self):
        programs.import_file(self.db, "tester", "program", PROGRAMS_CSV)
        before = self.sandbox.tracker.read_bytes()
        t1, p1 = self.w.call("/api/tracker")[1], self.w.call("/api/programs")[1]
        f = write(self.sandbox.root / "s.csv", [rec()])
        scholarships.import_file(self.db, "tester", f)
        self.w.call("/api/scholarships")
        self.assertEqual((self.w.call("/api/tracker")[1], self.w.call("/api/programs")[1]), (t1, p1))
        self.assertEqual(self.sandbox.tracker.read_bytes(), before)


class SafetyTests(unittest.TestCase):
    def imports(self, path):
        tree = ast.parse(Path(path).read_text(encoding="utf-8"))
        names = set()
        for n in ast.walk(tree):
            if isinstance(n, ast.Import):
                names |= {a.name.split(".")[0] for a in n.names}
            elif isinstance(n, ast.ImportFrom) and n.module:
                names.add(n.module.split(".")[0])
            elif isinstance(n, ast.Constant) and isinstance(n.value, str) and n.value.startswith("scholarships.handle"):
                names.add("scholarships")  # a webext.ROUTES target
        return names

    def test_no_code_path_from_scholarships_to_auto_apply(self):
        allowed = {"scholarships.py", "import_scholarships.py", "convert_scholarships_v5.py", "webext.py",
                   "scholarship_america.py", "scholarship_discovery.py", "discover_scholarships.py"}
        for f in sorted(REPO.glob("*.py")):
            if f.name in allowed or f.name.startswith("test_"):
                continue
            self.assertNotIn("scholarships", self.imports(f), f"{f.name} must not reach scholarship records")
        for f in ("apply.py", "find_jobs.py", "generic.py", "workday.py"):
            self.assertFalse({"import_scholarships", "convert_scholarships_v5"} & self.imports(REPO / f), f)
        targets = {k for k, v in __import__("webext").ROUTES.items() if v.startswith("scholarships.")}
        self.assertEqual(targets, {("GET", "/api/scholarships"), ("POST", "/api/scholarships/annotate"),
                                   ("POST", "/api/scholarships/import")})
        self.assertEqual(self.imports(REPO / "scholarships.py"), {"csv", "re", "sqlite3", "threading", "datetime", "pathlib"})
        js = (REPO / "webapp" / "app" / "scholarships.js").read_text()
        for word in ("/api/apply", "data-one", "auto-submit"):
            self.assertNotIn(word, js)

    def test_real_files_are_git_ignored(self):
        for p in ("profiles/x/scholarships/mine.csv", "scholarships/mine.csv", "data/programs.db"):
            r = subprocess.run(["git", "check-ignore", "-q", p], cwd=REPO)
            self.assertEqual(r.returncode, 0, f"{p} must be git-ignored")


class PageTests(Base):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def open(self, fill=True, width=1440):
        self.sandbox = self.box([row("A", "new")], setting="")
        self.db = scholarships.db_path(self.sandbox.root)
        if fill:
            f = self.sandbox.root / "s.csv"
            scholarships.import_file(self.db, "tester", write(f, [rec(year="2026", deadline="2026-02-01")]))
            scholarships.import_file(self.db, "tester", write(f, [
                rec(),
                rec("B", award_type="noncash", status="opening_soon", deadline="Needs Verification", award_min="",
                    award_max="", last_verified=""),
                rec("C", award_type="fellowship", status="closed_monitor", deadline="2020-01-01")]))
        web = self.web(self.sandbox)
        page = self.browser.new_page(viewport={"width": width, "height": 900})
        self.addCleanup(page.close)
        self.errors = []
        page.on("pageerror", lambda e: self.errors.append(str(e)))
        page.goto(web.base)
        page.locator('#nav [data-s="scholarships"]').click()
        return page

    def tearDown(self):
        self.assertEqual(getattr(self, "errors", []), [])

    def names(self, page):
        return [t.replace("Example Scholarship ", "") for t in
                page.locator("tbody tr[data-scrow] td:first-child").all_inner_texts()]

    def test_list_filters_and_no_apply(self):
        page = self.open()
        page.locator("tbody tr[data-scrow]").first.wait_for()
        nav = [n.split("\n")[0] for n in page.locator("#nav button").all_inner_texts()]
        self.assertEqual(nav[:4], ["Overview", "Applications", "Programs", "Scholarships"])
        self.assertEqual(self.names(page), ["A", "B", "C"])
        view = page.locator("#view")
        self.assertEqual(view.get_by_role("button", name="Apply").count(), 0)
        self.assertEqual(view.locator("[data-details]").count(), 0)  # the job details button isn't for these rows
        self.assertIn("$500 to $2,000", view.inner_text())
        self.assertEqual(page.locator("tr", has_text="Example Scholarship C").locator(".sc-past").count(), 1)
        for key, value, want in (("status", "opening_soon", ["B"]), ("within", "past", ["C"]),
                                 ("within", "unverified", ["B"]), ("award", "cash", ["A"]),
                                 ("award", "noncash", ["B"]), ("my", "not_started", ["A", "B", "C"])):
            page.locator(f'[data-scf="{key}"]').select_option(value)
            self.assertEqual(self.names(page), want, (key, value))
            page.locator(f'[data-scf="{key}"]').select_option("")
        page.locator('[data-scf="my"]').select_option("submitted")
        page.get_by_role("button", name="Clear filters").click()
        self.assertEqual(self.names(page), ["A", "B", "C"])

    def test_detail_and_my_status_saved(self):
        page = self.open()
        page.get_by_role("button", name="Show details for Example Scholarship A").click()
        text = page.locator(".scdetail").inner_text()
        for want in ("$500 to $2,000", "Deadline", "Made-up undergrads", "One letter.", "Official page", "Last verified", "2026"):
            self.assertIn(want, text)
        self.assertEqual(page.locator(".scdetail a", has_text="Official page").get_attribute("href"), "https://example.com/s/a")
        page.locator(".scnote").fill("Ask for a letter")
        page.locator("[data-scsave]").click()
        page.locator(".toast.show", has_text="Notes saved").wait_for()
        page.get_by_label("My status for Example Scholarship A").select_option("submitted")
        page.locator(".toast.show", has_text="Saved").wait_for()
        a = scholarships.list_rows(self.db, "tester")[0]
        new, old = a["cycles"]
        self.assertEqual((new["year"], new["my_status"], new["my_notes"]), (2027, "submitted", "Ask for a letter"))
        self.assertRegex(new["submitted_at"], r"^\d{4}-\d{2}-\d{2}$")
        self.assertEqual((old["my_status"], old["my_notes"]), ("not_started", ""))
        page.get_by_role("button", name="Show details for Example Scholarship B").click()
        self.assertIn("Not verified yet", page.locator(".scdetail").last.inner_text())

    def test_empty_state_on_a_phone(self):
        page = self.open(fill=False, width=390)
        page.locator(".empty-state", has_text="No scholarships yet").wait_for()
        self.assertIn("import_scholarships.py --profile tester", page.locator(".empty-state").inner_text())
        self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), 390)


if __name__ == "__main__":
    unittest.main()
