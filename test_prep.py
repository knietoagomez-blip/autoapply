"""M4: the interview prep page assembles from local data only. No network (news and Wikipedia are off)."""
import csv
import os
import tempfile
import threading
import unittest
from datetime import date, timedelta
from pathlib import Path

os.environ["HANDSOFF_NO_NEWS"] = "1"
os.environ["HANDSOFF_NO_WIKIPEDIA"] = "1"

import assessment_dates
import csvstore
import draft_store
import firm_notes
import job_labels
import prep


class FakeWeb:
    def __init__(self, rows=(), profile="first_name: Ada\nschool: Acme University\n"):
        self.DATA_ROOT = Path(tempfile.mkdtemp())
        self.LOCK = threading.Lock()
        self.dir = self.DATA_ROOT / "profiles" / "p"
        self.dir.mkdir(parents=True)
        (self.dir / "profile.yaml").write_text(profile, encoding="utf-8")
        fields = list(dict.fromkeys(csvstore.COLS + ["role"]))
        with (self.dir / "tracker.csv").open("w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=fields, restval="")
            w.writeheader()
            w.writerows(rows)
        self.running = None

    def folder(self, name):
        if name != "p":
            raise KeyError(name)
        return self.dir

    def tracker_file(self, name):
        return self.folder(name) / "tracker.csv"

    def active(self, name):
        return self.running

    def save_profile(self, name, raw):
        (self.dir / "profile.yaml").write_text(raw, encoding="utf-8")


def job(firm, title, desk, url, **kw):
    return {"firm": firm, "title": title, "desk": desk, "url": url, "status": "new", "location": "New York", **kw}


class PrepPage(unittest.TestCase):
    def test_guess_role(self):
        self.assertEqual(prep.guess_role("Summer 2027 Analyst", "Investment Banking"), "IB")
        self.assertEqual(prep.guess_role("Intern", "Sales & Trading"), "S&T")
        self.assertEqual(prep.guess_role("Summer Analyst", "Private Equity"), "PE")
        self.assertEqual(prep.guess_role("Intern", ""), "Other")

    def test_every_role_has_topics_and_no_em_dash(self):
        by_role, behavioral = prep.technicals()
        self.assertEqual(set(by_role), set(job_labels.ROLES))
        for role, items in by_role.items():
            self.assertTrue(10 <= len(items) <= 20, role)
        self.assertTrue(behavioral)
        self.assertNotIn("—", prep.TECHNICALS.read_text(encoding="utf-8"))

    def test_page_collects_everything_for_the_firm(self):
        w = FakeWeb([job("Acme Capital", "Summer Analyst", "Investment Banking", "https://example.com/a"),
                     job("Acme Capital LLC", "Intern", "Sales & Trading", "https://example.com/b", role="PE"),
                     job("Other Bank", "Intern", "Research", "https://example.com/c")])
        firm_notes.save(w.dir, "Acme Capital", {"contacts": [{"name": "Sam", "role": "VP", "how": "Coffee chat"}],
                                                "notes": "Ask about deal flow", "interviews": [{"date": "2026-12-20", "note": "Round 1"}]})
        assessment_dates.add(w.dir, {"url": "https://example.com/a", "firm": "Acme Capital", "vendor": "HireVue", "due": "2027-01-05", "source": "manual"})
        assessment_dates.add(w.dir, {"url": "https://example.com/c", "firm": "Other Bank", "vendor": "SHL", "due": "2027-01-06", "source": "manual"})
        draft_store.write(w.dir, "drafts.json", "why", [{"id": "1", "firm": "Acme Capital", "desk": "IB", "text": "t", "added": "2026-12-01", "model": "m"}])
        p = prep.page(w, "p", "acme capital")
        self.assertIn(p["firm"], ("Acme Capital", "Acme Capital LLC"))
        self.assertEqual([j["role"] for j in p["jobs"]], ["IB", "PE"])
        self.assertEqual(p["desks"], ["IB", "PE"])
        self.assertEqual(set(p["technicals"]), {"IB", "PE"})
        self.assertEqual([c["name"] for c in p["contacts"]], ["Sam"])
        self.assertEqual(p["notes"], "Ask about deal flow")
        self.assertEqual([a["vendor"] for a in p["assessments"]], ["HireVue"])
        self.assertEqual(len(p["drafts"]["why"]), 1)
        self.assertEqual(p["news"], {"status": "offline", "items": []})  # no network in tests
        self.assertEqual(p["about"]["status"], "offline")

    def test_firm_with_no_jobs_still_gets_a_page(self):
        w = FakeWeb()
        firm_notes.save(w.dir, "Acme Capital", {"notes": "x"})
        p = prep.page(w, "p", "Acme Capital")
        self.assertEqual((p["jobs"], p["desks"]), ([], []))
        self.assertEqual(list(p["technicals"]), ["Other"])

    def test_which_firm(self):
        with self.assertRaises(ValueError):
            prep.page(FakeWeb(), "p", " ")


if __name__ == "__main__":
    unittest.main()
