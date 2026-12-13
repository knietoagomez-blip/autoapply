"""M0: assessments.json store (dedupe, 0600, atomic) and its calendar events."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import assessment_dates as ad
import assessments
import calendar_feed
from test_approval import Base, row


class Store(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())

    def item(self, **kw):
        return {"url": "https://hirevue.example/x", "firm": "Example Capital", "vendor": "HireVue", "due": "2027-01-20", **kw}

    def test_add_load_permissions(self):
        a = ad.add(self.d, self.item())
        self.assertEqual(ad.load(self.d)["items"], [a])
        self.assertEqual((self.d / "assessments.json").stat().st_mode & 0o777, 0o600)
        self.assertEqual((a["source"], a["done"]), ("manual", False))
        self.assertEqual([p.name for p in self.d.iterdir()], ["assessments.json"])  # no temp files left

    def test_dedupe_on_url_and_vendor_later_due_wins(self):
        ad.add(self.d, self.item(due="2027-01-20"))
        ad.add(self.d, self.item(due="2027-01-25", url="https://hirevue.example/x"))
        ad.add(self.d, self.item(due="2027-01-22"))
        items = ad.load(self.d)["items"]
        self.assertEqual((len(items), items[0]["due"]), (1, "2027-01-25"))
        ad.add(self.d, self.item(vendor="SHL"))  # another vendor on the same link is another item
        self.assertEqual(len(ad.load(self.d)["items"]), 2)

    def test_validation(self):
        for bad in ({"due": "01/20/2027"}, {"due": "2027-02-30"}, {"vendor": ""}, {"url": "http://x.test"}):
            with self.assertRaises(ValueError):
                ad.add(self.d, self.item(**bad))
        with self.assertRaises(ValueError):
            ad.add(self.d, "nope")

    def test_done_and_remove(self):
        a = ad.add(self.d, self.item())
        self.assertTrue(ad.set_done(self.d, a["id"], True)["done"])
        ad.remove(self.d, a["id"])
        self.assertEqual(ad.load(self.d)["items"], [])
        with self.assertRaises(KeyError):
            ad.remove(self.d, a["id"])
        with self.assertRaises(KeyError):
            ad.set_done(self.d, "zz", True)

    def test_damaged_file_reads_as_empty(self):
        (self.d / "assessments.json").write_text("{nope", encoding="utf-8")
        self.assertEqual(ad.load(self.d), {"items": []})
        ad.add(self.d, self.item())  # and is replaced cleanly
        self.assertEqual(len(ad.load(self.d)["items"]), 1)

    def test_failed_write_leaves_the_old_file(self):
        ad.add(self.d, self.item())
        before = (self.d / "assessments.json").read_bytes()
        with mock.patch("assessment_dates.json.dump", side_effect=OSError("disk")):
            with self.assertRaises(OSError):
                ad.add(self.d, self.item(vendor="SHL"))
        self.assertEqual((self.d / "assessments.json").read_bytes(), before)

    def test_vendors_match_assessments_py_and_prep_links_are_https(self):
        self.assertEqual(set(ad.VENDORS), set(assessments.VENDORS.values()))
        for v, url in ad.PREP_LINKS.items():
            self.assertIn(v, ad.VENDORS)
            self.assertTrue(url.startswith("https://"), url)


class Events(Base):
    def test_events_kind_title_and_prep_link(self):
        b = self.box([row("A", "new")])
        w = self.web(b)
        ad.add(b.person, {"url": "https://x.test/1", "firm": "Example Capital", "vendor": "HireVue", "due": "2027-01-20"})
        ad.add(b.person, {"url": "https://x.test/2", "firm": "Other", "vendor": "Pymetrics", "due": "2027-01-21"})
        done = ad.add(b.person, {"url": "https://x.test/3", "firm": "Done Co", "vendor": "SHL", "due": "2027-01-22"})
        ad.set_done(b.person, done["id"], True)
        ev = w.call("/api/calendar")[1]["events"]
        got = [e for e in ev if e["kind"] == "assessment"]
        self.assertEqual([e["title"] for e in got], ["Assessment due: Example Capital (HireVue)", "Assessment due: Other (Pymetrics)"])
        self.assertEqual(got[0]["prep_url"], ad.PREP_LINKS["HireVue"])
        self.assertNotIn("prep_url", got[1])  # no verified page for this vendor
        self.assertEqual(len({e["uid"] for e in got}), 2)
        body = calendar_feed.ics(got).replace("\r\n ", "")
        self.assertIn("DESCRIPTION:Prep: " + ad.PREP_LINKS["HireVue"].replace(",", "\\,").replace(";", "\\;"), body)


if __name__ == "__main__":
    unittest.main()
