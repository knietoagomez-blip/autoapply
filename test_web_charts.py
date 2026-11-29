"""T37: Overview charts (applications over time, status breakdown) and the first-application celebration."""
import json
from datetime import date, timedelta

from playwright.sync_api import sync_playwright

import history
from test_approval import Base, row

TODAY = date.today()
MON = TODAY - timedelta(days=TODAY.weekday())


def d(weeks_ago, plus=0):
    return (MON - timedelta(weeks=weeks_ago) + timedelta(days=min(plus, 6))).isoformat()


def lab(weeks_ago):
    x = MON - timedelta(weeks=weeks_ago)
    return x.strftime("%b ") + str(x.day)


class Charts(Base):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def rows(self):
        return [row("s1", "submitted", found=d(2)), row("s2", "submitted", found=d(2)), row("s3", "submitted?", found=d(1)),
                row("n1", "new", found=d(0)), row("n2", "new", found=d(0)), row("h1", "manual", found=d(1)),
                row("k1", "skipped", found=d(5)), row("r1", "reviewed", found=d(0), interviewing="yes")]

    def open(self, rows=None, sent=None, first_sent=None, init=None, reduced=False, flag=False):
        box = self.box(self.rows() if rows is None else rows, setting="")
        web = self.web(box)
        urls = {r["firm"]: r["url"] for r in box.rows()}
        sent = {"s1": (d(2, 1), False), "s2": (d(2, 3), False), "s3": (d(0, 0), False)} if sent is None else sent
        jobs = {urls[k]: {"seen": v[0], "status": "submitted", "changed": v[0], "sent": v[0], "approx": v[1]} for k, v in sent.items()}
        (box.person / history.FILE).write_text(json.dumps({"version": 1, "first_sent": first_sent, "jobs": jobs}))
        ctx = self.browser.new_context(viewport={"width": 1440, "height": 900}, reduced_motion="reduce" if reduced else "no-preference")
        self.addCleanup(ctx.close)
        page = ctx.new_page()
        self.errors = []
        page.on("pageerror", lambda e: self.errors.append(str(e)))
        if flag:
            page.add_init_script("localStorage.setItem('aa_celebrated_tester','1')")
        if init:
            page.add_init_script(init)
        page.goto(web.base)
        page.locator(".stats").wait_for()
        if page.locator(".chart-toggle").count():
            page.locator(".chart-toggle").click()
        self.web_, self.box_ = web, box
        return page

    def test_weekly_chart_bars_tooltip_and_table(self):
        page = self.open(first_sent=None, flag=True)
        page.locator("#weeklyChart .wk").first.wait_for()
        self.assertEqual(page.locator("#weeklyChart .wk").count(), 12)
        self.assertEqual(page.locator("#weeklyChart .wk.on").count(), 1)  # today's week
        self.assertEqual(page.locator("#weeklyChart .fdot").count(), 12)
        # sent: two in week -2, one in this week; found: row dates above
        page.locator("#weeklyChart .vh tbody tr").first.wait_for(state="attached")
        table = page.locator("#weeklyChart table tbody tr").evaluate_all("r=>r.map(x=>[...x.cells].map(c=>c.textContent))")
        self.assertEqual(len(table), 12)
        self.assertEqual(table[-1], [lab(0), "1", "3"])
        self.assertEqual(table[-3], [lab(2), "2", "2"])
        self.assertEqual(table[-2], [lab(1), "0", "2"])
        self.assertEqual(page.locator("#weeklyChart .wbar").count(), 2)  # weeks with sends only
        h2, h0 = (page.locator("#weeklyChart .wk").nth(i).locator(".wbar").bounding_box()["height"] for i in (9, 11))
        self.assertAlmostEqual(h2 / h0, 2.0, places=1)
        page.locator("#weeklyChart .wk").nth(9).focus()
        tip = page.locator("#chartTip")
        self.assertEqual(tip.inner_text(), f"Week of {lab(2)}: 2 sent, 2 found")
        self.assertTrue(tip.evaluate("e=>e.classList.contains('show')"))
        self.assertIn("jobs found per week", page.locator("#weeklyChart svg").get_attribute("aria-label"))
        self.assertEqual(self.errors, [])

    def test_breakdown_matches_counts_and_legend_navigates(self):
        page = self.open(flag=True)
        page.locator("#statusChart .sb-leg button").first.wait_for()
        got = page.locator("#statusChart .sb-leg button").evaluate_all(
            "b=>Object.fromEntries(b.map(x=>[x.children[1].textContent,+x.children[2].textContent]))")
        c = page.evaluate("S.counts")
        self.assertEqual(got, {"To apply": c["new"], "At review": c["reviewed"],
                               "Sent": c["submitted"] + c["submitted?"], "Needs a hand": c["manual"], "Skipped": c["skipped"]})
        self.assertEqual(page.locator("#statusChart .sb-total strong").inner_text(), "3")
        self.assertIn("1 interviewing", page.locator("#statusChart .sb-int").inner_text())
        page.locator("#statusChart .sb-leg button", has_text="To apply").click()
        page.locator("tbody tr").first.wait_for()
        self.assertEqual(page.evaluate("[S.screen,S.filter]"), ["apps", "new"])
        self.assertEqual(self.errors, [])

    def test_applied_card_is_gone(self):
        page = self.open(flag=True)
        self.assertEqual(page.locator(".applied-card").count(), 0)
        self.assertEqual(page.evaluate("typeof appliedCard"), "undefined")
        self.assertEqual(page.locator(".side-col .applied-card, .side-col .chart-card").count(), 0)

    def test_no_sent_jobs_and_empty_tracker(self):
        page = self.open(rows=[row("n1", "new", found=d(0))], sent={}, flag=True)
        page.locator("#weeklyChart .chart-empty").wait_for()
        self.assertIn("starts with your first application", page.locator(".chart-empty").inner_text())
        self.assertEqual(page.locator("#weeklyChart .fdot").count(), 12)  # found line still drawn
        page = self.open(rows=[], sent={}, flag=True)
        self.assertEqual(page.locator(".charts").count(), 0)

    def test_confetti_once_then_not_after_reload(self):
        # the canvas lives only 2.5 s, shorter than open() can take on a busy runner: note it when it is added
        seen = ("window.__confetti=false;new MutationObserver(()=>{if(document.getElementById('confetti'))"
                "window.__confetti=true}).observe(document,{childList:true,subtree:true})")
        page = self.open(first_sent=TODAY.isoformat(), sent={"s1": (TODAY.isoformat(), False)}, init=seen)
        page.wait_for_function("window.__confetti===true")
        self.assertEqual(page.locator(".celebrate-toast").inner_text(), "First application sent. That's a big one.")
        self.assertEqual(page.evaluate("localStorage.getItem('aa_celebrated_tester')"), "1")
        page.reload()
        page.locator(".stats").wait_for()
        page.wait_for_timeout(800)
        self.assertEqual(page.locator("#confetti").count(), 0)
        self.assertEqual(page.locator(".celebrate-toast").count(), 0)
        self.assertEqual(self.errors, [])

    def test_reduced_motion_is_toast_only(self):
        page = self.open(first_sent=TODAY.isoformat(), sent={"s1": (TODAY.isoformat(), False)}, reduced=True)
        page.locator(".celebrate-toast").wait_for()
        self.assertEqual(page.locator("#confetti").count(), 0)

    def test_old_or_approx_history_gets_no_surprise(self):
        page = self.open(first_sent=None, sent={"s1": (d(2), True), "s2": (d(3), True)})
        page.wait_for_timeout(800)
        self.assertEqual(page.locator("#confetti").count() + page.locator(".celebrate-toast").count(), 0)
        old = (TODAY - timedelta(days=10)).isoformat()
        page = self.open(first_sent=old, sent={"s1": (old, False)})
        page.wait_for_timeout(800)
        self.assertEqual(page.locator("#confetti").count() + page.locator(".celebrate-toast").count(), 0)

    def test_setting_turns_it_off(self):
        page = self.open(first_sent=TODAY.isoformat(), sent={"s1": (TODAY.isoformat(), False)},
                         init="localStorage.setItem('aa_celebrate','off')")
        page.wait_for_timeout(800)
        self.assertEqual(page.locator("#confetti").count() + page.locator(".celebrate-toast").count(), 0)
        page.locator("#settings").click()
        box = page.locator("#setCelebrate")
        self.assertFalse(box.is_checked())
        box.check()
        self.assertEqual(page.evaluate("localStorage.getItem('aa_celebrate')"), "on")


if __name__ == "__main__":
    import unittest
    unittest.main()
