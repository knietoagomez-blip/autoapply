"""Fix E: weak duplicate signals (same_employer, _place, per-city copies). Synthetic data only."""
import unittest

import dedupe
import importer
import protect


_n = [0]


def row(firm, title="2027 Summer Analyst Intern", location="", url="", status="new", **kw):
    if not url:
        _n[0] += 1
        url = f"https://example.com/careers/p{_n[0]}"
    return {"firm": firm, "title": title, "location": location, "url": url, "status": status, **kw}


GH = "https://boards.greenhouse.io/acme/jobs/"


class SameEmployer(unittest.TestCase):
    def test_prefix_names(self):
        self.assertTrue(dedupe.same_employer("Galaxy", "Galaxy Digital"))
        self.assertTrue(dedupe.same_employer("Galaxy Digital", "Galaxy"))
        self.assertTrue(dedupe.same_employer("Wells Fargo", "Wells Fargo Securities"))
        self.assertTrue(dedupe.same_employer("Acme Inc", "ACME"))

    def test_generic_or_different(self):
        self.assertFalse(dedupe.same_employer("Capital", "Capital One"))
        self.assertFalse(dedupe.same_employer("First Republic", "First Horizon"))
        self.assertFalse(dedupe.same_employer("", "Galaxy"))
        self.assertFalse(dedupe.same_employer("Galaxy", "Digital Galaxy"))


class Place(unittest.TestCase):
    def test_new_york_forms_equal(self):
        forms = ["New York, NY", "New York, New York, United States", "New York", "new york, ny, usa"]
        self.assertEqual({dedupe._place(f) for f in forms}, {"new york"})

    def test_no_place(self):
        for f in ["Multiple Locations", "Remote", "United States", "", None, "USA"]:
            self.assertEqual(dedupe._place(f), "", f)

    def test_other_cities(self):
        self.assertEqual(dedupe._place("Chicago, IL"), "chicago")
        self.assertNotEqual(dedupe._place("Chicago, IL"), dedupe._place("Boston, MA"))


class Places(unittest.TestCase):
    def test_portland(self):
        self.assertIs(dedupe.same_place("Portland, OR", "Portland, ME"), False)
        self.assertIs(dedupe.same_place("Portland, OR", "Portland, Oregon, United States"), True)

    def test_new_york_same(self):
        self.assertIs(dedupe.same_place("New York, NY", "New York, United States"), True)
        self.assertIs(dedupe.same_place("New York, NY", "New York"), True)
        self.assertIs(dedupe.same_place("New York, New York, United States", "New York, NY"), True)

    def test_state_or_country_only_is_no_place(self):
        for f in ["NY", "California, United States", "California", "Canada", "United States"]:
            self.assertEqual(dedupe._place(f), "", f)
            self.assertIsNone(dedupe.same_place(f, "Chicago, IL"), f)


class Match(unittest.TestCase):
    def test_galaxy_possible(self):
        kind, r = dedupe.match(row("Galaxy", url="https://linkedin.com/jobs/view/1234567"),
                               [row("Galaxy Digital", url=GH + "1111")], broad=True)
        self.assertEqual(kind, "possible")

    def test_capital_none(self):
        self.assertEqual(dedupe.match(row("Capital"), [row("Capital One")], broad=True), (None, None))

    def test_ny_forms_possible(self):
        # discovery flags (broad) see the NY forms as one place; strict callers keep the old rule
        kind, _ = dedupe.match(row("Acme", location="New York, NY"), [row("Acme", location="New York, United States")],
                               broad=True)
        self.assertEqual(kind, "possible")

    def test_multiple_locations_is_no_place(self):
        kind, _ = dedupe.match(row("Acme", location="Multiple Locations"), [row("Acme", location="Chicago, IL")], broad=True)
        self.assertEqual(kind, "possible")

    def test_per_city_handled_possible(self):
        kind, _ = dedupe.match(row("Acme", location="Chicago, IL"),
                               [row("Acme", location="Boston, MA", status="submitted")], broad=True)
        self.assertEqual(kind, "possible")

    def test_per_city_rejected_possible(self):
        kind, _ = dedupe.match(row("Acme", location="Chicago, IL"),
                               [row("Acme", location="Boston, MA", status="skipped", outcome="rejected")], broad=True)
        self.assertEqual(kind, "possible")

    def test_per_city_both_new_none(self):
        self.assertEqual(dedupe.match(row("Acme", location="Chicago, IL"),
                                      [row("Acme", location="Boston, MA")], broad=True), (None, None))

    def test_two_greenhouse_ids_never_possible(self):
        a = row("Galaxy", url=GH + "1111", location="Chicago, IL")
        b = row("Galaxy Digital", url=GH + "2222", location="Chicago, IL", status="submitted")
        self.assertEqual(dedupe.match(a, [b], broad=True), (None, None))

    def test_two_linkedin_urls_never_same(self):
        a = row("Acme", url="https://linkedin.com/jobs/view/1000001")
        b = row("Other Co", url="https://linkedin.com/jobs/view/1000002")
        self.assertEqual(dedupe.match(a, [b], broad=True), (None, None))


class Handled(unittest.TestCase):
    def test_delta_dental_only_flagged_by_broad_match(self):
        job = row("Delta", url="https://linkedin.com/jobs/view/1234567")
        twin = row("Delta Dental", url=GH + "1111", status="submitted")
        self.assertEqual(dedupe.match(job, [twin], broad=True)[0], "possible")
        self.assertEqual(dedupe.match(job, [twin]), (None, None))  # removed-jobs / importer / review style
        self.assertEqual(dedupe.already_handled(job, [job, twin]), (None, None))
        self.assertEqual(protect.possible_twins(job, [job, twin]), [])

    def test_equal_employer_still_handled(self):
        job = row("Acme", url="https://linkedin.com/jobs/view/1234567")
        twin = row("Acme Inc", url=GH + "1111", status="submitted")
        self.assertEqual(dedupe.already_handled(job, [job, twin])[0], "possible")
        self.assertEqual(protect.possible_twins(job, [job, twin]), [twin])

    def test_per_city_not_flagged_without_broad(self):
        a = row("Acme", location="Chicago, IL")
        b = row("Acme", location="Boston, MA", status="submitted")
        self.assertEqual(dedupe.match(a, [b]), (None, None))


class ImporterPlace(unittest.TestCase):
    def test_linkless_chicago_line_does_not_update_boston_row(self):
        existing = [{"firm": "Acme Capital", "title": "2027 Summer Analyst", "location": "Boston, MA",
                     "url": "https://acme.example/jobs/1", "status": "submitted"}]
        head = ["Company", "Job title", "Location", "URL", "Date applied", "Status", "Comments"]
        line = ["Acme Capital", "2027 Summer Analyst", "Chicago, IL", "", "", "Rejected", ""]
        from datetime import date
        p = importer.plan(head, [line], actions=None, existing=existing, source="mine.csv", today=date(2026, 11, 26))
        self.assertEqual(p["counts"]["update"], 0)
        boston = next(x for x in p["rows"] if x["url"] == "https://acme.example/jobs/1")
        self.assertNotEqual(boston.get("outcome"), "rejected")



class WashingtonDC(unittest.TestCase):
    def test_dc_is_a_city(self):
        for l in ("Washington, DC", "Washington, D.C.", "Washington DC"):
            self.assertEqual(dedupe._place(l), "washington", l)
        self.assertFalse(dedupe.same_place("Washington, DC", "Los Angeles, CA"))
        self.assertEqual(dedupe._place("Washington"), "")  # the state alone


class StrictPlaces(unittest.TestCase):
    def test_remote_differs_from_a_city_in_strict_mode(self):
        self.assertTrue(dedupe.places_differ("Remote", "Boston, MA"))
        self.assertTrue(dedupe.places_differ("Portland, OR", "Portland, ME"))
        self.assertFalse(dedupe.places_differ("", "Boston, MA"))
        self.assertTrue(dedupe.places_differ("London, Ontario, Canada", "London, United Kingdom"))
        self.assertTrue(dedupe.places_differ("London, Canada", "London, United Kingdom"))
        self.assertFalse(dedupe.places_differ("Chicago, IL", "Chicago, IL, United States"))
        self.assertTrue(dedupe.same_place("New York, NY", "New York, United States"))  # broad mode only
        self.assertTrue(dedupe.places_differ("Wayne", "Wayne, PA"))  # strict = the old rule
        self.assertTrue(dedupe.places_differ("Paris", "Paris, TX, USA, United States"))
        self.assertFalse(dedupe.places_differ("USA", "Boston, MA"))  # country only = no place, as before
        self.assertTrue(dedupe.places_differ("London, CA", "London, US"))
        job = {"firm": "Acme", "title": "Summer Analyst", "location": "Remote", "url": "https://a.example/1"}
        rows = [{"firm": "Acme", "title": "Summer Analyst", "location": "Boston, MA", "url": "https://a.example/2",
                 "status": "submitted"}]
        self.assertEqual(dedupe.match(job, rows)[0], None)

    def test_tracker_review_place_rules(self):
        import tracker_review
        rows = [{"firm": "Acme", "title": "Summer Analyst", "location": "Portland, OR", "url": "u1"},
                {"firm": "Acme", "title": "Summer Analyst", "location": "Portland", "url": "u2"}]
        kind, hits = tracker_review.match_confirmed({"firm": "Acme", "title": "Summer Analyst",
                                                     "location": "Portland, OR"}, rows)
        self.assertEqual((kind, hits), ("sure", [0]))


class TrackerReviewSameCity(unittest.TestCase):
    def test_same_city_written_differently_stays_sure(self):
        import tracker_review
        kind, _ = tracker_review.match_confirmed({"firm": "Acme", "title": "Summer Analyst", "location": "New York, NY"},
                                                 [{"firm": "Acme", "title": "Summer Analyst",
                                                   "location": "New York, New York, United States", "url": "u4"}])
        self.assertEqual(kind, "sure")  # same city written differently: sure, as before

if __name__ == "__main__":
    unittest.main()
