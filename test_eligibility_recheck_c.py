"""Fix C: the dry-run eligibility recheck skips protected rows, reads the descriptions folder, shows
transitions and lists possibly wrong ineligible rows. Made-up rows and posting text only."""
import csv
import io
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

import eligibility_recheck as er

COLS = ["firm", "title", "url", "status", "eligibility", "eligibility_reason", "notes", "outcome", "interviewing",
        "my_notes"]
TITLE = "2027 Summer Intern, Example Strategy"
PHD = "You must be currently enrolled in a PhD program.\n"
MBA_QUOTE_NO_WORD = 'requires an MBA: "you must be enrolled in a program"'


def row(n, status="new", title=TITLE, **kw):
    r = dict.fromkeys(COLS, "")
    r.update(firm=f"Firm {n}", title=title, url=f"https://example.com/jobs/{n}", status=status)
    r.update(kw)
    return r


class RecheckC(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.person = self.root / "profiles" / "tester"
        self.person.mkdir(parents=True)
        (self.person / "firms.yaml").write_text(
            'search:\n  eligibility:\n    graduation: "2028-05"\n    internship_years: [2027]\n')
        self.tracker = self.person / "tracker.csv"

    def write(self, rows):
        with open(self.tracker, "w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=COLS)
            w.writeheader()
            w.writerows(rows)

    def desc(self, folder, n, text):
        d = self.person / folder if isinstance(folder, str) else folder
        d.mkdir(exist_ok=True)
        (d / f"{n}.txt").write_text(f"https://example.com/jobs/{n}\n{text}")

    def read(self, path):
        with open(path, newline="") as fh:
            return list(csv.DictReader(fh))

    def go(self, *args):
        out = io.StringIO()
        with mock.patch.object(er, "ROOT", self.root), redirect_stdout(out):
            code = er.main(["--profile", "tester", *args])
        return code, out.getvalue()

    def test_protected_rows_untouched_and_counts_add_up(self):
        rows = [row(1), row(2, "submitted", "PhD Summer Intern 2027"), row(3, "skipped"),
                row(4, outcome="rejected"), row(5, interviewing="yes"), row(6, "check"),
                row(7, "manual"), row(8, "ineligible", "PhD Summer Intern 2027"), row(9, "submitted?"),
                row(10, my_notes="Rejected on 2026-10-01")]
        self.write(rows)
        before = self.tracker.read_bytes()
        code, text = self.go()
        self.assertEqual(code, 0)
        self.assertIn("1 waiting rows checked", text)
        # 1 checked, 7 protected (2,3,4,5,6,9,10), 2 other (manual, ineligible not included)
        self.assertIn("Rows: 10 total = 1 checked + 7 protected, not checked + 2 other statuses, not checked.", text)
        self.assertEqual(self.tracker.read_bytes(), before)

    def test_transitions_listed_and_nothing_approved(self):
        self.write([row(1, eligibility="", title="PhD Summer Intern 2027"), row(2, "review", eligibility="review"),
                    row(3, "review", eligibility="ineligible")])
        self.desc("descriptions", 2, "Open to undergraduate students graduating in May 2028.")
        _, text = self.go()
        self.assertIn("blank -> ineligible: 1", text)
        self.assertIn("review -> ", text)
        self.assertIn("ineligible -> no description: 1", text)
        self.assertIn("nothing is approved", text)

    def test_include_ineligible_flags(self):
        grad = "the stated graduation dates don't include your graduation month"
        self.write([row(1, "ineligible", eligibility="ineligible", eligibility_reason=MBA_QUOTE_NO_WORD),
                    row(2, "ineligible", eligibility="ineligible", eligibility_reason="the title says PhD"),
                    row(3, "ineligible", title="PhD Summer Intern 2027", eligibility="ineligible",
                        eligibility_reason="the title says PhD"),
                    row(4, "ineligible", eligibility="ineligible", eligibility_reason=grad),
                    row(5, "ineligible", eligibility="ineligible", eligibility_reason=grad)])
        self.desc("descriptions", 2, "Open to undergraduate students graduating in May 2028.")
        self.desc("descriptions", 5, "Open to undergraduate students graduating in May 2028.")
        _, plain = self.go()
        self.assertNotIn("Possibly wrong", plain)
        _, text = self.go("--include-ineligible")
        self.assertIn("Ineligible rows checked: 5 (2 with posting text, 3 title only or ambiguous link).", text)
        self.assertIn("Possibly wrong ineligible: 4", text)
        tail = text.split("Possibly wrong")[1]
        # grouped (b), (a), (c); title-only disagreement is never (b)
        self.assertLess(tail.index(er.FLAG_B), tail.index(er.FLAG_A))
        self.assertLess(tail.index(er.FLAG_A), tail.index(er.FLAG_C))
        b_part = tail.split(er.FLAG_A)[0]
        self.assertIn("Firm 2", b_part)
        self.assertNotIn("Firm 1", b_part)
        self.assertNotIn("Firm 3", tail)
        c_part = tail.split(er.FLAG_C)[1]
        self.assertIn("Firm 4 / " + TITLE + " (title only)", c_part)
        self.assertIn("Firm 5 / " + TITLE + " (descriptions)", c_part)
        self.assertIn(f"{er.FLAG_C}: 2", tail)
        self.assertIn("Rows: 5 total = 5 checked + 0 protected", text)

    def test_descriptions_default_and_text_dir_wins(self):
        self.write([row(1)])
        self.desc("descriptions", 1, "Open to undergraduate students graduating in May 2028.")
        report = self.root / "r.csv"
        self.go("--report", str(report))
        got = self.read(report)[0]
        self.assertEqual(got["text_source"], "descriptions")
        other = self.root / "mine"
        other.mkdir()
        self.desc(other, 1, PHD)
        report2 = self.root / "r2.csv"
        self.go("--text-dir", str(other), "--report", str(report2))
        got = self.read(report2)[0]
        self.assertEqual((got["text_source"], got["new_eligibility"]), ("text-dir", "ineligible"))
        self.assertEqual(got["transition"], "blank -> ineligible")
        self.assertEqual(list(got)[-5:], ["stored_eligibility", "new_eligibility", "transition", "flag", "text_source"])

    def test_report_never_overwritten(self):
        self.write([row(1)])
        report = self.root / "r.csv"
        report.write_text("keep")
        self.assertEqual(self.go("--report", str(report))[0], 2)
        self.assertEqual(report.read_text(), "keep")

    def test_no_network_module_loaded(self):
        names = ("urllib.request", "requests", "http.client", "httpx", "socket")
        before = {n for n in names if n in sys.modules}
        self.write([row(1)])
        self.go("--include-ineligible")
        self.assertEqual({n for n in names if n in sys.modules}, before)

    def test_workday_locale_matches_find_jobs_description(self):
        import find_jobs
        url = "https://acme.wd5.myworkdayjobs.com/en-US/Careers/job/NYC/Intern_R12345"
        self.write([row(1, url=url)])
        saved = find_jobs.save_description(self.person, url.replace("/en-US", "") + "#", PHD)
        self.assertIsNotNone(saved)
        report = self.root / "w.csv"
        self.go("--report", str(report))
        self.assertEqual(self.read(report)[0]["text_source"], "descriptions")

    def test_fragment_links_do_not_share_text_and_duplicates_are_ambiguous(self):
        base = "https://example.com/careers"
        self.write([row(1, url=base + "#job-1"), row(2, url=base + "#job-2"),
                    row(3, url=base + "/x"), row(4, url=base + "/x")])
        (self.person / "descriptions").mkdir()
        (self.person / "descriptions" / "a.txt").write_text(base + "#job-1\n" + PHD)
        (self.person / "descriptions" / "b.txt").write_text(base + "/x\n" + PHD)
        report = self.root / "f.csv"
        self.go("--report", str(report))
        got = [r["text_source"] for r in self.read(report)]
        self.assertEqual(got, ["descriptions", "title only", "ambiguous link", "ambiguous link"])

    def test_title_only_ineligible_is_not_a_fresh_verdict(self):
        self.write([row(1, "ineligible", title="PhD Summer Intern 2027", eligibility="ineligible",
                        eligibility_reason="the title says PhD")])
        report = self.root / "i.csv"
        self.go("--include-ineligible", "--report", str(report))
        got = self.read(report)[0]
        self.assertEqual((got["new_eligibility"], got["transition"]), ("no description", "ineligible -> no description"))

    def test_status_is_normalised_and_bad_inputs_are_friendly(self):
        self.write([row(1, " New "), row(2, "SUBMITTED")])
        _, text = self.go()
        self.assertIn("Rows: 2 total = 1 checked + 1 protected", text)
        self.assertEqual(self.go("--report", str(self.root / "nope" / "r.csv"))[0], 2)
        (self.person / "descriptions").mkdir()
        (self.person / "descriptions" / "dir.txt").mkdir()
        code, text = self.go()
        self.assertEqual(code, 0)
        self.assertIn("Skipped unreadable", text)

    def test_quote_keyword_rule(self):
        self.assertTrue(er.quote_lacks_keyword('requires a PhD: "enrolled in a program"'))
        self.assertFalse(er.quote_lacks_keyword('requires a PhD: "enrolled in a Ph.D. program"'))
        self.assertFalse(er.quote_lacks_keyword("the title says PhD"))
        self.assertTrue(er.quote_lacks_keyword('asks for 3+ years of experience: "some experience"'))



class MalformedLinks(unittest.TestCase):
    def test_bad_link_has_no_key(self):
        import eligibility_recheck as er
        self.assertIsNone(er.link_key("https://[broken/jobs/1"))
        self.assertIsNone(er.link_key("https:///jobs/1"))

    def test_tracking_parameter_still_matches(self):
        import eligibility_recheck as er
        rows = [{"firm": "F", "title": "2027 Summer Intern, Example Strategy", "url": "https://example.com/jobs/1?ref=mail",
                 "status": "new"}]
        texts = {er.link_key("https://example.com/jobs/1"): "Applicants must be pursuing a PhD."}
        got = er.recheck(rows, {"graduation": "2028-05", "internship_years": [2027]}, texts)
        self.assertNotEqual(got[0]["new_eligibility"], "no description", got[0])
        # a different fragment is a different job, even with one row and one text
        rows[0]["url"] = "https://example.com/careers#job-2"
        texts = {er.link_key("https://example.com/careers#job-1"): "Applicants must be pursuing a PhD."}
        got = er.recheck(rows, {"graduation": "2028-05", "internship_years": [2027]}, texts)
        self.assertEqual(got[0]["new_eligibility"], "no description", got[0])
        self.assertIsNone(er.link_key("https://example.com:bad/jobs/1"))
        # --text-dir under a looser link replaces a saved description for the same page
        cached = {er.link_key("https://example.com/jobs/1"): "old"}
        merged = er.override(cached, {er.link_key("https://example.com/jobs/1?ref=mail"): "new"})
        self.assertEqual(list(merged.values()), ["new"])
        self.assertTrue(er.link_key("https://example.com/jobs/1"))

if __name__ == "__main__":
    unittest.main()
