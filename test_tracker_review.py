"""tracker_review.py on a made-up tracker in a throwaway copy. Made-up firms and titles only."""
import csv
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import csvstore

REPO = Path(__file__).resolve().parent
COLS = csvstore.COLS


def row(firm, title, url, status="new", location="New York, NY", **extra):
    r = {c: "" for c in COLS}
    r.update(firm=firm, title=title, url=url, status=status, location=location, **extra)
    return r


ROWS = [
    row("Northwind Capital", "2027 Summer Analyst - Credit", "https://nw.wd1.myworkdayjobs.com/Campus/job/NY/Summer-Analyst_R10001"),
    row("Northwind Capital", "2027 Summer Analyst - Credit", "https://nw.wd1.myworkdayjobs.com/Campus/job/LA/Summer-Analyst_R10002",
        location="Los Angeles, CA"),
    row("Contoso Bank", "Summer Analyst, Fund Finance", "https://www.linkedin.com/jobs/view/4400000001", status="reviewed"),
    row("Contoso Bank", "Summer Analyst, Fund Finance", "https://linkedin.com/jobs/view/4400000001?trk=abc"),
    row("Fabrikam Partners", "Investment Banking Summer Analyst", "https://boards.greenhouse.io/fabrikam/jobs/123456"),
    row("Tailspin Insurance", "Underwriting Intern", "https://x.example/tailspin/1", status="stuck"),
    row("Adatum Advisors", "Valuation Summer Analyst", "https://x.example/adatum/1"),
]
CONFIRMED = [
    {"firm": "Fabrikam Partners LLC", "title": "Investment Banking Summer Analyst", "date": "2026-10-24",
     "outcome": "submitted"},
    {"firm": "Northwind Capital", "title": "2027 Summer Analyst - Credit", "date": "2026-10-20",
     "outcome": "rejected"},  # two locations, no location given: only possible
    {"firm": "Adatum Advisors", "title": "Valuation Summer Analyst Program", "date": "2026-11-01",
     "outcome": "interview"},  # close title only: possible
    {"firm": "Wingtip Group", "title": "Summer Analyst", "date": "2026-09-30", "outcome": "submitted"},
]


class TrackerReviewTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        for f in REPO.glob("*.py"):
            shutil.copy(f, root / f.name)
        shutil.copy(REPO / "firms.yaml", root / "firms.yaml")
        self.person = root / "profiles" / "tester"
        self.person.mkdir(parents=True)
        self.root = root
        self.write_profile("first_name: Test\n")
        with (self.person / "tracker.csv").open("w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=COLS)
            w.writeheader()
            w.writerows(ROWS)
        with (root / "confirmed.csv").open("w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=["firm", "title", "date", "outcome"])
            w.writeheader()
            w.writerows(CONFIRMED)

    def write_profile(self, text):
        (self.person / "profile.yaml").write_text(text)

    def run_it(self, *args):
        return subprocess.run([sys.executable, "-B", "tracker_review.py", "--profile", "tester",
                               "--confirmed", "confirmed.csv", *args], cwd=self.root,
                              capture_output=True, text=True, timeout=60)

    def report(self):
        with (self.person / "tracker_review.csv").open(newline="", encoding="utf-8") as fh:
            return list(csv.DictReader(fh))

    def test_dry_run_changes_nothing(self):
        before = (self.person / "tracker.csv").read_bytes()
        r = self.run_it()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((self.person / "tracker.csv").read_bytes(), before)
        self.assertIn("Dry run", r.stdout)
        self.assertEqual(list(self.person.glob("tracker.csv.bak-*")), [])

    def test_proposals(self):
        self.run_it()
        rep = self.report()
        sure = [(p["firm"], p["proposed"]) for p in rep if p["sure"] == "yes" and p["proposed"]]
        self.assertEqual(sure, [("Fabrikam Partners", "submitted")])
        hand = [(p["line"], p["why"][:20]) for p in rep if p["sure"] == "no"]
        whys = " ".join(p["why"] for p in rep)
        self.assertIn("maybe the confirmed application Northwind", whys)  # 2 locations
        self.assertIn("maybe the confirmed application Adatum", whys)
        self.assertIn("same job as line 4", whys)  # the two Contoso LinkedIn links
        self.assertIn("unknown status 'stuck'", whys)
        self.assertTrue(any(p["why"] == "already applied, not in tracker" and p["firm"] == "Wingtip Group"
                            for p in rep))
        self.assertTrue(hand)

    def test_apply_backs_up_and_applies_only_sure_changes(self):
        r = self.run_it("--apply")
        self.assertEqual(r.returncode, 0, r.stderr)
        backups = list(self.person.glob("tracker.csv.bak-*"))
        self.assertEqual(len(backups), 1)
        rows = csvstore.load_rows(self.person / "tracker.csv")
        self.assertEqual([x["status"] for x in rows], ["new", "new", "reviewed", "new", "submitted", "stuck", "new"])
        self.assertIn("confirmed by Gmail 2026-10-24", rows[4]["notes"])
        self.assertEqual([x["status"] for x in csvstore.load_rows(backups[0])], [r["status"] for r in ROWS])

    def test_with_approval_unapproved_new_rows_go_to_review(self):
        self.write_profile("first_name: Test\nrequire_approval: true\n")
        self.run_it("--apply")
        rows = csvstore.load_rows(self.person / "tracker.csv")
        self.assertEqual([x["status"] for x in rows],
                         ["review", "review", "reviewed", "review", "submitted", "stuck", "review"])

    def test_rejected_sure_match_becomes_skipped(self):
        with (self.root / "confirmed.csv").open("w", newline="", encoding="utf-8") as fh:
            fh.write("firm,title,location,date,outcome\nNorthwind Capital,2027 Summer Analyst - Credit,"
                     "\"New York, NY\",2026-10-20,rejected\n")
        self.run_it("--apply")
        rows = csvstore.load_rows(self.person / "tracker.csv")
        self.assertEqual(rows[0]["status"], "skipped")
        self.assertIn("rejected", rows[0]["notes"])
        self.assertEqual(rows[1]["status"], "new")  # the LA location is untouched

    def test_refuses_during_a_run(self):
        import os
        (self.person / ".run.lock").write_text(str(os.getppid()))
        r = self.run_it("--apply")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("apply run is going", r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
