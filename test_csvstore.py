import csv
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import csvstore

OLD = ["firm", "desk", "title", "location", "posted", "url", "status", "notes", "found"]


def old_bytes(rows):
    """Exactly what the writer at db168a8 produced."""
    buf = io.StringIO(newline="")
    w = csv.DictWriter(buf, fieldnames=OLD)
    w.writeheader()
    w.writerows(rows)
    return buf.getvalue().encode()


ROWS = [{**{c: "" for c in OLD}, "firm": 'Société, "Générale"', "url": "https://x/1", "status": "new",
         "notes": "two\nlines"},
        {**{c: "" for c in OLD}, "url": "https://x/2", "status": "stuck"}]


class CsvStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.f = Path(self.tmp.name) / "tracker.csv"

    def tearDown(self):
        self.tmp.cleanup()

    def header(self):
        return self.f.read_text(encoding="utf-8").splitlines()[0].split(",")

    def test_old_nine_column_tracker_round_trips_byte_for_byte(self):
        self.f.write_bytes(old_bytes(ROWS))
        rows = csvstore.load_rows(self.f)
        self.assertEqual(rows, ROWS)
        csvstore.save_rows(rows, self.f)
        self.assertEqual(self.f.read_bytes(), old_bytes(ROWS))

    def test_new_file_matches_old_writer(self):
        csvstore.save_rows([dict(r) for r in ROWS], self.f)
        self.assertEqual(self.f.read_bytes(), old_bytes(ROWS))

    def test_unknown_columns_and_order_survive_edits_and_new_rows(self):
        order = ["url", "my_crm_id", "status", "firm", "recruiter", "title", "desk",
                 "location", "posted", "notes", "found"]
        self.f.write_text(",".join(order) + "\nhttps://x/1,CRM-7,new,A,Pat,T,,,,,\n", encoding="utf-8")
        rows = csvstore.load_rows(self.f)
        rows[0]["status"] = "reviewed"
        rows.append({"url": "https://x/2", "status": "new"})
        csvstore.save_rows(rows, self.f)
        self.assertEqual(self.header(), order)
        got = csvstore.load_rows(self.f)
        self.assertEqual((got[0]["my_crm_id"], got[0]["recruiter"], got[0]["status"]), ("CRM-7", "Pat", "reviewed"))
        self.assertEqual((got[1]["my_crm_id"], got[1]["firm"]), ("", ""))

    def test_new_field_is_added_at_the_end(self):
        self.f.write_bytes(old_bytes(ROWS))
        rows = csvstore.load_rows(self.f)
        rows[1]["approved_at"] = "2026-11-26T10:00:00"
        csvstore.save_rows(rows, self.f)
        self.assertEqual(self.header(), OLD + ["approved_at"])
        self.assertEqual([r["approved_at"] for r in csvstore.load_rows(self.f)], ["", "2026-11-26T10:00:00"])

    def test_older_file_with_fewer_columns_and_excel_bom(self):
        self.f.write_text("﻿firm,title,url,status\nA,T,https://x/1,new\n", encoding="utf-8")
        row = csvstore.load_rows(self.f)[0]
        self.assertEqual((row["firm"], row["notes"], row["found"]), ("A", "", ""))
        csvstore.save_rows([row], self.f)
        self.assertEqual(self.header()[:4], ["firm", "title", "url", "status"])
        self.assertEqual(set(self.header()), set(OLD))

    def test_saving_no_rows_keeps_the_header(self):
        self.f.write_text(",".join(OLD + ["extra"]) + "\n", encoding="utf-8")
        csvstore.save_rows([], self.f)
        self.assertEqual(self.header(), OLD + ["extra"])

    def test_malformed_file_is_refused_not_truncated(self):
        for text in (",".join(OLD) + "\n" + ",".join("abcdefghij") + "\n", "url,url\n1,2\n"):
            self.f.write_text(text, encoding="utf-8")
            with self.assertRaises(ValueError):
                csvstore.load_rows(self.f)

    def assert_untouched(self, before):
        self.assertEqual(self.f.read_bytes(), before)
        self.assertEqual(os.listdir(self.tmp.name), ["tracker.csv"])  # no temp file left behind

    def test_failure_halfway_through_writing_leaves_file_intact(self):
        self.f.write_bytes(old_bytes(ROWS))
        before = self.f.read_bytes()

        class Boom:
            def __str__(self):
                raise OSError("disk full")

        many = [dict(ROWS[0], url=f"https://x/{i}") for i in range(5000)]  # enough to reach the disk first
        many[4000]["notes"] = Boom()
        with self.assertRaises(OSError):
            csvstore.save_rows(many, self.f)
        self.assert_untouched(before)

    def test_failure_at_sync_swap_or_interrupt_leaves_file_intact(self):
        self.f.write_bytes(old_bytes(ROWS))
        before = self.f.read_bytes()
        for target, error in (("os.fsync", OSError), ("os.replace", OSError), ("os.replace", KeyboardInterrupt)):
            with self.subTest(target=target, error=error), patch(f"csvstore.{target}", side_effect=error):
                with self.assertRaises(error):
                    csvstore.save_rows([dict(ROWS[0])], self.f)
            self.assert_untouched(before)

    def test_process_killed_mid_save_leaves_file_intact(self):
        import subprocess
        import sys
        self.f.write_bytes(old_bytes(ROWS))
        before = self.f.read_bytes()
        code = ("import os,sys,csvstore\n"
                "csvstore.os.replace=lambda a,b: os._exit(9)\n"
                "csvstore.save_rows([{'url':'z'}]*5000, sys.argv[1])")
        r = subprocess.run([sys.executable, "-c", code, str(self.f)], cwd=Path(__file__).parent)
        self.assertEqual(r.returncode, 9)
        self.assertEqual(self.f.read_bytes(), before)

    # (b) damaged files
    BAD = {
        "extra cells": (",".join(OLD) + "\n" + ",".join("abcdefghi") + "\n" + ",".join("abcdefghijk") + "\n", 3,
                        "11 cells"),
        "extra cells after a two-line note and a blank line":
            (",".join(OLD) + '\na,b,c,d,e,f,g,"one\ntwo",i\n\n' + ",".join("abcdefghij") + "\n", 5, "10 cells"),
        "duplicate column": ("url,status,url\n1,new,2\n", 1, "both named 'url'"),
        "not utf-8": (",".join(OLD).encode() + b"\nSoci\xe9t\xe9,,,,,,,,\n", 2, "UTF-8"),
    }

    def test_damaged_file_error_names_the_line_and_it_is_never_saved_over(self):
        for name, (text, line, words) in self.BAD.items():
            data = text if isinstance(text, bytes) else text.encode()
            self.f.write_bytes(data)
            for action in (lambda: csvstore.load_rows(self.f), lambda: csvstore.save_rows([dict(ROWS[0])], self.f)):
                with self.subTest(name=name):
                    with self.assertRaises(csvstore.TrackerError) as e:
                        action()
                    self.assertIn(f"tracker.csv line {line}:", str(e.exception))
                    self.assertIn(words, str(e.exception))
                    self.assert_untouched(data)

    # (c) leftovers from killed saves
    def killed_save(self):
        import subprocess
        import sys
        code = ("import os,sys,csvstore\n"
                "csvstore.os.replace=lambda a,b: os._exit(9)\n"
                "csvstore.save_rows([{'url':'z'}], sys.argv[1])")
        subprocess.run([sys.executable, "-c", code, str(self.f)], cwd=Path(__file__).parent)

    def names(self):
        return sorted(os.listdir(self.tmp.name))

    def test_next_successful_save_removes_leftovers_from_killed_saves(self):
        self.f.write_bytes(old_bytes(ROWS))
        self.killed_save()
        self.killed_save()
        (self.f.parent / "tracker.csv.tmp").write_text("left by the old web app")
        self.assertEqual(len(self.names()), 4)
        csvstore.save_rows(csvstore.load_rows(self.f), self.f)
        self.assertEqual(self.names(), ["tracker.csv"])

    def test_failed_save_removes_nothing_else(self):
        self.f.write_bytes(old_bytes(ROWS))
        self.killed_save()
        before = self.names()
        with patch("csvstore.os.replace", side_effect=OSError), self.assertRaises(OSError):
            csvstore.save_rows(csvstore.load_rows(self.f), self.f)
        self.assertEqual(self.names(), before)

    def test_cleanup_keeps_other_files_and_saves_still_in_progress(self):
        import subprocess
        import sys
        other = subprocess.Popen([sys.executable, "-c", "input()"], stdin=subprocess.PIPE)
        self.addCleanup(lambda: other.communicate(b"\n"))
        keep = [f"tracker.csv.{other.pid}-abc12345.tmp",  # another process that is still running
                "tracker.backup-2026-11-26.csv", "tracker.csv.bak", "tracker.csv.notes.tmp",
                "other.csv.999999-abc.tmp"]
        for name in keep:
            (self.f.parent / name).write_text("keep")
        mine = self.f.parent / f"tracker.csv.{os.getpid()}-inflight.tmp"  # another thread, mid-save
        mine.write_text("keep")
        with patch.object(csvstore, "_WRITING", {mine.resolve()}):
            csvstore.save_rows([dict(ROWS[0])], self.f)
        self.assertEqual(self.names(), sorted(keep + [mine.name, "tracker.csv"]))

    def test_file_permissions_are_kept(self):
        self.f.write_bytes(old_bytes(ROWS))
        os.chmod(self.f, 0o600)
        csvstore.save_rows(csvstore.load_rows(self.f), self.f)
        self.assertEqual(self.f.stat().st_mode & 0o777, 0o600)


if __name__ == "__main__":
    unittest.main()
