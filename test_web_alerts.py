"""T40: desktop alerts (per-type settings, away detection) and one-click retry (error / retry_later only)."""
import sys
import unittest

from playwright.sync_api import sync_playwright

from test_approval import Base, row, url, echo_page_problems

INIT = """
window.__notes=[];
window.Notification=class{constructor(t,o){this.title=t;this.o=o;window.__notes.push({title:t,body:o&&o.body,tag:o&&o.tag});window.__last=this}close(){}};
Notification.permission="granted";Notification.requestPermission=async()=>"granted";
window.__away=false;
Object.defineProperty(document,"hidden",{get:()=>window.__away,configurable:true});
document.hasFocus=()=>!window.__away;
"""
YES = "2026-11-26T10:00:00-05:00"


class Page(Base):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def open(self, rows, setting="require_approval: false\n"):
        box = self.box(rows, setting=setting)
        w = self.web(box)
        page = self.browser.new_page()
        self.addCleanup(page.close)
        self.errors = []
        page.on("pageerror", lambda e: self.errors.append(str(e)))
        echo_page_problems(page, self)
        page.add_init_script(INIT)
        page.goto(w.base)
        page.locator("#nav").wait_for()
        page.wait_for_function("S.rows.length>0")
        return w, page

    def notes(self, page):
        return page.evaluate("window.__notes")

    def emit(self, page, ev):
        page.evaluate("e=>onEvent(e)", ev)


def now_t(page):
    return page.evaluate("new Date().toTimeString().slice(0,8)")


class Alerts(Page):
    def test_pause_alert_only_when_away_and_type_on(self):
        w, page = self.open([row("A", "new")])
        pause = {"type": "pause", "kind": "captcha", "msg": "solve it", "job": "A"}
        page.evaluate("S.run={kind:'apply',done:false,results:[],pause:null}")
        self.emit(page, pause)  # visible and focused: toast only
        self.assertEqual(self.notes(page), [])
        self.assertIn("HandsOff needs you", page.locator("#toast").inner_text())
        page.evaluate("window.__away=true")
        self.emit(page, pause)
        n = self.notes(page)
        self.assertEqual(len(n), 1)
        self.assertEqual(n[0]["tag"], "pause:tester")
        page.evaluate("localSet('alerts',JSON.stringify({pause:false}))")
        self.emit(page, pause)
        self.assertEqual(len(self.notes(page)), 1)  # switched off
        self.assertEqual(self.errors, [])

    def test_unfocused_visible_window_still_alerts(self):
        w, page = self.open([row("A", "new")])
        page.evaluate("document.hasFocus=()=>false;S.run={kind:'apply',done:false,results:[],pause:null}")
        self.emit(page, {"type": "pause", "kind": "captcha", "msg": "x", "job": "A"})
        self.assertEqual(len(self.notes(page)), 1)

    def run_end(self, page, statuses, kind="apply"):
        t = now_t(page)
        self.emit(page, {"type": "start", "t": t})
        page.evaluate("k=>{S.run.kind=k}", kind)
        for i, s in enumerate(statuses):
            self.emit(page, {"type": "result", "job": f"J{i} | Firm", "status": s})
        page.evaluate("window.__away=true")
        self.emit(page, {"type": "end", "code": 0, "t": t})

    def test_run_end_counts_jobs_that_need_a_hand(self):
        w, page = self.open([row("A", "new")])
        page.evaluate("S.run={kind:'apply',done:false,results:[],pause:null}")
        self.run_end(page, ["reviewed", "reviewed", "error", "retry_later", "reviewed"])
        page.wait_for_function("window.__notes.length>0")
        n = self.notes(page)
        self.assertEqual(len(n), 1, n)  # the core's own hidden-tab call does not add a second one
        self.assertIn("3 done, 2 need a hand", n[0]["body"])
        page.evaluate("window.__last.onclick()")
        self.assertEqual(page.evaluate("[S.screen,S.filter]"), ["apps", "attn"])
        self.assertEqual(self.errors, [])

    def test_attn_switch_off_drops_the_need_a_hand_part(self):
        w, page = self.open([row("A", "new")])
        page.evaluate("localSet('alerts',JSON.stringify({attn:false}));S.run={kind:'apply',done:false,results:[],pause:null}")
        self.run_end(page, ["reviewed", "error"])
        page.wait_for_function("window.__notes.length>0")
        self.assertNotIn("need", self.notes(page)[0]["body"])

    def test_old_run_replayed_on_load_is_quiet(self):
        w, page = self.open([row("A", "new")])
        page.evaluate("S.run={kind:'apply',done:false,results:[],pause:null};window.__away=true")
        self.emit(page, {"type": "end", "code": 0, "t": "01:02:03"})
        page.wait_for_function("S.run.done")
        page.wait_for_timeout(300)
        self.assertEqual(self.notes(page), [])

    def test_visible_run_end_shows_a_toast_only(self):
        w, page = self.open([row("A", "new")])
        page.evaluate("S.run={kind:'apply',done:false,results:[],pause:null}")
        t = now_t(page)
        self.emit(page, {"type": "result", "job": "J | F", "status": "error"})
        self.emit(page, {"type": "end", "code": 0, "t": t})
        page.wait_for_function("document.querySelector('#toast').textContent.includes('Run finished')")
        self.assertEqual(self.notes(page), [])

    def test_settings_fieldset_saves_choices(self):
        w, page = self.open([row("A", "new")])
        page.evaluate("openSettings('Notifications')")
        self.assertEqual(page.locator("#alertsSet [data-alert]").count(), 4)
        self.assertTrue(page.locator('[data-alert="deadline"]').is_checked())
        page.locator('[data-alert="run-end"]').uncheck()
        self.assertFalse(page.evaluate("alertPrefs()['run-end']"))
        self.assertTrue(page.evaluate("alertPrefs().pause"))

    def test_settings_explain_blocked_and_default(self):
        w, page = self.open([row("A", "new")])
        page.evaluate("Object.defineProperty(Notification,'permission',{get:()=>'denied',configurable:true});0")
        page.locator("#settings").click()
        self.assertIn("127.0.0.1", page.locator("#alertsSet").inner_text())
        page.locator("#setClose").click()
        page.evaluate("Object.defineProperty(Notification,'permission',{get:()=>'default',configurable:true});0")
        page.locator("#settings").click()
        self.assertEqual(page.locator("#alertOn").count(), 1)


class Retry(Page):
    ROWS = lambda self: [
        row("e1", "error", found="2026-11-01"), row("r1", "retry_later", found="2026-10-01"),
        row("m1", "manual"), row("s1", "submitted"), row("q1", "submitted?"), row("c1", "check"), row("n1", "new")]

    def test_counts_only_error_and_retry_later_and_old_button_is_gone(self):
        w, page = self.open(self.ROWS())
        self.assertEqual(page.locator("#retry").count(), 0)
        btn = page.locator('[data-retry="ask"]')
        self.assertEqual(btn.inner_text().strip(), "Retry 2")
        page.locator('#nav [data-s="apps"]').click()
        self.assertEqual(page.locator('[data-retry="ask"]').inner_text().strip(), "Retry 2")
        self.assertEqual(page.locator("#retry").count(), 0)
        self.assertEqual(self.errors, [])

    def test_no_button_when_nothing_to_retry(self):
        w, page = self.open([row("n1", "new"), row("m1", "manual")])
        self.assertEqual(page.locator("[data-retry]").count(), 0)

    def test_click_confirms_then_starts_those_urls_oldest_first(self):
        w, page = self.open(self.ROWS())
        cmds = []
        w.m.OVERRIDE_CMD = lambda c: cmds.append(c[1:]) or [sys.executable, "-c", "pass"]
        page.locator('[data-retry="ask"]').click()
        self.assertIn("Chrome opens and stops on each review page", page.locator(".retry-ask").inner_text())
        self.assertEqual(cmds, [])
        page.locator('[data-retry="no"]').click()
        self.assertEqual(page.locator(".retry-ask").count(), 0)
        page.locator('[data-retry="ask"]').click()
        page.locator('[data-retry="go"]').click()
        page.wait_for_function("S.screen==='run'")
        self.assertEqual(len(cmds), 1)
        args = cmds[0]
        self.assertEqual([a for a in args if a.startswith("http")], [url("r1"), url("e1")])
        self.assertNotIn("--auto-submit", args)

    def test_row_menu_try_again_sends_one_url_and_only_on_those_rows(self):
        w, page = self.open(self.ROWS())
        cmds = []
        w.m.OVERRIDE_CMD = lambda c: cmds.append(c[1:]) or [sys.executable, "-c", "pass"]
        page.locator('#nav [data-s="apps"]').click()
        page.wait_for_selector("tbody tr")
        self.assertEqual(page.locator("[data-retry-one]").count(), 2)
        page.locator(f'[data-retry-one="{url("e1")}"]').evaluate("b=>b.click()")
        page.wait_for_function("S.screen==='run'")
        self.assertEqual([a for a in cmds[0] if a.startswith("http")], [url("e1")])

    def test_cap_at_25(self):
        rows = [row(f"e{i:02d}", "error", found=f"2026-10-{i + 1:02d}") for i in range(27)]
        w, page = self.open(rows)
        cmds = []
        w.m.OVERRIDE_CMD = lambda c: cmds.append(c[1:]) or [sys.executable, "-c", "pass"]
        page.evaluate("window.__toasts=[];const t=toast;toast=(m,b)=>{__toasts.push(m);t(m,b)}")  # the instant stand-in run's end toast can replace this one
        page.locator('[data-retry="ask"]').click()
        self.assertIn("25 of 27", page.locator(".retry-ask").inner_text())
        page.locator('[data-retry="go"]').click()
        page.wait_for_function("S.screen==='run'")
        self.assertEqual(len([a for a in cmds[0] if a.startswith("http")]), 25)
        self.assertTrue(any("2 more next time" in (m or "") for m in page.evaluate("__toasts")))

    def test_disabled_during_a_run(self):
        w, page = self.open(self.ROWS())
        page.evaluate("S.run={kind:'apply',done:false,results:[],pause:null};render()")
        self.assertTrue(page.locator('[data-retry="ask"]').is_disabled())

    def test_approval_mode_skips_unapproved_rows(self):
        rows = [row("e1", "error", YES), row("e2", "error"), row("r1", "retry_later", YES), row("r2", "retry_later")]
        w, page = self.open(rows, setting="require_approval: true\n")
        # the gate lets only an approved retry_later row run by URL; an errored row is not allowed there
        self.assertEqual(page.locator('[data-retry="ask"]').inner_text().strip(), "Retry 1")
        cmds = []
        w.m.OVERRIDE_CMD = lambda c: cmds.append(c[1:]) or [sys.executable, "-c", "pass"]
        page.locator('[data-retry="ask"]').click()
        page.locator('[data-retry="go"]').click()
        page.wait_for_function("S.screen==='run'")
        self.assertEqual([a for a in cmds[0] if a.startswith("http")], [url("r1")])


if __name__ == "__main__":
    unittest.main()
