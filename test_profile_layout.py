"""Root-layout cutoff policy and guarded entry-point tests."""
import contextlib
import csv
import datetime
import http.client
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import profile_layout


ROOT = Path(__file__).resolve().parent
CUTOFF = datetime.date(2027, 1, 15)


def tree_snapshot(root):
    root = Path(root)
    return {str(p.relative_to(root)): (p.read_bytes() if p.is_file() else None)
            for p in root.rglob("*")}


def freeze_sitecustomize(folder, patch_migrate=False):
    source = """import datetime
import profile_layout
class FrozenDate(datetime.date):
    @classmethod
    def today(cls):
        return cls(2027, 1, 15)
profile_layout.date = FrozenDate
"""
    if patch_migrate:
        source += (
            "import http.client\n"
            "def _refuse_migration_app_probe(self, *args, **kwargs):\n"
            "    raise ConnectionRefusedError('offline migration test')\n"
            "http.client.HTTPConnection.request = _refuse_migration_app_probe\n"
        )
    Path(folder, "sitecustomize.py").write_text(source, encoding="utf-8")


def run_script(script, data, patch_migrate=False, *args):
    with tempfile.TemporaryDirectory() as injector:
        freeze_sitecustomize(injector, patch_migrate)
        env = dict(os.environ)
        env["HANDSOFF_DATA_DIR"] = str(data)
        env["HANDSOFF_NO_UPDATE"] = "1"
        env["HANDSOFF_NO_KEYCHAIN"] = "1"
        env["PYTHONPATH"] = os.pathsep.join((injector, str(ROOT), env.get("PYTHONPATH", "")))
        return subprocess.run([sys.executable, "-B", str(ROOT / script), *args], cwd=ROOT,
                              env=env, capture_output=True, text=True, timeout=30)


def run_code(code, data):
    with tempfile.TemporaryDirectory() as injector:
        freeze_sitecustomize(injector)
        env = dict(os.environ)
        env["HANDSOFF_DATA_DIR"] = str(data)
        env["HANDSOFF_NO_UPDATE"] = "1"
        env["HANDSOFF_NO_KEYCHAIN"] = "1"
        env["PYTHONPATH"] = os.pathsep.join((injector, str(ROOT), env.get("PYTHONPATH", "")))
        return subprocess.run([sys.executable, "-B", "-c", code], cwd=ROOT, env=env,
                              capture_output=True, text=True, timeout=30)


class ProfileLayoutTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def test_cutoff_is_inclusive_january_15(self):
        self.assertTrue(profile_layout.legacy_allowed(datetime.date(2027, 1, 14)))
        self.assertFalse(profile_layout.legacy_allowed(CUTOFF))
        self.assertFalse(profile_layout.legacy_allowed(datetime.date(2027, 1, 16)))

    def test_root_markers_ignore_shared_settings(self):
        (self.root / "secrets.env").write_text("APIFY_TOKEN=fake\n", encoding="utf-8")
        (self.root / "firms.yaml").write_text("search: {}\n", encoding="utf-8")
        self.assertFalse(profile_layout.root_layout_present(self.root))
        (self.root / "tracker.csv").write_text("firm,title\n", encoding="utf-8")
        self.assertTrue(profile_layout.root_layout_present(self.root))
        (self.root / "tracker.csv").unlink()
        (self.root / "profile.yaml").write_text("first_name: Test\n", encoding="utf-8")
        self.assertTrue(profile_layout.root_layout_present(self.root))

    def test_profiles_returns_only_valid_profile_directories(self):
        for name in ("alice", "all", "Upper", "bad name", "a" * 32):
            folder = self.root / "profiles" / name
            folder.mkdir(parents=True)
            (folder / "profile.yaml").write_text("first_name: Test\n", encoding="utf-8")
        self.assertEqual(profile_layout.profiles(self.root), ["alice"])

    def test_profile_marker_that_cannot_be_opened_is_still_discovered(self):
        person = self.root / "profiles" / "tester"
        person.mkdir(parents=True)
        (person / "profile.yaml").mkdir()
        self.assertEqual(profile_layout.profiles(self.root), ["tester"])

    def test_guard_allows_legacy_only_before_cutoff_and_named_profiles_after(self):
        (self.root / "tracker.csv").write_text("firm,title\n", encoding="utf-8")
        self.assertEqual(profile_layout.require_profiles(self.root, today=datetime.date(2027, 1, 14)), [])
        with contextlib.redirect_stderr(io.StringIO()) as stderr:
            with self.assertRaises(SystemExit) as raised:
                profile_layout.require_profiles(self.root, today=CUTOFF)
        self.assertEqual(raised.exception.code, 2)
        self.assertEqual(stderr.getvalue(), profile_layout.ROOT_MIGRATION_MESSAGE + "\n")
        person = self.root / "profiles" / "alice"
        person.mkdir(parents=True)
        (person / "profile.yaml").write_text("first_name: Alice\n", encoding="utf-8")
        self.assertEqual(profile_layout.require_profiles(self.root, today=CUTOFF), ["alice"])

    def test_fresh_cli_requires_a_profile_but_web_can_start_empty(self):
        with contextlib.redirect_stderr(io.StringIO()) as stderr:
            with self.assertRaises(SystemExit) as raised:
                profile_layout.require_profiles(self.root, today=CUTOFF)
        self.assertEqual(raised.exception.code, 2)
        self.assertEqual(stderr.getvalue(), profile_layout.CREATE_PROFILE_MESSAGE + "\n")
        self.assertEqual(profile_layout.require_profiles(self.root, today=CUTOFF, allow_empty=True), [])

    def test_root_only_cli_stops_with_one_line_before_writing_shared_firms(self):
        (self.root / "profile.yaml").write_text("first_name: Legacy\n", encoding="utf-8")
        (self.root / "tracker.csv").write_text("firm,title\n", encoding="utf-8")
        before = tree_snapshot(self.root)
        for script in ("apply.py", "find_jobs.py"):
            result = run_script(script, self.root)
            self.assertEqual(result.returncode, 2, result.stderr)
            self.assertEqual(result.stdout, "")
            self.assertEqual(result.stderr, profile_layout.ROOT_MIGRATION_MESSAGE + "\n")
            self.assertEqual(tree_snapshot(self.root), before)
        self.assertFalse((self.root / "firms.yaml").exists())

    def test_fresh_cli_prints_one_create_line_and_ignores_shared_files(self):
        (self.root / "secrets.env").write_text("APIFY_TOKEN=fake\n", encoding="utf-8")
        before = tree_snapshot(self.root)
        for script in ("apply.py", "find_jobs.py"):
            result = run_script(script, self.root)
            self.assertEqual(result.returncode, 2, result.stderr)
            self.assertEqual(result.stdout, "")
            self.assertEqual(result.stderr, profile_layout.CREATE_PROFILE_MESSAGE + "\n")
            self.assertEqual(tree_snapshot(self.root), before)
            self.assertFalse((self.root / "firms.yaml").exists())

    def test_named_profile_with_root_leftovers_still_runs(self):
        person = self.root / "profiles" / "alice"
        person.mkdir(parents=True)
        (person / "profile.yaml").write_text("first_name: Alice\n", encoding="utf-8")
        for name, content in (("profile.yaml", "first_name: Legacy\n"),
                              ("tracker.csv", "firm,title\n"),
                              ("firms.yaml", "search:\n  search_queries: []\n  max_per_query: 10\n")):
            (self.root / name).write_text(content, encoding="utf-8")
        result = run_script("find_jobs.py", self.root, False, "--profile", "alice", "--estimate")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("alice", result.stdout.lower())

    def test_web_startup_allows_fresh_setup_and_gates_root_profile_api(self):
        fresh_before = tree_snapshot(self.root)
        fresh = run_code("""import sys, web
class FakeServer:
    def __init__(self, *args): self.daemon_threads = False
    def serve_forever(self): pass
    def shutdown(self): pass
web.Server = FakeServer
web.updater.update = lambda: {"state": "no_access"}
web.watch_for_updates = lambda stop: None
sys.argv = ["web.py", "--no-open", "--port", "0"]
web.main()
print(web.people())
""", self.root)
        self.assertEqual(fresh.returncode, 0, fresh.stderr)
        self.assertIn("No profiles yet. Create one first: python new_profile.py NAME", fresh.stdout)
        self.assertIn("[]", fresh.stdout)
        self.assertEqual(tree_snapshot(self.root), fresh_before)

        (self.root / "profile.yaml").write_text("first_name: Legacy\n", encoding="utf-8")
        (self.root / "tracker.csv").write_text("firm,title\n", encoding="utf-8")
        before = tree_snapshot(self.root)
        root_helpers = run_code("""import web
print(web.people())
try:
    web.folder(web.ROOT_NAME)
except KeyError:
    print('root-gated')
""", self.root)
        self.assertEqual(root_helpers.returncode, 0, root_helpers.stderr)
        self.assertIn("[]", root_helpers.stdout)
        self.assertIn("root-gated", root_helpers.stdout)
        root_paths = run_code("import paths; paths.Person(None)", self.root)
        self.assertEqual(root_paths.returncode, 2)
        self.assertEqual(root_paths.stdout, "")
        self.assertEqual(root_paths.stderr, profile_layout.ROOT_MIGRATION_MESSAGE + "\n")
        root_start = run_script("web.py", self.root, False, "--no-open")
        self.assertEqual(root_start.returncode, 2)
        self.assertEqual(root_start.stdout, "")
        self.assertEqual(root_start.stderr, profile_layout.ROOT_MIGRATION_MESSAGE + "\n")
        self.assertEqual(tree_snapshot(self.root), before)

        person = self.root / "profiles" / "alice"
        person.mkdir(parents=True)
        (person / "profile.yaml").write_text("first_name: Alice\n", encoding="utf-8")
        migrated = run_code("import web; print(web.people()); print(web.ROOT_NAME)", self.root)
        self.assertEqual(migrated.returncode, 0, migrated.stderr)
        self.assertIn("['alice']", migrated.stdout)
        self.assertIn("_root", migrated.stdout)

    def test_migration_cli_copies_root_after_cutoff_and_keeps_source(self):
        import programs
        import scholarships

        (self.root / "profile.yaml").write_text("first_name: Legacy\n", encoding="utf-8")
        (self.root / "tracker.csv").write_bytes(b"firm,title\nExample,Analyst\n")
        source_before = {name: (self.root / name).read_bytes() for name in ("profile.yaml", "tracker.csv")}
        fixture = ROOT / "tests/fixtures/programs/sample_programs.csv"
        db = programs.db_path(self.root)
        programs.import_file(db, "_root", "program", fixture)
        scholarship_csv = self.root / "scholarships.csv"
        rows = []
        for year in (2027, 2028):
            rows.append(["Example Foundation", "Legacy Award", str(year), "https://example.test/award",
                         "https://example.test/source", "1000", "", "cash", "no", "no", "",
                         "students", "", f"{year}-03-01", "open", "apply_soon", "2026-11-30"])
        with scholarship_csv.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.writer(fh)
            writer.writerow(scholarships.COLUMNS)
            writer.writerows(rows)
        scholarships.import_file(db, "_root", scholarship_csv, now="2026-11-30T12:00:00")
        original_program_rows = programs.list_rows(db, "_root")
        original_awards = scholarships.list_rows(db, "_root")
        cycle = next(c for c in original_awards[0]["cycles"] if c["year"] == 2027)
        scholarships.annotate(db, "_root", cycle["id"], my_status="submitted", my_notes="kept",
                              submitted_at="2026-11-29")
        original_awards = scholarships.list_rows(db, "_root")

        result = run_script("migrate.py", self.root, True, "--name", "imported")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("profiles/imported", result.stdout)
        self.assertEqual((self.root / "profiles/imported/profile.yaml").read_bytes(), source_before["profile.yaml"])
        self.assertEqual((self.root / "profiles/imported/tracker.csv").read_bytes(), source_before["tracker.csv"])
        for name, contents in source_before.items():
            self.assertEqual((self.root / name).read_bytes(), contents)
        self.assertEqual(programs.list_rows(db, "_root"), original_program_rows)
        copied_program_rows = programs.list_rows(db, "imported")
        self.assertEqual([{k: v for k, v in row.items() if k != "id"} for row in copied_program_rows],
                         [{k: v for k, v in row.items() if k != "id"} for row in original_program_rows])
        self.assertEqual(scholarships.list_rows(db, "_root"), original_awards)
        copied_awards = scholarships.list_rows(db, "imported")
        self.assertEqual(len(copied_awards), 1)
        self.assertNotEqual(copied_awards[0]["id"], original_awards[0]["id"])
        copied_cycles = {c["year"]: c for c in copied_awards[0]["cycles"]}
        old_cycles = {c["year"]: c for c in original_awards[0]["cycles"]}
        self.assertEqual(set(copied_cycles), {2027, 2028})
        self.assertEqual(copied_cycles[2027]["my_status"], old_cycles[2027]["my_status"])
        self.assertEqual(copied_cycles[2027]["my_notes"], old_cycles[2027]["my_notes"])
        self.assertEqual(copied_cycles[2027]["submitted_at"], old_cycles[2027]["submitted_at"])

    def test_migration_probe_injection_overrides_a_simulated_active_app(self):
        import migrate

        class ActiveAppResponse:
            status = 200

            @staticmethod
            def read(_limit):
                return json.dumps({"app": "HandsOff", "release": False}).encode("utf-8")

        with tempfile.TemporaryDirectory() as injector:
            freeze_sitecustomize(injector, patch_migrate=True)
            original_date = profile_layout.date
            try:
                with mock.patch.object(http.client.HTTPConnection, "request", lambda *_a, **_k: None), \
                        mock.patch.object(http.client.HTTPConnection, "getresponse", lambda *_a, **_k: ActiveAppResponse()):
                    self.assertTrue(migrate._old_app_running())  # the probe would report a live app
                    source = Path(injector, "sitecustomize.py").read_text(encoding="utf-8")
                    exec(compile(source, str(Path(injector, "sitecustomize.py")), "exec"), {"__name__": "sitecustomize"})
                    self.assertFalse(migrate._old_app_running())  # the test injection blocks the probe safely
            finally:
                profile_layout.date = original_date


if __name__ == "__main__":
    unittest.main()
