"""verify_programs.py against made-up example.com pages. A fake sender stands in for the network."""
import ast
import csv
import gzip
import sqlite3
import ssl
import tempfile
import unittest
from datetime import date
from pathlib import Path

import programs
import verify_programs as vp

REPO = Path(__file__).resolve().parent
TODAY = date(2026, 12, 1)
FILL = "<p>" + "Example Org helps students learn about finance careers. " * 12 + "</p>"
NAME = "Example Fellowship 2027"


def page(body, title="Example Fellowship"):
    return f"<html><head><style>x{{}}</style></head><body><h1>{title}</h1>{body}{FILL}</body></html>"


def ok(html, **head):
    return 200, {"content-type": "text/html; charset=utf-8", **head}, html.encode()


class Net:
    """sites: {url: (status, headers, body)}. robots.txt is 404 unless listed. Records every request."""

    def __init__(self, sites=None, private=()):
        self.sites, self.private, self.asked, self.slept, self.now = dict(sites or {}), set(private), [], [], 0.0

    def send(self, host, target, ip):
        url = f"https://{host}{target}"
        self.asked.append(url)
        if url in self.sites:
            return self.sites[url]
        return 404, {}, b""

    def resolve(self, host):
        if host in self.private:
            raise ValueError(f"{host} is not a public address")
        return ["93.184.216.34"]

    def sleep(self, s):
        self.slept.append(s)
        self.now += s

    def fetcher(self):
        return vp.Fetcher(send=self.send, resolve=self.resolve, sleep=self.sleep, clock=lambda: self.now)


def rec(url="https://example.com/p", name=NAME):
    return {"url": url, "name": name, "organization": "Example Org"}


def check(body, url="https://example.com/p", name=NAME, **kw):
    net = Net({url: ok(page(body))})
    return vp.check_one(rec(url, name), net.fetcher(), TODAY, **kw)


class Dates(unittest.TestCase):
    def test_clear_deadline_is_accepted_with_its_sentence(self):
        got = check("<p>Application deadline: January 15, 2027.</p>")
        self.assertEqual((got["result"], got["date"]), ("accepted", "2027-01-15"))
        self.assertIn("Application deadline: January 15, 2027.", got["sentence"])

    def test_same_date_twice_is_one_date(self):
        got = check("<p>Apply by January 15.</p><p>Application deadline: January 15, 2027.</p>")
        self.assertEqual((got["result"], got["date"]), ("accepted", "2027-01-15"))

    def test_start_graduation_and_posted_dates_are_ignored(self):
        got = check("<p>Program starts June 7, 2027. Graduating May 20, 2028. Posted on November 1, 2026. "
                    "Applications close before the program begins June 7, 2027.</p>")
        self.assertEqual((got["result"], got["date"]), ("no deadline date found", ""))

    def test_no_year_is_never_written(self):
        got = check("<p>Apply by January 15.</p>")
        self.assertEqual((got["result"], got["date"], got["other_dates"]),
                         ("date has no year on the page", "", "01-15 (no year)"))
        got = check("<p>Apply by March 5, 25 spots are open.</p>")
        self.assertNotEqual(got["result"], "accepted")

    def test_two_dates_or_two_rounds_write_nothing(self):
        got = check("<p>Application deadline: January 15, 2027.</p><p>Applications close March 1, 2027.</p>")
        self.assertEqual((got["result"], got["date"]), ("more than one deadline date", ""))
        self.assertEqual(got["other_dates"], "2027-01-15, 2027-03-01")
        got = check("<p>Apply by January 15, 2027.</p><p>Applications close March 1.</p>")
        self.assertEqual(got["result"], "more than one deadline date")
        got = check("<p>Priority deadline: January 15, 2027. Later applicants join round 2.</p>")
        self.assertEqual(got["result"], "page mentions several rounds")

    def test_rolling_past_and_far_dates_are_reported_only(self):
        got = check("<p>Apply by January 15, 2027. Applications are reviewed on a rolling basis.</p>")
        self.assertEqual(got["result"], "page also says rolling")
        self.assertEqual(check("<p>Reviewed on a rolling basis.</p>")["result"], "rolling mentioned, no date")
        got = check("<p>Application deadline: October 1, 2026.</p>")
        self.assertEqual((got["result"], got["date"]), ("possibly closed (date is past)", "2026-10-01"))
        self.assertEqual(check("<p>Apply by January 15, 2029.</p>")["result"], "date is more than 400 days away")

    def test_another_programs_date_on_the_same_site_is_refused(self):
        got = check("<p>Apply by January 15, 2027.</p>", name="Example Org Summer Scholarship")
        self.assertEqual(got["result"], "program name not on page")

    def test_text_in_scripts_does_not_count(self):
        got = check("<script>var s = 'Apply by January 15, 2027';</script>")
        self.assertEqual(got["result"], "no deadline date found")


class Fetching(unittest.TestCase):
    def one(self, sites, url="https://example.com/p", **kw):
        net = Net(sites, **kw)
        return net, vp.check_one(rec(url), net.fetcher(), TODAY)

    def test_http_blocks_stop(self):
        for code in (401, 403, 429):
            _, got = self.one({"https://example.com/p": (code, {}, b"")})
            self.assertEqual(got["result"], f"blocked: HTTP {code}")

    def test_login_wall_and_bot_check(self):
        _, got = self.one({"https://example.com/p": ok('<form><input type="password"></form> Apply by Jan 5, 2027')})
        self.assertEqual(got["result"], "blocked: login wall")
        _, got = self.one({"https://example.com/p": ok("<p>Just a moment. Verify you are human.</p>")})
        self.assertEqual(got["result"], "blocked: CAPTCHA or bot check")
        net, got = self.one({"https://example.com/p": (302, {"location": "https://id.example.com/sso/start"}, b"")})
        self.assertEqual(got["result"], "blocked: login page")
        self.assertNotIn("https://id.example.com/sso/start", net.asked)

    def test_robots_disallow_means_the_page_is_never_requested(self):
        net, got = self.one({"https://example.com/robots.txt": (200, {}, b"User-agent: *\nDisallow: /p\n")})
        self.assertEqual(got["result"], "blocked: robots.txt disallows this page")
        self.assertEqual(net.asked, ["https://example.com/robots.txt"])

    def test_unreadable_robots_skips_the_site(self):
        net, got = self.one({"https://example.com/robots.txt": (500, {}, b"")})
        self.assertEqual(got["result"], "blocked: robots.txt could not be read (HTTP 500)")
        self.assertNotIn("https://example.com/p", net.asked)

    def test_certificates_are_always_checked_and_never_empty_on_a_mac(self):
        context = vp.tls_context()
        self.assertEqual((context.verify_mode, context.check_hostname), (ssl.CERT_REQUIRED, True))
        if Path(vp.SYSTEM_CERTS).is_file():
            self.assertTrue(context.get_ca_certs() or ssl.get_default_verify_paths().capath)
        self.assertEqual(vp.tls_context("/no/such/file").verify_mode, ssl.CERT_REQUIRED)

    def test_redirects_are_checked_like_the_first_address(self):
        for target, private, word in (("https://intra.example.net/x", ("intra.example.net",), "not a public address"),
                                      ("https://www.linkedin.com/jobs/1", (), "never fetched"),
                                      ("http://example.com/plain", (), "not an https address")):
            net, got = self.one({"https://example.com/p": (302, {"location": target}, b"")}, private=private)
            self.assertIn(word, got["result"])
            self.assertNotIn(target, net.asked)
            self.assertEqual(len([u for u in net.asked if not u.endswith("robots.txt")]), 1)

    def test_refused_addresses_never_send_anything(self):
        for url in ("https://app.joinhandshake.com/x", "http://example.com/p", "https://example.com:8443/p"):
            net, got = self.one({}, url=url)
            self.assertTrue(got["result"].startswith("refused:"), got["result"])
            self.assertEqual(net.asked, [])

    def test_requests_to_one_host_are_spaced(self):
        net, got = self.one({"https://example.com/p": ok(page("<p>Apply by January 15, 2027.</p>"))})
        self.assertEqual(got["result"], "accepted")
        self.assertEqual(net.slept, [vp.HOST_GAP])  # robots.txt, then the page

    def test_not_a_page_too_big_and_compressed(self):
        _, got = self.one({"https://example.com/p": (200, {"content-type": "application/pdf"}, b"%PDF")})
        self.assertEqual(got["result"], "fetch failed: not a web page")
        _, got = self.one({"https://example.com/p": ok("x" * (vp.MAX_BYTES + 1))})
        self.assertIn("over 2 MB", got["result"])
        body = gzip.compress(page("<p>Apply by January 15, 2027.</p>").encode())
        _, got = self.one({"https://example.com/p": (200, {"content-type": "text/html",
                                                          "content-encoding": "gzip"}, body)})
        self.assertEqual(got["result"], "accepted")

    def test_thin_page_needs_the_browser_flag(self):
        net = Net({"https://example.com/p": ok("<div id=app></div>")})
        got = vp.check_one(rec(), net.fetcher(), TODAY, renderer=lambda *a: self.fail("browser used without --browser"))
        self.assertEqual((got["result"], got["method"]), ("almost no text without JavaScript (try --browser)", "http"))
        got = vp.check_one(rec(), net.fetcher(), TODAY, browser=True,
                           renderer=lambda url, f: (url, page("<p>Apply by January 15, 2027.</p>")))
        self.assertEqual((got["result"], got["method"]), ("accepted", "browser"))

    def test_real_browser_runs_javascript_and_blocks_posts_and_linkedin(self):
        asked = []
        html = """<div id=app></div><script>
          document.getElementById('app').textContent = 'Example Fellowship. Apply by January 15, 2027.';
          fetch('https://example.com/track', {method: 'POST'}).catch(() => 0);
          fetch('https://www.linkedin.com/x').catch(() => 0);</script>"""

        def fulfil(url):
            asked.append(url)
            return html
        final, out = vp.render("https://example.com/p", Net().fetcher(), fulfil=fulfil)
        self.assertEqual(asked, ["https://example.com/p"])
        self.assertIn("Apply by January 15, 2027.", vp.page_text(out)[0])


def csv_row(name, status="open", deadline="Needs Verification", url="https://example.com/p", notes=""):
    r = dict.fromkeys(programs.COLUMNS, "")
    r.update(name=name, organization="Example Org", type="fellowship", url=url, source_url=url,
             status=status, deadline=deadline, priority="monitor", notes=notes)
    return [r[c] for c in programs.COLUMNS]


class Files(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.src = self.dir / "programs_v1.csv"
        rows = [programs.COLUMNS,
                csv_row(NAME, notes='Keeps "quotes", commas\nand a second line'),
                csv_row("Closed One", status="closed_monitor"),
                csv_row("Dated One", deadline="2027-02-01"),
                csv_row("Blocked One", status="opening_soon", url="https://example.com/no")]
        with open(self.src, "w", newline="", encoding="utf-8-sig") as fh:
            csv.writer(fh).writerows(rows)
        self.net = Net({"https://example.com/p": ok(page("<p>Apply by January 15, 2027.</p>")),
                        "https://example.com/no": (403, {}, b"")})

    def go(self, **kw):
        return vp.run([self.src], self.net.fetcher(), today=TODAY, stamp="t1", say=lambda *_: None, **kw)

    def read(self, path):
        with open(path, newline="", encoding="utf-8-sig") as fh:
            return list(csv.reader(fh))

    def test_only_accepted_deadlines_change_and_input_is_untouched(self):
        before = self.src.read_bytes()
        report, written = self.go()
        self.assertEqual(self.src.read_bytes(), before)
        self.assertEqual([p.name for p in written], ["programs_v1.verified-t1.csv", "verify-report-t1.csv"])
        self.assertEqual([r["row"] for r in report], [2, 5])  # only open / opening_soon + Needs Verification
        old, new = self.read(self.src), self.read(written[0])
        diff = [(i, j) for i in range(len(old)) for j in range(13) if old[i][j] != new[i][j]]
        self.assertEqual(diff, [(1, programs.COLUMNS.index("deadline"))])
        self.assertEqual(new[1][5], "2027-01-15")
        self.assertTrue(written[0].read_bytes().startswith(b"\xef\xbb\xbf"))
        good, rejected = programs.parse(written[0])
        self.assertEqual((len(good), rejected), (4, []))

    def test_never_overwrites(self):
        _, written = self.go()
        before = [p.read_bytes() for p in written]
        self.net.asked.clear()
        with self.assertRaises(FileExistsError):
            self.go()
        self.assertEqual([p.read_bytes() for p in written], before)
        self.assertEqual(self.net.asked, [])

    def test_only_limits_rows_and_database_is_untouched(self):
        db = self.dir / "programs.db"
        programs.import_file(db, "tester", "program", self.src)
        before = db.read_bytes()
        report, _ = self.go(only=1)
        self.assertEqual(len(report), 1)
        self.assertEqual(db.read_bytes(), before)
        con = sqlite3.connect(db)
        self.addCleanup(con.close)
        self.assertEqual(con.execute("SELECT count(*) FROM programs WHERE deadline='2027-01-15'").fetchone()[0], 0)

    def test_newest_files_skip_our_outputs_and_other_csvs(self):
        self.go()
        (self.dir / "notes.csv").write_text("a,b\n1,2\n")
        intern = self.dir / "internships_v1.csv"
        intern.write_bytes(self.src.read_bytes())
        self.assertEqual([p.name for p in vp.newest_files(self.dir)], ["programs_v1.csv", "internships_v1.csv"])

    def test_formula_cells_in_the_report_are_escaped(self):
        out = self.dir / "r.csv"
        vp.write_report(out, [{"name": "=HYPERLINK(1)", "sentence": "+1 apply", "result": "x"}])
        with open(out, newline="", encoding="utf-8") as fh:
            row = list(csv.DictReader(fh))[0]
        self.assertEqual((row["name"], row["sentence"], row["result"]), ("'=HYPERLINK(1)", "'+1 apply", "x"))


class Safety(unittest.TestCase):
    def test_nothing_imports_this_module_and_it_cannot_write_data(self):
        for f in REPO.glob("*.py"):
            # scholarship_discovery.py borrows the polite fetcher only; test_scholarship_discovery.py checks
            # that nothing in the apply pipeline can reach it
            if f.name in ("verify_programs.py", "test_verify_programs.py", "scholarship_discovery.py",
                          "test_scholarship_discovery.py"):
                continue
            tree = ast.parse(f.read_text(encoding="utf-8"))
            names = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
            names |= {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
            self.assertNotIn("verify_programs", names, f.name)
        src = (REPO / "verify_programs.py").read_text(encoding="utf-8")
        for word in ("import_file", "annotate", "connect(", "db_path", "tracker.save", "Popen"):
            self.assertNotIn(word, src, word)


if __name__ == "__main__":
    unittest.main()
