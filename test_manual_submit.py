"""The person submits by hand during a pause (manual_submit.py), on mock confirmation pages.
No real site: made-up addresses are answered locally and everything else is blocked.
Runs headless with its own browser. Run: python test_manual_submit.py"""
import sys
import time
import unittest
from unittest.mock import patch

from playwright.sync_api import sync_playwright

import manual_submit as ms
import workday
from test_approval import Base, row
from test_web_alerts import Page as WebPage

SITE = "https://jobs.example.test"
FORM = ('<h1>Apply for this job</h1><p>Thanks for applying your time to read this.</p>'
        '<label>First Name <input id="first_name"></label><button>Submit application</button>')
IMC_LIKE = "<h1>Step one, done!</h1><p>Thanks for applying to join our team.</p>"
PAGES = {
    "/co/jobs/1": FORM,
    "/co/jobs/1/confirmation": IMC_LIKE,
    "/co/jobs/1/thank-you": "<h1>All set</h1>",
    "/survey/confirmation": IMC_LIKE + '<p>Step two (optional)</p><label>How did we do? <textarea></textarea></label>',
    "/received": "<h1>Application received</h1>",
    "/we-got-it": "<p>We've received your application.</p>",
    "/posting": "<h1>Intern</h1><p>Applications received after Friday are not read. Once your application is "
                "received we reply.</p><a>Apply</a>",
    "/jobs/thanksgiving-internship": "<h1>Thanksgiving Internship</h1><a>Apply</a>",
    "/account/confirmation": "<h1>Your email address has been verified</h1>",
    "/register/thank-you": "<h1>Thank you for registering</h1>",
    "/half/confirmation": '<h1>Confirm your details</h1><input id="name">',
    "/newsletter-only/confirmation": '<h1>Done</h1><input id="newsletter-email">',
}


class Detect(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def setUp(self):
        self.ctx = self.browser.new_context()
        self.ctx.route("**/*", lambda r: r.fulfill(status=200, content_type="text/html; charset=utf-8",
                                                   body=PAGES.get(r.request.url[len(SITE):].split("?")[0], "<p>x</p>"))
                       if r.request.url.startswith(SITE) else r.abort())
        self.page = self.ctx.new_page()
        self.addCleanup(self.ctx.close)
        self.addCleanup(ms.stop)

    def start(self, path="/co/jobs/1"):
        self.page.goto(SITE + path)
        ms.start_job(self.ctx)

    def pause(self, during=None, delay_ms=150, reply=""):
        """workday.ask_human with the person doing `during` in the browser while input() is waiting.
        The browser does it on a timer, so Playwright hears nothing until the pause is over, as in a real run."""
        if during:
            self.page.evaluate(f"() => {{ setTimeout(() => {{ {during} }}, {delay_ms}) }}")

        def waiting(_prompt):
            time.sleep(1.5)
            return reply
        with patch("builtins.input", waiting):
            workday.ask_human("Can't find a Next button.")

    def found(self, **kw):
        with self.assertRaises(ms.SubmittedByHand) as e:
            self.pause(**kw)
        return e.exception

    def test_same_tab_goes_to_a_confirmation_page(self):
        self.start()
        e = self.found(during=f"location.href = '{SITE}/co/jobs/1/confirmation'")
        self.assertEqual(e.how, "confirmation page")
        self.assertIn("Step one, done", e.text)

    def test_confirmation_in_a_new_tab(self):
        self.start()
        e = self.found(during=f"window.open('{SITE}/co/jobs/1/confirmation')")
        self.assertEqual(len(self.ctx.pages), 2)
        self.assertEqual(self.page.url, SITE + "/co/jobs/1")  # the form's own tab never moved
        self.assertIn("Thanks for applying", e.text)

    def test_address_or_wording_alone_is_enough(self):
        for path in ("/co/jobs/1/thank-you", "/received", "/we-got-it", "/newsletter-only/confirmation",
                     "/survey/confirmation"):
            with self.subTest(path):
                ms.stop()
                self.start()
                self.found(during=f"location.href = '{SITE}{path}'")

    def test_page_that_changes_without_a_new_address(self):
        self.start()
        self.found(during=f"document.body.innerHTML = {IMC_LIKE!r}")

    def test_not_a_confirmation(self):
        for path in ("/co/jobs/1", "/posting", "/jobs/thanksgiving-internship", "/account/confirmation",
                     "/register/thank-you", "/half/confirmation"):
            with self.subTest(path):
                ms.stop()
                self.start()
                self.pause(during=f"location.href = '{SITE}{path}'")  # no exception

    def test_a_confirmation_open_before_the_job_does_not_count(self):
        old = self.ctx.new_page()
        old.goto(SITE + "/co/jobs/1/confirmation")
        self.start()
        self.pause()  # no exception

    def test_a_queued_tab_that_gets_submitted_does_not_count_for_this_job(self):
        """R20: while a new job fills, the person submits a queued tab: that is the queued job's, not this one's."""
        queued = self.ctx.new_page()
        queued.goto(SITE + "/co/jobs/2/apply")
        ms.start_job(self.ctx, ignore=[queued])
        queued.evaluate(f"() => {{ setTimeout(() => {{ location.href = '{SITE}/co/jobs/2/confirmation' }}, 150) }}")
        self.pause()  # no exception
        ms.start_job(self.ctx)
        self.assertTrue(ms.confirmations(self.ctx), "without ignore the queued tab's confirmation is seen")

    def test_button_counts_even_without_a_confirmation_page(self):
        self.start()
        self.assertEqual(self.found(reply="submitted").how, "button")

    def test_plain_enter_outside_a_run_changes_nothing(self):
        self.pause()

    def test_broad_excepts_cannot_swallow_it(self):
        self.start()
        with self.assertRaises(ms.SubmittedByHand):
            try:
                self.pause(reply="submitted")
            except Exception:
                pass


# a stand-in run: apply.py itself, with a browser that is never opened and a flow that just pauses. The sandbox
# swaps in a fake workday.py, so the flow does here what the real ask_human does: input(), then after_pause()
FAKE = r"""
import sys
from unittest import mock
import apply, manual_submit
page = mock.MagicMock()
page.url = "about:blank"
ctx = mock.MagicMock(); ctx.pages = [page]
pw = mock.MagicMock(); pw.__enter__.return_value.chromium.launch_persistent_context.return_value = ctx
def flow(*a):
    for _ in range(2):
        try:
            manual_submit.after_pause(input("\n>>> Can't find a Next button.\n    Press Enter here when done... "))
        except Exception:
            pass
    return "reviewed"
def run():
    with mock.patch.object(apply, "sync_playwright", return_value=pw), mock.patch.object(apply, "is_workday", return_value=True), \
         mock.patch.object(apply, "apply_workday", flow):
        apply.main()
run()
"""


class WholeRun(Base):
    """apply.py marks the row and goes on to the next job."""

    def test_row_is_marked_and_the_next_job_runs(self):
        import subprocess
        rows = [row("A", "new"), row("B", "new")]
        box = self.box(rows, setting="require_approval: false\n")
        w = self.web(box)
        cmd = w.m.OVERRIDE_CMD
        w.m.OVERRIDE_CMD = lambda c: [sys.executable, "-u", "-c", FAKE, *c[3:]]
        self.addCleanup(setattr, w.m, "OVERRIDE_CMD", cmd)
        run = w.m.start("tester", "apply", {"limit": 2})
        self.addCleanup(run.stop)

        def wait(test):
            for _ in range(300):
                if test():
                    return
                time.sleep(0.1)
            self.fail("timed out:\n" + "\n".join(e.get("text", "") for e in run.events))

        wait(lambda: run.pause)
        self.assertEqual(w.call("/api/submitted", {"person": "tester"})[0], 200)  # job A: the button
        code, body = w.call("/api/submitted", {"person": "tester"})  # a second click must not reach job B
        wait(lambda: run.pause and "B" in (run.pause["job"] or ""))
        self.assertTrue(code == 400 or run.pause, body)
        run.cont()  # job B: plain Continue, twice
        wait(lambda: run.pause)
        run.cont()
        wait(lambda: run.done)
        got = {r["firm"]: r for r in w.m.load_rows(w.m.tracker_file("tester"))}
        self.assertEqual(got["A"]["status"], "submitted")
        self.assertRegex(got["A"]["notes"], r"submitted by hand during pause \d{4}-\d{2}-\d{2}")
        self.assertEqual(got["B"]["status"], "reviewed")
        self.assertNotIn("by hand", got["B"]["notes"])
        self.assertEqual(w.call("/api/submitted", {"person": "tester"})[0], 400)  # nothing running


class Card(WebPage):
    """The button on the web app's pause card."""
    PAUSER = [sys.executable, "-u", "-c",
              "r = input('\\n>>> Can\\'t find a Next button.\\n    Press Enter here when done... '); print('GOT[' + r + ']')"]

    def paused(self):
        w, page = self.open([row("A", "new")])
        w.m.OVERRIDE_CMD = lambda c: self.PAUSER
        page.evaluate("begin('/api/apply', {limit: 1})")
        page.locator("#view .needs #sentIt").wait_for()
        return w, page

    def replies(self, w):
        run = w.m.RUNS["tester"]
        for _ in range(100):
            if run.done:
                break
            time.sleep(0.1)
        return [e["text"] for e in run.events if e.get("text", "").startswith("GOT[")]

    def test_button_asks_first_then_sends_the_word(self):
        w, page = self.paused()
        page.once("dialog", lambda d: d.dismiss())
        page.click("#view .needs #sentIt")
        page.wait_for_timeout(400)
        self.assertIsNotNone(w.m.RUNS["tester"].pause)  # cancelled: still paused
        page.once("dialog", lambda d: d.accept())
        page.click("#view .needs #sentIt")
        self.assertEqual(self.replies(w), ["GOT[submitted]"])

    def test_continue_is_unchanged(self):
        w, page = self.paused()
        page.click("#view .needs #cont")
        self.assertEqual(self.replies(w), ["GOT[]"])


del WebPage  # its own tests run in test_web_alerts.py


if __name__ == "__main__":
    unittest.main()
