"""Task 1: migration copies old HandsOff profiles without changing their source."""
import ast
import csv
import os
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import migrate
import programs
import scholarships
import webext
from playwright.sync_api import sync_playwright


class FakeWeb:
    def __init__(self, root):
        self.DATA_ROOT = Path(root) / "new-data"
        self.ROOT = Path(root) / "release-root"
        self.ROOT.mkdir(parents=True)
        self.DATA_ROOT.mkdir()
        self.ROOT_NAME = "_root"
        self.LOCK = __import__("threading").Lock()
        self.RUNS = {}
        self.people = lambda: []
        self.check_idle = lambda name: None


def snapshot(root):
    out = {}
    for p in Path(root).rglob("*"):
        rel = str(p.relative_to(root))
        if p.is_file():
            out[rel] = (p.read_bytes(), p.stat().st_mode & 0o777)
        elif p.is_dir():
            out[rel] = (None, p.stat().st_mode & 0o777)
    return out


def plant_person(root, name="ann", first="Ann"):
    d = Path(root) / "profiles" / name
    (d / "browser-profile" / "Default").mkdir(parents=True)
    (d / "profile.yaml").write_text(f'first_name: "{first}"\nresume_path: "resume.pdf"\n', encoding="utf-8")
    (d / "secrets.env").write_text("EMAIL_APP_PASSWORD=not-for-output\n", encoding="utf-8")
    (d / "tracker.csv").write_bytes(b"firm,title\nExample,Analyst\n")
    (d / "accounts.json").write_bytes(b'{"site":"example"}')
    (d / "firms.yaml").write_text("firms: []\n", encoding="utf-8")
    (d / "status_history.json").write_text('{"jobs":{}}', encoding="utf-8")
    (d / "run.log").write_bytes(b"safe old log\n")
    (d / "resume.pdf").write_bytes(b"%PDF-example")
    (d / "browser-profile" / "Default" / "Cookies").write_bytes(b"cookie bytes")
    (d / "email_oauth.json").write_text('{"gmail":"private-token"}', encoding="utf-8")
    os.chmod(d, 0o700)
    os.chmod(d / "secrets.env", 0o600)
    return d


class MigrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name) / "home"
        self.home.mkdir()
        self.web = FakeWeb(Path(self.temp.name) / "app")
        self.source = self.home / "Desktop" / "autoapply"
        self.source.mkdir(parents=True)
        self.env = mock.patch.dict(os.environ, {"HANDSOFF_RELEASE_MODE": "1", "HANDSOFF_DATA_DIR": str(self.web.DATA_ROOT)})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.home_patch = mock.patch.object(Path, "home", return_value=self.home)
        self.home_patch.start()
        self.addCleanup(self.home_patch.stop)

    def post(self, source=None, people=None):
        return migrate.handle_post(self.web, "", {"source": str(source or self.source),
                                                   "people": people or [{"name": "ann"}]})

    def test_migration_does_not_import_programs_feature(self):
        tree = ast.parse(Path(migrate.__file__).read_text(encoding="utf-8"))
        imported = {alias.name.split(".")[0] for node in ast.walk(tree) if isinstance(node, ast.Import)
                    for alias in node.names}
        imported.update(node.module.split(".")[0] for node in ast.walk(tree)
                        if isinstance(node, ast.ImportFrom) and node.module)
        self.assertNotIn("programs", imported)
        self.assertNotIn("scholarships", imported)

    def test_get_is_release_only_and_lists_profile_metadata_without_values(self):
        plant_person(self.source)
        with mock.patch.dict(os.environ, {"HANDSOFF_RELEASE_MODE": "0"}):
            self.assertEqual(migrate.find_old(self.web), [])
        found = migrate.find_old(self.web)
        self.assertEqual(found[0]["people"][0]["suggested_name"], "ann")
        item = found[0]["people"][0]
        self.assertGreater(item["size"], 0)
        self.assertNotIn("EMAIL_APP_PASSWORD", str(found))
        self.assertNotIn("private-token", str(found))
        self.assertTrue(migrate.handle_get(self.web, "", {})["enabled"])

    def test_api_routes_keep_the_doctor_migration_contract(self):
        self.assertEqual(webext.ROUTES[("GET", "/api/migrate")], "migrate.handle_get")
        self.assertEqual(webext.ROUTES[("POST", "/api/migrate")], "migrate.handle_post")

    def test_profile_layout_copies_bytes_modes_and_selected_program_rows(self):
        original = plant_person(self.source)
        # Add one source program row and an unrelated person's row.
        fixture = Path(__file__).parent / "tests/fixtures/programs/sample_programs.csv"
        db = programs.db_path(self.source)
        programs.import_file(db, "ann", "program", fixture)
        programs.import_file(db, "other", "program", fixture)
        before = snapshot(self.source)
        with mock.patch.object(migrate, "_old_app_running", return_value=False):
            result = self.post()
        target = self.web.DATA_ROOT / "profiles" / "ann"
        self.assertEqual(result["copied"], ["ann"])
        self.assertEqual((target / "profile.yaml").read_bytes(), (original / "profile.yaml").read_bytes())
        self.assertEqual((target / "resume.pdf").read_bytes(), b"%PDF-example")
        self.assertEqual((target / "browser-profile/Default/Cookies").read_bytes(), b"cookie bytes")
        self.assertEqual((target / "email_oauth.json").read_bytes(), (original / "email_oauth.json").read_bytes())
        self.assertEqual((target / "secrets.env").stat().st_mode & 0o777, 0o600)
        self.assertEqual(target.stat().st_mode & 0o777, 0o700)
        copied = programs.list_rows(programs.db_path(self.web.DATA_ROOT), "ann")
        self.assertEqual(len(copied), 5)
        self.assertEqual(programs.list_rows(programs.db_path(self.web.DATA_ROOT), "other"), [])
        self.assertEqual(snapshot(self.source), before)
        self.assertTrue(result["source_untouched"])

    def test_root_layout_uses_first_name_and_requires_a_name_when_blank(self):
        root = self.home / "autoapply"
        root.mkdir()
        (root / "profile.yaml").write_text('first_name: "Jamie"\n', encoding="utf-8")
        (root / "tracker.csv").write_bytes(b"root tracker")
        before = snapshot(root)
        with mock.patch.object(migrate, "_old_app_running", return_value=False):
            self.post(root, [{"name": "_root"}])
        target = self.web.DATA_ROOT / "profiles" / "jamie"
        self.assertEqual((target / "tracker.csv").read_bytes(), b"root tracker")
        self.assertEqual(snapshot(root), before)
        # A second old root with no first_name must be explicitly named.
        blank = self.home / "blank-old"
        blank.mkdir()
        (blank / "profile.yaml").write_text('first_name: ""\n', encoding="utf-8")
        with mock.patch.object(migrate, "_old_app_running", return_value=False):
            with self.assertRaisesRegex(ValueError, "profile name"):
                self.post(blank, [{"name": "_root"}])
            self.post(blank, [{"name": "_root", "new_name": "new-person"}])
        self.assertTrue((self.web.DATA_ROOT / "profiles/new-person/profile.yaml").exists())

    def test_absolute_resume_is_brought_under_profile_and_referenced_relatively(self):
        person = plant_person(self.source)
        external = self.home / "separate-resume.pdf"
        external.write_bytes(b"%PDF-external-resume")
        (person / "profile.yaml").write_text(f'first_name: "Ann"\nresume_path: "{external}"\n', encoding="utf-8")
        source_before = snapshot(self.source)
        with mock.patch.object(migrate, "_old_app_running", return_value=False):
            self.post()
        target = self.web.DATA_ROOT / "profiles" / "ann"
        profile = __import__("yaml").safe_load((target / "profile.yaml").read_text(encoding="utf-8"))
        self.assertEqual(profile["resume_path"], "resume-imported.pdf")
        self.assertEqual((target / "resume-imported.pdf").read_bytes(), b"%PDF-external-resume")
        self.assertEqual(snapshot(self.source), source_before)

    def test_name_clashes_live_runs_and_old_app_are_refused_without_partial_copy(self):
        plant_person(self.source)
        existing = self.web.DATA_ROOT / "profiles" / "ann"
        existing.mkdir(parents=True)
        with mock.patch.object(migrate, "_old_app_running", return_value=False):
            with self.assertRaisesRegex(ValueError, "already exists"):
                self.post()
        existing.rmdir()
        self.web.RUNS = {"tester": object()}
        self.web.check_idle = lambda name: (_ for _ in ()).throw(ValueError("A run is going"))
        with mock.patch.object(migrate, "_old_app_running", return_value=False):
            with self.assertRaisesRegex(ValueError, "run is going"):
                self.post()
        self.web.check_idle = lambda name: None
        with mock.patch.object(migrate, "_old_app_running", return_value=True):
            with self.assertRaisesRegex(ValueError, "Close the old HandsOff first"):
                self.post()
        self.assertFalse((self.web.DATA_ROOT / "profiles/ann").exists())
        self.assertFalse(list((self.web.DATA_ROOT / "profiles").glob(".migrate-*")))

    def test_live_source_lock_and_unsafe_names_are_refused(self):
        person = plant_person(self.source)
        (person / ".run.lock").write_text("123456\n", encoding="ascii")
        with mock.patch.object(migrate.os, "kill", side_effect=PermissionError):
            with self.assertRaisesRegex(ValueError, "Close the old HandsOff first"):
                self.post()
        (person / ".run.lock").unlink()
        with mock.patch.object(migrate, "_old_app_running", return_value=False):
            with self.assertRaisesRegex(ValueError, "profile name"):
                self.post(people=[{"name": "ann", "new_name": "../../outside"}])

    def test_changed_source_tracker_is_reported_after_copy(self):
        person = plant_person(self.source)
        with mock.patch.object(migrate, "_old_app_running", return_value=False):
            self.post()
        tracker = person / "tracker.csv"
        os.utime(tracker, ns=(tracker.stat().st_atime_ns, tracker.stat().st_mtime_ns + 10_000_000_000))
        item = migrate._find_people(self.source.resolve(), self.web)[0]
        self.assertTrue(item["copied"])
        self.assertTrue(item["newer"])


def import_scholarships(db, profile, *names_and_years):
    """Made-up rows: ("A", 2027) is Example Scholarship A for 2027."""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "s.csv"
        with open(path, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=scholarships.COLUMNS, restval="")
            w.writeheader()
            for n, year in names_and_years:
                w.writerow({"organization": f"Example Org {n}", "name": f"Example Scholarship {n}", "cycle_year": year,
                            "url": f"https://example.com/s/{n.lower()}", "award_type": "cash",
                            "deadline": f"{year}-02-01", "status": "open", "priority": "monitor"})
        return scholarships.import_file(db, profile, path)


def table_names(db):
    con = sqlite3.connect(db)
    try:
        return {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")} - {"sqlite_sequence"}
    finally:
        con.close()


FIXTURE = Path(__file__).parent / "tests/fixtures/programs/sample_programs.csv"


class ScholarshipMigrationTests(unittest.TestCase):
    setUp = MigrationTests.setUp
    post = MigrationTests.post

    def prepare(self):
        plant_person(self.source)
        self.src_db = scholarships.db_path(self.source)
        self.db = scholarships.db_path(self.web.DATA_ROOT)

    def run_post(self, **kw):
        with mock.patch.object(migrate, "_old_app_running", return_value=False):
            return self.post(**kw)

    def assert_nothing_copied(self, name="ann"):
        self.assertFalse((self.web.DATA_ROOT / "profiles" / name).exists())
        self.assertEqual(list((self.web.DATA_ROOT / "profiles").glob(".migrate-*")), [])
        self.assertFalse((self.web.DATA_ROOT / migrate.STATE_FILE).exists())

    def test_schema_matches_the_feature(self):
        def shape(con):
            out = {}
            for t in ("scholarships", "scholarship_cycles"):
                unique = [tuple(c[2] for c in con.execute(f"PRAGMA index_info({i[1]})"))
                          for i in con.execute(f"PRAGMA index_list({t})").fetchall() if i[2]]
                out[t] = ([tuple(r) for r in con.execute(f"PRAGMA table_info({t})")], sorted(unique),
                          [tuple(r) for r in con.execute(f"PRAGMA foreign_key_list({t})")])
            return out
        mine = sqlite3.connect(":memory:")
        for statement in migrate.SCHOLARSHIPS_SCHEMA:
            mine.execute(statement)
        theirs = scholarships.connect(":memory:")
        self.assertEqual(shape(mine), shape(theirs))
        mine.close()
        theirs.close()

    def test_copied_under_the_new_name_with_new_ids_and_my_fields(self):
        self.prepare()
        import_scholarships(self.src_db, "ann", ("A", 2027), ("A", 2028), ("B", 2027))
        import_scholarships(self.src_db, "other", ("C", 2027))
        programs.import_file(self.src_db, "ann", "program", FIXTURE)
        a = scholarships.list_rows(self.src_db, "ann")[0]
        cycle = next(c for c in a["cycles"] if c["year"] == 2027)
        scholarships.annotate(self.src_db, "ann", cycle["id"], my_status="submitted", my_notes="sent",
                              submitted_at="2026-11-01")
        source_rows = scholarships.list_rows(self.src_db, "ann")
        import_scholarships(self.db, "zed", ("Y", 2027), ("Z", 2027))  # ids already taken in the new data
        zed = scholarships.list_rows(self.db, "zed")
        before = snapshot(self.source)
        result = self.run_post(people=[{"name": "ann", "new_name": "bea"}])
        self.assertEqual((result["program_rows"], result["scholarship_rows"], result["scholarship_cycle_rows"]), (5, 2, 3))
        got = scholarships.list_rows(self.db, "bea")
        strip = lambda rows: [{**{k: v for k, v in r.items() if k not in ("id", "cycles")},
                               "cycles": [{k: v for k, v in c.items() if k != "id"} for c in r["cycles"]]} for r in rows]
        self.assertEqual(strip(got), strip(source_rows))
        kept = next(c for c in got[0]["cycles"] if c["year"] == 2027)
        self.assertEqual((kept["my_status"], kept["my_notes"], kept["submitted_at"]), ("submitted", "sent", "2026-11-01"))
        self.assertFalse({r["id"] for r in got} & {r["id"] for r in zed})
        self.assertEqual(scholarships.list_rows(self.db, "zed"), zed)
        self.assertEqual(scholarships.list_rows(self.db, "ann") + scholarships.list_rows(self.db, "other"), [])
        self.assertEqual(len(programs.list_rows(self.db, "bea")), 5)
        self.assertEqual(snapshot(self.source), before)

    def test_old_database_with_only_scholarships(self):
        self.prepare()
        import_scholarships(self.src_db, "ann", ("A", 2027))
        self.assertEqual(migrate._find_people(self.source.resolve(), self.web)[0]["program_profiles"], ["ann"])
        before = snapshot(self.source)
        result = self.run_post()
        self.assertEqual((result["program_rows"], result["scholarship_rows"]), (0, 1))
        self.assertEqual(table_names(self.db), {"scholarships", "scholarship_cycles"})
        self.assertEqual(snapshot(self.source), before)

    def test_old_database_with_only_programs_gains_no_tables(self):
        self.prepare()
        programs.import_file(self.src_db, "ann", "program", FIXTURE)
        before = snapshot(self.source)
        result = self.run_post()
        self.assertEqual((result["program_rows"], result["scholarship_rows"]), (5, 0))
        self.assertEqual(table_names(self.db), {"programs"})
        self.assertEqual(snapshot(self.source), before)

    def test_old_database_with_neither_table(self):
        self.prepare()
        self.src_db.parent.mkdir()
        sqlite3.connect(self.src_db).close()
        result = self.run_post()
        self.assertEqual((result["program_rows"], result["scholarship_rows"]), (0, 0))
        self.assertFalse(self.db.exists())

    def test_clash_takes_everything_back(self):
        self.prepare()
        import_scholarships(self.src_db, "ann", ("B", 2027), ("A", 2027))
        programs.import_file(self.src_db, "ann", "program", FIXTURE)
        import_scholarships(self.db, "ann", ("A", 2026))  # left in the new data, with no profile folder
        before = scholarships.list_rows(self.db, "ann")
        with self.assertRaisesRegex(ValueError, "Scholarships data already exists"):
            self.run_post()
        self.assert_nothing_copied()
        self.assertEqual(scholarships.list_rows(self.db, "ann"), before)
        self.assertEqual(table_names(self.db), {"scholarships", "scholarship_cycles"})  # programs rolled back too

    def test_database_error_partway_takes_everything_back(self):
        self.prepare()
        import_scholarships(self.src_db, "ann", ("A", 2027))
        programs.import_file(self.src_db, "ann", "program", FIXTURE)
        real = migrate._insert

        def fail_on_years(con, table, values):
            if table == "scholarship_cycles":
                raise sqlite3.OperationalError("disk is full")
            return real(con, table, values)

        with mock.patch.object(migrate, "_insert", fail_on_years):
            with self.assertRaisesRegex(ValueError, "Nothing was imported"):
                self.run_post()
        self.assert_nothing_copied()
        self.assertEqual(table_names(self.db), set())

    def test_linked_database_is_ignored(self):
        self.prepare()
        elsewhere = self.home / "elsewhere.db"
        import_scholarships(elsewhere, "ann", ("A", 2027))
        self.src_db.parent.mkdir()
        self.src_db.symlink_to(elsewhere)
        self.assertEqual(migrate._find_people(self.source.resolve(), self.web)[0]["program_profiles"], [])
        self.assertEqual(self.run_post()["scholarship_rows"], 0)
        self.assertFalse(self.db.exists())

    def test_root_layout_scholarships_follow_the_new_name(self):
        root = self.home / "autoapply"
        root.mkdir()
        (root / "profile.yaml").write_text('first_name: "Jamie"\n', encoding="utf-8")
        import_scholarships(scholarships.db_path(root), "_root", ("A", 2027))
        self.run_post(source=root, people=[{"name": "_root"}])
        self.assertEqual(len(scholarships.list_rows(scholarships.db_path(self.web.DATA_ROOT), "jamie")), 1)


class MigrationUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def test_custom_source_can_be_scanned_and_copied_from_welcome(self):
        page = self.browser.new_page()
        self.addCleanup(page.close)
        errors, calls = [], []
        page.on("pageerror", lambda error: errors.append(str(error)))
        picked = {"source": "/picked/old", "label": "/picked/old", "people": [
            {"name": "bea", "first_name": "Bea", "suggested_name": "bea", "file_count": 3, "size": 60,
             "exists": False, "root_layout": False, "copied": False, "newer": False}]}
        import json
        page.set_content('<div id="sideCard"></div><main id="view"><h1>Welcome to HandsOff.</h1>'
                         '<form id="createProfile"><input name="name"></form></main>')
        page.evaluate("""(data)=>{window.S={person:'',screen:''};window.HO={slots:{},slot(n,f){this.slots[n]=f},on(){},
          fill(n){return this.slots[n]?this.slots[n]:""}};window.renderSide=()=>{document.querySelector('#sideCard').innerHTML=HO.fill('side-card')};
          window.__calls=[];window.api=async(path,body)=>{__calls.push({path,body});
          if(body)return {copied:['bea'],source_untouched:true,message:'Old folder untouched.'};
          return {enabled:true,sources:path.includes('source=')?[data.picked]:[]}}}""",
          {"picked": picked})
        page.add_script_tag(path=str(Path(__file__).parent / "webapp/app/migrate.js"))
        card = page.locator("#view .mg-welcome")
        card.wait_for(timeout=5000)
        self.assertIn("No old folder found yet", card.inner_text())
        card.locator(".mg-custom summary").click()
        card.locator(".mg-path").fill("/picked/old")
        card.locator(".mg-scan").click()
        card.locator('[data-mg-copy="0"]').wait_for(timeout=5000)
        card.locator('[data-mg-pick="0:0"]').check()
        card.locator('[data-mg-copy="0"]').click()
        card.locator(".mg-note").wait_for(timeout=5000)
        calls = page.evaluate("__calls")
        self.assertTrue(any(c["path"].startswith("/api/migrate?source=") for c in calls))
        sent = next(c["body"] for c in calls if c["body"])
        self.assertEqual(sent["source"], "/picked/old")
        self.assertEqual(sent["people"], [{"name": "bea", "new_name": "bea"}])
        self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()
