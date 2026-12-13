"""M3: early_calendar.json passes the same schema checks as handsoff-cloud's early-calendar-core.ts validate(),
and is still the byte copy of the cloud file when that checkout is next to this one."""
import json
import re
import unittest
from pathlib import Path
from urllib.parse import urlsplit

import opens_soon

FILE = Path(opens_soon.FILE)
KINDS = {"internship", "insight", "diversity", "early_id", "fellowship"}
YEARS = {"freshman", "sophomore", "junior", "senior"}
BLOCKED = ("linkedin.com", "handshake.com", "joinhandshake.com")


def https_ok(u):
    if not isinstance(u, str):
        return False
    s = urlsplit(u)
    host = s.hostname or ""
    return s.scheme == "https" and "." in host and not s.username and not s.password and not any(
        host == b or host.endswith("." + b) for b in BLOCKED)


class Data(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(FILE.read_text(encoding="utf-8"))

    def test_header(self):
        self.assertEqual(self.data["version"], 1)
        self.assertTrue(opens_soon.real_date(self.data["updated"]))
        self.assertTrue(self.data["entries"])

    def test_every_entry(self):
        seen = set()
        for i, e in enumerate(self.data["entries"]):
            at = f"entries[{i}] {e.get('id')}"
            with self.subTest(at):
                self.assertRegex(e["id"], r"^[a-z0-9]+(-[a-z0-9]+)*$")
                self.assertNotIn(e["id"], seen)
                seen.add(e["id"])
                self.assertTrue(e["firm"].strip() and e["program"].strip())
                self.assertIn(e["kind"], KINDS)
                self.assertTrue(e["class_years"] and set(e["class_years"]) <= YEARS)
                self.assertTrue(e["last_open"] is None or opens_soon.real_date(e["last_open"]))
                self.assertTrue(e["last_open_month"] is None or opens_soon.real_month(e["last_open_month"]))
                if e["last_open"]:
                    self.assertEqual(e["last_open"][:7], e["last_open_month"])
                self.assertTrue(e["last_close"] is None or opens_soon.real_date(e["last_close"]))
                if "next_open" in e:
                    self.assertTrue(opens_soon.real_date(e["next_open"]))
                if "next_open_month" in e:
                    self.assertTrue(opens_soon.real_month(e["next_open_month"]))
                self.assertTrue(https_ok(e["url"]), e["url"])
                self.assertTrue(https_ok(e["source_url"]), e["source_url"])
                self.assertTrue(opens_soon.real_date(e["verified_on"]))
                self.assertIsInstance(e["note"], str)

    def test_no_em_dashes_in_text_we_show(self):
        for e in self.data["entries"]:
            self.assertNotIn("—", e["firm"] + e["program"])

    def test_loader_keeps_every_entry(self):
        self.assertEqual(len(opens_soon.load_entries()), len(self.data["entries"]))

    def test_same_as_the_cloud_file_when_it_is_next_door(self):
        for cand in (FILE.parent.parent / "handsoff-cloud" / "web" / "lib" / "early-calendar.json",):
            if cand.exists():
                self.assertEqual(cand.read_bytes(), FILE.read_bytes())


if __name__ == "__main__":
    unittest.main()
