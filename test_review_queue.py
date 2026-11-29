"""R20a: the review queue (`apply.py --queue N`). Fill several applications to their review page first, each in its
own tab, then walk the tabs one by one. Nothing is ever submitted.

The real apply.py runs in a throwaway copy against local mock pages with a real (headless) Chromium. Only the
form filling is a stand-in (it reads one marker word from the mock page); the review point, the review pause,
the queue, filled.py, manual_submit.py and progress.py are the real code. The real generic.py review branch is
tested on its own below. No network, no real job site.
Run: python test_review_queue.py"""
import csv
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import sync_playwright

import csvstore
import filled
import manual_submit as ms

REPO = Path(__file__).resolve().parent
PROMPT = "Press Enter here when done... "
POSIX = os.name == "posix"

REVIEW = ('<h1>Review {name}</h1><label>First name <input value="Test"></label>'
          '<button>Submit application</button>')
PAGES = {
    "ERR": "<h1>ERRORPAGE</h1>",
    "CLOSED": "<h1>CLOSEDPAGE</h1>",
    "CAP": "<h1>CAPTCHAPAGE</h1>" + REVIEW.format(name="CAP"),
    "EXP": REVIEW.format(name="EXP") + '<script>setInterval(async () => { if ((await fetch("/flag/expire")).ok) '
           'document.body.innerHTML = "<p>Your session expired</p>"; }, 200)</script>',
    "CONF": REVIEW.format(name="CONF") + '<script>setInterval(async () => { if ((await fetch("/flag/conf")).ok) '
            'location.href = "/confirmation"; }, 200)</script>',
}
EXPIRED = "<p>Your session expired</p>"
CONFIRMATION = "<h1>Thank you for applying</h1><p>We have received your application.</p>"

# Appended to the throwaway generic.py: a stand-in for the long form filling, then the real review point.
STAND_IN = '''

def handle_cookie_banner(page, wait_s=0):
    return False


def _apply_generic(page, profile, auto_submit=False, queue=False):
    print("TABS", len(page.context.pages), flush=True)
    filled.start(profile.get("_job_url") or "")
    t = page_text(page)
    if "ERRORPAGE" in t:
        raise RuntimeError("boom")
    if "CLOSEDPAGE" in t:
        return "skipped:posting closed"
    if "CAPTCHAPAGE" in t:
        ask_human("CAPTCHA on screen. Solve it in the browser (don't click anything else).")
    filled.record("First name", "Test", "text", "profile:first_name")
    msg = review_message(page, set())
    if queue:
        LAST_REVIEW["message"] = msg
        filled.save(paths.ACTIVE.dir, page.url)
        live_thumb.snap(page, paths.ACTIVE.dir, force=True)
        return "queued"
    pause(page, msg)
    return review_result(page)
'''


class Site:
    """Local mock job site. Paths /job/<NAME>; flags set by a test change what a page does."""

    def __init__(self):
        self.flags = set()
        site = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                path = self.path.split("?")[0]
                code, body = 200, ""
                if path.startswith("/flag/"):
                    code = 200 if path[6:] in site.flags else 404
                elif path == "/confirmation":
                    body = CONFIRMATION
                elif path.startswith("/job/"):
                    name = path[5:]
                    if name == "EXP" and "expire" in site.flags:
                        body = EXPIRED
                    else:
                        body = PAGES.get(name, REVIEW.format(name=name))
                data = body.encode()
                self.send_response(code)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"

    def url(self, name):
        return f"{self.base}/job/{name}"

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()


class Box:
    """A throwaway copy of the app with one person, a tracker, and the stand-ins described above."""

    def __init__(self, site, names, setting=""):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name).resolve()
        for f in list(REPO.glob("*.py")) + [REPO / "firms.yaml"]:
            shutil.copy(f, self.root / f.name)
        with (self.root / "generic.py").open("a") as g:
            g.write(STAND_IN)
        src = (self.root / "apply.py").read_text()
        for old, new in (
                ("headless=False", "headless=True"),
                ("def follow_apply(ctx, page):", "def follow_apply(ctx, page):\n    return page, page.url\n\n\n"
                                                   "def _old_follow_apply(ctx, page):"),
                ('return "myworkdayjobs.com" in u', 'return "myworkdayjobs.com" in u or "/job/WD" in u'),
                ("from workday import apply_workday, ask_human",
                 "from workday import ask_human\n\n\ndef apply_workday(page, url, profile, auto):\n"
                 "    print('WORKDAY-NORMAL-PATH', flush=True)\n    return 'reviewed'\n")):
            assert old in src, old
            src = src.replace(old, new)
        (self.root / "apply.py").write_text(src)
        self.person = self.root / "profiles" / "tester"
        self.person.mkdir(parents=True)
        (self.person / "profile.yaml").write_text("first_name: Test\nrequire_approval: false\n" + setting)
        self.tracker = self.person / "tracker.csv"
        with self.tracker.open("w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=csvstore.COLS)
            w.writeheader()
            for n in names:
                r = {c: "" for c in csvstore.COLS}
                r.update(firm=n, title=f"Intern {n}", url=site.url(n), status="new")
                w.writerow(r)

    def close(self):
        self._tmp.cleanup()

    def rows(self):
        return {r["firm"]: r for r in csvstore.load_rows(self.tracker)}

    def env(self, **extra):
        env = {k: v for k, v in os.environ.items() if k != "AUTOAPPLY_PROFILE"}
        env.update(HANDSOFF_TEST_NO_PACING="1", HANDSOFF_NO_UPDATE="1", HANDSOFF_WEB="1", PYTHONPATH="")
        env.update(extra)
        return env


class Run:
    """apply.py as a subprocess. Reads its output as it comes; answers each "Press Enter" prompt on request."""

    def __init__(self, box, *args):
        self.p = subprocess.Popen([sys.executable, "-B", "apply.py", "--yes", *args], cwd=box.root, env=box.env(),
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.buf = ""
        self._t = threading.Thread(target=self._read, daemon=True)
        self._t.start()

    def _read(self):
        fd = self.p.stdout.fileno()
        while True:
            chunk = os.read(fd, 4096)
            if not chunk:
                return
            self.buf += chunk.decode("utf-8", "replace")

    def prompts(self):
        return self.buf.count(PROMPT)

    def wait_prompts(self, n, timeout=120):
        end = time.time() + timeout
        while time.time() < end:
            if self.prompts() >= n:
                return
            if self.p.poll() is not None and self.prompts() < n:
                time.sleep(0.3)
                if self.prompts() >= n:
                    return
                raise AssertionError(f"run ended with {self.prompts()} prompts, wanted {n}:\n{self.buf}")
            time.sleep(0.1)
        raise AssertionError(f"timed out waiting for prompt {n}:\n{self.buf}")

    def reply(self, text=""):
        self.p.stdin.write((text + "\n").encode())
        self.p.stdin.flush()

    def finish(self, timeout=60):
        try:
            code = self.p.wait(timeout)
        finally:
            self._t.join(5)
        return code

    def kill(self):
        if self.p.poll() is None:
            self.p.kill()
            self.p.wait()


class Base(unittest.TestCase):
    def setUp(self):
        self.site = Site()
        self.addCleanup(self.site.close)
        self.runs = []

    def make(self, names, setting=""):
        box = Box(self.site, names, setting)
        self.addCleanup(box.close)
        return box

    def start(self, box, *args):
        run = Run(box, *args)
        self.runs.append(run)
        self.addCleanup(run.kill)
        return run

    def order(self, run):
        """Firms in the order their review headers were printed."""
        import re
        return re.findall(r"== review \d+ of \d+: (\w+) \|", run.buf)


class QueueRuns(Base):
    def test_three_queued_then_three_reviews_in_order(self):
        box = self.make(["A", "B", "C"])
        run = self.start(box, "--queue", "3")
        run.wait_prompts(1)
        self.assertEqual(run.buf.count("-> filled, waiting for review"), 3)  # zero pauses while filling
        self.assertLess(run.buf.index("-> filled, waiting for review"), run.buf.index("== review 1 of 3"))
        self.assertEqual(box.rows()["A"]["status"], "new")  # nothing set before the person has seen the page
        for n in (2, 3, 4):  # home tab + the queued tabs + the one being filled: queued tabs are kept
            self.assertIn(f"TABS {n}\n", run.buf.replace("\r", ""))
        for k in (1, 2, 3):
            run.wait_prompts(k)
            self.assertEqual(run.prompts(), k)  # one review pause at a time
            run.reply("")
        self.assertEqual(run.finish(), 0)
        self.assertEqual(self.order(run), ["A", "B", "C"])
        self.assertEqual([r["status"] for r in box.rows().values()], ["reviewed"] * 3)
        # the progress lines the web part will read
        self.assertIn('@@progress {"stage": "queue", "page": 1, "total": 3}', run.buf)
        self.assertIn('@@progress {"stage": "queue", "page": 3, "total": 3}', run.buf)
        self.assertIn('@@progress {"stage": "review", "page": 1, "total": 3}', run.buf)
        self.assertIn('@@progress {"stage": "review", "page": 3, "total": 3}', run.buf)
        # one sheet per tab, the index says which
        index = json.loads((box.person / "filled_fields" / "index.json").read_text())
        self.assertEqual([(r["n"], r["firm"], r["state"]) for r in index], [(1, "A", "done"), (2, "B", "done"), (3, "C", "done")])
        self.assertTrue((box.person / "filled_fields" / "2.json").exists())
        self.assertEqual(json.loads((box.person / "filled_fields.json").read_text())["fields"][0]["label"], "First name")

    def test_more_rows_than_the_queue_fill_review_fill_review(self):
        box = self.make(["A", "B", "C"])
        run = self.start(box, "--queue", "2")
        for k in (1, 2, 3):
            run.wait_prompts(k)
            run.reply("")
        self.assertEqual(run.finish(), 0)
        self.assertEqual(self.order(run), ["A", "B", "C"])
        self.assertRegex(run.buf, r"(?s)review 2 of 2.*== C \|.*review 1 of 1")  # C filled only after A and B were reviewed
        self.assertEqual([r["status"] for r in box.rows().values()], ["reviewed"] * 3)

    def test_submitted_by_hand_marks_only_that_row(self):
        box = self.make(["A", "B", "C"])
        run = self.start(box, "--queue", "3")
        run.wait_prompts(1)
        run.reply("")
        run.wait_prompts(2)
        run.reply(ms.ANSWER)  # the web "I submitted it" button, on tab 2
        run.wait_prompts(3)
        run.reply("")
        self.assertEqual(run.finish(), 0)
        rows = box.rows()
        self.assertEqual(rows["A"]["status"], "reviewed")
        self.assertEqual(rows["B"]["status"], "submitted")
        self.assertIn("submitted by hand during pause", rows["B"]["notes"])
        self.assertEqual(rows["C"]["status"], "reviewed")

    def test_confirmation_in_tab_two_does_not_count_for_tab_one(self):
        box = self.make(["A", "CONF", "C"])
        run = self.start(box, "--queue", "3")
        run.wait_prompts(1)
        self.site.flags.add("conf")  # tab 2 jumps to a confirmation page while tab 1 is being reviewed
        time.sleep(3)
        run.reply("")
        run.wait_prompts(2)  # CONF has no pause: its tab already shows the confirmation
        run.reply("")
        self.assertEqual(run.finish(), 0)
        rows = box.rows()
        self.assertEqual(rows["A"]["status"], "reviewed")
        self.assertNotIn("by hand", rows["A"]["notes"])
        self.assertEqual(rows["CONF"]["status"], "submitted")  # its own review found the confirmation page
        self.assertEqual(rows["C"]["status"], "reviewed")

    def test_captcha_pause_happens_at_once(self):
        box = self.make(["A", "CAP", "C"])
        run = self.start(box, "--queue", "3")
        run.wait_prompts(1)
        self.assertIn("CAPTCHA on screen", run.buf)
        self.assertNotIn("== review", run.buf)  # not held back until the review pass
        run.reply("")
        for k in (2, 3, 4):
            run.wait_prompts(k)
            run.reply("")
        self.assertEqual(run.finish(), 0)
        self.assertEqual(self.order(run), ["A", "CAP", "C"])

    def test_workday_row_runs_the_normal_way_and_is_not_queued(self):
        box = self.make(["A", "WD1", "C"])
        run = self.start(box, "--queue", "2")
        run.wait_prompts(1)
        self.assertIn("WORKDAY-NORMAL-PATH", run.buf)
        self.assertLess(run.buf.index("WORKDAY-NORMAL-PATH"), run.buf.index("== review 1 of 2"))
        self.assertEqual(box.rows()["WD1"]["status"], "reviewed")  # its status came at once
        run.reply("")
        run.wait_prompts(2)
        run.reply("")
        self.assertEqual(run.finish(), 0)
        self.assertEqual(self.order(run), ["A", "C"])  # the Workday row never took a queue slot

    def test_error_and_closed_get_their_status_at_once(self):
        box = self.make(["ERR", "CLOSED", "A"])
        run = self.start(box, "--queue", "3")
        run.wait_prompts(1)
        rows = box.rows()
        self.assertEqual(rows["ERR"]["status"], "error")
        self.assertEqual(rows["CLOSED"]["status"], "skipped")
        self.assertEqual(rows["A"]["status"], "new")
        self.assertEqual(run.buf.count("TABS 2"), 3)  # the finished jobs' tabs were closed before the next one opened
        run.reply("")
        self.assertEqual(run.finish(), 0)
        self.assertEqual(box.rows()["A"]["status"], "reviewed")

    def test_expired_review_page_becomes_retry_later(self):
        box = self.make(["A", "EXP", "C"])
        run = self.start(box, "--queue", "3")
        run.wait_prompts(1)
        self.site.flags.add("expire")
        time.sleep(2)
        run.reply("")
        run.wait_prompts(2)  # C: the expired one was skipped without a pause
        run.reply("")
        self.assertEqual(run.finish(), 0)
        rows = box.rows()
        self.assertEqual(rows["A"]["status"], "reviewed")
        self.assertEqual(rows["EXP"]["status"], "retry_later")
        self.assertIn("review page expired while queued", rows["EXP"]["notes"])
        self.assertEqual(rows["C"]["status"], "reviewed")

    def test_pacing_stop_mid_fill_goes_straight_to_the_review_pass(self):
        # same path as quiet hours (pacer.before_application refuses): the cap is deterministic
        box = self.make(["A", "B", "C", "D"], setting="daily_application_cap: 2\n")
        run = self.start(box, "--queue", "4")
        run.wait_prompts(1)
        self.assertIn("Stopped: Daily application cap reached", run.buf)
        self.assertLess(run.buf.index("Stopped:"), run.buf.index("== review 1 of 2"))
        run.reply("")
        run.wait_prompts(2)
        run.reply("")
        self.assertEqual(run.finish(), 0)
        rows = box.rows()
        self.assertEqual([rows[n]["status"] for n in "ABCD"], ["reviewed", "reviewed", "new", "new"])

    @unittest.skipUnless(POSIX, "signals")
    def test_sigterm_during_review_keeps_status_and_adds_the_note(self):
        box = self.make(["A", "B", "C"])
        run = self.start(box, "--queue", "3")
        run.wait_prompts(1)
        run.reply("")  # A reviewed
        run.wait_prompts(2)
        run.p.send_signal(signal.SIGTERM)  # while B is being reviewed
        self.assertEqual(run.finish(), 143)
        rows = box.rows()
        self.assertEqual(rows["A"]["status"], "reviewed")
        for n in "BC":
            self.assertEqual(rows[n]["status"], "new")
            self.assertEqual(rows[n]["notes"].count("queued, not reviewed when HandsOff closed"), 1)
        self.assertNotIn("queued, not reviewed", rows["A"]["notes"])
        self.assertFalse((box.person / ".run.lock").exists())

    @unittest.skipUnless(POSIX, "signals")
    def test_sigterm_while_filling_notes_the_queued_rows(self):
        box = self.make(["A", "CAP"])
        run = self.start(box, "--queue", "2")
        run.wait_prompts(1)  # A is queued, CAP waits at its CAPTCHA pause
        run.p.send_signal(signal.SIGTERM)
        self.assertEqual(run.finish(), 143)
        rows = box.rows()
        self.assertEqual(rows["A"]["status"], "new")
        self.assertIn("queued, not reviewed when HandsOff closed", rows["A"]["notes"])
        self.assertIn("stopped when HandsOff closed", rows["CAP"]["notes"])

    def test_without_queue_every_review_pauses_in_place(self):
        box = self.make(["A", "B"])
        run = self.start(box)
        run.wait_prompts(1)
        self.assertNotIn("== B |", run.buf)  # B has not even started
        self.assertNotIn("@@progress {\"stage\": \"queue\"", run.buf)
        run.reply("")
        run.wait_prompts(2)
        run.reply("")
        self.assertEqual(run.finish(), 0)
        self.assertEqual([r["status"] for r in box.rows().values()], ["reviewed"] * 2)
        self.assertFalse((box.person / "filled_fields").exists())


class Refused(Base):
    def go(self, *args, yes=True):
        box = self.make(["A"])
        cmd = [sys.executable, "-B", "apply.py", *(["--yes"] if yes else []), *args]
        r = subprocess.run(cmd, cwd=box.root, env=box.env(), capture_output=True, text=True, timeout=60, input="")
        return box, r

    def test_with_auto_submit(self):
        box, r = self.go("--queue", "3", "--auto-submit")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("--queue can't be used with --auto-submit", r.stdout + r.stderr)
        self.assertEqual(box.rows()["A"]["status"], "new")

    def test_out_of_range(self):
        for n in ("11", "0", "-1"):
            _, r = self.go("--queue", n)
            self.assertNotEqual(r.returncode, 0, n)
            self.assertIn("from 1 to 10", r.stdout + r.stderr)

    def test_with_a_link_and_without_yes(self):
        _, r = self.go("--queue", "2", "https://example.test/x")
        self.assertIn("batch and --retry runs", r.stdout + r.stderr)
        _, r = self.go("--queue", "2", yes=False)
        self.assertIn("--queue needs --yes", r.stdout + r.stderr)


class PieceTests(unittest.TestCase):
    """filled.py and manual_submit.py parts, no browser run."""

    def test_filled_tab_sheets(self):
        with tempfile.TemporaryDirectory() as d:
            filled.start("https://x.test/job")
            filled.record("First name", "Test", "text", "profile:first_name")
            sheet = filled.sheet("https://x.test/apply")
            self.assertEqual(sheet["url"], "https://x.test/apply")
            filled.save_tab(d, 2, sheet, {"url": "u2", "firm": "B", "title": "T", "state": "queued"})
            filled.save_tab(d, 1, sheet, {"url": "u1", "firm": "A", "title": "T"})
            filled.save_tab(d, 2, sheet, {"url": "u2", "firm": "B", "title": "T", "state": "reviewing"})
            index = json.loads((Path(d) / "filled_fields" / "index.json").read_text())
            self.assertEqual([(r["n"], r["state"]) for r in index], [(1, "queued"), (2, "reviewing")])
            self.assertEqual(set(index[0]), {"n", "url", "firm", "title", "state"})
            filled.restore(d, sheet)
            self.assertEqual(json.loads((Path(d) / "filled_fields.json").read_text()), sheet)
            filled.clear_tabs(d)
            self.assertEqual(list((Path(d) / "filled_fields").glob("*.json")), [])
            filled.save_tab("/nonexistent/folder/x", 1, sheet)  # never raises
            filled.restore("/nonexistent/folder/x", sheet)

    def test_routing_decision(self):
        src = (REPO / "apply.py").read_text()
        ns = {}
        start = src.index("def is_workday")
        exec(src[start:src.index("\n\ndef follow_apply")], ns)
        exec(src[src.index("def uses_home_tab"):src.index("class ReviewQueue")], ns)
        use = ns["uses_home_tab"]
        self.assertTrue(use({"url": "https://t.wd1.myworkdayjobs.com/x", "notes": ""}))
        self.assertTrue(use({"url": "https://x.test/a", "notes": "Easy Apply"}))
        self.assertFalse(use({"url": "https://boards.example.test/a", "notes": ""}))

    def test_manual_submit_watches_one_tab(self):
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            ctx = browser.new_context()
            base = "https://jobs.example.test"
            pages = {"/a": "<h1>Review</h1><button>Submit</button>",
                     "/confirmation": "<h1>Thank you for applying</h1>"}
            ctx.route("**/*", lambda r: r.fulfill(status=200, content_type="text/html", body=pages.get(
                r.request.url[len(base):].split("?")[0], "<p>x</p>")) if r.request.url.startswith(base) else r.abort())
            one, two = ctx.new_page(), ctx.new_page()
            one.goto(base + "/a")
            two.goto(base + "/confirmation")
            try:
                self.assertEqual(len(ms.confirmations(ctx)), 1)
                self.assertEqual(ms.confirmations(ctx, one), [])
                self.assertEqual(len(ms.confirmations(ctx, two)), 1)
                ms.start_job(ctx, one)
                self.assertEqual(ms._page, one)
                one.evaluate("location.href = '/confirmation'")  # tab 1 itself confirms during its pause
                one.wait_for_timeout(500)
                with patch("builtins.input", lambda _p: ""):
                    with self.assertRaises(ms.SubmittedByHand):
                        import workday
                        workday.ask_human("review")
                ms.stop()
                self.assertIsNone(ms._page)
                # tab 2's confirmation was already open when tab 1's job started: with a page, only tab 1 is looked at
                one.goto(base + "/a")
                ms.start_job(ctx, one)
                with patch("builtins.input", lambda _p: ""):
                    import workday
                    workday.ask_human("review")  # no raise: the confirmation in tab 2 is not tab 1's
                ms.stop()
                # default (no page): unchanged, every tab counts, earlier ones excluded by the snapshot
                ms.start_job(ctx)
                self.assertEqual(ms._page, None)
                ms.stop()
            finally:
                ms.stop()
                browser.close()


class RealGenericBranch(unittest.TestCase):
    """The real generic.py review point: queue=True returns "queued" without a pause; the words are the same."""

    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def setUp(self):
        import generic
        self.generic = generic
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.page = self.browser.new_page()
        self.addCleanup(self.page.close)
        self.page.set_content('<form><h1>Review your application</h1><label>First Name <input value="Test"></label>'
                              '<button type="button">Submit</button></form>')
        self.profile = {"first_name": "Test"}

    def run_generic(self, **kw):
        g = self.generic
        calls = []
        with patch.object(g.paths, "ACTIVE", type("A", (), {"dir": Path(self.tmp.name), "debug": Path(self.tmp.name) / "d.json"})()), \
                patch.object(g, "pause", lambda page, msg: calls.append(msg)), \
                patch("builtins.input", side_effect=AssertionError("no prompt expected")):
            result = g.apply_generic(self.page, self.profile, **kw)
        return result, calls

    def test_queue_returns_queued_without_pausing(self):
        result, calls = self.run_generic(queue=True)
        self.assertEqual(result, "queued")
        self.assertEqual(calls, [])
        self.assertIn("Review page. Check everything", self.generic.LAST_REVIEW["message"])
        self.assertTrue((Path(self.tmp.name) / "filled_fields.json").exists())

    def test_normal_path_pauses_with_the_same_words(self):
        queued, _ = self.run_generic(queue=True)
        words = self.generic.LAST_REVIEW["message"]
        result, calls = self.run_generic()
        self.assertEqual(result, "reviewed")
        self.assertEqual(calls, [words])

    def test_review_alive(self):
        g = self.generic
        self.assertTrue(g.review_alive(self.page))
        self.page.set_content("<p>Your session expired</p>")
        self.assertFalse(g.review_alive(self.page))
        page = self.browser.new_page()
        page.close()
        self.assertFalse(g.review_alive(page))

    def test_review_alive_sees_a_form_in_a_frame(self):
        self.page.set_content('<p>Apply</p><iframe srcdoc="&lt;input name=a&gt;&lt;button&gt;Next&lt;/button&gt;"></iframe>')
        self.page.wait_for_timeout(500)
        self.assertTrue(self.generic.review_alive(self.page))


if __name__ == "__main__":
    unittest.main()
