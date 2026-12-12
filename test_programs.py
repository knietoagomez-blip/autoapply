"""T51: Programs section. The importer against the fake fixtures (tests/fixtures/programs, example.com rows only),
the /api/programs routes, the Programs screen in a headless browser, and that nothing in the apply pipeline can
reach Programs records."""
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

import programs
from test_approval import REPO, Base, row

FIX = REPO / "tests" / "fixtures" / "programs"
GOOD, INTERN, INVALID, BADHEAD = (FIX / f for f in ("sample_programs.csv", "sample_internships.csv",
                                                    "sample_invalid_rows.csv", "sample_bad_header.csv"))
ROW_D_NOTES = 'Ask about "demo day", cohort size | 2 interviews, then a pitch'


def read(path):
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.reader(fh))


def write(path, lines, bom=False):
    with open(path, "w", newline="", encoding="utf-8-sig" if bom else "utf-8") as fh:
        csv.writer(fh).writerows(lines)


class Store(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)
        self.db = self.dir / "data" / "programs.db"

    def imp(self, path, kind="program", **kw):
        return programs.import_file(self.db, "tester", kind, path, **kw)

    def rows(self, kind=None):
        return programs.list_rows(self.db, "tester", kind)

    def by_name(self, name):
        return next(r for r in self.rows() if r["name"] == name)


class ImporterTests(Store):
    def test_fixtures_hold_only_fake_example_rows(self):
        for f in FIX.glob("*.csv"):
            for line in read(f)[1:]:
                for v in line:
                    if v.startswith("http"):
                        self.assertRegex(v, r"^https?://example\.com/", f.name)

    def test_import_then_again_is_idempotent(self):
        out = self.imp(GOOD)
        self.assertEqual((out["inserted"], out["updated"], out["unchanged"], out["rejected_rows"]), (5, 0, 0, 0))
        out = self.imp(GOOD)
        self.assertEqual((out["inserted"], out["updated"], out["unchanged"], out["flagged_missing"]), (0, 0, 5, 0))

    def test_internships(self):
        out = self.imp(INTERN, "internship")
        self.assertEqual(out["inserted"], 2)
        self.assertEqual({r["kind"] for r in self.rows()}, {"internship"})

    def test_invalid_rows_each_with_the_right_reason(self):
        out = self.imp(INVALID)
        self.assertEqual((out["inserted"], out["rejected_rows"]), (1, 6))
        got = {r["row"]: (r["field"], r["value"]) for r in out["rejected"]}
        self.assertEqual(got, {2: ("type", "webinar"), 3: ("status", "pending"), 4: ("priority", "urgent"),
                               5: ("deadline", "2027-02-30"), 6: ("url", "http://example.com/l"), 7: ("name", "")})
        reasons = {r["field"]: r["reason"] for r in out["rejected"]}
        for field, word in [("type", "type"), ("status", "status"), ("priority", "priority"),
                            ("deadline", "date"), ("url", "https://"), ("name", "empty")]:
            self.assertIn(word, reasons[field])
        # then the good file: row A has the same key with different fields
        out = self.imp(GOOD)
        self.assertEqual((out["inserted"], out["updated"], out["unchanged"]), (4, 1, 0))
        a = self.by_name("Example Fellowship A")
        self.assertEqual((a["url"], a["priority"], a["deadline"]), ("https://example.com/a", "apply_now", "2027-01-15"))

    def test_bad_header_rejects_the_whole_file_and_writes_nothing(self):
        with self.assertRaises(programs.HeaderError) as e:
            self.imp(BADHEAD)
        self.assertIn("org", e.exception.found)
        self.assertFalse(self.db.exists())
        self.imp(GOOD)
        before = self.db.read_bytes()
        with self.assertRaises(programs.HeaderError):
            self.imp(BADHEAD)
        self.assertEqual(self.db.read_bytes(), before)

    def test_own_fields_survive_reimport(self):
        self.imp(GOOD)
        a = self.by_name("Example Fellowship A")
        programs.annotate(self.db, "tester", a["id"], my_status="submitted", my_notes="sent essay", submitted_at="2026-11-20")
        changed = self.dir / "changed.csv"
        lines = read(GOOD)
        lines[1][9] = "new notes from the sheet"
        write(changed, lines)
        out = self.imp(changed)
        self.assertEqual(out["updated"], 1)
        a = self.by_name("Example Fellowship A")
        self.assertEqual((a["my_status"], a["my_notes"], a["submitted_at"], a["notes"]),
                         ("submitted", "sent essay", "2026-11-20", "new notes from the sheet"))

    def test_row_missing_from_new_file_is_flagged_not_deleted(self):
        self.imp(GOOD)
        short = self.dir / "short.csv"
        write(short, [l for l in read(GOOD) if not l[0].startswith("Example Insight C")])
        out = self.imp(short)
        self.assertEqual(out["flagged_missing"], 1)
        self.assertEqual(out["missing"], [{"organization": "Example Org C", "name": "Example Insight C"}])
        self.assertEqual(len(self.rows()), 5)
        self.assertTrue(self.by_name("Example Insight C")["missing_from_latest_import"])
        self.imp(GOOD)  # back in the file: flag cleared
        self.assertFalse(self.by_name("Example Insight C")["missing_from_latest_import"])

    def test_move_from_programs_to_internships_keeps_my_status(self):
        self.imp(GOOD)
        self.imp(INTERN, "internship")
        b = self.by_name("Example Ambassador B")
        programs.annotate(self.db, "tester", b["id"], my_status="in_progress", my_notes="ask Sam")
        lines = read(GOOD)
        moved = next(l for l in lines if l[0] == "Example Ambassador B")
        progs, interns = self.dir / "p.csv", self.dir / "i.csv"
        write(progs, [l for l in lines if l is not moved])
        write(interns, read(INTERN) + [moved])
        self.imp(progs)  # flagged missing first, as the person would usually run it
        out = self.imp(interns, "internship")
        self.assertEqual((out["moved"], out["inserted"], out["unchanged"]), (1, 0, 2))
        b = [r for r in self.rows() if r["name"] == "Example Ambassador B"]
        self.assertEqual(len(b), 1)
        self.assertEqual((b[0]["kind"], b[0]["my_status"], b[0]["my_notes"], b[0]["missing_from_latest_import"]),
                         ("internship", "in_progress", "ask Sam", False))

    def test_notes_with_commas_quotes_and_pipe_round_trip(self):
        self.imp(GOOD)
        d = self.by_name("Example Accelerator D")
        self.assertEqual(d["notes"], ROW_D_NOTES)
        self.assertEqual(d["paid"], "$500, paid monthly")
        self.assertEqual(d["eligibility"], "Founders, any year")

    def test_default_sort_is_file_order_and_priority_sort(self):
        self.imp(GOOD)
        names = [r["name"] for r in self.rows("program")]  # owner, Nov 27: the CSV's own order is the default
        self.assertEqual(names, ["Example Fellowship A", "Example Ambassador B", "Example Insight C", "Example Accelerator D", "Example Leadership E"])
        self.assertEqual([r["name"] for r in sorted(self.rows("program"), key=programs.sort_key)],
                         ["Example Fellowship A", "Example Ambassador B", "Example Accelerator D",
                          "Example Insight C", "Example Leadership E"])
        rows = [dict(priority="apply_now", deadline=d, file_order=i)
                for i, d in enumerate(["Needs Verification", "rolling", "2027-05-01", "2027-01-01"])]
        self.assertEqual([r["deadline"] for r in sorted(rows, key=programs.sort_key)],
                         ["2027-01-01", "2027-05-01", "rolling", "Needs Verification"])

    def test_file_order_kept(self):
        self.imp(GOOD)
        by_order = sorted(self.rows(), key=lambda r: r["file_order"])
        self.assertEqual([r["name"] for r in by_order], [l[0] for l in read(GOOD)[1:]])

    def test_bom_and_whitespace(self):
        f = self.dir / "bom.csv"
        lines = read(GOOD)
        lines[1] = [f"  {v} " for v in lines[1]]
        write(f, lines, bom=True)
        out = self.imp(f)
        self.assertEqual((out["inserted"], out["rejected_rows"]), (5, 0))
        self.assertEqual(self.by_name("Example Fellowship A")["organization"], "Example Org A")

    def test_key_is_case_insensitive_and_duplicates_keep_the_first(self):
        f = self.dir / "dup.csv"
        lines = read(GOOD)
        dup = list(lines[1])
        dup[0], dup[1], dup[9] = "example fellowship a ", "EXAMPLE ORG A", "second copy"
        write(f, lines + [dup])
        out = self.imp(f)
        self.assertEqual((out["inserted"], out["rejected_rows"]), (5, 1))
        self.assertIn("duplicate of row 2", out["rejected"][0]["reason"])
        self.assertNotEqual(self.by_name("Example Fellowship A")["notes"], "second copy")

    def test_dry_run_writes_nothing(self):
        out = self.imp(GOOD, dry_run=True)
        self.assertEqual(out["inserted"], 5)
        self.assertFalse(self.db.exists())
        self.imp(INTERN, "internship")
        before = self.db.read_bytes()
        out = self.imp(GOOD, dry_run=True)
        self.assertEqual(out["inserted"], 5)
        self.assertEqual(self.db.read_bytes(), before)
        self.assertEqual(len(self.rows("program")), 0)

    def test_profiles_are_kept_apart(self):
        self.imp(GOOD)
        programs.import_file(self.db, "other", "program", INTERN)
        self.assertEqual(len(self.rows()), 5)
        a = self.by_name("Example Fellowship A")
        with self.assertRaises(KeyError):
            programs.annotate(self.db, "other", a["id"], my_status="submitted")

    def test_annotate_checks_values(self):
        self.imp(GOOD)
        a = self.by_name("Example Fellowship A")
        for kw in ({"my_status": "applied"}, {"submitted_at": "Nov 20"}, {"my_notes": "x" * 4001}, {}):
            with self.assertRaises(ValueError):
                programs.annotate(self.db, "tester", a["id"], **kw)

    def test_summary_text_never_prints_notes_or_eligibility(self):
        out = self.imp(INVALID)
        text = programs.summary_text(out)
        self.assertIn("1 inserted", text)
        self.assertIn("6 rejected", text)
        for l in read(INVALID)[1:]:
            self.assertNotIn(l[9], text)  # notes
            if len(l[6]) > 3:
                self.assertNotIn(l[6], text)  # eligibility


class CliTests(unittest.TestCase):
    """import_programs.py in a copy of the repo, so the real data/ folder is never touched."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        for f in ("programs.py", "import_programs.py"):
            shutil.copy(REPO / f, self.root / f)
        (self.root / "profiles" / "tester").mkdir(parents=True)

    def run_cli(self, *args):
        return subprocess.run([sys.executable, "-B", "import_programs.py", *map(str, args)], cwd=self.root,
                              capture_output=True, text=True, timeout=60)

    def test_exit_codes_and_output(self):
        r = self.run_cli("--profile", "tester", "--kind", "program", GOOD)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("5 inserted, 0 updated, 0 unchanged, 0 rejected, 0 flagged missing", r.stdout)
        self.assertTrue((self.root / "data" / "programs.db").exists())
        r = self.run_cli("--profile", "tester", INVALID)
        self.assertEqual(r.returncode, 1)
        self.assertIn("row 2: type = 'webinar'", r.stdout)
        r = self.run_cli("--profile", "tester", BADHEAD)
        self.assertEqual(r.returncode, 2)
        self.assertIn("expected: name, organization, type", r.stdout)
        self.assertIn("found:    name, org, type", r.stdout)
        r = self.run_cli("--profile", "nobody", GOOD)
        self.assertEqual(r.returncode, 2)

    def test_old_root_layout(self):
        shutil.rmtree(self.root / "profiles")
        (self.root / "profile.yaml").write_text("first_name: Test\n")
        for args in (["--profile", "_root"], []):
            r = self.run_cli(*args, "--dry-run", GOOD)
            self.assertEqual(r.returncode, 0, r.stdout)
            self.assertIn("for _root:", r.stdout)

    def test_kind_from_file_name_and_dry_run(self):
        f = self.root / "my_internships_2027.csv"
        shutil.copy(INTERN, f)
        r = self.run_cli("--profile", "tester", "--dry-run", f)
        self.assertEqual(r.returncode, 0)
        self.assertIn("DRY RUN", r.stdout)
        self.assertIn("as internship", r.stdout)
        self.assertFalse((self.root / "data").exists())


class SafetyTests(unittest.TestCase):
    def imports(self, path):
        tree = ast.parse(Path(path).read_text(encoding="utf-8"))
        names = set()
        for n in ast.walk(tree):
            if isinstance(n, ast.Import):
                names |= {a.name.split(".")[0] for a in n.names}
            elif isinstance(n, ast.ImportFrom) and n.module:
                names.add(n.module.split(".")[0])
            elif isinstance(n, ast.Constant) and isinstance(n.value, str) and n.value.startswith("programs.handle"):
                names.add("programs")  # a webext.ROUTES target
        return names

    def test_no_code_path_from_programs_to_auto_apply(self):
        # verify_programs.py only reads and writes CSVs; test_verify_programs.py checks nothing imports it
        allowed = {"programs.py", "import_programs.py", "webext.py", "verify_programs.py", "early_programs.py"}  # early_programs: M3 "Add to Programs", by hand
        self.assertNotIn("programs", self.imports(REPO / "program_guard.py"))  # apply.py's read-only check
        for f in sorted(REPO.glob("*.py")):
            if f.name in allowed or f.name.startswith("test_"):
                continue
            self.assertNotIn("programs", self.imports(f), f"{f.name} must not reach Programs records")
        # the only routes into it are the three Programs routes, none of which starts a run
        targets = {k: v for k, v in __import__("webext").ROUTES.items() if v.startswith("programs.")}
        self.assertEqual(set(targets), {("GET", "/api/programs"), ("POST", "/api/programs/annotate"),
                                        ("POST", "/api/programs/import")})
        self.assertEqual(self.imports(REPO / "programs.py"), {"csv", "re", "sqlite3", "threading", "datetime", "pathlib"})
        src = (REPO / "programs.py").read_text()
        for word in ("web.start", "save_rows", "tracker_file", "Popen"):
            self.assertFalse(word in src, word)
        js = (REPO / "webapp" / "app" / "programs.js").read_text()
        for word in ("/api/apply", "data-one", "auto-submit"):
            self.assertNotIn(word, js)

    def test_real_csvs_and_store_are_git_ignored(self):
        for p in ("profiles/jeremy/programs/x.csv", "data/programs.db", "programs/x.csv"):
            r = subprocess.run(["git", "check-ignore", "-q", p], cwd=REPO)
            self.assertEqual(r.returncode, 0, f"{p} must be git-ignored")
        for f in FIX.glob("*.csv"):
            r = subprocess.run(["git", "check-ignore", "-q", str(f.relative_to(REPO))], cwd=REPO)
            self.assertEqual(r.returncode, 1, f"{f.name} is a fixture and must be committed")


class ApplyGuardTests(Base):
    """apply.py refuses links saved in Programs, before it adds a tracker row or opens a browser (Jeremy's PR 72 check)."""
    PROG = "https://example.com/a"

    def setUp(self):
        self.ok = "https://t.wd1.myworkdayjobs.com/job/ok-new"

    def sandbox(self, gated, rows=None):
        b = self.box(rows if rows is not None else [row("ok-new", "new", approved="2026-11-01")],
                     setting="require_approval: true\n" if gated else "")
        programs.import_file(programs.db_path(b.root), "someone", "program", GOOD)
        return b

    def test_program_link_refused_with_approval_on_and_off(self):
        variants = [self.PROG, "http://www.example.com/a/", self.PROG + "?utm_source=linkedin&ref=x#apply",
                    "https://EXAMPLE.com/a", "https://example.com/d/source"]
        for gated in (False, True):
            for extra in ([], ["--auto-submit"], ["--retry"]):
                if gated and extra == ["--auto-submit"]:
                    continue  # refused for another reason when approval is on
                with self.subTest(gated=gated, extra=extra):
                    b = self.sandbox(gated)
                    before = b.tracker.read_bytes()
                    r = b.apply("--yes", *extra, *variants)
                    self.assertNotEqual(r.returncode, 0)
                    self.assertEqual(r.stdout.count("listed in Programs"), len(variants), r.stdout + r.stderr)
                    self.assertFalse(b.browser_opened())
                    self.assertEqual(b.calls(), [])
                    self.assertEqual(b.tracker.read_bytes(), before)

    def test_other_links_still_apply_and_batch_skips_program_rows(self):
        b = self.sandbox(False, [row("ok-new", "new"), {**row("prog", "new"), "url": self.PROG + "/"}])
        r = b.apply("--yes", self.PROG, self.ok)
        self.assertIn("listed in Programs", r.stdout)
        self.assertEqual(b.applied(), [self.ok])
        b2 = self.sandbox(False, [row("ok-new", "new"), {**row("prog", "new"), "url": self.PROG + "/"}])
        r = b2.apply("--yes")
        self.assertEqual(b2.applied(), [self.ok])
        self.assertEqual({x["url"]: x["status"] for x in b2.rows()}[self.PROG + "/"], "new")

    def test_unreadable_programs_db_stops_everything(self):
        b = self.box([row("ok-new", "new")], setting="")
        db = programs.db_path(b.root)
        db.parent.mkdir()
        db.write_bytes(b"not a database" * 100)
        r = b.apply("--yes")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("Programs", r.stdout + r.stderr)
        self.assertFalse(b.browser_opened())
        self.assertEqual(b.calls(), [])

    def test_no_programs_db_changes_nothing(self):
        b = self.box([row("ok-new", "new")], setting="")
        b.apply("--yes")
        self.assertEqual(b.applied(), [self.ok])
        self.assertFalse((b.root / "data").exists())

    def test_clean(self):
        import program_guard as g
        self.assertEqual(g.clean("http://www.Example.com/jobs/1/?utm_campaign=x&b=2&a=1#top"), "https://example.com/jobs/1?a=1&b=2")
        self.assertNotEqual(g.clean("https://x.com/job?gh_jid=1"), g.clean("https://x.com/job?gh_jid=2"))


class ApiTests(Base):
    def setUp(self):
        self.sandbox = self.box([row("A", "new")], setting="")
        self.w = self.web(self.sandbox)
        self.db = programs.db_path(self.sandbox.root)

    def test_empty_state_then_rows(self):
        code, j = self.w.call("/api/programs")
        self.assertEqual((code, j["rows"], j["files"]), (200, [], []))
        self.assertEqual(j["folder"], "profiles/tester/programs/")
        programs.import_file(self.db, "tester", "program", GOOD)
        code, j = self.w.call("/api/programs")
        self.assertEqual([r["name"] for r in j["rows"]][:3], ["Example Fellowship A", "Example Ambassador B", "Example Insight C"])
        self.assertNotIn("profile", j["rows"][0])

    def test_annotate_only_own_fields(self):
        programs.import_file(self.db, "tester", "program", GOOD)
        a = programs.list_rows(self.db, "tester")[0]
        code, j = self.w.call("/api/programs/annotate", {"id": a["id"], "my_status": "submitted",
                                                         "submitted_at": "2026-11-27", "name": "hacked", "url": "https://x"})
        self.assertEqual(code, 200, j)
        self.assertEqual((j["row"]["my_status"], j["row"]["name"], j["row"]["url"]), ("submitted", a["name"], a["url"]))
        self.assertEqual(self.w.call("/api/programs/annotate", {"id": a["id"], "my_status": "nope"})[0], 400)
        self.assertEqual(self.w.call("/api/programs/annotate", {"id": 99999, "my_status": "submitted"})[0], 404)

    def test_reimport_only_from_the_programs_folder(self):
        d = self.sandbox.person / "programs"
        d.mkdir()
        shutil.copy(GOOD, d / "sample_programs.csv")
        shutil.copy(INTERN, d / "sample_internships.csv")
        code, j = self.w.call("/api/programs")
        self.assertEqual(j["files"], ["sample_internships.csv", "sample_programs.csv"])
        code, j = self.w.call("/api/programs/import", {"file": "sample_internships.csv"})
        self.assertEqual((code, j["summary"]["kind"], j["summary"]["inserted"]), (200, "internship", 2))
        for bad in ("../profile.yaml", "/etc/passwd", "missing.csv"):
            self.assertEqual(self.w.call("/api/programs/import", {"file": bad})[0], 400)
        shutil.copy(BADHEAD, d / "bad.csv")
        code, j = self.w.call("/api/programs/import", {"file": "bad.csv"})
        self.assertEqual(code, 400)
        self.assertIn("Expected", j["error"])

    def test_tracker_untouched(self):
        before = self.sandbox.tracker.read_bytes()
        _, t1 = self.w.call("/api/tracker")
        programs.import_file(self.db, "tester", "program", GOOD)
        self.w.call("/api/programs")
        _, t2 = self.w.call("/api/tracker")
        self.assertEqual(t1, t2)
        self.assertEqual(self.sandbox.tracker.read_bytes(), before)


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
        self.db = programs.db_path(self.sandbox.root)
        if fill:
            programs.import_file(self.db, "tester", "program", GOOD)
            programs.import_file(self.db, "tester", "internship", INTERN)
        web = self.web(self.sandbox)
        page = self.browser.new_page(viewport={"width": width, "height": 900})
        self.addCleanup(page.close)
        self.errors = []
        page.on("pageerror", lambda e: self.errors.append(str(e)))
        page.goto(web.base)
        page.locator('#nav [data-s="programs"]').click()
        return page

    def tearDown(self):
        self.assertEqual(getattr(self, "errors", []), [])

    def names(self, page):
        return page.locator("tbody tr[data-pgrow] td:first-child").all_inner_texts()

    def test_screen_sort_filters_badges_and_no_apply(self):
        page = self.open()
        page.locator("tbody tr[data-pgrow]").first.wait_for()
        nav = page.locator("#nav button").all_inner_texts()
        self.assertEqual([n.split("\n")[0] for n in nav][:3], ["Overview", "Applications", "Programs"])
        self.assertEqual(self.names(page), ["Example Fellowship A", "Example Ambassador B", "Example Insight C", "Example Accelerator D", "Example Leadership E"])  # file order by default
        view = page.locator("#view")
        self.assertEqual(view.get_by_role("button", name="Apply").count(), 0)
        self.assertNotIn("Apply to", view.inner_text())
        self.assertEqual(page.locator("tr", has_text="Example Leadership E").locator(".pg-past").count(), 1)  # 2026-09-30
        page.locator("#pgPrio").check()
        self.assertEqual(self.names(page)[:3], ["Example Fellowship A", "Example Ambassador B", "Example Accelerator D"])
        page.locator('[data-pgf="priority"]').select_option("monitor")
        self.assertEqual(self.names(page), ["Example Leadership E"])
        page.locator('[data-pgf="priority"]').select_option("")
        page.locator('[data-pgk="internship"]').click()
        self.assertEqual(self.names(page), ["Example Diversity Internship F", "Example Leadership Internship G"])

    def test_detail_and_my_status_saved(self):
        page = self.open()
        tr = page.locator("tr[data-pgrow]", has_text="Example Accelerator D")
        tr.get_by_role("button", name="Show details for Example Accelerator D").click()
        self.assertEqual(page.locator("[data-pgnotes]").inner_text(), ROW_D_NOTES)
        page.locator(".pgnote").fill("Ask for a referral")
        page.locator("[data-pgsave]").click()
        page.locator(".toast.show", has_text="Notes saved").wait_for()
        page.get_by_label("My status for Example Accelerator D").select_option("submitted")
        page.locator(".toast.show", has_text="Saved").wait_for()
        d = next(r for r in programs.list_rows(self.db, "tester") if r["name"] == "Example Accelerator D")
        self.assertEqual((d["my_status"], d["my_notes"]), ("submitted", "Ask for a referral"))
        self.assertRegex(d["submitted_at"], r"^\d{4}-\d{2}-\d{2}$")

    def test_empty_state_on_a_phone(self):
        page = self.open(fill=False, width=390)
        page.locator(".empty-state", has_text="No programs yet").wait_for()
        self.assertIn("import_programs.py --profile tester --kind program", page.locator(".empty-state").inner_text())
        self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), 390)


if __name__ == "__main__":
    unittest.main()
