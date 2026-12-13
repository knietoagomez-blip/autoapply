"""M3: the "Opens (est.)" calendar source: the estimate math (same as early-calendar-core.ts), month-only entries,
the year boundary, and the firm / class-year / window filters."""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import calendar_feed
import opens_soon as os_
import prefs


def entry(**kw):
    e = {"id": "acme-insight", "firm": "Acme Capital", "program": "Insight Day", "kind": "insight", "class_years": ["freshman", "sophomore"],
         "last_open": None, "last_open_month": None, "last_close": None, "url": "https://example.com/insight",
         "source_url": "https://example.com/src", "verified_on": "2026-12-11", "note": ""}
    e.update(kw)
    return e


class Estimate(unittest.TestCase):
    def test_stated_date_wins_over_last_year(self):
        e = entry(next_open="2027-01-01", last_open="2026-08-15", last_open_month="2026-08")
        self.assertEqual(os_.estimated_open(e, "2026-12-11"), {"date": "2027-01-01", "approximate": False, "basis": "next_open"})

    def test_stated_month_uses_the_first(self):
        e = entry(next_open_month="2027-02")
        self.assertEqual(os_.estimated_open(e, "2026-12-11"), {"date": "2027-02-01", "approximate": True, "basis": "next_open_month"})

    def test_a_passed_stated_date_falls_back_to_last_year(self):
        e = entry(next_open="2026-12-01", last_open="2025-12-01", last_open_month="2025-12")
        self.assertEqual(os_.estimated_open(e, "2026-12-11")["date"], "2027-12-01")

    def test_last_open_repeats_this_year_then_next(self):
        e = entry(last_open="2025-09-15", last_open_month="2025-09")
        self.assertEqual(os_.estimated_open(e, "2026-08-01")["date"], "2026-09-15")
        self.assertEqual(os_.estimated_open(e, "2026-09-15")["date"], "2026-09-15")  # today counts
        self.assertEqual(os_.estimated_open(e, "2026-09-16")["date"], "2027-09-15")

    def test_year_boundary(self):
        e = entry(last_open="2025-01-05", last_open_month="2025-01")
        est = os_.estimated_open(e, "2026-12-20")
        self.assertEqual((est["date"], est["basis"], est["approximate"]), ("2027-01-05", "last_open", False))

    def test_month_only_is_approximate_on_the_first(self):
        e = entry(last_open_month="2025-03")
        self.assertEqual(os_.estimated_open(e, "2026-12-11"), {"date": "2027-03-01", "approximate": True, "basis": "last_open_month"})
        self.assertEqual(os_.estimated_open(e, "2026-03-01")["date"], "2026-03-01")

    def test_feb_29_becomes_mar_1_in_a_common_year(self):
        e = entry(last_open="2024-02-29", last_open_month="2024-02")
        self.assertEqual(os_.estimated_open(e, "2026-12-11")["date"], "2027-03-01")
        self.assertEqual(os_.estimated_open(e, "2027-12-11")["date"], "2028-02-29")

    def test_no_dates_means_none(self):
        self.assertIsNone(os_.estimated_open(entry(), "2026-12-11"))

    def test_bad_today_is_refused(self):
        with self.assertRaises(ValueError):
            os_.estimated_open(entry(), "12/11/2026")


class Fake:
    """A tiny stand-in for web.py: a person's folder with a tracker.csv, and no Programs database."""

    def __init__(self, folder, firms=()):
        self.folder_ = Path(folder)
        self.DATA_ROOT = Path(folder)
        self.ROOT_NAME = ""
        (self.folder_ / "tracker.csv").write_text("firm,desk,title,location,posted,url,status,notes,found\n" + "".join(
            f"{f},,Analyst,NYC,,https://example.com/{i},new,,\n" for i, f in enumerate(firms)), encoding="utf-8")

    def folder(self, name):
        return self.folder_

    def tracker_file(self, name):
        return self.folder_ / "tracker.csv"


class Events(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.addCleanup(self._t.cleanup)
        self.dir = Path(self._t.name)
        self.entries = [
            entry(id="a", firm="Acme Capital", program="Insight Day", next_open="2027-01-10"),
            entry(id="b", firm="Zeta Partners", program="Junior Summer", class_years=["junior"], last_open="2025-12-20", last_open_month="2025-12"),
            entry(id="c", firm="Acme Capital", program="Far Away", next_open="2027-09-01"),
            entry(id="d", firm="Acme Capital", program="No date"),
        ]

    def run_events(self, firms, **kw):
        return os_.events(Fake(self.dir, firms), "p", today="2026-12-11", entries=self.entries, **kw)

    def test_only_firms_the_person_has(self):
        ev = self.run_events(["Acme Capital & Co."])
        self.assertEqual([e["title"] for e in ev], ["Opens (stated by the firm): Acme Capital Insight Day"])
        self.assertEqual(ev[0]["kind"], "opens")
        self.assertEqual(ev[0]["date"], "2027-01-10")
        self.assertEqual(ev[0]["basis"], "stated by the firm")
        self.assertTrue(ev[0]["uid"].endswith("@handsoff"))

    def test_estimated_title_and_window(self):
        prefs.save(self.dir, {"opens_all": True})
        ev = self.run_events([])
        titles = [e["title"] for e in ev]
        self.assertIn("Opens (est.): Zeta Partners Junior Summer", titles)  # 2026-12-20 is inside the window
        self.assertNotIn("Opens (stated by the firm): Acme Capital Far Away", titles)  # 2027-09-01 is past 180 days
        self.assertEqual(len(ev), 2)
        self.assertEqual([e["date"] for e in ev], sorted(e["date"] for e in ev))

    def test_class_year_filter(self):
        prefs.save(self.dir, {"opens_all": True, "class_year": "junior"})
        self.assertEqual([e["firm"] for e in self.run_events([])], ["Zeta Partners"])
        prefs.save(self.dir, {"class_year": "freshman"})
        self.assertEqual([e["firm"] for e in self.run_events([])], ["Acme Capital"])
        prefs.save(self.dir, {"class_year": "graduate"})
        self.assertEqual(len(self.run_events([])), 2)  # graduate = no filter

    def test_nothing_known_means_nothing_shown(self):
        self.assertEqual(self.run_events([]), [])
        self.assertEqual(self.run_events(["Unrelated Bank"]), [])

    def test_missing_data_file_gives_no_entries(self):
        self.assertEqual(os_.load_entries(self.dir / "nope.json"), [])
        (self.dir / "bad.json").write_text("{", encoding="utf-8")
        self.assertEqual(os_.load_entries(self.dir / "bad.json"), [])

    def test_loader_drops_entries_without_an_https_link(self):
        f = self.dir / "e.json"
        f.write_text(json.dumps({"version": 1, "entries": [entry(), entry(id="x", url="http://example.com")]}), encoding="utf-8")
        self.assertEqual([e["id"] for e in os_.load_entries(f)], ["acme-insight"])

    def test_calendar_feed_picks_it_up_and_survives_without_it(self):
        web = Fake(self.dir, ["Acme Capital"])
        base = calendar_feed.events(web, "p")
        self.assertTrue(all(e["kind"] != "opens" or e["firm"] for e in base))
        self.assertIn("opens_soon", calendar_feed.EXTRA_SOURCES)


if __name__ == "__main__":
    unittest.main()
