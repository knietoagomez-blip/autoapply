"""M0: firm headlines from a saved RSS fixture. Never touches the network."""
import json
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

import firm_news

FIXTURE = (Path(__file__).parent / "tests/fixtures/news/rss.xml").read_bytes()
NOW = datetime(2026, 12, 11, 12, 0, tzinfo=timezone.utc)
_parse = firm_news.parse
REAL_GET = firm_news._get


class News(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.calls = []

        def get(url):
            self.calls.append(url)
            return FIXTURE
        for p in (mock.patch.object(firm_news, "_get", get),
                  mock.patch.object(firm_news, "parse", lambda b, now=None: _parse(b, now=NOW))):
            p.start()
            self.addCleanup(p.stop)

    def test_parse_keeps_recent_https_items_newest_first(self):
        items = _parse(FIXTURE, now=NOW)
        self.assertEqual([i["url"] for i in items], ["https://news.example.test/a1", "https://news.example.test/a2"])
        self.assertEqual(items[0], {"title": "Example Capital hires new head of M&A", "source": "Example Wire",
                                    "date": "2026-12-09", "url": "https://news.example.test/a1"})

    def test_bad_xml_is_offline(self):
        with mock.patch.object(firm_news, "_get", lambda u: b"<html><nope"):
            self.assertEqual(firm_news.headlines(self.root, "Example Capital"), {"status": "offline", "items": []})

    def test_only_the_firm_name_is_sent(self):
        firm_news.headlines(self.root, "Example Capital | Summer Analyst")
        self.assertEqual(len(self.calls), 1)
        self.assertIn("news.google.com/rss/search?q=%22Example+Capital%22", self.calls[0])
        self.assertNotIn("Summer", self.calls[0])

    def test_cache_hit_and_ttl(self):
        a = firm_news.headlines(self.root, "Example Capital")
        self.assertEqual(a["status"], "found")
        firm_news.headlines(self.root, "example capital")
        self.assertEqual(len(self.calls), 1)  # cached, case-insensitive
        path = self.root / "firm-news.json"
        cache = json.loads(path.read_text())
        cache["example capital"]["at"] = time.time() - 25 * 3600
        path.write_text(json.dumps(cache))
        firm_news.headlines(self.root, "Example Capital")
        self.assertEqual(len(self.calls), 2)

    def test_miss_is_cached_for_six_hours(self):
        with mock.patch.object(firm_news, "_get", lambda u: b'<rss><channel></channel></rss>'):
            self.assertEqual(firm_news.headlines(self.root, "Nobody")["status"], "none")
        cache = json.loads((self.root / "firm-news.json").read_text())
        self.assertEqual(cache["nobody"]["items"], [])
        self.assertEqual(firm_news.headlines(self.root, "Nobody")["status"], "none")  # from cache, no fetch
        self.assertEqual(self.calls, [])
        cache["nobody"]["at"] = time.time() - 7 * 3600
        (self.root / "firm-news.json").write_text(json.dumps(cache))
        self.assertEqual(firm_news.headlines(self.root, "Nobody")["status"], "found")  # refetched (fixture)

    def test_offline_is_not_cached(self):
        def boom(url):
            raise OSError("down")
        with mock.patch.object(firm_news, "_get", boom):
            self.assertEqual(firm_news.headlines(self.root, "Example Capital")["status"], "offline")
        self.assertFalse((self.root / "firm-news.json").exists())

    def test_fetch_false_never_fetches(self):
        self.assertEqual(firm_news.headlines(self.root, "Example Capital", fetch=False), {"status": "none", "items": []})
        self.assertEqual(self.calls, [])

    def test_no_news_env_is_offline(self):
        with mock.patch.dict("os.environ", {"HANDSOFF_NO_NEWS": "1"}):
            with self.assertRaises(OSError):
                REAL_GET("https://news.google.com/rss/search?q=x")
            with mock.patch.object(firm_news, "_get", REAL_GET):
                self.assertEqual(firm_news.headlines(self.root, "Example Capital")["status"], "offline")

    def test_only_google_news_addresses(self):
        with self.assertRaises(ValueError):
            REAL_GET("https://evil.example.test/rss")

    def test_empty_name(self):
        self.assertEqual(firm_news.headlines(self.root, "  ")["status"], "none")
        self.assertEqual(self.calls, [])


if __name__ == "__main__":
    unittest.main()
