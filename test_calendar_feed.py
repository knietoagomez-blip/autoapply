"""R22: calendar events from tracker closing dates, Programs deadlines and Firms interview dates; .ics output
follows RFC 5545 (CRLF, folding at 75 octets, escaping, all-day dates, stable UIDs)."""
import io
import re
import sys
import types
import unittest
from contextlib import redirect_stderr
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

import calendar_feed as cf
import firm_notes
import programs
from test_approval import Base, row


class IcsTests(unittest.TestCase):
    EV = [{"date": "2027-01-31", "kind": "closes", "title": "Closes: Example, Inc; Analyst \\ Intern\nline2",
           "firm": "Example", "url": "https://example.test/j/1", "uid": "abc@handsoff"},
          {"date": "2027-02-28", "kind": "interview", "title": "Interview: " + "Ünïcode firm name " * 8,
           "firm": "X", "url": "", "uid": "def@handsoff"}]

    def test_rfc5545_shape(self):
        text = cf.ics(self.EV, now=datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc))
        self.assertTrue(text.startswith("BEGIN:VCALENDAR\r\nVERSION:2.0\r\n"))
        self.assertTrue(text.endswith("END:VCALENDAR\r\n"))
        self.assertNotIn("\n", text.replace("\r\n", ""))  # every line ends in CRLF
        for line in text.split("\r\n"):
            self.assertLessEqual(len(line.encode("utf-8")), 75, line)
        unfolded = text.replace("\r\n ", "")
        self.assertIn("SUMMARY:Closes: Example\\, Inc\\; Analyst \\\\ Intern\\nline2\r\n", unfolded)
        self.assertIn("DTSTART;VALUE=DATE:20270131\r\nDTEND;VALUE=DATE:20270201\r\n", unfolded)
        self.assertIn("DTSTART;VALUE=DATE:20270228\r\nDTEND;VALUE=DATE:20270301\r\n", unfolded)
        self.assertIn("DTSTAMP:20261130T120000Z", unfolded)
        self.assertIn("SUMMARY:Interview: " + "Ünïcode firm name " * 7 + "Ünïcode firm name", unfolded)
        self.assertEqual(unfolded.count("BEGIN:VEVENT"), 2)
        self.assertIn("URL:https://example.test/j/1", unfolded)

    def test_fold_never_splits_a_character(self):
        line = "SUMMARY:" + "é" * 100
        folded = cf.fold(line)
        for part in folded.split("\r\n"):
            part.encode("utf-8").decode("utf-8")
            self.assertLessEqual(len(part.encode("utf-8")), 75)
        self.assertEqual(folded.replace("\r\n ", ""), line)

    def test_empty_calendar_is_valid(self):
        text = cf.ics([])
        self.assertEqual(text.count("BEGIN:VEVENT"), 0)
        self.assertIn("PRODID:-//HandsOff//Calendar//EN\r\n", text)

    def test_url_controls_cannot_inject_calendar_properties_or_events(self):
        event = {**self.EV[0], "url": "https://example.test/job\r\nBEGIN:VEVENT\r\nSUMMARY:Injected\x00"}
        text = cf.ics([event])
        self.assertEqual(text.count("BEGIN:VEVENT"), 1)
        self.assertEqual(text.count("END:VEVENT"), 1)
        self.assertNotIn("Injected", text)
        self.assertNotIn("URL:", text)

    def test_last_supported_day_uses_a_duration_without_overflow(self):
        event = {**self.EV[0], "date": "9999-12-31"}
        text = cf.ics([event])
        self.assertIn("DTSTART;VALUE=DATE:99991231\r\nDURATION:P1D\r\n", text)
        self.assertNotIn("DTEND", text)


class PrepUrlTests(unittest.TestCase):
    def test_prep_url_is_a_description_and_unsafe_ones_are_dropped(self):
        ev = {"date": "2027-01-20", "kind": "assessment", "title": "Assessment due: X (HireVue)", "firm": "X", "url": "",
              "uid": "a@handsoff", "prep_url": "https://prep.example.test/a,b;c"}
        text = cf.ics([ev, {**ev, "uid": "b@handsoff", "prep_url": "http://insecure.test/"},
                       {**ev, "uid": "c@handsoff", "prep_url": "https://x.test/\r\nBEGIN:VEVENT"}]).replace("\r\n ", "")
        self.assertIn("DESCRIPTION:Prep: https://prep.example.test/a\\,b\\;c\r\n", text)
        self.assertEqual(text.count("DESCRIPTION:"), 1)
        self.assertEqual(text.count("BEGIN:VEVENT"), 3)


class ExtraSourceTests(Base):
    def setUp(self):
        self.b = self.box([row("Example Capital", "new", closes="2027-01-15")])
        self.w = self.web(self.b)
        self.addCleanup(sys.modules.pop, "zz_extra_events", None)

    def kinds(self):
        return [e["kind"] for e in self.w.call("/api/calendar")[1]["events"]]

    def test_absent_sources_change_nothing(self):
        with mock.patch.object(cf, "EXTRA_SOURCES", ("assessment_dates", "opens_soon", "zz_not_here")):
            self.assertEqual(self.kinds(), ["deadline"])  # opens_soon does not exist yet; no assessments saved

    def test_present_source_events_are_added_and_sorted(self):
        mod = types.ModuleType("zz_extra_events")
        mod.events = lambda web, name: [{"date": "2027-01-01", "kind": "opens", "title": "Opens (est.): Y", "firm": "Y", "url": "", "uid": "o@handsoff"},
                                        {"date": "bad", "kind": "opens", "title": "x", "uid": "z"}]
        sys.modules["zz_extra_events"] = mod
        with mock.patch.object(cf, "EXTRA_SOURCES", ("zz_extra_events",)):
            self.assertEqual(self.kinds(), ["opens", "deadline"])

    def test_raising_source_is_skipped(self):
        mod = types.ModuleType("zz_extra_events")

        def boom(web, name):
            raise RuntimeError("x")
        mod.events = boom
        sys.modules["zz_extra_events"] = mod
        with mock.patch.object(cf, "EXTRA_SOURCES", ("zz_extra_events",)), redirect_stderr(io.StringIO()):
            self.assertEqual(self.kinds(), ["deadline"])


class EventTests(Base):
    def setUp(self):
        self.b = self.box([row("Example Capital", "new", closes="2027-01-15"), row("Sent Co", "submitted", closes="2027-01-16"),
                           row("No Date", "new", closes="soon"), row("Bad Date", "new", closes="2027-02-30")])
        self.w = self.web(self.b)
        firm_notes.save(self.b.person, "Example Capital", {"interviews": [{"date": "2027-01-20", "note": "Superday"}],
                                                           "contacts": [{"name": "Pat", "follow_up": "2027-01-22"},
                                                                        {"name": "Sam"}]})
        progs = [{"organization": "Example Bank", "name": "Insight Day", "kind": "program", "deadline": "2027-01-10",
                  "my_status": "not_started", "url": "https://example.test/p"},
                 {"organization": "Done Bank", "name": "Fellowship", "kind": "program", "deadline": "2027-01-11",
                  "my_status": "submitted", "url": ""},
                 {"organization": "Rolling Bank", "name": "Week", "kind": "program", "deadline": "rolling", "my_status": ""}]
        self.program_patch = mock.patch.object(firm_notes, "_programs", lambda web, name: progs)
        self.program_patch.start()
        self.addCleanup(self.program_patch.stop)

    def test_three_sources_sorted_and_stable(self):
        status, out = self.w.call("/api/calendar")
        self.assertEqual(status, 200)
        got = [(e["date"], e["kind"]) for e in out["events"]]
        # T11: job closing dates are "deadline" too; T3: contact follow-ups
        self.assertEqual(got, [("2027-01-10", "deadline"), ("2027-01-15", "deadline"), ("2027-01-20", "interview"),
                               ("2027-01-22", "followup")])
        self.assertEqual(out["events"][1]["title"], "Deadline: Example Capital Role Example Capital")
        self.assertIn("Superday", out["events"][2]["title"])
        self.assertEqual(out["events"][3]["title"], "Follow up: Pat (Example Capital)")
        again = self.w.call("/api/calendar")[1]
        self.assertEqual([e["uid"] for e in again["events"]], [e["uid"] for e in out["events"]])
        self.assertEqual(len({e["uid"] for e in out["events"]}), 4)

    def test_program_events_read_the_real_programs_database(self):
        self.program_patch.stop()
        fixture = Path(__file__).parent / "tests/fixtures/programs/sample_programs.csv"
        programs.import_file(programs.db_path(self.b.root), "tester", "program", fixture)
        status, out = self.w.call("/api/calendar")
        self.assertEqual(status, 200, out)
        item = next(e for e in out["events"] if e["kind"] == "deadline" and e["title"].endswith("Example Fellowship A"))
        self.assertEqual(item["date"], "2027-01-15")
        self.assertEqual(item["firm"], "Example Org A")

    def test_ics_route_needs_the_token(self):
        import urllib.error
        import urllib.request
        url = f"{self.w.base}/api/calendar.ics?person=tester"
        with self.assertRaises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(url, timeout=10)
        self.assertIn(e.exception.code, (401, 403))
        with urllib.request.urlopen(url + "&token=" + self.w.m.TOKEN, timeout=10) as r:
            self.assertTrue(r.headers["Content-Type"].startswith("text/calendar"))
            self.assertIn("attachment", r.headers["Content-Disposition"])
            body = r.read().decode("utf-8")
        self.assertEqual(len(re.findall("BEGIN:VEVENT", body)), 4)


if __name__ == "__main__":
    unittest.main()
