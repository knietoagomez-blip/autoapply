"""Job sources keep descriptions, and Workday descriptions are fetched only when eligibility needs them.
No network: requests is replaced."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import find_jobs as f
import csvstore


class R:
    def __init__(self, data):
        self.data = data

    def raise_for_status(self):
        pass

    def json(self):
        return self.data


class Person:
    def __init__(self, root):
        self.tracker = root / "tracker.csv"
        self.profile = root / "profile.yaml"
        self.label = lambda: "tester"

    def run_holder(self):
        return None


def wd_job(i, title="Fund Finance Summer Analyst"):
    return {"title": title, "location": "New York", "posted": "", "url": f"https://a.wd1.myworkdayjobs.com/en-US/C/job/x_R{i}",
            "_detail": f"https://a.wd1.myworkdayjobs.com/wday/cxs/a/C/job/x_R{i}"}


class SourceTests(unittest.TestCase):
    def test_workday_cap_is_reported_and_configurable(self):
        page = {"total": 300, "jobPostings": [{"title": "T", "externalPath": f"/job/{i}"} for i in range(20)]}
        with patch.object(f.requests, "post", return_value=R(page)) as post, patch("builtins.print") as pr:
            out = f.workday_jobs("https://acme.wd5.myworkdayjobs.com/en-US/Campus", "intern", cap=60)
        self.assertEqual(len(out), 60)
        self.assertEqual(post.call_count, 3)
        self.assertIn("has 300 results; only the first 60", " ".join(str(c) for c in pr.call_args_list))

    def test_no_note_when_everything_was_read(self):
        page = {"total": 5, "jobPostings": [{"title": "T", "externalPath": f"/job/{i}"} for i in range(5)]}
        with patch.object(f.requests, "post", return_value=R(page)), patch("builtins.print") as pr:
            f.workday_jobs("https://acme.wd5.myworkdayjobs.com/Campus", "intern")
        self.assertEqual(pr.call_count, 0)

    def test_greenhouse_and_lever_keep_descriptions(self):
        with patch.object(f.requests, "get", return_value=R({"jobs": [
                {"title": "A", "absolute_url": "u", "content": "&lt;p&gt;Open to the Class of 2028&lt;/p&gt;"}]})) as g:
            self.assertEqual(f.greenhouse_jobs("tok")[0]["desc"], "Open to the Class of 2028")
        self.assertIn("content=true", g.call_args[0][0])
        with patch.object(f.requests, "get", return_value=R([{"text": "B", "hostedUrl": "h", "description": "<p>Hi</p>",
                                                             "lists": [{"text": "You", "content": "<li>Junior</li>"}]}])):
            self.assertEqual(f.lever_jobs("co")[0]["desc"], "Hi\nYou\nJunior")


class YearFromDescriptionTests(unittest.TestCase):
    def test_a_lever_or_greenhouse_description_now_counts_for_the_year(self):
        s = {"year": "2027", "title_any_of": "summer|intern"}
        job = {"title": "Private Equity Intern", "location": "", "desc": ""}
        self.assertIsNone(f.keep(job, s))
        self.assertEqual(f.keep({**job, "desc": "Summer 2027 program"}, s), "front")


class DetailFetchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.person = Person(Path(self.tmp.name))
        csvstore.save_rows([], self.person.tracker)

    def run_add(self, s, jobs):
        detail = {"jobPostingInfo": {"jobDescription": "<p>Summer 2027 internship. Open to students graduating in May 2028.</p>"}}
        with patch.object(f.requests, "get", return_value=R(detail)) as get, \
                patch.object(f.paths, "ROOT", Path(self.tmp.name)), patch("builtins.print"):
            f.add_to_tracker(self.person, [("Acme", jobs, "Acme")], s)
        return get.call_count, csvstore.load_rows(self.person.tracker)

    def test_fetched_only_with_eligibility_and_within_budget(self):
        base = {"year": "2027", "title_any_of": "summer|intern"}
        calls, rows = self.run_add(base, [wd_job(i) for i in range(3)])
        self.assertEqual(calls, 0)  # Kenny's settings: no extra requests
        self.assertNotIn("_detail", rows[0] if rows else {})
        csvstore.save_rows([], self.person.tracker)
        mine = {**base, "eligibility": {"graduation": "2028-05", "internship_years": [2027],
                                         "fulltime_start_from": "2028-06"}, "max_detail_fetches": 2}
        calls, rows = self.run_add(mine, [wd_job(i) for i in range(3)])
        self.assertEqual(calls, 2)
        self.assertEqual(len(rows), 3)
        self.assertEqual([r["eligibility"] for r in rows], ["eligible", "eligible", "review"])
        self.assertTrue(all("_detail" not in r for r in rows))


if __name__ == "__main__":
    unittest.main()
