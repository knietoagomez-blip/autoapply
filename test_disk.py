"""R13: disk use report (GET /api/disk). The Settings fieldset was removed on Dec 2."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock


import disk


class SizeAndReport(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(__import__("shutil").rmtree, self.tmp, True)

    def test_size_of_tree_and_symlink(self):
        root = self.tmp / "t"
        (root / "a" / "b").mkdir(parents=True)
        (root / "one").write_bytes(b"x" * 100)
        (root / "a" / "two").write_bytes(b"x" * 200)
        (root / "a" / "b" / "three").write_bytes(b"x" * 300)
        big = self.tmp / "outside"
        big.mkdir()
        (big / "huge").write_bytes(b"x" * 100000)
        os.symlink(big, root / "link")
        self.assertGreaterEqual(disk.size_of(root), 600)
        self.assertLess(disk.size_of(root), 5000, "symlinked folder not followed")
        self.assertEqual(disk.size_of(self.tmp / "missing"), 0)

    def test_report_in_dev_and_release_mode(self):
        data = self.tmp / "home-name-data"
        (data / "profiles" / "secretperson").mkdir(parents=True)
        (data / "profiles" / "secretperson" / "tracker.csv").write_text("x" * 50)
        web = SimpleNamespace(DATA_ROOT=data)
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("HANDSOFF_SUPPORT_DIR", None)
            dev = disk.report(web)
        self.assertEqual([i["id"] for i in dev["items"]], ["data"])
        self.assertEqual(dev["total"], dev["items"][0]["bytes"])
        support = self.tmp / "support"
        (support / "versions" / "v").mkdir(parents=True)
        (support / "versions" / "v" / "f").write_bytes(b"x" * 1000)
        (support / "browsers").mkdir()
        with mock.patch.dict(os.environ, {"HANDSOFF_SUPPORT_DIR": str(support)}):
            rel = disk.report(web)
        ids = [i["id"] for i in rel["items"]]
        self.assertEqual(ids, ["data", "versions", "envs", "browsers", "logs"])
        self.assertEqual(rel["total"], sum(i["bytes"] for i in rel["items"]))
        self.assertGreaterEqual(rel["items"][1]["bytes"], 1000)
        text = json.dumps(rel)
        for bad in (str(self.tmp), "secretperson", "home-name-data", str(Path.home())):
            self.assertNotIn(bad, text)
        self.assertEqual(disk.handle_get(web, "x", {}), disk.report(web))

    def test_dev_checkout_counts_only_person_data(self):
        root = self.tmp / "repo"
        (root / "profiles" / "p").mkdir(parents=True)
        (root / "profiles" / "p" / "f").write_bytes(b"x" * 500)
        (root / "venv").mkdir()
        (root / "venv" / "big").write_bytes(b"x" * 50000)
        web = SimpleNamespace(DATA_ROOT=root, ROOT=root)
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("HANDSOFF_SUPPORT_DIR", None)
            got = disk.report(web)["items"][0]["bytes"]
        self.assertGreaterEqual(got, 500)
        self.assertLess(got, 50000, "venv is code, not data")


if __name__ == "__main__":
    unittest.main()
