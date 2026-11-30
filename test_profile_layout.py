"""Root-layout cutoff policy and guarded entry-point tests."""
import contextlib
import datetime
import io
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
        source += "import migrate\nmigrate._old_app_running = lambda: False\n"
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
        (self.root / "firms.yaml").write_text("search: {}\n", encoding="utf-8")
        before = tree_snapshot(self.root)
        result = run_script("find_jobs.py", self.root)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertEqual(result.stderr, profile_layout.CREATE_PROFILE_MESSAGE + "\n")
        self.assertEqual(tree_snapshot(self.root), before)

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
        fresh = run_code("import web; print(web.people())", self.root)
        self.assertEqual(fresh.returncode, 0, fresh.stderr)
        self.assertEqual(fresh.stdout.strip(), "[]")
        self.assertEqual(tree_snapshot(self.root), fresh_before)

        (self.root / "profile.yaml").write_text("first_name: Legacy\n", encoding="utf-8")
        (self.root / "tracker.csv").write_text("firm,title\n", encoding="utf-8")
        before = tree_snapshot(self.root)
        root_web = run_code("import web", self.root)
        self.assertEqual(root_web.returncode, 2)
        self.assertEqual(root_web.stdout, "")
        self.assertEqual(root_web.stderr, profile_layout.ROOT_MIGRATION_MESSAGE + "\n")
        self.assertEqual(tree_snapshot(self.root), before)

        person = self.root / "profiles" / "alice"
        person.mkdir(parents=True)
        (person / "profile.yaml").write_text("first_name: Alice\n", encoding="utf-8")
        migrated = run_code("import web; print(web.people()); print(web.ROOT_NAME)", self.root)
        self.assertEqual(migrated.returncode, 0, migrated.stderr)
        self.assertIn("['alice']", migrated.stdout)
        self.assertIn("_root", migrated.stdout)

    def test_migration_cli_copies_root_after_cutoff_and_keeps_source(self):
        (self.root / "profile.yaml").write_text("first_name: Legacy\n", encoding="utf-8")
        (self.root / "tracker.csv").write_bytes(b"firm,title\nExample,Analyst\n")
        source_before = {name: (self.root / name).read_bytes() for name in ("profile.yaml", "tracker.csv")}
        result = run_script("migrate.py", self.root, True, "--name", "imported")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("profiles/imported", result.stdout)
        self.assertEqual((self.root / "profiles/imported/profile.yaml").read_bytes(), source_before["profile.yaml"])
        self.assertEqual((self.root / "profiles/imported/tracker.csv").read_bytes(), source_before["tracker.csv"])
        for name, contents in source_before.items():
            self.assertEqual((self.root / name).read_bytes(), contents)


if __name__ == "__main__":
    unittest.main()
