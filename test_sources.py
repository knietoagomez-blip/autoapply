"""Job sources keep descriptions, and Workday descriptions are fetched only when eligibility needs them.
No network: requests is replaced."""
import tempfile
import json
import types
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


class CostTests(unittest.TestCase):
    CFG = {"search": {"search_queries": ["a", "b", "c"], "max_per_query": 100, "date_posted": "month"},
           "firms": [{"name": "W", "workday": "https://w.wd1.myworkdayjobs.com/X"}, {"name": "G", "greenhouse": "g"}]}

    def printed(self, fn, *a):
        with patch("builtins.print") as pr:
            fn(*a)
        return "\n".join(" ".join(map(str, c.args)) for c in pr.call_args_list)

    def test_estimate_calls_nothing_and_shows_the_most_it_can_cost(self):
        with patch.object(f.requests, "post") as post, patch.object(f.requests, "get") as get:
            out = self.printed(f.estimate, self.CFG)
        post.assert_not_called(), get.assert_not_called()
        self.assertIn("at most 300 results, about $0.12", out)
        self.assertIn("1 Workday, 1 Greenhouse, 0 Lever", out)
        capped = {**self.CFG, "search": {**self.CFG["search"], "max_linkedin_results": 150}}
        self.assertIn("at most 150 results, about $0.06", self.printed(f.estimate, capped))

    def test_linkedin_budget_stops_queries(self):
        import os
        with tempfile.TemporaryDirectory() as tmp:
            s = {"search_queries": ["a", "b", "c"], "max_per_query": 100, "max_linkedin_results": 150, "queries": []}
            asked = []

            def fake(q, s, limit=None):
                asked.append((q, limit))
                return [{"url": f"https://linkedin.com/jobs/view/{q}{i}"} for i in range(limit)]
            with patch.object(f.paths, "DATA_ROOT", Path(tmp)), patch.dict(os.environ, {"APIFY_TOKEN": "x"}), \
                    patch.object(f, "linkedin_jobs", fake), patch("builtins.print"):
                f.fetch_all({"search": s})
            self.assertEqual(asked, [("a", 100), ("b", 50)])
            self.assertFalse((Path(tmp) / "apify_spend.json").exists())

    def test_cap_estimate_uses_the_query_cost_and_reports_skips(self):
        cfg = {"search": {"search_queries": ["a", "b", "c"], "max_per_query": 100,
                          "apify_price_per_1000": 10.0, "apify_max_usd_per_run": 1.5}}
        out = self.printed(f.estimate, cfg)
        self.assertIn("at most 100 results, about $1.00", out)
        self.assertIn("LinkedIn 'b': skipped (apify_max_usd_per_run $1.50 would be exceeded)", out)
        self.assertIn("LinkedIn 'c': skipped (apify_max_usd_per_run $1.50 would be exceeded)", out)

    def test_monthly_cap_reserves_then_reconciles_actual_item_cost(self):
        with tempfile.TemporaryDirectory() as tmp:
            s = {"search_queries": ["a", "b", "c"], "max_per_query": 10,
                 "apify_price_per_1000": 10.0, "apify_max_usd_per_run": 0.15,
                 "apify_max_usd_per_month": 0.15}
            asked = []

            def fake(query, settings, limit=None):
                asked.append((query, limit))
                return [{"url": f"https://linkedin.com/jobs/view/{query}-{i}"} for i in range(5)]

            with patch.object(f.paths, "DATA_ROOT", Path(tmp)), patch.object(f, "utc_month", return_value="2026-11"), \
                    patch.dict("os.environ", {"APIFY_TOKEN": "fake"}), patch.object(f, "linkedin_jobs", fake), \
                    patch("builtins.print") as pr:
                batches = f.fetch_all({"search": s})
                spent = json.loads((Path(tmp) / "apify_spend.json").read_text())
            self.assertEqual(asked, [("a", 10), ("b", 10)])
            self.assertEqual(len(batches), 2)
            self.assertAlmostEqual(spent["months"]["2026-11"], 0.1)
            self.assertIn("LinkedIn 'c': not run (apify_max_usd_per_run $0.15 would be exceeded)",
                          " ".join(str(call) for call in pr.call_args_list))

    def test_monthly_cap_reads_prior_month_spend_and_blocks_before_apify(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "apify_spend.json"
            path.write_text(json.dumps({"months": {"2026-11": 0.06}}))
            s = {"search_queries": ["a"], "max_per_query": 100,
                 "apify_price_per_1000": 10.0, "apify_max_usd_per_month": 1.0}
            with patch.object(f.paths, "DATA_ROOT", Path(tmp)), patch.object(f, "utc_month", return_value="2026-11"), \
                    patch.dict("os.environ", {"APIFY_TOKEN": "fake"}), patch.object(f, "linkedin_jobs") as call, \
                    patch("builtins.print") as pr:
                f.fetch_all({"search": s})
            call.assert_not_called()
            self.assertIn("apify_max_usd_per_month $1.00 would be exceeded",
                          " ".join(str(call) for call in pr.call_args_list))
            self.assertAlmostEqual(f.read_month_spend(path, "2026-11"), 0.06)

    def test_ambiguous_apify_failure_keeps_the_monthly_reservation(self):
        with tempfile.TemporaryDirectory() as tmp:
            s = {"search_queries": ["a"], "max_per_query": 10,
                 "apify_price_per_1000": 10.0, "apify_max_usd_per_month": 1.0}

            def failed(*args, **kwargs):
                raise RuntimeError("timeout after request")

            with patch.object(f.paths, "DATA_ROOT", Path(tmp)), patch.object(f, "utc_month", return_value="2026-11"), \
                    patch.dict("os.environ", {"APIFY_TOKEN": "fake"}), patch.object(f, "linkedin_jobs", failed), \
                    patch("builtins.print"):
                self.assertEqual(f.fetch_all({"search": s}), [])
            self.assertAlmostEqual(f.read_month_spend(Path(tmp) / "apify_spend.json", "2026-11"), 0.1)

    def test_shape_changed_search_is_not_added_and_actual_cost_is_kept(self):
        with tempfile.TemporaryDirectory() as tmp:
            s = {"search_queries": ["a"], "max_per_query": 10,
                 "apify_price_per_1000": 10.0, "apify_max_usd_per_month": 1.0}

            def changed(*args, **kwargs):
                raise f.ApifyShapeChanged(5)

            with patch.object(f.paths, "DATA_ROOT", Path(tmp)), patch.object(f, "utc_month", return_value="2026-11"), \
                    patch.dict("os.environ", {"APIFY_TOKEN": "fake"}), patch.object(f, "linkedin_jobs", changed), \
                    patch("builtins.print") as pr:
                self.assertEqual(f.fetch_all({"search": s}), [])
            self.assertAlmostEqual(f.read_month_spend(Path(tmp) / "apify_spend.json", "2026-11"), 0.05)
            self.assertIn("LinkedIn search results changed shape; nothing was added",
                          " ".join(str(call) for call in pr.call_args_list))

    def test_apify_build_is_optional_and_shape_guard_uses_raw_fields(self):
        from unittest.mock import Mock

        rows = [{"companyName": "Acme", "title": "Summer Analyst", "applyUrl": "https://x/1",
                 "postedDate": "2026-11-01"},
                {"companyName": "Other", "title": "Intern", "url": "https://x/2", "date": "2026-11-02"}]
        actor = Mock()
        actor.call.return_value = {"defaultDatasetId": "dataset"}
        client = Mock()
        client.actor.return_value = actor
        client.dataset.return_value.iterate_items.return_value = iter(rows)
        module = types.SimpleNamespace(ApifyClient=lambda token: client)
        with patch.dict("sys.modules", {"apify_client": module}), patch.dict("os.environ", {"APIFY_TOKEN": "fake"}):
            got = f.linkedin_jobs("query", {"apify_build": "build-42"}, 10)
        actor.call.assert_called_once_with(run_input={"keywords": "query", "location": "United States",
                                                      "datePosted": "r604800", "limit": 10}, build="build-42")
        self.assertEqual(got[0]["firm"], "Acme")
        self.assertEqual(got[1]["url"], "https://x/2")

        actor.call.reset_mock()
        with patch.dict("sys.modules", {"apify_client": module}), patch.dict("os.environ", {"APIFY_TOKEN": "fake"}):
            f.linkedin_jobs("query", {}, 10)
        actor.call.assert_called_once_with(run_input={"keywords": "query", "location": "United States",
                                                      "datePosted": "r604800", "limit": 10})

        malformed = [{"title": "Summer Analyst", "companyName": "Acme", "applyUrl": "https://x/1",
                      "postedDate": "2026-11-01"},
                     {"title": "Intern", "companyName": "Acme", "applyUrl": "https://x/2"}]
        client.dataset.return_value.iterate_items.return_value = iter(malformed)
        with patch.dict("sys.modules", {"apify_client": module}), patch.dict("os.environ", {"APIFY_TOKEN": "fake"}):
            # Exactly half incomplete is below the strict greater-than-half stop threshold.
            self.assertEqual(len(f.linkedin_jobs("query", {}, 10)), 2)
        malformed.append({"title": "Analyst"})
        client.dataset.return_value.iterate_items.return_value = iter(malformed)
        with patch.dict("sys.modules", {"apify_client": module}), patch.dict("os.environ", {"APIFY_TOKEN": "fake"}):
            with self.assertRaises(f.ApifyShapeChanged) as raised:
                f.linkedin_jobs("query", {}, 10)
        self.assertEqual(raised.exception.item_count, 3)

    def test_summary_counts_repeats_and_unique_finds(self):
        a = [{"url": "https://www.linkedin.com/jobs/view/1000001?trk=x"}, {"url": "https://linkedin.com/jobs/view/1000002"}]
        b = [{"url": "https://linkedin.com/jobs/view/1000001"}]
        out = self.printed(f.search_summary, self.CFG, [("LinkedIn 'a'", a, ""), ("LinkedIn 'b'", b, ""),
                                                        ("W", [{}] * 4, "W")])
        self.assertIn("3 results, 2 unique, 1 repeats", out)
        self.assertIn("LinkedIn 'a': 2 results, 1 found by no other query", out)
        self.assertIn("LinkedIn 'b': 1 results, 0 found by no other query", out)
        self.assertIn("W: 4 postings", out)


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
        self.assertEqual(calls, 0)  # default settings: no extra requests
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
