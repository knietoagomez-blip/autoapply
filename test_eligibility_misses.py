"""A bachelor's mentioned somewhere must not let a PhD-only posting through, and the dry-run recheck of old
tracker rows. Made-up firms and posting text."""
import csv
import io
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

import eligibility
import eligibility_recheck as er

SETTINGS = {"graduation": "2028-05", "internship_years": [2027], "fulltime_start_from": "2028-06"}
TITLE = "2027 Summer Intern, Example Strategy"


def verdict(desc, title=TITLE):
    return eligibility.assess(title, desc, SETTINGS)


class PhDOnly(unittest.TestCase):
    def check(self, want, cases):
        for desc in cases:
            with self.subTest(desc=desc):
                got = verdict(desc)
                self.assertEqual(got["eligibility"], want, got["eligibility_reason"])

    def test_a_bachelors_mentioned_elsewhere_does_not_cancel_the_phd_bar(self):
        self.check("ineligible", [
            "You must be currently enrolled in a PhD program.\nOur analysts hold a Bachelor's degree or higher.",
            "Must be enrolled in an accredited university pursuing a Ph.D.\nA Bachelor's degree in math is required.",
            "Applicants must have completed a Bachelor's degree and be enrolled in a PhD program.",
            "Hold a bachelor's degree. Currently pursuing a PhD in economics.",
            "PhD students only. Example Capital was founded by a team with B.S. degree students in mind.",
            "Candidates must be pursuing a PhD. Undergraduate students are not eligible.",
            "This role is open only to current PhD candidates. You will mentor undergraduate volunteers.",
        ])

    def test_postings_that_offer_it_to_undergraduates_are_not_barred(self):
        self.check("review", [
            "Open to students pursuing a Bachelor's, Master's or PhD in a quantitative field.",
            "Must be enrolled in a Bachelor's or PhD program.",
            "We want candidates pursuing a BS, MS, or PhD.",
            "PhD or Bachelor's candidates enrolled in finance may apply.",
            "Undergraduate students are eligible. A separate track requires you to be enrolled in a PhD program.",
            "Pursuing a Bachelor's degree in Finance.\nResearch track: currently pursuing a PhD.",
            "We are looking for undergraduate interns. PhD candidates enrolled elsewhere join our lab.",
            "Rising juniors welcome. The lab's fellows are pursuing a PhD.",
        ])

    def test_a_phd_that_is_only_mentioned_does_not_bar(self):
        self.check("review", [
            "A Bachelor's degree is required. Students will work with our PhD economists.",
            "Bachelor's degree required. PhD preferred.",
            "Bachelor's degree required; a PhD is not required.",
            "Our team has Bachelor's graduates. We support employees pursuing a PhD.",
            "You hold a Bachelor's degree and are mentored by PhD researchers.",
        ])

    def test_mba_and_masters_behave_as_before(self):
        self.check("review", ["Must be enrolled in an MBA program. Our staff hold Bachelor's degrees.",
                              "Must be enrolled in a master's program. A bachelor's degree is required."])
        self.check("ineligible", ["Must be enrolled in an MBA program.",
                                  "Candidates must hold a PhD in a quantitative field."])


def row(url, title, status="review", firm="Example Capital"):
    return {"firm": firm, "title": title, "url": url, "status": status}


class Recheck(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        person = self.root / "profiles" / "tester"
        person.mkdir(parents=True)
        (person / "firms.yaml").write_text(
            'search:\n  eligibility:\n    graduation: "2028-05"\n    internship_years: [2027]\n')
        self.tracker = person / "tracker.csv"
        rows = [row("https://example.com/jobs/1?utm_source=x", TITLE, "new"),
                row("https://example.com/jobs/2", "PhD Summer Intern 2027"),
                row("https://example.com/jobs/3", "2027 Summer Analyst"),
                row("https://example.com/jobs/4", "PhD Summer Intern 2027", "submitted")]
        with open(self.tracker, "w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)
        self.texts = self.root / "texts"
        self.texts.mkdir()
        (self.texts / "one.txt").write_text(
            "https://www.example.com/jobs/1/\nYou must be currently enrolled in a PhD program.\n")

    def go(self, *args):
        out = io.StringIO()
        with mock.patch.object(er, "ROOT", self.root), redirect_stdout(out):
            code = er.main(["--profile", "tester", *args])
        return code, out.getvalue()

    def test_counts_reasons_and_no_description_and_the_tracker_is_untouched(self):
        before, files = self.tracker.read_bytes(), sorted(self.root.rglob("*"))
        code, text = self.go("--text-dir", str(self.texts))
        self.assertEqual(code, 0)
        self.assertIn("3 waiting rows checked: 2 would be ineligible, 0 review, 0 eligible, 1 no description", text)
        self.assertIn("requires a PhD", text)
        self.assertIn("the title says PhD", text)
        self.assertEqual((self.tracker.read_bytes(), sorted(self.root.rglob("*"))), (before, files))

    def test_without_pasted_text_only_titles_count(self):
        self.assertIn("1 would be ineligible, 0 review, 0 eligible, 2 no description", self.go()[1])

    def test_report_is_new_only_and_there_is_no_apply_option(self):
        report = self.root / "r.csv"
        self.assertEqual(self.go("--report", str(report))[0], 0)
        before = report.read_bytes()
        self.assertEqual(self.go("--report", str(report))[0], 2)
        self.assertEqual(report.read_bytes(), before)
        with self.assertRaises(SystemExit), redirect_stdout(io.StringIO()), mock.patch("sys.stderr", io.StringIO()):
            er.main(["--profile", "tester", "--apply"])

    def test_missing_settings_or_tracker(self):
        (self.root / "profiles" / "tester" / "firms.yaml").write_text("search: {}\n")
        self.assertEqual(self.go()[0], 2)
        self.tracker.unlink()
        self.assertEqual(self.go()[0], 2)


if __name__ == "__main__":
    unittest.main()
