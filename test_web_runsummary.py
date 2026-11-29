"""T52: last apply run summary, filter links, dismissal, and storage failures."""
from playwright.sync_api import sync_playwright

from test_approval import Base, row


class RunSummary(Base):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def open(self, rows=None, init=None):
        box = self.box(rows or [row("A", "new")], setting="require_approval: false\n")
        web = self.web(box)
        # Import caching can leave paths.py pointed at the real checkout in this harness.
        web.m.DATA_ROOT = box.root
        web.m.PROFILES = box.root / "profiles"
        page = self.browser.new_page()
        self.addCleanup(page.close)
        self.errors = []
        page.on("pageerror", lambda e: self.errors.append(str(e)))
        if init:
            page.add_init_script(init)
        page.goto(web.base)
        page.locator("#nav").wait_for()
        page.wait_for_function("S.rows.length>0")
        return web, page

    def send_run(self, page, statuses, kind="apply"):
        page.evaluate("k=>S.run={kind:k,done:false,results:[],pause:null}", kind)
        page.evaluate("()=>onEvent({type:'start',t:new Date().toTimeString().slice(0,8)})")
        for job, status in statuses:
            page.evaluate("x=>onEvent({type:'result',job:x[0],status:x[1]})", [job, status])
        page.evaluate("()=>onEvent({type:'end',code:0,t:new Date().toTimeString().slice(0,8)})")
        page.wait_for_function("S.run.done")
        if kind == "apply":
            page.wait_for_function("document.querySelector('.rs-card')")

    def test_apply_summary_counts_links_and_dismisses(self):
        note = "submitted by hand during pause 2026-11-28"
        rows = [row("FirmA", "reviewed"), row("FirmB", "submitted", notes=note),
                row("FirmC", "submitted"), row("FirmD", "manual"), row("FirmE", "retry_later"),
                row("FirmF", "error"), row("FirmG", "skipped")]
        _, page = self.open(rows)
        self.send_run(page, [("FirmA | Role FirmA | NY", "reviewed"), ("FirmB | Role FirmB | NY", "submitted"),
                             ("FirmC | Role FirmC | NY", "submitted"), ("FirmD | Role FirmD", "manual"),
                             ("FirmE | Role E", "retry_later"), ("FirmF | Role F", "error"),
                             ("FirmG | Role G", "skipped")])
        card = page.locator(".rs-card")
        self.assertIn("Reached review: 2", card.inner_text())
        self.assertIn("1 submitted by hand", card.inner_text())
        self.assertIn("3 needed a hand", card.inner_text())
        self.assertIn("1 skipped", card.inner_text())
        saved = page.evaluate("JSON.parse(localStorage.getItem('aa_lastrun_tester'))")
        self.assertEqual(saved["counts"], {"reviewed": 1, "hand": 1, "atReview": 2, "needsHand": 3, "skipped": 1, "total": 7})
        self.assertGreaterEqual(saved["seconds"], 0)
        card.locator('[data-rs-filter="attn"]').click()
        self.assertEqual(page.evaluate("[S.screen,S.filter]"), ["apps", "attn"])
        page.evaluate("go('overview')")
        card.wait_for()
        page.locator(".rs-card [data-rs-dismiss]").click()
        self.assertEqual(page.evaluate("localStorage.getItem('aa_lastrun_tester')"), "")
        self.assertEqual(page.locator(".rs-card").count(), 0)
        self.assertEqual(self.errors, [])

    def test_search_run_does_not_replace_last_apply_summary(self):
        _, page = self.open()
        page.evaluate("localSet('lastrun_tester',JSON.stringify({version:1,counts:{reviewed:1,hand:0,atReview:1,needsHand:0,skipped:0,total:1},seconds:4}))")
        self.send_run(page, [("New role | Firm", "new")], kind="find")
        saved = page.evaluate("JSON.parse(localStorage.getItem('aa_lastrun_tester'))")
        self.assertEqual(saved["seconds"], 4)
        self.assertEqual(saved["counts"]["total"], 1)
        self.assertEqual(self.errors, [])

    def test_corrupt_or_unavailable_local_storage_is_safe(self):
        _, page = self.open(init="""
          Object.defineProperty(Storage.prototype,'getItem',{value(){throw new Error('blocked')},configurable:true});
          Object.defineProperty(Storage.prototype,'setItem',{value(){throw new Error('blocked')},configurable:true});
        """)
        page.evaluate("S.run={kind:'apply',done:false,results:[],pause:null};onEvent({type:'start'});onEvent({type:'result',job:'A',status:'error'});onEvent({type:'end',code:0})")
        page.wait_for_function("S.run.done")
        self.assertTrue(page.locator("#nav").is_visible())
        self.assertEqual(page.locator(".rs-card").count(), 0)
        self.assertEqual(self.errors, [])

    def test_corrupt_saved_summary_is_ignored(self):
        _, page = self.open(init="localStorage.setItem('aa_lastrun_tester','{bad json')")
        self.assertEqual(page.locator(".rs-card").count(), 0)
        self.assertEqual(self.errors, [])


if __name__ == "__main__":
    import unittest
    unittest.main()
