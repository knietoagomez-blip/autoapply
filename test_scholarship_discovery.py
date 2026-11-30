"""Scholarships Phase 2: discovery on scholarshipamerica.org. No live network: a fake sender serves pages built
from tests/fixtures/scholarship_america (the real page structure, made-up text), and real sockets are blocked."""
import ast
import contextlib
import io
import json
import socket
import sqlite3
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest import mock

import discover_scholarships as cli
import program_guard
import scholarship_america as sa
import scholarship_discovery as discovery
import scholarships
import verify_programs as vp

REPO = Path(__file__).resolve().parent
FIX = REPO / "tests" / "fixtures" / "scholarship_america"
BASE = "https://scholarshipamerica.org/scholarship/"
NS = "http://www.sitemaps.org/schemas/sitemap/0.9"
TODAY = date(2026, 12, 1)
_patches = []


def setUpModule():
    def no_network(*a, **k):
        raise AssertionError("a test tried to use the network")
    for name in ("getaddrinfo", "create_connection"):
        p = mock.patch.object(socket, name, no_network)
        p.start()
        _patches.append(p)


def tearDownModule():
    for p in _patches:
        p.stop()


def html(title="Example Open Scholarship", status="Open", deadline="January 15, 2027 3:00 PM CT", award="$5,000",
         banner=None, banner_note="", eligibility="Be an invented student who shows financial need.",
         awards_text="Awards are not renewable.", requirements="One online recommendation form must be sent for you.",
         info_deadline=None):
    closed = status == "Closed"
    if banner is None:
        banner = ('Applications Currently <span class="mgpb-application-banner__closed">Closed</span>' if closed
                  else f"Applications Open - Deadline {deadline}")
    info = deadline if info_deadline is None else info_deadline
    parts = {
        "TITLE": title, "BANNER": banner, "BANNER_NOTE": banner_note, "AWARD": award,
        "STATUS": f'<span class="scholarship-content__status">{status}</span>' if status else "",
        "ASIDE_DEADLINE": "" if closed or not deadline else
        f'<p class="scholarship-content__deadline"><span class="deadline">Deadline</span>\n{deadline}\t\t</p>',
        "INFO_DEADLINE": "" if closed or not info else f"<dt><span></span> Deadline </dt><dd>{info}</dd>",
        "ELIGIBILITY": eligibility, "AWARDS_TEXT": awards_text,
        "REQUIREMENTS": "" if not requirements else
        '<div class="scholarship-content__requirements" id="requirements"><h2 class="scholarship-content__heading">'
        f"Requirements</h2><ul><li>A transcript.</li><li>{requirements}</li></ul></div>",
    }
    out = (FIX / "page.html").read_text(encoding="utf-8")
    for k, v in parts.items():
        out = out.replace("{{%s}}" % k, v)
    return out


def sitemap(pages):
    body = "".join(f"<url><loc>{u}</loc><lastmod>{m}</lastmod></url>" for u, m in pages.items())
    return f'<?xml version="1.0"?><urlset xmlns="{NS}">{body}</urlset>'


def parse(**kw):
    return sa.parse_page(html(**kw), BASE + "example-open/", TODAY)


class ParserTests(unittest.TestCase):
    def test_open_page(self):
        f, warnings = parse()
        self.assertEqual(warnings, [])
        self.assertEqual((f["name"], f["organization"], f["status"], f["deadline"], f["award_min"], f["award_max"],
                          f["award_type"], f["renewable"], f["need_based"], f["priority"], f["last_verified"]),
                         ("Example Open Scholarship", "Scholarship America", "open", "2027-01-15", "5000", "5000",
                          "cash", "no", "yes", "needs_my_check", "2026-12-01"))
        self.assertEqual(f["eligibility"].split("\n"),
                         ["Applicants must:", "• Be an invented student who shows financial need.",
                          "• Study widgets at an invented college.", "Institutions: Four-Year University",
                          "State/Territory: National"])
        self.assertEqual(f["recommendations"], "One online recommendation form must be sent for you.")
        self.assertEqual(f["notes"], "Award (as listed): $5,000\nDeadline (as listed): January 15, 2027 3:00 PM CT")
        for noise in ("999,999", "2030", "help@example.com", "Jump To", "apply.example.com", "Sign Up"):
            self.assertNotIn(noise, json.dumps(f))
        self.assertEqual(scholarships.check_row({**f, "cycle_year": "2027"}), [])

    def test_award_wording(self):
        for listed, want in (("$10,000", ("10000", "10000")), ("$5,000 - $10,000", ("5000", "10000")),
                             ("$2,500 – $5,000", ("2500", "5000")), ("$2000", ("2000", "2000")),
                             ("TBD", ("", "")), ("Varies", ("", "")), ("Up to $3,000", ("", "3000")),
                             ("$2,500 Renewable up to 3 years", ("2500", "2500"))):
            with self.subTest(listed=listed):
                f, _ = parse(award=listed, awards_text="")
                self.assertEqual((f["award_min"], f["award_max"]), want)
                self.assertIn(f"Award (as listed): {listed}", f["notes"])
                self.assertEqual(scholarships.check_row({**f, "cycle_year": "2027"}), [])

    def test_renewable_and_need(self):
        got = lambda **kw: parse(**kw)[0]
        self.assertEqual(got(award="$2,500 Renewable up to 3 years", awards_text="")["renewable"], "yes")
        self.assertEqual(got(awards_text="Awards are renewable for three years.")["renewable"], "yes")
        self.assertEqual(got(awards_text="This award is non-renewable.")["renewable"], "no")
        self.assertEqual(got(awards_text="The top award is renewable. Others are not renewable.")["renewable"], "")
        self.assertEqual(got(awards_text="A one-time deferral is allowed.")["renewable"], "")
        self.assertEqual(got(awards_text="Financial need is not considered.", eligibility="Be a student.")["need_based"], "no")
        self.assertEqual(got(awards_text="", eligibility="Be a student.")["need_based"], "")

    def test_deadlines_are_never_guessed(self):
        f, w = parse(info_deadline="February 1, 2027")
        self.assertEqual(f["deadline"], "Needs Verification")
        self.assertIn("different deadline dates", w[0])
        self.assertIn("February 1, 2027", f["notes"])
        for text in ("January 15", "TBD", "February 30, 2027", ""):
            self.assertEqual(parse(deadline=text)[0]["deadline"], "Needs Verification", text)
        self.assertEqual(parse(deadline="Rolling")[0]["deadline"], "rolling")
        closed, _ = parse(status="Closed", banner_note="<h3>Closed. Dates for the 2026 program were March 1, 2026.</h3>",
                          banner="Applications Closed - Deadline March 1, 2026")
        self.assertEqual((closed["status"], closed["deadline"], closed["priority"]),
                         ("closed_monitor", "Needs Verification", "monitor"))
        self.assertIn("2026 program", closed["notes"])

    def test_statuses_and_pages_that_arent_understood(self):
        self.assertEqual(parse(status="Coming Soon")[0]["status"], "opening_soon")
        self.assertTrue(parse(banner="Applications Currently Closed")[1])
        for kw, word in (({"status": "Paused"}, "unknown status"), ({"status": ""}, "no status")):
            with self.assertRaisesRegex(sa.Layout, word):
                parse(**kw)
        with self.assertRaisesRegex(sa.Layout, "no scholarship title"):
            sa.parse_page("<html><body><h1>Not found</h1></body></html>", BASE + "x/", TODAY)

    def test_missing_sections_stay_blank_and_text_is_safe(self):
        f, _ = parse(requirements="", title="=HYPERLINK(1)")
        self.assertEqual(f["recommendations"], "")
        self.assertEqual(f["name"], "'=HYPERLINK(1)")
        f, _ = parse(eligibility="word " * 3000)
        self.assertLess(len(f["eligibility"]), sa.LONG + 40)
        sa.tree("<div>" * 5000 + "x" + "</span>" * 50)  # deep and broken markup doesn't crash

    def test_sitemap(self):
        pages, ignored = sa.parse_sitemap((FIX / "sitemap.xml").read_text(encoding="utf-8"))
        self.assertEqual(sorted(pages), [BASE + "example-closed/", BASE + "example-open/"])
        self.assertEqual(len(ignored), 3)
        for bad in ('<!DOCTYPE x [<!ENTITY a "b">]><urlset/>', "<html></html>", "not xml", sitemap({})):
            with self.assertRaises(sa.Layout):
                sa.parse_sitemap(bad)


class Site:
    """The fake website. pages: {slug: {"lastmod": ..., "kw": html() arguments}}."""

    def __init__(self):
        self.pages = {"a": {"lastmod": "2026-11-01", "kw": {"title": "Example A"}},
                      "b": {"lastmod": "2026-11-01", "kw": {"title": "Example B", "status": "Closed"}}}
        self.override, self.asked, self.slept, self.now, self.clock_now = {}, [], [], datetime(2026, 12, 1, 9), 0.0

    def send(self, host, target, ip):
        url = f"https://{host}{target}"
        self.asked.append(url)
        if url in self.override:
            got = self.override[url]
            if isinstance(got, BaseException):
                raise got
            return got
        path = target.lstrip("/")
        if path == "robots.txt":
            return 200, {"content-type": "text/plain"}, (FIX / "robots.txt").read_bytes()
        xml = {"content-type": "text/xml; charset=UTF-8"}
        listed = {BASE + s + "/": p["lastmod"] for s, p in sorted(self.pages.items())}
        half = len(listed) // 2 or 1
        if path == "scholarship-sitemap.xml":
            return 200, xml, sitemap(dict(list(listed.items())[:half])).encode()
        if path == "scholarship-sitemap2.xml":
            return 200, xml, sitemap(dict(list(listed.items())[half:]) or dict(list(listed.items())[:1])).encode()
        slug = path.removeprefix("scholarship/").strip("/")
        if slug in self.pages:
            return 200, {"content-type": "text/html; charset=utf-8"}, html(**self.pages[slug]["kw"]).encode()
        return 404, {}, b""

    def sleep(self, s):
        self.slept.append(s)
        self.clock_now += s

    def fetcher(self):
        return vp.Fetcher(send=self.send, resolve=lambda host: ["93.184.216.34"], sleep=self.sleep,
                          clock=lambda: self.clock_now)

    def pages_asked(self):
        return [u.removeprefix(BASE).strip("/") for u in self.asked if u.startswith(BASE)]


class Case(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)
        self.db = self.dir / "data" / "programs.db"
        self.site = Site()
        self.said = []

    def crawl(self, **kw):
        self.site.asked.clear()
        return discovery.crawl(self.db, fetcher=self.site.fetcher(), now=lambda: self.site.now,
                               say=self.said.append, **kw)

    def sync(self, profile="tester", **kw):
        return discovery.sync_queue(self.db, profile, now=lambda: self.site.now, **kw)

    def run_both(self, **kw):
        out = self.crawl(**kw)
        self.sync()
        return out

    def later(self, days):
        self.site.now += timedelta(days=days)

    def items(self, state="pending", profile="tester"):
        return discovery.queue_items(self.db, profile, state)

    def sql(self, query):
        con = sqlite3.connect(self.db)
        try:
            return con.execute(query).fetchall()
        finally:
            con.close()


class CrawlTests(Case):
    def test_first_run_then_only_new_changed_and_weekly(self):
        out = self.crawl()
        self.assertEqual((out["fetched"], out["new"], out["requests"], out["stopped"]), (2, 2, 5, ""))
        self.assertEqual(self.sql("SELECT url, lastmod, fetched_lastmod FROM discovery_pages ORDER BY url"),
                         [(BASE + "a/", "2026-11-01", "2026-11-01"), (BASE + "b/", "2026-11-01", "2026-11-01")])
        self.later(1)
        self.assertEqual((self.crawl()["fetched"], self.site.pages_asked()), (0, []))
        self.site.pages["b"]["lastmod"] = "2026-12-02"
        self.site.pages["c"] = {"lastmod": "2026-12-02", "kw": {"title": "Example C"}}
        self.later(1)
        self.assertEqual(self.crawl()["due"], {"new": 1, "changed": 1})
        self.assertEqual(self.site.pages_asked(), ["c", "b"])  # new first
        self.later(6)  # a was last read 8 days ago, b and c 6
        self.assertEqual(self.crawl()["due"], {"weekly": 1})
        self.assertEqual(self.site.pages_asked(), ["a"])

    def test_three_seconds_between_requests_and_a_longer_crawl_delay_wins(self):
        self.crawl()
        self.assertEqual(self.site.slept, [3.0] * 4)
        self.site.slept.clear()
        self.site.override["https://scholarshipamerica.org/robots.txt"] = (
            200, {"content-type": "text/plain"}, b"User-agent: *\nCrawl-delay: 10\nDisallow:\n")
        self.later(8)
        self.crawl()
        self.assertEqual(self.site.slept, [10.0] * 4)

    def test_daily_cap_counts_every_request_and_the_rest_waits(self):
        self.site.pages = {f"p{i}": {"lastmod": "1", "kw": {"title": f"Example {i}"}} for i in range(6)}
        out = self.crawl(cap=5)
        self.assertEqual((out["requests"], out["fetched"], len(self.site.asked)), (5, 2, 5))
        self.assertIn("daily cap", out["stopped"])
        out = self.crawl(cap=5)
        self.assertEqual((out["requests"], self.site.asked), (0, []))
        self.later(1)
        self.assertEqual(self.crawl(cap=50)["fetched"], 4)
        self.assertEqual(self.site.pages_asked(), ["p2", "p3", "p4", "p5"])
        for bad in (0, discovery.MAX_CAP + 1):
            with self.assertRaises(ValueError):
                self.crawl(cap=bad)

    def test_a_stopped_run_resumes_and_the_count_is_kept(self):
        self.site.override[BASE + "b/"] = KeyboardInterrupt()
        with self.assertRaises(KeyboardInterrupt):
            self.crawl()
        self.assertEqual(self.sql("SELECT n FROM discovery_requests"), [(5,)])  # counted before it was sent
        self.assertFalse((self.db.parent / "discovery.lock").exists())
        self.site.override.clear()
        (self.db.parent / "discovery.lock").write_text("999999999")  # left by a run that died
        self.crawl()
        self.assertEqual(self.site.pages_asked(), ["b"])

    def test_only_one_run_at_a_time(self):
        with discovery.run_lock(self.db):
            with self.assertRaisesRegex(discovery.Halt, "another discovery run"):
                self.crawl()
        self.assertEqual(self.site.asked, [])

    def test_failures_are_logged_and_retried_later(self):
        self.site.override[BASE + "a/"] = (500, {}, b"")
        out = self.crawl()
        self.assertEqual((out["fetched"], out["failures"], out["stopped"]), (1, 1, ""))
        self.assertEqual([(f["stage"], f["url"], f["result"]) for f in discovery.failures(self.db, today=TODAY)],
                         [("page", BASE + "a/", "fetch failed: HTTP 500")])
        self.assertIn("FAILED", "\n".join(self.said))
        self.crawl()
        self.assertEqual(self.site.pages_asked(), [])  # backs off
        self.later(1)
        self.site.override.clear()
        self.assertEqual(self.crawl()["due"], {"retry": 1})
        self.assertEqual(self.sql("SELECT fails FROM discovery_pages WHERE url LIKE '%/a/'"), [(0,)])

    def stops(self, override, word, pages_asked):
        self.site.override.update(override)
        out = self.crawl()
        self.assertIn(word, out["stopped"])
        self.assertEqual(len(self.site.pages_asked()), pages_asked)
        self.assertTrue(discovery.failures(self.db, today=TODAY))
        return out

    def test_robots_disallow_or_unreadable_means_no_page(self):
        robots = "https://scholarshipamerica.org/robots.txt"
        self.stops({robots: (200, {"content-type": "text/plain"}, b"User-agent: *\nDisallow: /\n")}, "robots.txt", 0)
        self.assertEqual(self.site.asked, [robots])

    def test_unreadable_robots(self):
        self.stops({"https://scholarshipamerica.org/robots.txt": (503, {}, b"")}, "could not be read", 0)

    def test_429_stops_and_stays_quiet_for_a_day(self):
        self.stops({BASE + "a/": (429, {}, b"")}, "HTTP 429", 1)
        out = self.crawl()
        self.assertIn("slow down", out["stopped"])
        self.assertEqual(self.site.asked, [])
        self.later(2)
        self.site.override.clear()
        self.assertEqual(self.crawl()["stopped"], "")

    def test_bot_check_stops(self):
        wall = b"<html><body>Just a moment... checking your browser</body></html>"
        self.stops({BASE + "a/": (200, {"content-type": "text/html"}, wall)}, "CAPTCHA", 1)

    def test_two_server_errors_in_a_row_stop(self):
        self.site.pages = {s: {"lastmod": "1", "kw": {}} for s in "abcd"}
        self.stops({BASE + s + "/": (502, {}, b"") for s in "abcd"}, "server errors", 2)

    def test_changed_layout_stops_after_five(self):
        self.site.pages = {f"p{i}": {"lastmod": "1", "kw": {"status": ""}} for i in range(8)}
        self.stops({}, "reader needs an update", 5)
        self.assertEqual(self.sync(), 0)

    def test_redirects_never_leave_the_site_or_the_scholarship_pages(self):
        self.site.override[BASE + "a/"] = (301, {"location": "https://example.com/scholarship/a/"}, b"")
        self.site.override[BASE + "b/"] = (301, {"location": "/about/"}, b"")
        self.site.override["https://scholarshipamerica.org/about/"] = (200, {"content-type": "text/html"}, html().encode())
        out = self.crawl()
        self.assertEqual((out["fetched"], out["failures"]), (0, 2))
        self.assertFalse([u for u in self.site.asked if "example.com" in u])
        results = " ".join(f["result"] for f in discovery.failures(self.db, today=TODAY))
        self.assertIn("another site", results)
        self.assertIn("redirected away", results)

    def test_wrong_type_and_too_big_are_failures(self):
        self.site.override[BASE + "a/"] = (200, {"content-type": "application/pdf"}, b"%PDF")
        self.site.override[BASE + "b/"] = (200, {"content-type": "text/html"}, b"x" * (vp.MAX_BYTES + 1))
        self.assertEqual(self.crawl()["failures"], 2)

    def test_a_page_is_only_unlisted_when_both_sitemaps_were_read(self):
        self.run_both()
        del self.site.pages["a"]
        self.site.override["https://scholarshipamerica.org/scholarship-sitemap2.xml"] = (500, {}, b"")
        self.later(1)
        self.run_both()
        self.assertEqual(self.sql("SELECT SUM(listed) FROM discovery_pages"), [(2,)])
        self.site.override.clear()
        self.later(1)
        self.run_both()
        self.assertEqual(self.sql("SELECT listed FROM discovery_pages WHERE url LIKE '%/a/'"), [(0,)])
        self.assertEqual(self.items()[0]["note"], discovery.GONE)

    def test_dry_run_fetches_no_page_and_saves_nothing_about_pages(self):
        out = self.crawl(dry_run=True)
        self.assertEqual((out["requests"], out["due"], self.site.pages_asked()), (3, {"new": 2}, []))
        self.assertEqual(self.sql("SELECT COUNT(*) FROM discovery_pages"), [(0,)])
        self.assertEqual(self.sql("SELECT COUNT(*) FROM scholarship_queue"), [(0,)])
        self.assertEqual(self.sql("SELECT n FROM discovery_requests"), [(3,)])
        self.assertIn("would fetch (new)", "\n".join(self.said))

    def test_the_real_sender_names_itself_and_asks_only_over_https(self):
        with mock.patch.object(vp, "send", return_value=(200, {}, b"")) as send:
            discovery.network_send(sa.HOST, "/robots.txt", "93.184.216.34")
        self.assertEqual(send.call_args.kwargs["agent"], discovery.AGENT)
        self.assertTrue(all(u.startswith("https://scholarshipamerica.org/") for u in sa.SITEMAPS))


class QueueTests(Case):
    def csv_row(self, **kw):
        return {"organization": "Example Sponsor", "name": "Example A", "cycle_year": "2027", "url": BASE + "a/",
                "source_url": "", "award_min": "", "award_max": "", "award_type": "cash", "renewable": "",
                "need_based": "", "recommendations": "", "eligibility": "mine", "notes": "", "deadline": "2027-01-15",
                "status": "open", "priority": "apply_now", "last_verified": "", **kw}

    def import_csv(self, *recs):
        import csv
        path = self.dir / "s.csv"
        with open(path, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=scholarships.COLUMNS)
            w.writeheader()
            w.writerows(recs)
        return scholarships.import_file(self.db, "tester", path)

    def mine(self):
        return scholarships.list_rows(self.db, "tester")

    def change(self, slug="a", days=1, **kw):
        self.site.pages[slug]["kw"].update(kw)
        self.site.pages[slug]["lastmod"] = (self.site.now + timedelta(days=days)).isoformat()
        self.later(days)
        self.run_both()

    def test_finds_wait_in_the_queue_and_reach_no_list(self):
        self.run_both()
        self.assertEqual([(i["kind"], i["proposal"]["name"]) for i in self.items()], [("new", "Example A")])
        self.assertEqual(self.mine(), [])
        self.assertFalse(list(self.dir.rglob("tracker.csv")))
        self.sync()
        self.assertEqual(len(self.items()), 1)

    def test_include_closed_and_a_closed_page_that_opens(self):
        self.crawl()
        self.assertEqual(self.sync("all", include_closed=True), 2)
        self.sync()
        self.change("b", status="Open")
        self.assertEqual([i["proposal"]["name"] for i in self.items()], ["Example A", "Example B"])

    def test_accept_writes_one_scholarship_that_a_csv_import_leaves_alone(self):
        self.run_both()
        item = self.items()[0]
        got = discovery.accept(self.db, "tester", item["id"], organization="Example Sponsor Inc")
        self.assertEqual(got["year"], 2027)
        [row] = self.mine()
        self.assertEqual((row["organization"], row["name"], row["source_file"], row["cycles"][0]["my_status"],
                          row["cycles"][0]["deadline"]),
                         ("Example Sponsor Inc", "Example A", discovery.MARK, "not_started", "2027-01-15"))
        with self.assertRaisesRegex(ValueError, "isn't waiting"):
            discovery.accept(self.db, "tester", item["id"])
        out = self.import_csv(self.csv_row(organization="Example Other", name="Example Z", url="https://example.com/z"))
        self.assertEqual(out["flagged_missing"], 0)
        row = next(r for r in self.mine() if r["name"] == "Example A")
        self.assertFalse(row["missing_from_latest_import"] or row["cycles"][0]["missing_from_latest_import"])

    def test_a_changed_page_comes_back_and_my_fields_are_kept(self):
        self.run_both()
        discovery.accept(self.db, "tester", self.items()[0]["id"])
        cid = self.mine()[0]["cycles"][0]["id"]
        scholarships.annotate(self.db, "tester", cid, my_status="in_progress", my_notes="mine")
        self.later(8)
        self.run_both()  # re-read, nothing changed: nothing to review
        self.assertEqual(self.items(), [])
        self.change(deadline="February 1, 2027", award="$7,000")
        [item] = self.items()
        self.assertEqual(item["kind"], "update")
        self.assertEqual(sorted(item["changed"]), ["award_max", "award_min", "deadline", "notes"])
        self.assertEqual(self.mine()[0]["award_max"], "5000")  # untouched until accepted
        discovery.accept(self.db, "tester", item["id"])
        [row] = self.mine()
        c = row["cycles"][0]
        self.assertEqual((row["award_max"], c["deadline"], c["my_status"], c["my_notes"], c["priority"], c["year"]),
                         ("7000", "2027-02-01", "in_progress", "mine", "needs_my_check", 2027))

    def test_closing_never_erases_the_date_and_a_new_cycle_needs_a_year(self):
        self.run_both()
        discovery.accept(self.db, "tester", self.items()[0]["id"])
        self.change(status="Closed")
        discovery.accept(self.db, "tester", self.items()[0]["id"])
        c = self.mine()[0]["cycles"][0]
        self.assertEqual((c["status"], c["deadline"]), ("closed_monitor", "2027-01-15"))
        self.change(status="Open", deadline="January 14, 2028")
        item = self.items()[0]
        with self.assertRaisesRegex(ValueError, "--year"):
            discovery.accept(self.db, "tester", item["id"])
        discovery.accept(self.db, "tester", item["id"], year=2028)
        new, old = self.mine()[0]["cycles"]
        self.assertEqual((new["year"], new["deadline"], old["year"], old["deadline"]),
                         (2028, "2028-01-14", 2027, "2027-01-15"))

    def test_already_on_my_list_shows_only_later_changes(self):
        self.import_csv(self.csv_row(url=BASE + "a/?utm_source=x"))
        self.run_both()
        self.assertEqual(self.items(), [])
        self.assertEqual(len(self.items("in_list")), 1)
        self.change(deadline="January 20, 2027")
        [item] = self.items()
        self.assertEqual(item["kind"], "update")
        discovery.decide(self.db, "tester", item["id"], "reject")  # keep my list as it is
        self.assertEqual(self.mine()[0]["cycles"][0]["deadline"], "2027-01-15")
        self.sync()
        self.assertEqual(self.items(), [])

    def test_added_by_hand_while_waiting(self):
        self.run_both()
        self.import_csv(self.csv_row())
        self.assertEqual(self.sync(), 0)

    def test_same_name_is_flagged_and_an_exact_match_refused(self):
        self.import_csv(self.csv_row(organization="Scholarship America", url="https://example.com/other"))
        self.run_both()
        [item] = self.items()
        self.assertIn("maybe already in your list", item["note"])
        with self.assertRaisesRegex(ValueError, "already has"):
            discovery.accept(self.db, "tester", item["id"])
        self.assertEqual((len(self.mine()), len(self.items())), (1, 1))

    def test_rejected_returns_only_if_reopened_or_redated_and_ignored_never(self):
        self.run_both()
        discovery.decide(self.db, "tester", self.items()[0]["id"], "reject")
        self.change(award="$9,000")
        self.assertEqual(self.items(), [])
        self.change(deadline="March 3, 2027", info_deadline="March 3, 2027")
        self.assertEqual(len(self.items()), 1)
        discovery.decide(self.db, "tester", self.items()[0]["id"], "reject")
        self.change(status="Closed")
        self.change(status="Open")
        self.assertEqual(len(self.items()), 1)
        discovery.decide(self.db, "tester", self.items()[0]["id"], "ignore")
        self.change(status="Closed")
        self.change(status="Open", deadline="April 4, 2027", info_deadline="April 4, 2027")
        self.assertEqual((self.items(), len(self.items("ignored"))), ([], 1))

    def test_each_person_has_their_own_queue(self):
        self.run_both()
        self.sync("other")
        item = self.items()[0]
        for call in (lambda: discovery.accept(self.db, "other", item["id"]),
                     lambda: discovery.decide(self.db, "other", item["id"], "ignore"),
                     lambda: discovery.get_item(self.db, "other", item["id"])):
            with self.assertRaises(KeyError):
                call()
        discovery.accept(self.db, "tester", item["id"])
        self.assertEqual(len(self.items(profile="other")), 1)
        self.assertEqual(scholarships.list_rows(self.db, "other"), [])

    def test_apply_guard_refuses_queued_links(self):
        self.run_both()
        known = program_guard.links(self.db)
        self.assertTrue(program_guard.is_program(BASE + "a/?utm_source=linkedin", known))
        self.assertFalse(program_guard.is_program(BASE + "zzz/", known))


class CliTests(Case):
    def run_cli(self, *args, fetcher=None):
        out = io.StringIO()
        with mock.patch.object(cli, "pick_profile", lambda given: given or "tester"), contextlib.redirect_stdout(out):
            code = cli.main(["--db", str(self.db), "--profile", "tester", *args], fetcher=fetcher)
        return code, out.getvalue()

    def test_run_review_and_exit_codes(self):
        code, out = self.run_cli("run", "--dry-run", fetcher=self.site.fetcher())
        self.assertEqual(code, 0, out)
        self.assertIn("DRY RUN", out)
        self.assertEqual(self.run_cli("queue")[1].strip(), "Nothing waiting for review.")
        code, out = self.run_cli("run", fetcher=self.site.fetcher())
        self.assertEqual(code, 0, out)
        self.assertIn("1 waiting for your review", out)
        item = self.items()[0]["id"]
        self.assertIn("Example A", self.run_cli("queue")[1])
        self.assertIn("eligibility:", self.run_cli("show", str(item))[1])
        self.assertEqual(self.run_cli("accept", str(item), "--year", "99")[0], 2)
        self.assertEqual(self.run_cli("accept", str(item))[0], 0)
        self.assertEqual(self.run_cli("reject", str(item))[0], 2)
        self.assertEqual(self.run_cli("show", "999")[0], 2)
        self.assertEqual(self.run_cli("failures")[0], 0)

    def test_parse_is_offline(self):
        f = self.dir / "saved.html"
        f.write_text(html(), encoding="utf-8")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["parse", str(f)]), 0)
        self.assertEqual(json.loads(out.getvalue())["fields"]["deadline"], "2027-01-15")


class SafetyTests(unittest.TestCase):
    MINE = {"scholarship_america.py", "scholarship_discovery.py", "discover_scholarships.py"}

    def imports(self, path):
        tree = ast.parse(Path(path).read_text(encoding="utf-8"))
        names = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        return names | {n.module.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}

    def test_nothing_else_imports_discovery(self):
        modules = {Path(f).stem for f in self.MINE}
        for f in sorted(REPO.glob("*.py")):
            if f.name not in self.MINE and not f.name.startswith("test_"):
                self.assertFalse(modules & self.imports(f), f.name)

    def test_discovery_has_no_way_to_apply_or_click(self):
        for name in self.MINE:
            got = self.imports(REPO / name)
            self.assertFalse(got & {"apply", "tracker", "paths", "generic", "workday", "playwright", "subprocess"}, name)
            src = (REPO / name).read_text(encoding="utf-8")
            for word in ("render(", ".post(", '"POST"', "tracker.csv\", "):
                self.assertNotIn(word, src, (name, word))

    def test_fixtures_are_made_up(self):
        text = "".join(f.read_text(encoding="utf-8") for f in FIX.iterdir())
        for word in ("@scholarshipamerica.org", "saiapply.org", "eepurl.com"):  # only on real pages
            self.assertNotIn(word, text)


if __name__ == "__main__":
    unittest.main()
