"""R8: blank profile keys the next jobs' forms usually ask for. Names only, read only, fast."""
import csv
import json
import tempfile
import time
import unittest
from pathlib import Path

import profile_gaps as pg

COLS = ["firm", "desk", "title", "location", "posted", "url", "status", "notes", "found"]


def tracker(path, rows):
    with Path(path).open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=COLS, restval="")
        w.writeheader()
        w.writerows(rows)


def job(n, status="new", host="job-boards.greenhouse.io/example"):
    return {"firm": f"Firm {n}", "title": "Summer 2027 Analyst Intern", "url": f"https://{host}/jobs/{n}", "status": status}


class Base(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = Path(t.name)
        self.tr = self.d / "tracker.csv"

    def filled(self, url, fields, name="filled_fields.json"):
        p = self.d / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"url": url, "fields": fields}), encoding="utf-8")


class GapTests(Base):
    PROFILE = {"first_name": "Test", "last_name": "Person", "email": "test@example.com", "phone": "",
               "gpa": None, "school": "Example University"}

    def test_keys_for_labels(self):
        self.assertEqual(pg.keys_for("Phone number"), ("phone",))
        self.assertEqual(pg.keys_for("GPA (4.0 scale)"), ("gpa",))
        self.assertEqual(pg.keys_for("Full legal name"), ("first_name", "last_name"))
        self.assertEqual(pg.keys_for("Earliest start date"), ("available_from",))
        self.assertEqual(pg.keys_for("Expected graduation date"), ("grad_year",))
        self.assertEqual(pg.keys_for("Will your university sponsor a visa for a long time to come in this program?"), ())
        self.assertEqual(pg.keys_for(""), ())

    def test_same_patterns_as_generic(self):
        src = (Path(__file__).resolve().parent / "generic.py").read_text(encoding="utf-8")
        block = src[src.index("TEXT_FIELDS = ["):src.index("]\n", src.index("TEXT_FIELDS = ["))]
        theirs = [(p, k) for p, k in __import__("re").findall(r'\(r"(.*?)", "(\w+)"\)', block)]
        self.assertEqual(theirs, pg.TEXT_FIELDS)

    def test_blank_keys_from_matching_forms_only_names(self):
        tracker(self.tr, [job(1), job(2), job(3, "submitted")])
        self.filled("https://job-boards.greenhouse.io/example/jobs/9", [
            {"label": "First name", "value": "Test", "kind": "text", "source": "profile:first_name"},
            {"label": "Phone", "value": "", "kind": "text", "source": "default"},
            {"label": "GPA", "value": "", "kind": "text", "source": "default"},
            {"label": "Resume", "value": "r.pdf", "kind": "file", "source": "upload:resume"}])
        (self.d / "debug_fields.json").write_text(json.dumps({"url": "https://example.wd1.myworkdayjobs.com/x",
            "fields": [{"label": "Middle name", "value": ""}], "file_inputs": []}), encoding="utf-8")
        out = pg.gaps(self.d, self.PROFILE, self.tr)
        self.assertEqual(out["jobs"], 2)
        self.assertEqual(out["keys"], ["gpa", "phone", "resume_path"])  # Workday form not used: next jobs are Greenhouse
        self.assertNotIn("test@example.com", json.dumps(out))

    def test_queue_sheets_and_upload_boxes_count(self):
        tracker(self.tr, [job(1)])
        self.filled("https://job-boards.greenhouse.io/example/jobs/9", [{"label": "Phone", "value": ""}], "filled_fields/1.json")
        self.filled("https://job-boards.greenhouse.io/example/jobs/8", [{"label": "Phone", "value": ""}], "filled_fields/2.json")
        (self.d / "filled_fields" / "index.json").write_text("[]")
        (self.d / "debug_fields.json").write_text(json.dumps({"url": "https://job-boards.greenhouse.io/example/jobs/7",
            "fields": [], "file_inputs": [{"ctx": "Upload your transcript (PDF)"}]}), encoding="utf-8")
        out = pg.gaps(self.d, self.PROFILE, self.tr)
        self.assertEqual(out["keys"], ["phone", "transcript_path"])
        self.assertEqual(out["forms"], 3)

    def test_no_history_or_no_new_rows_means_nothing(self):
        tracker(self.tr, [job(1)])
        self.assertEqual(pg.gaps(self.d, self.PROFILE, self.tr)["keys"], [])
        self.filled("https://job-boards.greenhouse.io/example/jobs/9", [{"label": "Phone", "value": ""}])
        tracker(self.tr, [job(1, "submitted")])
        self.assertEqual(pg.gaps(self.d, self.PROFILE, self.tr), {"keys": [], "jobs": 0, "forms": 0})
        self.assertEqual(pg.gaps(self.d, self.PROFILE, self.d / "missing.csv")["keys"], [])

    def test_other_systems_used_when_none_match(self):
        tracker(self.tr, [job(1, host="jobs.lever.co/example")])
        self.filled("https://job-boards.greenhouse.io/example/jobs/9", [{"label": "Phone", "value": ""}])
        self.assertEqual(pg.gaps(self.d, self.PROFILE, self.tr)["keys"], ["phone"])

    def test_bad_files_are_ignored(self):
        tracker(self.tr, [job(1)])
        (self.d / "filled_fields.json").write_text("{not json")
        (self.d / "debug_fields.json").write_text("[1, 2]")
        self.assertEqual(pg.gaps(self.d, self.PROFILE, self.tr)["keys"], [])

    def test_fast_on_500_rows(self):
        tracker(self.tr, [job(i, "new" if i % 3 else "submitted") for i in range(500)])
        self.filled("https://job-boards.greenhouse.io/example/jobs/9",
                    [{"label": f"Question {i}", "value": ""} for i in range(200)] + [{"label": "Phone", "value": ""}])
        start = time.perf_counter()
        out = pg.gaps(self.d, self.PROFILE, self.tr)
        self.assertLess(time.perf_counter() - start, 0.2)
        self.assertEqual(out["jobs"], 10)


if __name__ == "__main__":
    unittest.main()
