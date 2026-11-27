"""T35: status_history.json (history.py) and GET /api/history."""
import json
import tempfile
import unittest
from pathlib import Path

import history
from test_approval import Base, row


def r(url, status, found=""):
    return {"url": url, "status": status, "found": found}


class ObserveTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.d = Path(self.tmp.name)

    def test_backfill_marks_already_sent_rows_approx_and_dates_them_by_found(self):
        h = history.observe(self.d, [r("a", "submitted", "2027-01-05"), r("b", "check", ""), r("c", "new", "2027-01-06")],
                            today="2027-02-01")
        self.assertEqual(h["jobs"]["a"], {"seen": "2027-01-05", "status": "submitted", "changed": "2027-02-01", "sent": "2027-01-05", "approx": True})
        self.assertEqual((h["jobs"]["b"]["sent"], h["jobs"]["b"]["approx"]), ("2027-02-01", True))  # no found date: today
        self.assertEqual((h["jobs"]["c"]["sent"], h["jobs"]["c"]["approx"]), (None, False))
        self.assertIsNone(h["first_sent"])  # an approximate date never counts as a first send

    def test_a_status_change_to_sent_after_first_sight_is_dated_today(self):
        history.observe(self.d, [r("a", "reviewed", "2027-01-05")], today="2027-02-01")
        h = history.observe(self.d, [r("a", "submitted", "2027-01-05")], today="2027-02-03")
        j = h["jobs"]["a"]
        self.assertEqual((j["sent"], j["approx"], j["changed"], j["status"]), ("2027-02-03", False, "2027-02-03", "submitted"))
        self.assertEqual(h["first_sent"], "2027-02-03")
        h = history.observe(self.d, [r("a", "submitted?", "2027-01-05"), r("b", "reviewed")], today="2027-02-09")
        self.assertEqual((h["jobs"]["a"]["sent"], h["first_sent"]), ("2027-02-03", "2027-02-03"))  # sent date and first_sent stay

    def test_first_sent_is_the_first_real_one_and_never_cleared(self):
        history.observe(self.d, [r("a", "new"), r("b", "new")], today="2027-02-01")
        history.observe(self.d, [r("a", "submitted"), r("b", "new")], today="2027-02-02")
        h = history.observe(self.d, [r("a", "new"), r("b", "submitted")], today="2027-02-05")  # a is set back, b is sent
        self.assertEqual(h["first_sent"], "2027-02-02")
        self.assertEqual(h["jobs"]["a"]["sent"], "2027-02-02")

    def test_removed_rows_stay(self):
        history.observe(self.d, [r("a", "new"), r("b", "new")], today="2027-02-01")
        h = history.observe(self.d, [r("b", "new")], today="2027-02-02")
        self.assertEqual(sorted(h["jobs"]), ["a", "b"])

    def test_nothing_is_written_when_nothing_changed(self):
        history.observe(self.d, [r("a", "new")], today="2027-02-01")
        f = self.d / history.FILE
        before = f.stat().st_mtime_ns
        history.observe(self.d, [r("a", "new")], today="2027-02-09")
        self.assertEqual(f.stat().st_mtime_ns, before)
        self.assertEqual(json.loads(f.read_text())["version"], 1)

    def test_broken_file_is_set_aside_and_rebuilt(self):
        (self.d / history.FILE).write_text("{not json")
        h = history.observe(self.d, [r("a", "new", "2027-01-01")], today="2027-02-01")
        self.assertEqual(list(h["jobs"]), ["a"])
        bad = list(self.d.glob("status_history.bad-*.json"))
        self.assertEqual(len(bad), 1)
        self.assertEqual(bad[0].read_text(), "{not json")
        (self.d / history.FILE).write_text('{"jobs": []}')  # valid JSON, wrong shape
        history.observe(self.d, [r("a", "new")], today="2027-02-02")
        self.assertEqual(len(list(self.d.glob("status_history.bad-*.json"))), 2)

    def test_bad_found_dates_fall_back_to_today(self):
        h = history.observe(self.d, [r("a", "new", "2027-13-45"), r("b", "new", "soon")], today="2027-02-01")
        self.assertEqual((h["jobs"]["a"]["seen"], h["jobs"]["b"]["seen"]), ("2027-02-01", "2027-02-01"))


class ApiTests(Base):
    def test_history_endpoint(self):
        box = self.box([row("a", "submitted"), row("b", "reviewed")], setting="")
        web = self.web(box)
        before = box.tracker.read_bytes()
        code, h = web.call("/api/history")
        self.assertEqual(code, 200, h)
        self.assertEqual(len(h["jobs"]), 2)
        self.assertTrue(all(j["approx"] for j in h["jobs"].values() if j["sent"]))
        self.assertIsNone(h["first_sent"])
        self.assertTrue((box.person / history.FILE).exists())
        self.assertEqual(box.tracker.read_bytes(), before)  # watching never edits the tracker
        # the user sends b in Chrome and sets it to submitted
        u = box.rows()[1]["url"]
        self.assertEqual(web.call("/api/status", {"url": u, "status": "submitted"})[0], 200)
        code, h = web.call("/api/history")
        self.assertEqual((h["jobs"][u]["approx"], h["jobs"][u]["status"]), (False, "submitted"))
        self.assertIsNotNone(h["first_sent"])

    def test_tracker_reply_has_no_history_keys(self):
        box = self.box([row("a", "submitted")], setting="")
        web = self.web(box)
        code, j = web.call("/api/tracker")
        self.assertEqual(sorted(j), ["counts", "rows"])
        self.assertNotIn("sent", j["rows"][0])
        self.assertFalse((box.person / history.FILE).exists())  # only /api/history creates it

    def test_unknown_person_is_404(self):
        web = self.web(self.box([row("a", "new")]))
        import urllib.error, urllib.request
        req = urllib.request.Request(web.base + "/api/history?person=nobody", headers={"X-Token": web.m.TOKEN})
        with self.assertRaises(urllib.error.HTTPError) as cm:
            urllib.request.urlopen(req)
        self.assertEqual(cm.exception.code, 404)


if __name__ == "__main__":
    unittest.main()
