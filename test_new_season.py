"""R9: dry-run and safe recruiting season rollover."""
import csv
import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import new_season


BASE_FIRMS = '''# shared comment survives
search:
  year: "2027"                      # year comment survives
  search_queries:
    - "2027 summer analyst"
    - "2027 private credit"
  queries: ["summer analyst", "2027 intern"]
  eligibility:
    internship_years: [2027] # eligibility comment survives
firms:
  # firm comment survives
  - name: Example Firm
'''


class SeasonTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.person = Path(self.temp.name) / "profiles" / "tester"
        self.person.mkdir(parents=True)
        (self.person / "profile.yaml").write_text("first_name: Test Person\n", encoding="utf-8")
        self.firms = self.person / "firms.yaml"
        self.firms.write_text(BASE_FIRMS, encoding="utf-8")
        self.tracker = self.person / "tracker.csv"
        self.header = ["firm", "desk", "title", "location", "posted", "url", "status", "notes", "found", "closes"]
        with self.tracker.open("w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(self.header)
            writer.writerow(["Example Firm", "IB", "Summer Analyst", "NY", "", "https://example.test/1", "new", "", "", "2027-11-30"])
        self.history = self.person / "status_history.json"
        self.history.write_text('{"version":1}\n', encoding="utf-8")

    def test_dry_run_changes_nothing(self):
        original_tracker = self.tracker.read_bytes()
        original_firms = self.firms.read_bytes()
        plan = new_season.preview(self.person, self.firms, 2028)
        self.assertEqual((plan["old_year"], plan["year"], plan["rows"]), (2027, 2028, 1))
        self.assertEqual(self.tracker.read_bytes(), original_tracker)
        self.assertEqual(self.firms.read_bytes(), original_firms)
        self.assertFalse((self.person / "tracker.season-2027.csv").exists())

    def test_cli_is_dry_run_by_default(self):
        before_tracker, before_firms = self.tracker.read_bytes(), self.firms.read_bytes()
        output = io.StringIO()
        with mock.patch.object(new_season, "PROFILES", self.person.parent), \
             mock.patch.object(new_season, "ROOT", Path(self.temp.name)), \
             mock.patch.object(new_season, "DATA_ROOT", Path(self.temp.name)), \
             contextlib.redirect_stdout(output):
            self.assertEqual(new_season.main(["--profile", "tester", "--year", "2028"]), 0)
        self.assertIn("Dry run", output.getvalue())
        self.assertEqual(self.tracker.read_bytes(), before_tracker)
        self.assertEqual(self.firms.read_bytes(), before_firms)

    def test_recruiting_year_must_move_forward(self):
        with self.assertRaisesRegex(ValueError, "after the current recruiting year"):
            new_season.preview(self.person, self.firms, 2027)

    def test_shared_preview_does_not_copy_or_create_data_files(self):
        root = Path(self.temp.name) / "app"
        data = Path(self.temp.name) / "data"
        root.mkdir()
        data.mkdir()
        source = root / "firms.yaml"
        source.write_text(BASE_FIRMS, encoding="utf-8")
        found = new_season._shared_firms_path(root, data, create=False)
        self.assertEqual(found, source)
        self.assertFalse((data / "firms.yaml").exists())

    def test_adds_eligibility_section_when_missing(self):
        text = 'search:\n  year: 2027\n  search_queries: ["2027 summer analyst"]\n'
        updated, old = new_season.update_firms_text(text, 2028)
        self.assertEqual(old, 2027)
        self.assertIn("internship_years: [2028]", updated)
        self.assertEqual(new_season.yaml.safe_load(updated)["search"]["eligibility"]["internship_years"], [2028])

    def test_apply_archives_tracker_and_history_and_keeps_header(self):
        original = self.tracker.read_bytes()
        result = new_season.apply_season(self.person, self.firms, 2028)
        archive = self.person / "tracker.season-2027.csv"
        self.assertEqual(archive.read_bytes(), original)
        self.assertEqual((self.person / "firms.yaml.season-2027.bak").read_text(encoding="utf-8"), BASE_FIRMS)
        with self.tracker.open(newline="", encoding="utf-8") as f:
            self.assertEqual(next(csv.reader(f)), self.header)
            self.assertEqual(list(csv.reader(f)), [])
        self.assertEqual((self.person / "status_history.season-2027.json").read_bytes(), b'{"version":1}\n')
        self.assertTrue(self.history.exists())
        self.assertEqual(result["year"], 2028)
        data = self.firms.read_text(encoding="utf-8")
        self.assertIn('# shared comment survives', data)
        self.assertIn('year: "2028"                      # year comment survives', data)
        self.assertIn('"2028 summer analyst"', data)
        self.assertIn('"2028 private credit"', data)
        self.assertIn('queries: ["summer analyst", "2027 intern"]', data)
        self.assertIn('internship_years: [2027, 2028] # eligibility comment survives', data)
        self.assertIn('# firm comment survives', data)

    def test_shared_settings_need_explicit_confirmation(self):
        before = self.firms.read_bytes()
        with self.assertRaisesRegex(ValueError, "shared firms.yaml"):
            new_season.apply_season(self.person, self.firms, 2028, shared=True)
        self.assertEqual(self.firms.read_bytes(), before)
        self.assertTrue(self.tracker.exists())
        new_season.apply_season(self.person, self.firms, 2028, shared=True, confirm_shared=True)

    def test_run_lock_refuses_changes(self):
        (self.person / ".run.lock").write_text("99999999\n", encoding="utf-8")
        with mock.patch("new_season.os.kill"):
            with self.assertRaisesRegex(ValueError, "A run is going"):
                new_season.apply_season(self.person, self.firms, 2028)
        self.assertTrue(self.tracker.exists())
        self.assertFalse((self.person / "tracker.season-2027.csv").exists())

    def test_existing_archive_refuses_to_overwrite(self):
        (self.person / "tracker.season-2027.csv").write_text("previous archive\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "already exists"):
            new_season.preview(self.person, self.firms, 2028)
        self.assertTrue(self.tracker.exists())

    def test_invalid_firms_yaml_is_refused(self):
        self.firms.write_text("search: [\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "not valid YAML"):
            new_season.preview(self.person, self.firms, 2028)

    def test_existing_settings_backup_refuses_to_overwrite(self):
        backup = self.person / "firms.yaml.season-2027.bak"
        backup.write_text("older backup\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "backup already exists"):
            new_season.preview(self.person, self.firms, 2028)
        self.assertEqual(backup.read_text(encoding="utf-8"), "older backup\n")

    def test_failed_settings_write_restores_tracker_and_yaml(self):
        original_tracker, original_firms = self.tracker.read_bytes(), self.firms.read_bytes()
        real_write = new_season._atomic_write

        def fail_new_yaml(path, data):
            if Path(path) == self.firms and data != original_firms:
                raise OSError("simulated settings write failure")
            return real_write(path, data)

        with mock.patch("new_season._atomic_write", side_effect=fail_new_yaml):
            with self.assertRaisesRegex(OSError, "simulated"):
                new_season.apply_season(self.person, self.firms, 2028)
        self.assertEqual(self.tracker.read_bytes(), original_tracker)
        self.assertEqual(self.firms.read_bytes(), original_firms)


if __name__ == "__main__":
    unittest.main()
