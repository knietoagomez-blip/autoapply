"""T38: firm logos. Letter tiles by default, opt-in site icons fetched by the local server from the firm's own site.
No test touches the internet: downloads go to a local stub server."""
import http.server
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

from playwright.sync_api import sync_playwright

import logos
import webext
from test_approval import Base, row

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
ICO = b"\x00\x00\x01\x00" + b"\x00" * 64
WEBP = b"RIFF\x00\x00\x00\x00WEBP" + b"\x00" * 16
GIF = b"GIF89a" + b"\x00" * 16
JPG = b"\xff\xd8\xff\xe0" + b"\x00" * 16
SVG = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'

# what the stub serves, by the Host header the downloader sends: {host: {path: (status, body, headers)}}
SITES = {
    "ok.test": {"/favicon.ico": (200, ICO, {})},
    "touch.test": {"/apple-touch-icon.png": (200, PNG, {}), "/favicon.ico": (200, ICO, {})},
    "big.test": {"/favicon.ico": (200, PNG + b"\x00" * (300 * 1024), {})},
    "svg.test": {"/apple-touch-icon.png": (200, SVG, {"Content-Type": "image/png"}), "/favicon.ico": (200, SVG, {})},
    "html.test": {"/favicon.ico": (200, b"<html>not an icon</html>", {"Content-Type": "image/x-icon"})},
    "other.test": {"/favicon.ico": (302, b"", {"Location": "https://evil.test/favicon.ico"})},
    "plain.test": {"/favicon.ico": (302, b"", {"Location": "http://plain.test/favicon.ico"})},
    "www.test": {"/favicon.ico": (302, b"", {"Location": "https://www.www.test/i.png"})},
    "www.www.test": {"/i.png": (200, PNG, {})},
    "loop.test": {"/favicon.ico": (302, b"", {"Location": "https://loop.test/favicon.ico"})},
    "evil.test": {"/favicon.ico": (200, PNG, {})},
    "none.test": {},
}


class Stub(http.server.BaseHTTPRequestHandler):
    seen = []

    def do_GET(self):
        host = self.headers.get("Host", "")
        Stub.seen.append((host, self.path, dict(self.headers)))
        status, body, headers = SITES.get(host, {}).get(self.path, (404, b"", {}))
        self.send_response(status)
        for k, v in headers.items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


class NetTestCase(unittest.TestCase):
    """logos.py with its network and cache pointed at a stub server and a temp folder."""

    @classmethod
    def setUpClass(cls):
        cls.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Stub)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.port = cls.srv.server_address[1]

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def setUp(self):
        import http.client
        Stub.seen = []
        logos._urls.clear()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for p in (mock.patch.object(logos, "CACHE", Path(self.tmp.name) / "logo-cache"),
                  mock.patch.object(logos, "_resolve", lambda host: ["93.184.216.34"]),
                  mock.patch.object(logos, "_connect", lambda host, ip: http.client.HTTPConnection("127.0.0.1", self.port)),
                  mock.patch.object(logos.firm_info, "website", lambda root, firm, fetch=True: "")):  # never Wikipedia
            p.start()
            self.addCleanup(p.stop)


class DomainTests(unittest.TestCase):
    def test_registrable(self):
        for host, want in [("www.example.com", "example.com"), ("jobs.example.co.uk", "example.co.uk"), ("example.com", "example.com"),
                           ("higher.gs.com", "gs.com"), ("localhost", None), ("10.0.0.1", None), ("", None)]:
            self.assertEqual(logos.registrable(host), want, host)

    def test_curated_name_wins_and_matches_like_firm_limits(self):
        t = {"goldman sachs": "gs.com", "citi": "citigroup.com"}
        self.assertEqual(logos.domain_for("Goldman Sachs & Co. LLC", "https://x.linkedin.com/jobs/1", t), "gs.com")
        self.assertEqual(logos.domain_for("CITI", "", t), "citigroup.com")
        self.assertIsNone(logos.domain_for("Citizens Bank", "", t))  # a prefix of a word is not a match

    def test_own_site_host_is_used_but_job_boards_are_not(self):
        t = {}
        self.assertEqual(logos.domain_for("Acme", "https://careers.acme.co.uk/jobs/1?utm_source=linkedin.com", t), "acme.co.uk")
        self.assertEqual(logos.domain_for("Acme", "https://higher.gs.com/roles/1", t), "gs.com")
        for u in ("https://www.linkedin.com/jobs/view/1", "https://acme.wd1.myworkdayjobs.com/x/job/1",
                  "https://boards.greenhouse.io/acme/jobs/1", "https://jobs.lever.co/acme/1", "https://acme.icims.com/jobs/1",
                  "https://acme.fa.us2.oraclecloud.com/hcmUI/1", "https://acme.taleo.net/job/1", "https://acme.tal.net/vx/1",
                  "https://jobs.smartrecruiters.com/Acme/1", "import:abc123", "", "ftp://acme.com/x", "https://10.0.0.1/x"):
            self.assertIsNone(logos.domain_for("Acme", u, t), u)

    def test_the_curated_file_has_only_real_company_sites(self):
        t = logos.curated()
        self.assertGreaterEqual(len(t), 60)
        self.assertEqual(t["goldman sachs"], "gs.com")
        self.assertFalse([k for k, d in t.items() if logos.is_board(d)])


class SniffTests(unittest.TestCase):
    def test_types_come_from_the_first_bytes(self):
        for data, ext in [(PNG, "png"), (ICO, "ico"), (WEBP, "webp"), (GIF, "gif"), (JPG, "jpg")]:
            self.assertEqual(logos.sniff(data)[0], ext)
        for bad in (SVG, b"<html>", b"", b"\x00\x00\x02\x00cur"):
            self.assertIsNone(logos.sniff(bad))


class AddressTests(unittest.TestCase):
    def test_private_loopback_and_link_local_are_refused(self):
        for host in ("127.0.0.1", "10.1.2.3", "192.168.0.9", "169.254.169.254", "172.16.0.1", "0.0.0.0", "::1", "localhost"):
            with self.assertRaises(ValueError, msg=host):
                logos._resolve(host)

    def test_downloading_from_a_private_address_connects_to_nothing(self):
        with mock.patch.object(logos, "_connect", side_effect=AssertionError("connected")):
            self.assertIsNone(logos.download("127.0.0.1"))
            self.assertIsNone(logos.download("169.254.169.254"))


class DownloadTests(NetTestCase):
    def test_apple_touch_icon_first_then_favicon(self):
        self.assertEqual(logos.download("touch.test"), (PNG, "png"))
        self.assertEqual([s[1] for s in Stub.seen], ["/apple-touch-icon.png"])
        Stub.seen.clear()
        self.assertEqual(logos.download("ok.test"), (ICO, "ico"))
        self.assertEqual([(s[0], s[1]) for s in Stub.seen],
                         [("ok.test", "/apple-touch-icon.png"), ("www.ok.test", "/apple-touch-icon.png"),
                          ("ok.test", "/apple-touch-icon-precomposed.png"), ("www.ok.test", "/apple-touch-icon-precomposed.png"),
                          ("ok.test", "/"), ("www.ok.test", "/"), ("ok.test", "/favicon.ico")])

    def test_icon_named_by_the_home_page(self):
        SITES["page.test"] = {"/": (200, b'<html><head><link rel="icon" href="/s.png" sizes="16x16">'
                                         b'<link rel="icon" type="image/svg+xml" href="/i.svg">'
                                         b'<link rel="apple-touch-icon" href="https://cdn.evil.test/x.png">'
                                         b'<link rel="apple-touch-icon" href="/assets/big.png?v=2" sizes="192x192">', {}),
                              "/assets/big.png?v=2": (200, PNG, {})}
        self.assertEqual(logos.download("page.test"), (PNG, "png"))
        self.assertEqual(Stub.seen[-1][1], "/assets/big.png?v=2")
        self.assertNotIn("/i.svg", [s[1] for s in Stub.seen])
        self.assertEqual(logos.page_icons('<link href="/a.png" rel="shortcut icon">', "x.test"), [("x.test", "/a.png")])

    def test_nothing_about_the_user_is_sent(self):
        logos.download("ok.test")
        for host, path, headers in Stub.seen:
            low = {k.lower(): v for k, v in headers.items()}
            self.assertIn(host, ("ok.test", "www.ok.test"))
            self.assertEqual(low["user-agent"], "HandsOff/1.0")
            for banned in ("cookie", "referer", "authorization", "x-token"):
                self.assertNotIn(banned, low)

    def test_refused_files(self):
        for host in ("big.test", "svg.test", "html.test", "none.test"):
            self.assertIsNone(logos.download(host), host)

    def test_size_cap_is_256_kb(self):
        SITES["edge.test"] = {"/favicon.ico": (200, PNG + b"\x00" * (logos.MAX_BYTES - len(PNG)), {})}
        self.assertIsNotNone(logos.download("edge.test"))
        SITES["edge.test"] = {"/favicon.ico": (200, PNG + b"\x00" * (logos.MAX_BYTES - len(PNG) + 1), {})}
        self.assertIsNone(logos.download("edge.test"))

    def test_redirects(self):
        self.assertIsNone(logos.download("other.test"))   # to another domain
        self.assertNotIn("evil.test", [s[0] for s in Stub.seen])
        self.assertIsNone(logos.download("plain.test"))   # to http
        self.assertIsNone(logos.download("loop.test"))    # never ends
        self.assertEqual(len([s for s in Stub.seen if s[0] == "loop.test" and s[1] == "/favicon.ico"]), logos.MAX_REDIRECTS + 1)
        Stub.seen.clear()
        self.assertEqual(logos.download("www.test"), (PNG, "png"))  # to a name under the same domain


class CacheTests(NetTestCase):
    def test_hit_is_cached_and_served_without_fetching(self):
        self.assertEqual(logos.icon("ok.test"), (ICO, "ico"))
        n = len(Stub.seen)
        self.assertEqual(logos.icon("ok.test"), (ICO, "ico"))
        self.assertEqual(len(Stub.seen), n)
        self.assertEqual(logos.icon("ok.test", fetch=False), (ICO, "ico"))

    def test_fetch_off_never_connects(self):
        self.assertIsNone(logos.icon("ok.test", fetch=False))
        self.assertEqual(Stub.seen, [])
        self.assertFalse(logos.CACHE.exists())

    def test_a_miss_is_remembered_for_a_week_then_tried_again(self):
        self.assertIsNone(logos.icon("none.test"))
        n = len(Stub.seen)
        self.assertGreater(n, 0)
        self.assertIsNone(logos.icon("none.test"))
        self.assertEqual(len(Stub.seen), n)
        f = next(logos.CACHE.glob("*.miss"))
        old = f.stat().st_mtime - 8 * 86400
        import os
        os.utime(f, (old, old))
        self.assertIsNone(logos.icon("none.test"))
        self.assertGreater(len(Stub.seen), n)

    def test_a_hit_expires_after_30_days(self):
        import os
        logos.icon("ok.test")
        f = next(logos.CACHE.glob("*.ico"))
        old = f.stat().st_mtime - 31 * 86400
        os.utime(f, (old, old))
        self.assertIsNone(logos.cached("ok.test"))

    def test_the_cache_is_capped_oldest_first(self):
        import os
        logos.icon("ok.test")
        first = next(logos.CACHE.glob("*.ico"))
        os.utime(first, (1, 1))
        with mock.patch.object(logos, "CACHE_CAP", len(ICO) + 10):
            logos.icon("touch.test")
        self.assertFalse(first.exists())
        self.assertEqual(len(list(logos.CACHE.glob("*.png"))), 1)


class FakeWeb:
    def __init__(self, rows):
        self.rows = rows
        self.DATA_ROOT = logos.CACHE.parent

    def tracker_file(self, name):
        return Path(tempfile.gettempdir()) / "no-such-tracker.csv"

    def load_rows(self, f):
        return self.rows


class HandleTests(NetTestCase):
    def call(self, firm, rows=(), **q):
        args = {"firm": [firm], **{k: [v] for k, v in q.items()}}
        return logos.handle(FakeWeb(list(rows)), "tester", args)

    def test_curated_firm_returns_the_icon_with_safe_headers(self):
        with mock.patch.object(logos, "curated", lambda: {"acme": "touch.test"}):
            out = self.call("Acme Inc")
        self.assertIsInstance(out, webext.Raw)
        self.assertEqual((out.data, out.ctype), (PNG, "image/png"))
        self.assertEqual(out.headers["X-Content-Type-Options"], "nosniff")
        self.assertIn("private", out.headers["Cache-Control"])

    def test_cache_is_stored_under_the_web_data_root(self):
        with tempfile.TemporaryDirectory() as root:
            web = FakeWeb([])
            web.DATA_ROOT = Path(root)
            with mock.patch.object(logos, "curated", lambda: {"acme": "ok.test"}):
                logos.handle(web, "tester", {"firm": ["Acme"]})
            self.assertTrue((Path(root) / "logo-cache").is_dir())
            self.assertTrue(list((Path(root) / "logo-cache").iterdir()))

    def test_firm_site_comes_from_the_posting_url_when_not_curated(self):
        rows = [{"firm": "Zed", "url": "https://www.linkedin.com/jobs/1"}, {"firm": "Zed", "url": "https://careers.ok.test/j/2"}]
        self.assertEqual(self.call("Zed", rows).data, ICO)
        self.assertLessEqual({s[0] for s in Stub.seen}, {"ok.test", "www.ok.test"})

    def test_firm_site_from_wikipedia_when_not_curated(self):
        rows = [{"firm": "Zed", "url": "https://www.linkedin.com/jobs/1"}]
        with mock.patch.object(logos.firm_info, "website", lambda root, firm, fetch=True: "https://www.ok.test/en"):
            self.assertEqual(self.call("Zed", rows).data, ICO)

    def test_no_site_is_a_404(self):
        rows = [{"firm": "Zed", "url": "https://www.linkedin.com/jobs/1"}]
        with self.assertRaises(KeyError):
            self.call("Zed", rows)
        self.assertEqual(Stub.seen, [])

    def test_fetch_0_answers_from_the_cache_only(self):
        rows = [{"firm": "Zed", "url": "https://ok.test/j"}]
        with self.assertRaises(KeyError):
            self.call("Zed", rows, fetch="0")
        self.assertEqual(Stub.seen, [])
        self.call("Zed", rows)
        n = len(Stub.seen)
        self.assertEqual(self.call("Zed", rows, fetch="0").data, ICO)
        self.assertEqual(len(Stub.seen), n)

    def test_firm_is_required(self):
        with self.assertRaises(ValueError):
            self.call("  ")

    def test_no_more_than_four_downloads_at_once(self):
        live, peak, lock = [0], [0], threading.Lock()
        real = logos.download

        def slow(domain):
            with lock:
                live[0] += 1
                peak[0] = max(peak[0], live[0])
            import time
            time.sleep(0.05)
            with lock:
                live[0] -= 1
            return real(domain)

        with mock.patch.object(logos, "download", slow):
            ts = [threading.Thread(target=logos.icon, args=(f"d{i}.test",)) for i in range(12)]
            [t.start() for t in ts]
            [t.join() for t in ts]
        self.assertLessEqual(peak[0], 4)
        self.assertGreater(peak[0], 1)


PIXEL = (b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\rIDATx\x9cc\xf8\xcf\xc0\xf0\x1f\x00\x05\x00\x01\xff\x89\x99=\x1d\x00\x00\x00\x00IEND\xaeB`\x82")


class ServerRouteTests(Base):
    """GET /api/logo through the real web server."""

    def test_route(self):
        r = row("Gamma", "new")
        r["url"] = "https://careers.gamma-example.com/jobs/1"
        web = self.web(self.box([r, row("Delta", "new")]))
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)

        def get(path, token=True):
            u = f"{web.base}/api/logo?{path}&person=tester" + (f"&token={web.m.TOKEN}" if token else "")
            try:
                with urllib.request.urlopen(u, timeout=15) as resp:
                    return resp.status, resp.headers, resp.read()
            except urllib.error.HTTPError as e:
                return e.code, e.headers, e.read()

        calls = []
        with mock.patch.object(logos, "CACHE", Path(tmp.name) / "c"), \
                mock.patch.object(logos, "download", lambda d: calls.append(d) or (PIXEL, "png")):
            self.assertEqual(get("firm=Gamma", token=False)[0], 403)
            self.assertEqual(get("firm=")[0], 400)
            self.assertEqual(get("firm=Delta")[0], 404)                 # a Workday link says nothing about the firm
            self.assertEqual(get("firm=Gamma&fetch=0")[0], 404)         # not downloaded yet, and fetch=0 downloads nothing
            self.assertEqual(calls, [])
            code, headers, body = get("firm=Gamma")
            self.assertEqual((code, headers["Content-Type"], body), (200, "image/png", PIXEL))
            self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
            self.assertEqual(calls, ["gamma-example.com"])
            self.assertEqual(get("firm=Gamma&fetch=0")[0], 200)
            self.assertEqual(calls, ["gamma-example.com"])


class PageTests(Base):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def open(self, rows, on=False, handler=None):
        web = self.web(self.box(rows))
        page = self.browser.new_page()
        self.addCleanup(page.close)
        self.errors, logo_requests = [], []
        page.logo_requests = logo_requests
        page.on("pageerror", lambda e: self.errors.append(str(e)))
        page.on("request", lambda r, seen=logo_requests: "/api/logo" in r.url and seen.append(r.url))
        if on:
            page.add_init_script("try{localStorage.setItem('aa_logos','1')}catch(e){}")
        if handler:
            page.route("**/api/logo?*", handler)
        page.goto(web.base)
        page.locator('#nav [data-s="apps"]').click()
        page.locator("tbody tr").first.wait_for()
        return page

    def rows(self):
        out = [row("Goldman Sachs", "new"), row("Truist", "new"), row("Goldman Sachs", "reviewed"), row("Truist", "submitted")]
        for i, r in enumerate(out):  # same firm twice, so each row needs its own link and title
            r["url"] += f"/{i}"
            r["title"] = f"Role {i}"
        return out

    def test_site_icons_are_requested_by_default_and_tiles_remain_as_fallback(self):
        page = self.open(self.rows(), handler=lambda route: route.fulfill(status=404, body="{}", content_type="application/json"))
        page.wait_for_timeout(300)
        self.assertEqual(len(page.logo_requests), 2)
        tiles = page.locator("tbody .flogo")
        self.assertEqual(tiles.count(), 4)
        texts = {t.inner_text() for t in tiles.all()}
        self.assertEqual(texts, {"GS", "T"})
        self.assertEqual(page.locator("tbody .flogo img").count(), 0)
        # the same firm always has the same color
        classes = {}
        for t in tiles.all():
            classes.setdefault(t.inner_text(), set()).add(t.get_attribute("class"))
        self.assertTrue(all(len(v) == 1 for v in classes.values()), classes)
        self.assertEqual(self.errors, [])

    def test_monogram_and_color_rules(self):
        page = self.open([row("A", "new")])
        got = page.evaluate("""()=>({gs:HO.logos.monogram("Goldman Sachs"),t:HO.logos.monogram("Truist"),
          jp:HO.logos.monogram("J.P. Morgan"),boa:HO.logos.monogram("Bank of America"),none:HO.logos.monogram(""),
          same:HO.logos.colorOf("Goldman Sachs")===HO.logos.colorOf("goldman  SACHS!"),
          range:[...Array(200).keys()].every(i=>{const c=HO.logos.colorOf("firm "+i);return c>=1&&c<=8}),
          spread:new Set([...Array(200).keys()].map(i=>HO.logos.colorOf("firm "+i))).size})""")
        self.assertEqual((got["gs"], got["t"], got["jp"], got["boa"], got["none"]), ("GS", "T", "JP", "BA", "#"))
        self.assertTrue(got["same"] and got["range"])
        self.assertGreaterEqual(got["spread"], 6)

    def test_option_is_in_settings_and_off(self):
        page = self.open([row("A", "new")])
        page.locator("#settings").click()
        box = page.locator("#logosOpt")
        self.assertTrue(box.is_checked())
        self.assertIn("Only the firm's web address is contacted", page.locator("#settingsBody").inner_text())

    def test_on_asks_once_per_firm_and_shows_the_icon(self):
        def handler(route):
            if "firm=Truist" in route.request.url:
                return route.fulfill(status=404, body="{}", content_type="application/json")
            route.fulfill(status=200, body=PIXEL, content_type="image/png")

        page = self.open(self.rows(), on=True, handler=handler)
        page.locator('tbody .flogo[data-firm="Goldman Sachs"] img').first.wait_for()
        page.wait_for_timeout(300)
        # re-render a few times: filters, search
        page.locator("#view [data-f]").first.click()
        page.wait_for_timeout(200)
        self.assertEqual(len(page.logo_requests), 2, page.logo_requests)
        self.assertEqual(len([u for u in page.logo_requests if "firm=Goldman%20Sachs" in u]), 1)
        self.assertEqual(page.locator('tbody .flogo[data-firm="Goldman Sachs"] img').count(), 2)
        self.assertEqual(page.locator('tbody .flogo[data-firm="Truist"] img').count(), 0)
        self.assertEqual(page.locator('tbody .flogo[data-firm="Truist"]').first.inner_text(), "T")  # tile stays
        self.assertEqual(self.errors, [])

    def test_a_broken_image_falls_back_to_the_letter_tile(self):
        page = self.open([row("Truist", "new")], on=True,
                         handler=lambda route: route.fulfill(status=200, body=b"not an image", content_type="image/png"))
        page.wait_for_timeout(800)
        self.assertEqual(page.locator("tbody .flogo img").count(), 0)
        self.assertEqual(page.locator("tbody .flogo").first.inner_text(), "T")

    def test_switching_it_off_removes_icons_and_stops_requests(self):
        page = self.open(self.rows(), on=True, handler=lambda route: route.fulfill(status=200, body=PIXEL, content_type="image/png"))
        page.locator("tbody .flogo img").first.wait_for()
        page.locator("#settings").click()
        page.locator("#logosOpt").uncheck()
        self.assertEqual(page.locator("tbody .flogo img").count(), 0)
        n = len(page.logo_requests)
        page.locator("#setClose").click()
        page.locator('#nav [data-s="overview"]').click()
        page.locator('#nav [data-s="apps"]').click()
        page.wait_for_timeout(300)
        self.assertEqual(len(page.logo_requests), n)
        self.assertEqual(page.evaluate("localStorage.getItem('aa_logos')"), "0")


if __name__ == "__main__":
    unittest.main()
