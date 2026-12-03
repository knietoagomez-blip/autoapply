"""T16 / T13: firm descriptions and websites from Wikipedia (firm_info.py). Offline: every reply is a fixture
shaped like the real REST summary / search / Wikidata replies."""
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import firm_info


def summary(title, desc, extract, qid="Q1", kind="standard"):
    return {"type": kind, "title": title, "description": desc, "extract": extract, "wikibase_item": qid,
            "content_urls": {"desktop": {"page": "https://en.wikipedia.org/wiki/" + title.replace(" ", "_")}}}


PAGES = {
    "Evercore": summary("Evercore", "American investment banking firm",
                        "Evercore Inc. is a global independent investment banking advisory firm founded in 1995.", "Q5417176"),
    "Citadel": summary("Citadel", "Central military fortification of a town",
                       "A citadel is the most fortified area of a town or city.", "Q88291"),
    "Citadel (company)": None,
    "Citadel LLC": summary("Citadel LLC", "American multinational hedge fund",
                           "Citadel LLC is an American multinational hedge fund and financial services company.", "Q5122674"),
    "Mercury": summary("Mercury", "", "Mercury may refer to:", "Q2", kind="disambiguation"),
    "Mercury (company)": None,
    "Lazard": summary("Lazard", "Financial advisory and asset management firm", "Lazard Inc. is a financial advisory firm.", "Q1"),
    "Jane Street": summary("Jane Street", "American actress", "Jane Street is an actress born in 1970.", "Q9"),
    "Jane Street (company)": None,
    "Jane Street Capital": summary("Jane Street Capital", "American trading firm",
                                   "Jane Street Capital is a quantitative trading firm.", "Q6153408"),
}
SEARCH = {"Citadel company": ["Citadel LLC", "Citadel Securities"], "Mercury company": ["Mercury Records"],
          "Jane Street company": ["Jane Street Capital"]}
WIKIDATA = {"Q5417176": "https://www.evercore.com", "Q5122674": "https://www.citadel.com/", "Q6153408": "https://www.janestreet.com/"}


def fake_get(url):
    from urllib.parse import unquote, urlsplit, parse_qs
    p = urlsplit(url)
    if p.path.startswith("/api/rest_v1/page/summary/"):
        return PAGES.get(unquote(p.path.rsplit("/", 1)[1]).replace("_", " "))
    if p.path == "/w/api.php":
        q = parse_qs(p.query)["srsearch"][0]
        return {"query": {"search": [{"title": t} for t in SEARCH.get(q, [])]}}
    if "Special:EntityData" in p.path:
        qid = p.path.rsplit("/", 1)[1][:-5]
        site = WIKIDATA.get(qid)
        claims = {"P856": [{"rank": "normal", "mainsnak": {"datavalue": {"value": site}}}]} if site else {}
        return {"entities": {qid: {"claims": claims}}}
    raise AssertionError(url)


class Lookup(unittest.TestCase):
    def setUp(self):
        self.calls = []
        p = mock.patch.object(firm_info, "_get_json", lambda u: (self.calls.append(u), fake_get(u))[1])
        p.start()
        self.addCleanup(p.stop)

    def test_direct_company_page(self):
        got = firm_info.lookup("Evercore")
        self.assertEqual(got["title"], "Evercore")
        self.assertEqual(got["website"], "https://www.evercore.com")
        self.assertIn("investment banking", got["extract"])

    def test_skips_a_page_about_something_else(self):
        got = firm_info.lookup("Citadel")
        self.assertEqual(got["title"], "Citadel LLC")
        self.assertEqual(got["website"], "https://www.citadel.com/")
        self.assertEqual(firm_info.lookup("Jane Street")["title"], "Jane Street Capital")

    def test_disambiguation_and_no_company_page(self):
        self.assertIsNone(firm_info.lookup("Mercury"))

    def test_only_wikipedia_and_wikidata_with_the_firm_name(self):
        firm_info.lookup("Citadel | Investing")
        self.assertTrue(self.calls)
        for u in self.calls:
            self.assertTrue(u.startswith(("https://en.wikipedia.org/", "https://www.wikidata.org/")), u)
        self.assertNotIn("Investing", " ".join(self.calls))

    def test_real_fetcher_refuses_other_hosts(self):
        self.addCleanup(mock.patch.stopall)
        mock.patch.stopall()
        with self.assertRaises(ValueError):
            firm_info._get_json("https://example.com/x")


class Cache(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.n = 0

        def get(u):
            self.n += 1
            return fake_get(u)
        p = mock.patch.object(firm_info, "_get_json", get)
        p.start()
        self.addCleanup(p.stop)

    def test_cached_hit_and_miss(self):
        self.assertTrue(firm_info.info(self.root, "Evercore")["found"])
        n = self.n
        self.assertEqual(firm_info.website(self.root, "Evercore Inc."), "https://www.evercore.com")
        self.assertEqual(self.n, n)  # served from the cache
        self.assertFalse(firm_info.info(self.root, "Mercury")["found"])
        self.assertIsNone(firm_info.info(self.root, "Lazard", fetch=False))
        data = json.loads((self.root / firm_info.CACHE_NAME).read_text())
        data["evercore"]["at"] = time.time() - (firm_info.HIT_DAYS + 1) * 86400
        (self.root / firm_info.CACHE_NAME).write_text(json.dumps(data))
        self.assertIsNone(firm_info.cached(self.root, "Evercore"))

    def test_network_trouble_is_not_cached(self):
        with mock.patch.object(firm_info, "_get_json", side_effect=OSError("down")):
            self.assertIsNone(firm_info.info(self.root, "Evercore"))
        self.assertIsNone(firm_info.cached(self.root, "Evercore"))


class Routes(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        (root / "profiles" / "tester").mkdir(parents=True)
        self.web = mock.Mock(DATA_ROOT=root, folder=lambda name: root / "profiles" / name)
        p = mock.patch.object(firm_info, "_get_json", fake_get)
        p.start()
        self.addCleanup(p.stop)

    def test_wikipedia_then_own_text(self):
        j = firm_info.handle_get(self.web, "tester", {"firm": ["Evercore"], "fetch": ["0"]})
        self.assertEqual((j["status"], j["about"]), ("unknown", ""))
        j = firm_info.handle_get(self.web, "tester", {"firm": ["Evercore"]})
        self.assertEqual((j["status"], j["source"]), ("found", "wikipedia"))
        self.assertTrue(j["page"].startswith("https://en.wikipedia.org/"))
        j = firm_info.handle_post(self.web, "tester", {"firm": "Evercore", "about": "Boutique I like."})
        self.assertEqual((j["about"], j["source"]), ("Boutique I like.", "you"))
        f = self.web.folder("tester") / firm_info.ABOUT_NAME
        self.assertEqual(f.stat().st_mode & 0o777, 0o600)
        j = firm_info.handle_post(self.web, "tester", {"firm": "Evercore", "about": ""})
        self.assertEqual(j["source"], "wikipedia")
        j = firm_info.handle_get(self.web, "tester", {"firm": ["Mercury"]})
        self.assertEqual((j["status"], j["about"]), ("none", ""))

    def test_bad_input(self):
        with self.assertRaises(ValueError):
            firm_info.handle_get(self.web, "tester", {"firm": [""]})
        with self.assertRaises(ValueError):
            firm_info.handle_post(self.web, "tester", {"firm": "X", "about": "x" * 3000})


if __name__ == "__main__":
    unittest.main()
