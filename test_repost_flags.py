"""Job-board and cross-company repost flags (dedupe.repost, tracker_review). Made-up firms."""
import csv
import subprocess
import sys
import unittest

import csvstore
import dedupe
import listing_sites
import test_tracker_review
import tracker_review
from test_tracker_review import TrackerReviewTests, row as tracker_row

LONG = "2027 Summer Intern Widget Strategy & Insights"


def row(firm, title=LONG, location="Springfield, NJ", url=None, status="review"):
    return {"firm": firm, "title": title, "location": location, "status": status,
            "url": url or f"https://www.linkedin.com/jobs/view/{abs(hash((firm, title, location))) % 10**9 + 10**9}"}


def flagged(a, b):
    return [r["firm"] for r in dedupe.repost(a, [a, b])]


class Repost(unittest.TestCase):
    def both_ways(self, a, b, want):
        self.assertEqual(bool(flagged(a, b)), want, (a, b))
        self.assertEqual(bool(flagged(b, a)), want, (b, a))

    def test_board_and_employer_same_title_and_place(self):
        self.both_ways(row("Example Labs"), row("BioSpace"), True)
        self.both_ways(row("Example Labs", "Treasury Intern"), row("Jobs via Dice", "Treasury Intern"), True)
        self.both_ways(row("Example Labs", location="Springfield, NJ, United States"), row("jooble"), True)

    def test_different_places_or_titles_do_not_flag(self):
        self.both_ways(row("Example Labs"), row("BioSpace", location="Shelbyville, NY"), False)
        self.both_ways(row("Example Labs"), row("BioSpace", LONG + " II"), False)

    def test_two_real_firms_need_a_specific_title_and_both_places(self):
        self.both_ways(row("Example Labs"), row("Sample Partners"), True)
        for title in ("Treasury Intern", "Finance Internship (Summer 2027)", "Summer 2027 Investment Banking Analyst"):
            self.both_ways(row("Example Labs", title), row("Sample Partners", title), False)
        self.both_ways(row("Example Labs", location=""), row("Sample Partners"), False)

    def test_blank_place_with_a_board_needs_a_specific_title(self):
        self.both_ways(row("Example Labs"), row("Lensa", location=""), True)
        self.both_ways(row("Example Labs", "Treasury Intern"), row("Lensa", "Treasury Intern", location=""), False)

    def test_board_names_are_exact(self):
        for name in listing_sites.BOARD_NAMES:
            self.assertTrue(dedupe.is_board(name), name)
        self.assertTrue(dedupe.is_board("Jobs via Dice, Inc."))
        for name in ("Dice Capital", "Talent Partners", "BioSpace Therapeutics", "Ladders Capital", "", "Group"):
            self.assertFalse(dedupe.is_board(name), name)

    def test_same_firm_and_two_requisitions_are_left_to_match(self):
        self.assertEqual(flagged(row("Example Labs"), row("Example Labs, Inc.", url="https://example.com/2")), [])
        a = row("Example Labs", url="https://x.wd1.myworkdayjobs.com/c/job/NJ/T_R12345")
        b = row("Example Holdco Labs", url="https://x.wd1.myworkdayjobs.com/c/job/NJ/T_R99999")
        self.assertEqual(flagged(a, b), [])

    def test_match_and_already_handled_do_not_change(self):
        a, b = row("Example Labs", status="new"), row("BioSpace", status="submitted")
        self.assertEqual(dedupe.match(a, [b]), (None, None))
        self.assertEqual(dedupe.already_handled(a, [a, b]), (None, None))


class Review(unittest.TestCase):
    def test_listed_for_a_person_only_and_each_pair_once(self):
        rows = [row("BioSpace", status="new"), row("Example Labs", status="new"), row("Sample Partners"),
                row("Lensa", "Quiet Role Nobody Else Posted Here")]
        got = [(p["line"], p["why"]) for p in tracker_review.review(rows, [], False)]
        self.assertEqual(got, [
            (2, "job board: likely a repost of line 3, Example Labs (new): apply to only one"),
            (4, "possible repost: same title and place as line 3, Example Labs (new)"),
            (5, "job-board listing: find the employer's own posting")])
        props = tracker_review.review(rows, [], False)
        self.assertTrue(all(p["sure"] == "no" and not p["proposed"] and not p["note"] for p in props))


class ApplyLeavesFlagsAlone(TrackerReviewTests):
    """The real command in a throwaway copy: flagged rows are reported, and --apply doesn't touch them."""

    def test_apply_leaves_flagged_rows_alone(self):
        made = [tracker_row("BioSpace", LONG, "https://example.com/board"),
                tracker_row("Example Labs", LONG, "https://example.com/labs")]
        tracker = self.person / "tracker.csv"
        with tracker.open("w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=csvstore.COLS)
            w.writeheader()
            w.writerows(made)
        before = tracker.read_bytes()
        got = subprocess.run([sys.executable, "-B", "tracker_review.py", "--profile", "tester", "--apply"],
                             cwd=self.root, capture_output=True, text=True, timeout=60)
        self.assertEqual(got.returncode, 0, got.stderr)
        self.assertIn("job board: likely a repost of line 3, Example Labs", got.stdout)
        self.assertIn("Nothing to apply.", got.stdout)
        self.assertEqual(tracker.read_bytes(), before)
        self.assertEqual(list(self.person.glob("tracker.csv.bak-*")), [])


# only their setup is borrowed: their own tests run in test_tracker_review.py
for name in [n for n in vars(test_tracker_review.TrackerReviewTests) if n.startswith("test_")]:
    setattr(ApplyLeavesFlagsAlone, name, None)
del TrackerReviewTests

if __name__ == "__main__":
    unittest.main()
