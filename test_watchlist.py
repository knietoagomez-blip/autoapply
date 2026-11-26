"""firms.watchlist.yaml: every entry is one find_jobs.py can read (no network)."""
import re
import unittest
from urllib.parse import urlparse

import yaml


class WatchlistTests(unittest.TestCase):
    def test_entries(self):
        firms = yaml.safe_load(open("firms.watchlist.yaml"))["firms"]
        self.assertEqual(len(firms), 27)
        for f in firms:
            kinds = [k for k in ("workday", "greenhouse", "lever") if f.get(k)]
            self.assertEqual(len(kinds), 1, f)
            if f.get("workday"):
                u = urlparse(f["workday"])
                self.assertTrue(u.netloc.endswith(".myworkdayjobs.com"), f)
                parts = [p for p in u.path.split("/") if p and not re.fullmatch(r"[a-z]{2}-[A-Z]{2}", p)]
                self.assertEqual(len(parts), 1, f)  # tenant from host, one site name
            else:
                self.assertRegex(f.get("greenhouse") or f.get("lever"), r"^[a-z0-9-]+$")
            if "queries" in f:
                self.assertIsInstance(f["queries"], list)


if __name__ == "__main__":
    unittest.main()
