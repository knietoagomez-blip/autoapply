"""R21: firm notes (contacts, notes, interview dates) in a side file that runs and reports never touch."""
import csv
import sqlite3
import stat
import tempfile
import unittest
import zipfile
from pathlib import Path

import firm_notes as fn
import programs
from test_approval import Base, row


class NotesFileTests(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = Path(t.name)

    def test_save_cleans_sorts_and_is_private(self):
        out = fn.save(self.d, "Example Capital, LLC", {
            "contacts": [{"name": "Test Contact", "role": "Analyst", "how": "Info session"}, {"name": " ", "role": ""}],
            "notes": "  Follow up in March.  ",
            "interviews": [{"date": "2027-02-10", "note": "Superday"}, {"date": "2027-01-05", "note": "First round"},
                           {"date": "", "note": ""}]})
        self.assertEqual(out["contacts"], [{"name": "Test Contact", "role": "Analyst", "how": "Info session"}])
        self.assertEqual([d["date"] for d in out["interviews"]], ["2027-01-05", "2027-02-10"])
        self.assertEqual(out["notes"], "Follow up in March.")
        f = self.d / fn.NAME
        self.assertEqual(stat.S_IMODE(f.stat().st_mode), 0o600)
        self.assertIn("example capital", fn.load(self.d))  # firm_limits normalization: LLC and comma dropped

    def test_same_firm_by_another_spelling_and_clearing(self):
        fn.save(self.d, "Example Capital", {"notes": "one"})
        fn.save(self.d, "EXAMPLE CAPITAL Inc.", {"notes": "two"})
        self.assertEqual(list(fn.load(self.d)), ["example capital"])
        self.assertEqual(fn.load(self.d)["example capital"]["notes"], "two")
        fn.save(self.d, "Example Capital", {})
        self.assertEqual(fn.load(self.d), {})

    def test_bad_input_refused(self):
        for args, word in (({"interviews": [{"date": "next week"}]}, "valid date"),
                           ({"interviews": [{"date": "2027-99-99"}]}, "valid date"),
                           ({"contacts": [{"name": "x" * 300}]}, "too long"),
                           ({"contacts": "Test"}, "contacts"),
                           ({"notes": 5}, "text")):
            with self.subTest(args=args), self.assertRaises(ValueError) as e:
                fn.save(self.d, "Example Capital", args)
            self.assertIn(word, str(e.exception))
        with self.assertRaises(ValueError):
            fn.save(self.d, "  ", {"notes": "x"})

    def test_corrupt_notes_are_not_replaced_by_a_save(self):
        path = self.d / fn.NAME
        original = b'{"firms": '
        path.write_bytes(original)
        with self.assertRaisesRegex(ValueError, "not valid JSON"):
            fn.save(self.d, "Example Capital", {"notes": "new note"})
        self.assertEqual(path.read_bytes(), original)

    def test_unreadable_notes_are_not_replaced_by_a_save(self):
        path = self.d / fn.NAME
        original = b"not utf-8: \xff"
        path.write_bytes(original)
        with self.assertRaisesRegex(ValueError, "can't be read"):
            fn.save(self.d, "Example Capital", {"notes": "new note"})
        self.assertEqual(path.read_bytes(), original)


class FirmsRouteTests(Base):
    def setUp(self):
        self.b = self.box([row("Example Capital", "submitted"), row("Example Capital LLC | Credit", "new"),
                           row("Other Bank", "new")])
        self.w = self.web(self.b)

    def test_groups_rows_and_keeps_notes_through_a_tracker_rewrite(self):
        status, out = self.w.call("/api/firms/annotate", {"firm": "Example Capital", "notes": "kept-note-r21",
                                                         "contacts": [{"name": "Test Contact", "role": "VP", "how": "Event"}]})
        self.assertEqual(status, 200, out)
        with self.b.tracker.open(encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
        with self.b.tracker.open("w", newline="", encoding="utf-8") as fh:  # a run rewrites the whole tracker
            w = csv.DictWriter(fh, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)
        status, out = self.w.call("/api/firms")
        self.assertEqual(status, 200)
        firms = {f["key"]: f for f in out["firms"]}
        self.assertEqual(sorted(firms), ["example capital", "other bank"])
        ex = firms["example capital"]
        self.assertEqual(len(ex["apps"]), 2)
        self.assertEqual(ex["sent"], 1)
        self.assertEqual(ex["programs"], [])  # no programs.db: still works
        self.assertEqual(ex["notes"], "kept-note-r21")
        self.assertEqual(ex["contacts"][0]["name"], "Test Contact")

    def test_saving_is_allowed_during_a_run(self):
        from types import SimpleNamespace
        self.w.m.RUNS["tester"] = SimpleNamespace(done=False, state=lambda: {"done": False})
        try:
            status, out = self.w.call("/api/firms/annotate", {"firm": "Other Bank", "notes": "during run"})
        finally:
            self.w.m.RUNS.pop("tester", None)
        self.assertEqual(status, 200, out)

    def test_read_only_scholarships_database_is_not_changed(self):
        db = self.b.root / "data" / "programs.db"
        db.parent.mkdir()
        with sqlite3.connect(db) as con:
            con.execute("CREATE TABLE scholarships (id INTEGER PRIMARY KEY, profile TEXT)")
        status, out = self.w.call("/api/firms")
        self.assertEqual(status, 200, out)
        with sqlite3.connect(db) as con:
            tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertEqual(tables, {"scholarships"})

    def test_programs_are_grouped_by_organization(self):
        fixture = Path(__file__).parent / "tests/fixtures/programs/sample_programs.csv"
        programs.import_file(programs.db_path(self.b.root), "tester", "program", fixture)
        status, out = self.w.call("/api/firms")
        self.assertEqual(status, 200, out)
        firms = {f["key"]: f for f in out["firms"]}
        self.assertIn("example org a", firms)
        self.assertEqual(firms["example org a"]["programs"][0]["name"], "Example Fellowship A")

    def test_unreadable_programs_database_is_reported(self):
        db = self.b.root / "data" / "programs.db"
        db.parent.mkdir()
        db.write_bytes(b"not a sqlite database")
        status, out = self.w.call("/api/firms")
        self.assertEqual(status, 400)
        self.assertIn("Programs data can't be read", out["error"])

    def test_support_report_never_includes_firm_notes(self):
        self.w.call("/api/firms/annotate", {"firm": "Other Bank", "notes": "zz-firm-note-secret-r21",
                                             "contacts": [{"name": "Zz Contact Person", "role": "", "how": ""}]})
        self.assertTrue((self.b.person / fn.NAME).exists())
        status, j = self.w.call("/api/report", {})
        self.assertEqual(status, 200, j)
        z = zipfile.ZipFile(j["path"])
        self.assertFalse(any("firm_notes" in n for n in z.namelist()))
        blob = "\n".join(z.read(n).decode("utf-8", "replace") for n in z.namelist())
        self.assertNotIn("zz-firm-note-secret-r21", blob)
        self.assertNotIn("Zz Contact Person", blob)


if __name__ == "__main__":
    unittest.main()
