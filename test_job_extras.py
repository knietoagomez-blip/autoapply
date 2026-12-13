"""Dec 3 job extras, server side: favorite / outcome / role columns (/api/annotate), Remove with Undo
(/api/bulk remove + removed.json), find_jobs not adding a removed job back, role prefs (/api/prefs) and the
contacts count (/api/firms/contacts). Made-up rows only."""
import json
import re
import unittest
from pathlib import Path

import csvstore
import job_labels
import removed
from test_approval import Base, REPO, row

JS = (REPO / "webapp" / "app" / "jobextras.js").read_text(encoding="utf-8")


def js_list(name):
    m = re.search(r"const %s=\[([^\]]*)\]" % name, JS)
    return re.findall(r'"([^"]+)"', m.group(1))


class Lists(unittest.TestCase):
    def test_js_lists_match_python(self):
        self.assertEqual(js_list("ROLES"), list(job_labels.ROLES))
        self.assertEqual(js_list("OUTCOMES"), list(job_labels.OUTCOMES))

    def test_new_columns_are_person_owned(self):
        for c in ("favorite", "outcome", "role"):
            self.assertIn(c, csvstore.USER_COLS)


class Annotate(Base):
    def setUp(self):
        self.b = self.box([row("A", "new"), row("B", "submitted")], setting="")
        self.w = self.web(self.b)
        self.url = self.b.rows()[0]["url"]

    def test_favorite_outcome_role_saved_and_cleared(self):
        code, j = self.w.call("/api/annotate", {"url": self.url, "favorite": True, "outcome": "superday", "role": "S&T"})
        self.assertEqual(code, 200, j)
        r = self.b.rows()[0]
        self.assertEqual((r["favorite"], r["outcome"], r["role"]), ("yes", "superday", "S&T"))
        self.w.call("/api/annotate", {"url": self.url, "favorite": False, "outcome": "", "role": ""})
        r = self.b.rows()[0]
        self.assertEqual((r["favorite"], r["outcome"], r["role"]), ("", "", ""))

    def test_bad_values_refused(self):
        for body in ({"favorite": "yes"}, {"outcome": "hired"}, {"role": "Banker"}):
            code, j = self.w.call("/api/annotate", {"url": self.url, **body})
            self.assertEqual(code, 400, (body, j))
        r = self.b.rows()[0]
        self.assertEqual((r.get("favorite", ""), r.get("outcome", ""), r.get("role", "")), ("", "", ""))

    def test_a_save_keeps_the_new_columns(self):
        self.w.call("/api/annotate", {"url": self.url, "favorite": True, "outcome": "offer"})
        rows = self.b.rows()
        rows[1]["status"] = "skipped"
        csvstore.save_rows([{k: v for k, v in r.items() if k not in ("favorite", "outcome")} for r in rows],
                           self.b.tracker)
        r = self.b.rows()[0]
        self.assertEqual((r["favorite"], r["outcome"]), ("yes", "offer"))


class Remove(Base):
    def setUp(self):
        self.b = self.box([row("A", "new", location="NYC"), row("B", "submitted"), row("C", "new")], setting="")
        self.w = self.web(self.b)
        self.urls = [r["url"] for r in self.b.rows()]

    def test_remove_and_undo(self):
        code, j = self.w.call("/api/bulk", {"action": "remove", "urls": [self.urls[1], "https://nope.example/x"]})
        self.assertEqual(code, 200, j)
        self.assertEqual(j["done"], 1)
        self.assertEqual(len(j["refused"]), 1)
        self.assertEqual([r["firm"] for r in self.b.rows()], ["A", "C"])
        gone = removed.load(self.b.person)
        self.assertEqual([g["url"] for g in gone], [self.urls[1]])
        self.assertNotIn("status", gone[0])
        code, j2 = self.w.call("/api/bulk", {"action": "restore", "items": j["undo"]})
        self.assertEqual((code, j2["done"]), (200, 1))
        self.assertEqual([r["firm"] for r in self.b.rows()], ["A", "B", "C"])
        self.assertEqual(self.b.rows()[1]["status"], "submitted")
        self.assertEqual(removed.load(self.b.person), [])
        # undo twice never duplicates
        self.w.call("/api/bulk", {"action": "restore", "items": j["undo"]})
        self.assertEqual(len(self.b.rows()), 3)

    def test_refused_during_a_run(self):
        self.w.m.check_idle = lambda name: (_ for _ in ()).throw(ValueError("A run is going."))
        code, j = self.w.call("/api/bulk", {"action": "remove", "urls": self.urls[:1]})
        self.assertNotEqual(code, 200)
        self.assertEqual(len(self.b.rows()), 3)

    def test_file_is_private_and_capped(self):
        folder = self.b.person
        removed.remember(folder, [{"url": f"https://x.example/{i}", "firm": "F", "status": "new"} for i in range(2005)])
        data = json.loads((folder / removed.NAME).read_text())
        self.assertEqual(len(data["jobs"]), removed.KEEP)
        self.assertEqual(data["jobs"][-1]["url"], "https://x.example/2004")
        self.assertEqual((folder / removed.NAME).stat().st_mode & 0o777, 0o600)
        removed.forget(folder, ["https://x.example/2004"])
        self.assertEqual(len(removed.load(folder)), removed.KEEP - 1)


class FindJobsSkipsRemoved(unittest.TestCase):
    def test_add_to_tracker_skips_removed(self):
        import tempfile
        from unittest.mock import patch
        import find_jobs
        from test_deadlines import Person
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        person = Person(root)
        csvstore.save_rows([], person.tracker)
        jobs = [{"title": "2027 Investment Banking Summer Analyst", "location": "New York", "posted": "",
                 "url": "https://x.com/job/1", "desc": ""},
                {"title": "2027 Private Equity Summer Intern", "location": "Boston", "posted": "",
                 "url": "https://x.com/job/2", "desc": ""}]
        # removed by exact link, and the same job reposted under a new link (dedupe "same")
        removed.remember(root, [{"url": "https://x.com/job/1", "firm": "Acme"},
                                {"url": "https://x.com/other", "firm": "Acme", "title": jobs[1]["title"],
                                 "location": "Boston"}])
        with patch.object(find_jobs.paths, "ROOT", root), patch("builtins.print"):
            find_jobs.add_to_tracker(person, [("Acme", jobs, "Acme")], {"year": "2027", "title_any_of": "summer|intern"})
        self.assertEqual(csvstore.load_rows(person.tracker), [])


class Prefs(Base):
    def test_roles_round_trip(self):
        b = self.box([row("A", "new")], setting="")
        w = self.web(b)
        pick = lambda j: {k: j[k] for k in ("roles", "asked")}  # M0 added more keys; the old two behave as before
        self.assertEqual(pick(w.call("/api/prefs")[1]), {"roles": [], "asked": False})
        code, j = w.call("/api/prefs", {"roles": ["PE", "IB"]})
        self.assertEqual((code, pick(j)), (200, {"roles": ["IB", "PE"], "asked": True}))
        self.assertEqual(w.call("/api/prefs")[1], j)
        self.assertEqual(w.call("/api/prefs", {"roles": ["Banker"]})[0], 400)
        self.assertEqual(pick(w.call("/api/prefs", {"roles": []})[1]), {"roles": [], "asked": True})
        self.assertEqual((b.person / "prefs.json").stat().st_mode & 0o777, 0o600)


class Contacts(Base):
    def test_counts_by_tracker_firm_text(self):
        b = self.box([row("Goldman Sachs", "new"), row("Lazard | Advisory", "new"), row("Nobody", "new")], setting="")
        w = self.web(b)
        self.assertEqual(w.call("/api/firms/contacts")[1], {"counts": {}})
        w.call("/api/firms/annotate", {"firm": "Goldman Sachs & Co. LLC",
                                       "contacts": [{"name": "Pat"}, {"name": "Sam"}]})
        w.call("/api/firms/annotate", {"firm": "Lazard", "contacts": [{"name": "Lee"}]})
        self.assertEqual(w.call("/api/firms/contacts")[1],
                         {"counts": {"Goldman Sachs": 2, "Lazard | Advisory": 1}})


if __name__ == "__main__":
    unittest.main()
