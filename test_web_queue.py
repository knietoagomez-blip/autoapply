"""R20b: the web part of "Fill first, review after": the switch, the --queue flag, the strip, the Queued list."""
import json
import sys
import time

from playwright.sync_api import sync_playwright

from test_approval import Base, row

STAND_IN = r"""
import json, sys
def p(**d): print("@@progress " + json.dumps(d), flush=True)
print("== FirmA | Role A", flush=True)
p(stage="queue", page=2, total=5)
input("\n>>> Can't find a Next button.\n    Press Enter here when done... ")
p(stage="review", page=1, total=3)
input("\n>>> Review page.\n    Press Enter here when done... ")
"""


class QueueWeb(Base):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def open(self, rows=None):
        box = self.box(rows or [row("A", "new")], setting="require_approval: false\n")
        web = self.web(box)
        web.m.DATA_ROOT = box.root
        web.m.PROFILES = box.root / "profiles"
        page = self.browser.new_page()
        self.addCleanup(page.close)
        self.errors = []
        page.on("pageerror", lambda e: self.errors.append(str(e)))
        page.goto(web.base)
        page.locator("#nav").wait_for()
        page.wait_for_function("S.rows.length>0")
        return box, web, page

    def capture(self, web):
        cmds = []
        web.m.OVERRIDE_CMD = lambda c: cmds.append(c[1:]) or [sys.executable, "-c", "pass"]
        self.addCleanup(setattr, web.m, "OVERRIDE_CMD", None)
        return cmds

    def go_apps(self, page):
        page.evaluate("go('apps')")
        page.locator("#queueOn").wait_for()

    def wait_run_done(self, web):
        for _ in range(100):
            r = web.m.RUNS.get("tester")
            if r and r.done:
                return
            time.sleep(0.05)

    def test_switch_off_sends_no_queue(self):
        _, web, page = self.open()
        cmds = self.capture(web)
        self.go_apps(page)
        self.assertFalse(page.locator("#queueOn").is_checked())
        page.evaluate("begin('/api/apply',{limit:5})")
        self.wait_run_done(web)
        self.assertEqual(len(cmds), 1)
        self.assertNotIn("--queue", cmds[0])
        self.assertEqual(self.errors, [])

    def test_switch_on_sends_queue_5_and_survives_reload(self):
        _, web, page = self.open()
        cmds = self.capture(web)
        self.go_apps(page)
        page.locator("#queueOn").check()
        self.assertEqual(page.evaluate("localStorage.getItem('aa_queue')"), "1")
        page.reload()
        page.locator("#nav").wait_for()
        self.go_apps(page)
        self.assertTrue(page.locator("#queueOn").is_checked())
        self.assertIn("Fills up to 5 applications", page.locator(".queue-hint").inner_text())
        page.evaluate("begin('/api/apply',{limit:5})")
        self.wait_run_done(web)
        self.assertEqual(cmds[0][cmds[0].index("--queue"):], ["--queue", "5"])
        page.wait_for_function("S.run&&S.run.done")
        self.go_apps(page)
        page.locator("#queueOn").uncheck()
        self.assertIsNone(page.evaluate("localStorage.getItem('aa_queue')"))
        self.assertEqual(self.errors, [])

    def test_urls_runs_never_get_queue(self):
        _, web, page = self.open()
        cmds = self.capture(web)
        self.go_apps(page)
        page.locator("#queueOn").check()
        page.evaluate("begin('/api/apply',{urls:['https://example.com/job']})")
        self.wait_run_done(web)
        self.assertNotIn("--queue", cmds[0])

    def test_server_validation(self):
        box = self.box([row("A", "new")], setting="require_approval: false\n")
        web = self.web(box)
        cmds = self.capture(web)
        for q in (0, None, False):
            code, _ = web.call("/api/apply", {"limit": 1, "queue": q})
            self.assertEqual(code, 200)
            self.wait_run_done(web)
        self.assertEqual(len(cmds), 3)
        for c in cmds:
            self.assertNotIn("--queue", c)
        for q in (11, "x", -1, 2.5, True):
            code, body = web.call("/api/apply", {"limit": 1, "queue": q})
            self.assertEqual(code, 400, q)
            self.assertEqual(body["error"], "Queue size must be 1 to 10.")
        self.assertEqual(len(cmds), 3)
        code, _ = web.call("/api/apply", {"urls": ["https://example.com/j"], "queue": 5})
        self.assertEqual(code, 200)
        self.wait_run_done(web)
        self.assertNotIn("--queue", cmds[-1])
        code, _ = web.call("/api/apply", {"limit": 1, "queue": 10})
        self.assertEqual(code, 200)
        self.wait_run_done(web)
        self.assertEqual(cmds[-1][-2:], ["--queue", "10"])

    def test_queue_route_without_file(self):
        box = self.box([row("A", "new")], setting="require_approval: false\n")
        web = self.web(box)
        self.assertEqual(web.call("/api/queue"), (200, {"items": []}))
        d = box.person / "filled_fields"
        d.mkdir(parents=True)
        (d / "index.json").write_text("not json", encoding="utf-8")
        self.assertEqual(web.call("/api/queue"), (200, {"items": []}))

    def test_strip_and_queued_list(self):
        box, web, page = self.open()
        d = box.person / "filled_fields"
        d.mkdir(parents=True)
        items = [{"n": 1, "url": "u1", "firm": "Firm <b>A</b>", "title": "Analyst", "state": "reviewing"},
                 {"n": 2, "url": "u2", "firm": "Firm B", "title": "Intern", "state": "queued"}]
        (d / "index.json").write_text(json.dumps(items), encoding="utf-8")
        web.m.OVERRIDE_CMD = lambda c: [sys.executable, "-u", "-c", STAND_IN]
        self.addCleanup(setattr, web.m, "OVERRIDE_CMD", None)
        page.evaluate("begin('/api/apply',{limit:1})")
        page.locator(".run-progress").wait_for()
        page.wait_for_function("document.querySelector('.run-progress li.active')?.textContent==='Filling 2 of 5'")
        page.locator("#cont").wait_for()
        box_text = page.locator(".queue-list").inner_text()
        self.assertIn("Queued:", box_text)
        self.assertIn("Firm <b>A</b>", box_text)  # escaped, shown as text
        self.assertIn("Firm B", box_text)
        self.assertEqual(page.locator(".queue-list b").count(), 1)
        page.locator("#cont").click()
        page.wait_for_function("document.querySelector('.run-progress li.active')?.textContent==='Review 1 of 3'")
        page.locator("#cont").click()
        self.assertEqual(self.errors, [])


if __name__ == "__main__":
    import unittest
    unittest.main()
