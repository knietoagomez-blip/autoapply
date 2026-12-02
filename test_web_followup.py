"""T8: follow-up nudges use status history and browser-local dismissals."""
import json
from datetime import date, timedelta

from playwright.sync_api import sync_playwright

import history
from test_approval import Base, row


def ago(n):
    return (date.today() - timedelta(days=n)).isoformat()


class FollowupTests(Base):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def open(self, rows, sent=None, init=None, hold=None):
        box = self.box(rows, setting="")
        web = self.web(box)
        # The web test helper imports paths.py from the checkout; point this sandbox server at its fixture data.
        web.m.DATA_ROOT = box.root
        web.m.PROFILES = box.root / "profiles"
        source = {r["firm"]: r for r in box.rows()}
        jobs = {}
        for name, (days, approx) in (sent or {}).items():
            url = source[name]["url"]
            stamp = ago(days)
            jobs[url] = {"seen": stamp, "status": "submitted", "changed": stamp,
                         "sent": stamp, "approx": approx}
        (box.person / history.FILE).write_text(json.dumps({"version": 1, "first_sent": None, "jobs": jobs}))
        page = self.browser.new_page(viewport={"width": 1440, "height": 1000})
        self.addCleanup(page.close)
        self.errors = []
        page.on("pageerror", lambda e: self.errors.append(str(e)))
        if init:
            page.add_init_script(init)
        if hold is not None:  # keep /api/history waiting until the test lets it go
            page.route("**/api/history*", lambda route: hold.append(route))
        page.goto(web.base)
        if hold is None:
            page.locator(".stats").wait_for()
        self.web_, self.box_ = web, box
        return page

    def test_eligibility_and_approximate_date(self):
        rows = [row("old", "submitted"), row("young", "submitted"),
                row("interview", "submitted", interviewing="yes"), row("skip", "skipped"),
                row("missing", "submitted")]
        page = self.open(rows, {"old": (20, True), "young": (13, False), "interview": (40, False), "skip": (50, False)})
        card = page.locator(".fucard")
        card.wait_for()
        self.assertEqual(card.locator(".furow").count(), 1)
        self.assertIn("Role old", card.inner_text())
        self.assertIn("about 20 days ago", card.inner_text())
        self.assertNotIn("Role young", card.inner_text())
        self.assertNotIn("Role missing", card.inner_text())
        self.assertEqual(page.locator(".fu-badge").count(), 1)
        self.assertEqual(self.errors, [])

    def test_top_five_and_see_all_opens_submitted_filter(self):
        rows = [row(f"job{i}", "submitted") for i in range(7)]
        page = self.open(rows, {f"job{i}": (20+i, False) for i in range(7)})
        page.locator(".fucard").wait_for()
        self.assertEqual(page.locator(".fucard .furow").count(), 5)
        page.locator("[data-fu-all]").click()
        self.assertEqual(page.evaluate("[S.screen,S.filter]"), ["apps", "submitted"])
        self.assertEqual(self.errors, [])

    def test_dismissals_are_persisted_and_hide_suggestions(self):
        rows = [row("done", "submitted"), row("skip", "submitted")]
        page = self.open(rows, {"done": (20, False), "skip": (18, False)})
        page.locator(".fucard").wait_for()
        page.locator('[data-fu-url$="done"][data-fu-dismiss="done"]').click()
        self.assertEqual(page.locator(".fucard .furow").count(), 1)
        page.locator('[data-fu-url$="skip"][data-fu-dismiss="skip"]').click()
        self.assertEqual(page.locator(".fucard").count(), 0)
        saved = json.loads(page.evaluate("localStorage.getItem('aa_followup_dismissed_tester')"))
        self.assertEqual(set(saved.values()), {"done", "skip"})
        self.assertEqual(self.errors, [])

    def test_setting_defaults_to_14_and_changes_threshold(self):
        page = self.open([row("old", "submitted")], {"old": (10, False)})
        page.evaluate("openSettings('Notifications')")
        self.assertEqual(page.locator("#followupDays").input_value(), "14")
        page.locator("#followupDays").fill("7")
        page.locator("#followupDays").dispatch_event("change")
        self.assertEqual(page.evaluate("localStorage.getItem('aa_followup_days')"), "7")
        page.locator("#setClose").click()
        page.locator(".fucard").wait_for()
        self.assertIn("Role old", page.locator(".fucard").inner_text())
        self.assertEqual(self.errors, [])

    def test_storage_failure_does_not_break_the_page(self):
        fail_history = "const f=window.fetch.bind(window);window.fetch=(u,o)=>String(u).includes('/api/history')?Promise.resolve(new Response('{\"error\":\"unavailable\"}',{status:500,headers:{'Content-Type':'application/json'}})):f(u,o)"
        page = self.open([row("old", "submitted")], {"old": (20, False)}, init=fail_history)
        page.locator(".stats").wait_for()
        page.wait_for_timeout(100)
        self.assertEqual(page.locator(".fucard").count(), 0)
        self.assertEqual(self.errors, [])

        page = self.open([row("old", "submitted")], {"old": (20, False)})
        page.locator(".fucard").wait_for()
        page.evaluate("Object.defineProperty(window,'localStorage',{configurable:true,get(){throw new Error('blocked')}})")
        page.locator('[data-fu-url$="old"][data-fu-dismiss="done"]').click()
        self.assertEqual(page.locator(".fucard .furow").count(), 1)  # storage failure leaves the nudge visible
        self.assertEqual(self.errors, [])

    def test_history_arriving_keeps_an_open_row_menu(self):
        # CI race: the history answer came in right after a row menu opened and its render closed the menu
        held = []
        page = self.open([row("old", "submitted"), row("other", "new")], {"old": (20, False)}, hold=held)
        page.locator('#nav [data-s="apps"]').click()
        tr = page.locator("tbody tr", has_text="Role old")
        tr.wait_for()
        self.assertTrue(held, "history was not requested")
        tr.locator("summary").click()
        self.assertEqual(page.locator("details.more[open]").count(), 1)
        for r in held:
            r.continue_()
        page.wait_for_timeout(1200)
        self.assertEqual(page.locator("details.more[open]").count(), 1)  # still open
        tr.locator("summary").click()  # closing it lets the waiting render through
        page.locator("tbody tr", has_text="Role old").locator(".fu-badge").wait_for(timeout=5000)
        self.assertEqual(self.errors, [])


if __name__ == "__main__":
    import unittest
    unittest.main()
