"""R7: the Live run screen shows how long the run has waited at a pause (mock run, no real site)."""
import sys
import time
import unittest

from test_approval import row
from test_web_alerts import Page


class PauseTimer(Page):
    PAUSER = [sys.executable, "-u", "-c",
              "input('\\n>>> Can\\'t find a Next button.\\n    Press Enter here when done... '); print('done')"]

    def paused(self, minutes):
        w, page = self.open([row("A", "new")])
        w.m.OVERRIDE_CMD = lambda c: self.PAUSER
        page.evaluate("begin('/api/apply', {limit: 1})")
        page.locator("#view .needs #cont").wait_for()
        run = w.m.RUNS["tester"]
        since = time.time() - minutes * 60
        run.pause["since"] = since
        for e in run.events:
            if e["type"] == "pause":
                e["since"] = since
        self.addCleanup(run.stop)
        page.reload()  # the page now replays the pause with the older "since"
        page.locator("#nav").wait_for()
        page.evaluate("go('run')")
        page.wait_for_function("document.getElementById('pauseWait')")
        return w, page

    def text(self, page):
        return page.locator("#pauseWait").inner_text()

    def test_shows_minutes_and_survives_reload(self):
        w, page = self.paused(12)
        self.assertEqual(self.text(page), "Waiting 12 min")
        page.reload()
        page.locator("#nav").wait_for()
        page.evaluate("go('run')")
        page.wait_for_function("document.getElementById('pauseWait')")
        self.assertEqual(self.text(page), "Waiting 12 min")
        page.click("#view .needs #cont")
        page.wait_for_function("!document.getElementById('pauseWait')")
        self.assertEqual(self.errors, [])

    def test_wording_for_short_and_long_waits(self):
        w, page = self.paused(0)
        self.assertEqual(self.text(page), "Waiting less than a minute")
        for secs, want in ((65 * 60, "Waiting 1 h 5 min"), (120 * 60, "Waiting 2 h")):
            page.evaluate("s=>{S.run.pause.since=Date.now()/1000-S.run.skew-s;render()}", secs)
            page.wait_for_function("t=>document.getElementById('pauseWait')?.textContent===t", arg=want)

    def test_clock_skew_is_corrected(self):
        w, page = self.paused(0)
        # the browser clock runs one hour ahead of the server; the pause started 12 minutes before "now"
        page.evaluate("""()=>{const R=S.run;R.now=1000000;R.pause.since=1000000-720;
          const d=Date.now;Date.now=()=>d()+3600000;R.skew=undefined;render()}""")
        page.wait_for_function("document.getElementById('pauseWait')?.textContent==='Waiting 12 min'")
        self.assertEqual(self.errors, [])


if __name__ == "__main__":
    unittest.main()
