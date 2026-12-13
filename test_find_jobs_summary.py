"""Fix F: find_jobs.add_to_tracker prints a summary where every posting lands in exactly one bucket.
Synthetic postings and a temp person folder only; no network."""
import io
import re
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.argv = sys.argv[:1]
# never read a real person's folder, secrets.env or keychain: an empty data folder of our own, set before import
import os  # noqa: E402
# a real profile may already be loaded when another module imported paths first: then don't run here
_SKIP = "paths" in sys.modules or "find_jobs" in sys.modules
if not _SKIP:
    _DATA = tempfile.mkdtemp(prefix="handsoff-test-")
    os.environ["HANDSOFF_DATA_DIR"] = _DATA
    (Path(_DATA) / "profiles" / "tester").mkdir(parents=True)  # one synthetic person (needed after Jan 14, 2027)
    (Path(_DATA) / "profiles" / "tester" / "profile.yaml").write_text("first_name: Test\n")
    os.environ["HANDSOFF_NO_KEYCHAIN"] = "1"
    os.environ.pop("AUTOAPPLY_PROFILE", None)
    import csvstore  # noqa: E402
    import find_jobs as f  # noqa: E402
    import removed  # noqa: E402

SETTINGS = {"year": "2027", "title_any_of": "summer|intern", "dedupe": True,
            "eligibility": {"graduation": "2028-05", "internship_years": [2027], "fulltime_start_from": "2028-06"}}
IB = "2027 Investment Banking Summer Analyst"


class Person:
    def __init__(self, root):
        self.tracker = Path(root) / "tracker.csv"
        self.profile = Path(root) / "profile.yaml"
        self.label = lambda: "tester"

    def run_holder(self):
        return None


def li(n, trk="x"):
    return f"https://www.linkedin.com/jobs/view/{n}?trk={trk}"


def job(url, title=IB, firm="Acme", loc="New York, NY", desc="Summer 2027 analyst."):
    return {"title": title, "firm": firm, "location": loc, "posted": "", "url": url, "desc": desc}


@unittest.skipIf(_SKIP, "run this file in its own process (tests/run_parallel.py does)")
class SummaryTests(unittest.TestCase):
    def run_it(self, settings=SETTINGS):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        person = Person(tmp.name)
        csvstore.save_rows([{"firm": "Acme", "title": IB, "location": "New York, NY", "url": li(4000100, "a"),
                             "status": "new"},
                            {"firm": "Beta", "title": "2027 Private Equity Summer Intern", "location": "Boston, MA",
                             "url": "https://x.com/seen", "status": "new"}], person.tracker)
        removed.remember(tmp.name, [{"url": li(4000200, "a"), "firm": "Gamma", "title": "2027 Sales & Trading Summer Analyst",
                                     "location": "Chicago, IL", "desk": "front"}])
        batch1 = [job(li(4000001)), job(li(4000002), title="2027 Private Equity Summer Intern", firm="Delta"),
                  job(li(4000003), title="2027 Sales & Trading Summer Analyst", firm="Epsilon",
                      desc="Must graduate in December 2026 to be eligible."),
                  job(""), job("https://x.com/seen"),
                  job(li(4000004), title="Software Engineer Intern 2027", firm="Zeta"),
                  job(li(4000100, "b"))]  # same job as a tracker row, different link text
        batch2 = [job(li(4000200, "b"), title="2027 Sales & Trading Summer Analyst", firm="Gamma", loc="Chicago, IL"),
                  job(li(4000200, "a"), title="2027 Sales & Trading Summer Analyst", firm="Gamma", loc="Chicago, IL"),
                  job(li(4000001))]  # removed under its own link; repeated inside the run
        out = io.StringIO()
        with patch.object(f.paths, "ROOT", Path(tmp.name)), redirect_stdout(out):
            f.add_to_tracker(person, [("one", batch1, "Acme"), ("two", batch2, "Acme")], settings)
        return out.getvalue(), csvstore.load_rows(person.tracker)

    def test_every_posting_lands_in_one_bucket_and_the_numbers_add_up(self):
        out, rows = self.run_it()
        m = re.search(r"(\d+) postings checked = (.*)", out)
        self.assertTrue(m, out)
        parts = {k: int(v) for v, k in re.findall(r"(\d+) ([a-z][^+]*?)(?: \+ |$)", m.group(2))}
        self.assertEqual(int(m.group(1)), 10)
        self.assertEqual(sum(parts.values()), 10)
        self.assertEqual(parts["already in the tracker (or earlier in this run)"], 2)
        self.assertEqual(parts["not a match"], 1)
        self.assertEqual(parts["duplicates"], 1)
        self.assertEqual(parts["removed by you"], 2)  # same link, and the same job under another link
        self.assertEqual(parts["no link"], 1)
        self.assertEqual(parts["added"], 3)
        new_rows = rows[2:]
        self.assertEqual(len(new_rows), 3)
        split = re.search(r"Added: (.*) \((\d+) flagged as possible duplicates\)", out)
        self.assertTrue(split, out)
        got = {k: int(v) for v, k in re.findall(r"(\d+) (\w+)", split.group(1))}
        want = {}
        for r in new_rows:
            want[r["status"]] = want.get(r["status"], 0) + 1
        self.assertEqual(got, want)
        self.assertEqual(want.get("ineligible"), 1)
        self.assertEqual(int(split.group(2)), sum("possible duplicate" in r["notes"] for r in new_rows))
        self.assertNotIn("warning", out)

    def test_old_total_line_is_kept(self):
        out, _ = self.run_it()
        self.assertRegex(out, r"(?m)^3 new postings added to ")
        self.assertIn("  one: 3 new", out)

    def test_nothing_added_omits_the_added_line_and_zero_buckets(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        person = Person(tmp.name)
        csvstore.save_rows([], person.tracker)
        out = io.StringIO()
        with patch.object(f.paths, "ROOT", Path(tmp.name)), redirect_stdout(out):
            f.add_to_tracker(person, [("one", [job("")], "Acme")], SETTINGS)
        text = out.getvalue()
        self.assertIn("1 postings checked = 0 added + 1 no link", text)
        self.assertNotIn("Added:", text)
        self.assertNotIn("not a match", text)

    def test_mismatch_warns_and_does_not_raise(self):
        out = io.StringIO()
        with redirect_stdout(out):
            f.print_summary(5, 1, {"no link": 1}, {"new": 1}, 0, {})
        self.assertIn("warning", out.getvalue())


if __name__ == "__main__":
    unittest.main()
