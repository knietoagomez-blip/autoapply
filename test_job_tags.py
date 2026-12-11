"""M1: class year and sponsorship tags. Every case in tests/fixtures/job_tags_cases.json (shared byte for byte with the
website repo), the side file (cap, mode, atomic write, bad data), the route, and find_jobs leaving tracker bytes alone."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import csvstore
import job_tags
from test_approval import Base, row
import test_support

CASES = Path(__file__).parent / "tests" / "fixtures" / "job_tags_cases.json"


class FixtureCases(unittest.TestCase):
    def test_fixture_is_big_and_well_formed(self):
        cases = json.loads(CASES.read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(cases), 40)
        for c in cases:
            self.assertEqual(set(c), {"title", "desc", "expect"})
            self.assertEqual(set(c["expect"]), {"class_years", "grad_years", "sponsorship", "us_auth_required"})
        text = CASES.read_text(encoding="utf-8")
        self.assertNotIn("@", text)  # no emails
        self.assertNotIn("—", text)

    def test_every_case(self):
        for i, c in enumerate(json.loads(CASES.read_text(encoding="utf-8"))):
            with self.subTest(i=i, title=c["title"], desc=c["desc"][:60]):
                self.assertEqual(job_tags.tags(c["title"], c["desc"]), c["expect"])

    def test_none_and_odd_input(self):
        self.assertEqual(job_tags.tags(None, None), {"class_years": [], "grad_years": [], "sponsorship": "", "us_auth_required": False})
        self.assertEqual(job_tags.tags("x", 5)["class_years"], [])


class SideFile(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def t(self, **kw):
        return {**{"class_years": [], "grad_years": [], "sponsorship": "", "us_auth_required": False}, **kw}

    def test_round_trip_private_and_empty_skipped(self):
        n = job_tags.save_many(self.dir, {"https://a.example/1": self.t(class_years=["junior"]), "https://a.example/2": self.t()})
        self.assertEqual(n, 1)
        self.assertEqual(list(job_tags.load(self.dir)), ["https://a.example/1"])
        self.assertEqual((self.dir / job_tags.NAME).stat().st_mode & 0o777, 0o600)
        self.assertEqual([p.name for p in self.dir.iterdir()], [job_tags.NAME])  # no temp file left behind

    def test_cap_keeps_newest(self):
        with patch.object(job_tags, "KEEP", 5):
            job_tags.save_many(self.dir, {f"https://a.example/{i}": self.t(sponsorship="no") for i in range(8)})
            job_tags.save_many(self.dir, {"https://a.example/0": self.t(sponsorship="yes")})
        got = job_tags.load(self.dir)
        self.assertEqual(list(got), [f"https://a.example/{i}" for i in (4, 5, 6, 7, 0)])
        self.assertEqual(got["https://a.example/0"]["sponsorship"], "yes")

    def test_failed_write_leaves_old_file(self):
        job_tags.save_many(self.dir, {"https://a.example/1": self.t(sponsorship="no")})
        before = (self.dir / job_tags.NAME).read_bytes()
        with patch("job_tags.os.replace", side_effect=OSError("disk")):
            with self.assertRaises(OSError):
                job_tags.save_many(self.dir, {"https://a.example/2": self.t(sponsorship="no")})
        self.assertEqual((self.dir / job_tags.NAME).read_bytes(), before)
        self.assertEqual([p.name for p in self.dir.iterdir()], [job_tags.NAME])

    def test_damaged_or_odd_file_reads_as_none_or_cleaned(self):
        (self.dir / job_tags.NAME).write_text("{not json")
        self.assertEqual(job_tags.load(self.dir), {})
        (self.dir / job_tags.NAME).write_text(json.dumps({"tags": {"u": {"class_years": ["junior", "x"], "grad_years": [2027, "a", 1999],
                                                                           "sponsorship": "maybe", "extra": 1}, "v": 5}}))
        self.assertEqual(job_tags.load(self.dir), {"u": self.t(class_years=["junior"], grad_years=[2027])})


class RouteAndFindJobs(Base):
    def test_route(self):
        b = self.box([row("A", "new")])
        job_tags.save_many(b.person, {"https://a.example/1": {"class_years": ["sophomore"], "grad_years": [], "sponsorship": "no", "us_auth_required": True}})
        w = self.web(b)
        code, j = w.call("/api/job-tags")
        self.assertEqual(code, 200)
        self.assertEqual(j["tags"]["https://a.example/1"]["class_years"], ["sophomore"])

    def test_route_empty(self):
        w = self.web(self.box([row("A", "new")]))
        self.assertEqual(w.call("/api/job-tags")[1], {"tags": {}})

    def test_find_jobs_saves_tags_and_tracker_bytes_match(self):
        import find_jobs
        from test_deadlines import Person
        jobs = [{"title": "2027 Investment Banking Summer Analyst", "location": "New York", "posted": "",
                 "url": "https://x.example/job/1", "desc": "Open to sophomores. We cannot sponsor visas. Must be authorized to work in the United States."},
                {"title": "2027 Private Equity Summer Intern", "location": "Boston", "posted": "",
                 "url": "https://x.example/job/2", "desc": ""}]
        out = []
        for with_desc in (True, False):
            tmp = tempfile.TemporaryDirectory()
            self.addCleanup(tmp.cleanup)
            root = Path(tmp.name)
            person = Person(root)
            csvstore.save_rows([], person.tracker)
            js = [dict(j) if with_desc else {**j, "desc": ""} for j in jobs]
            with patch.object(find_jobs.paths, "ROOT", root), patch("builtins.print"):
                find_jobs.add_to_tracker(person, [("Acme", js, "Acme")], {"year": "2027", "title_any_of": "summer|intern"})
            out.append((root, person.tracker.read_bytes()))
        tags = job_tags.load(out[0][0])
        self.assertEqual(list(tags), ["https://x.example/job/1"])
        self.assertEqual(tags["https://x.example/job/1"], {"class_years": ["sophomore"], "grad_years": [], "sponsorship": "no", "us_auth_required": True})
        self.assertEqual(job_tags.load(out[1][0]), {})  # nothing to say = no file entries
        self.assertEqual(out[0][1], out[1][1])  # tracker bytes don't depend on tags
        self.assertNotIn(b"sophomore", out[0][1])
        self.assertFalse((out[1][0] / job_tags.NAME).exists())


class ReportLeavesTagsOut(test_support.SupportTests):
    """Runs in the support test's sandbox: the tags file never reaches a problem report."""
    def test_tags_file_never_reaches_a_report(self):
        job_tags.save_many(self.box_.person, {"https://secret-tag-zz.example/1": {"class_years": ["junior"], "grad_years": [], "sponsorship": "no", "us_auth_required": False}})
        files = self.zipped(self.build())
        self.assertNotIn(job_tags.NAME, files)
        self.assertNotIn("secret-tag-zz", "\n".join(files.values()))
    # keep only the one test above from the parent class
    for _n in [n for n in dir(test_support.SupportTests) if n.startswith("test_")]:
        locals()[_n] = None
    test_tags_file_never_reaches_a_report = test_tags_file_never_reaches_a_report


if __name__ == "__main__":
    unittest.main()
