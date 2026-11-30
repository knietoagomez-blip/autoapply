"""R18: release notes from git, since(), read(), and the packaged zip."""
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

import release_notes as rn

ROOT = Path(__file__).resolve().parent


def git(repo, *args, env_extra=None):
    import os
    env = dict(os.environ, GIT_AUTHOR_NAME="Zed Secretname", GIT_AUTHOR_EMAIL="zed@example.invalid",
               GIT_COMMITTER_NAME="Zed Secretname", GIT_COMMITTER_EMAIL="zed@example.invalid")
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True, env=env).stdout


def make_repo(tmp):
    repo = Path(tmp)
    git(repo, "init", "-q", "-b", "main")
    (repo / "a").write_text("1")
    git(repo, "add", "a")
    git(repo, "commit", "-q", "-m", "Plain change")
    git(repo, "commit", "-q", "--allow-empty", "-m", "Squashed title (#7)", "-m", "Body text that must not appear")
    git(repo, "checkout", "-q", "-b", "feature")
    git(repo, "commit", "-q", "--allow-empty", "-m", "inner commit on branch")
    git(repo, "checkout", "-q", "main")
    git(repo, "merge", "--no-ff", "-q", "feature", "-m", "Merge pull request #9 from someone/feature",
        "-m", "Add the merge title\n\nSecond paragraph that must not appear")
    return repo


class FromGit(unittest.TestCase):
    def test_titles_prs_and_privacy(self):
        with tempfile.TemporaryDirectory() as tmp:
            entries = rn.from_git(make_repo(tmp))
        self.assertEqual([(e["pr"], e["title"]) for e in entries],
                         [(9, "Add the merge title"), (7, "Squashed title"), (None, "Plain change")])
        blob = json.dumps(entries)
        for bad in ("Secretname", "example.invalid", "must not appear", "inner commit"):
            self.assertNotIn(bad, blob)
        self.assertTrue(all(len(e["sha"]) == 12 for e in entries))

    def test_not_a_repo_is_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(rn.from_git(tmp), [])

    def test_long_title_cut(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            git(repo, "init", "-q", "-b", "main")
            git(repo, "commit", "-q", "--allow-empty", "-m", "x" * 300)
            self.assertEqual(len(rn.from_git(repo)[0]["title"]), 120)


class Since(unittest.TestCase):
    E = [{"sha": f"{i:012x}", "pr": i, "title": f"t{i}"} for i in range(15, 0, -1)]

    def test_newer_only(self):
        self.assertEqual([e["pr"] for e in rn.since(self.E, f"{12:012x}")], [15, 14, 13])
        self.assertEqual(rn.since(self.E, f"{15:012x}"), [])

    def test_unknown_is_newest_ten_and_none_is_empty(self):
        self.assertEqual(len(rn.since(self.E, "f" * 12)), 10)
        self.assertEqual(rn.since(self.E, None), [])
        self.assertEqual(rn.since(self.E, ""), [])


class ReadWrite(unittest.TestCase):
    def test_roundtrip_and_bad_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "n.json"
            self.assertEqual(rn.read(p), [])
            p.write_text("{not json")
            self.assertEqual(rn.read(p), [])
            p.write_text('{"a": 1}')
            self.assertEqual(rn.read(p), [])
            rn.write(p, [{"sha": "a" * 12, "pr": 1, "title": "Hi"}])
            self.assertEqual(rn.read(p), [{"sha": "a" * 12, "pr": 1, "title": "Hi"}])

    def test_release_mode_reads_packaged_file(self):
        import os
        from unittest import mock
        with tempfile.TemporaryDirectory() as tmp:
            rn.write(Path(tmp) / rn.FILE, [{"sha": "b" * 12, "pr": None, "title": "Packed"}])
            with mock.patch.dict(os.environ, {"HANDSOFF_RELEASE_MODE": "1", "HANDSOFF_VERSION": "c" * 40}):
                self.assertEqual(rn.current(tmp)[0]["title"], "Packed")
                self.assertEqual(rn.version(tmp), "c" * 12)


class Packaged(unittest.TestCase):
    def test_zip_has_parsable_notes(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "s.zip"
            subprocess.run([sys.executable, str(ROOT / "mac" / "release" / "package_source.py"), str(out)],
                           check=True, capture_output=True)
            z = zipfile.ZipFile(out)
            self.assertIn("handsoff/release-notes.json", z.namelist())
            self.assertIn("handsoff/release_notes.py", z.namelist())
            self.assertIsInstance(json.loads(z.read("handsoff/release-notes.json")), list)


if __name__ == "__main__":
    unittest.main()
