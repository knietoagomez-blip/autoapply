"""Shared firms.yaml stays in DATA_ROOT for release installs."""
import tempfile
import unittest
import importlib
import os
from pathlib import Path
from unittest import mock

import paths


class SharedFirmsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.root = self.base / "versions" / "old"
        self.data = self.base / "data"
        self.root.mkdir(parents=True)
        self.data.mkdir()
        (self.root / "firms.yaml").write_text("search:\n  marker: old\n", encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_source_checkout_uses_root_without_copying(self):
        result = paths.shared_firms(self.root, self.root)
        self.assertEqual(result, self.root / "firms.yaml")
        self.assertFalse((self.data / "firms.yaml").exists())

    def test_release_first_use_copies_shared_settings_into_data_root(self):
        result = paths.shared_firms(self.root, self.data)
        self.assertEqual(result, self.data / "firms.yaml")
        self.assertEqual(result.read_text(encoding="utf-8"), "search:\n  marker: old\n")

    def test_handsoff_data_dir_selects_release_settings_directory(self):
        with tempfile.TemporaryDirectory() as data_dir:
            try:
                with mock.patch.dict(os.environ, {"HANDSOFF_DATA_DIR": data_dir}):
                    importlib.reload(paths)
                    person = paths.Person("someone")
                    self.assertEqual(paths.DATA_ROOT, Path(data_dir).resolve())
                    self.assertEqual(person.firms, Path(data_dir).resolve() / "firms.yaml")
                    self.assertTrue(person.firms.is_file())
            finally:
                # Restore module constants after restoring the environment.
                importlib.reload(paths)

    def test_existing_data_copy_is_never_overwritten_after_bundle_update(self):
        result = paths.shared_firms(self.root, self.data)
        result.write_text("search:\n  marker: user edit\n", encoding="utf-8")

        new_root = self.base / "versions" / "new"
        new_root.mkdir(parents=True)
        (new_root / "firms.yaml").write_text("search:\n  marker: new defaults\n", encoding="utf-8")
        self.assertEqual(paths.shared_firms(new_root, self.data), result)
        self.assertEqual(result.read_text(encoding="utf-8"), "search:\n  marker: user edit\n")

    def test_person_override_and_shared_search_grouping_are_preserved(self):
        person_dir = self.data / "profiles" / "alex"
        person_dir.mkdir(parents=True)
        own = person_dir / "firms.yaml"
        own.write_text("search:\n  marker: person\n", encoding="utf-8")
        shared_person = self.data / "profiles" / "sam"
        shared_person.mkdir(parents=True)
        (self.data / "profiles" / "taylor").mkdir()

        with (mock.patch.object(paths, "ROOT", self.root),
              mock.patch.object(paths, "DATA_ROOT", self.data),
              mock.patch.object(paths, "PROFILES", self.data / "profiles")):
            alex = paths.Person("alex")
            sam = paths.Person("sam")
            taylor = paths.Person("taylor")

        self.assertEqual(alex.firms, own)
        self.assertEqual(sam.firms, self.data / "firms.yaml")
        self.assertEqual(sam.firms, taylor.firms)
        groups = {}
        for person in (alex, sam, taylor):
            groups.setdefault(person.firms, []).append(person)
        self.assertEqual({path: [p.name for p in people] for path, people in groups.items()},
                         {own: ["alex"], self.data / "firms.yaml": ["sam", "taylor"]})


if __name__ == "__main__":
    unittest.main()
