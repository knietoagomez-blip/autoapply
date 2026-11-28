"""QOL interactions: command palette, pipeline, compact list, and the application detail drawer."""
from playwright.sync_api import sync_playwright

from test_approval import Base, row, echo_page_problems


class QolTests(Base):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def open(self, rows=None):
        self.sandbox = self.box([row("A", "new"), row("B", "reviewed"), row("C", "submitted")] if rows is None else rows)
        web = self.web(self.sandbox)
        page = self.browser.new_page(viewport={"width": 1440, "height": 1000})
        self.addCleanup(page.close)
        self.errors = []
        page.on("pageerror", lambda e: self.errors.append(str(e)))
        echo_page_problems(page, self)
        page.goto(web.base)
        page.locator("#view .hero").wait_for()
        return page

    def test_pipeline_filters_and_charts_collapse_by_default(self):
        page = self.open([row("A", "new", "2026-11-26T10:00:00-05:00"), row("B", "reviewed"), row("C", "submitted")])
        self.assertEqual(page.locator(".pipeline-stage").count(), 4)
        self.assertTrue(page.locator("#chartContent").is_hidden())
        self.assertTrue(page.locator("#activityText").is_visible())
        page.locator(".chart-toggle").click()
        self.assertTrue(page.locator("#weeklyChart").is_visible())
        page.locator(".chart-toggle").click()
        page.locator(".pipeline-stage[data-f='new']").click()
        self.assertEqual(page.evaluate("[S.screen,S.filter]"), ["apps", "new"])
        self.assertEqual(page.locator("tbody tr").count(), 1, page.evaluate("({screen:S.screen,filter:S.filter,q:S.q,rows:S.rows.map(r=>r.status),view:document.querySelector('#view').innerText})"))
        self.assertEqual(self.errors, [])

    def test_command_palette_and_focus_mode(self):
        page = self.open()
        page.keyboard.press("Control+k")
        self.assertTrue(page.locator("#commandDlg[open]").is_visible())
        page.locator("#commandInput").fill("Toggle focus mode")
        page.get_by_role("option", name="Toggle focus mode").click()
        self.assertTrue(page.locator("body").evaluate("e=>e.classList.contains('focus-mode')"))
        self.assertTrue(page.locator("#focusToggle").is_visible())
        page.keyboard.press("Control+k")
        page.locator("#commandInput").fill("Toggle focus mode")
        page.get_by_role("option", name="Toggle focus mode").click()
        self.assertFalse(page.locator("body").evaluate("e=>e.classList.contains('focus-mode')"))
        self.assertEqual(self.errors, [])

    def test_detail_drawer_updates_status_and_records_a_timeline(self):
        page = self.open([row("A", "new")])
        page.locator('#nav [data-s="apps"]').click()
        page.locator("tbody tr").first.wait_for()
        page.locator("tbody tr [data-details]").click()
        self.assertTrue(page.locator("#detailDlg[open]").is_visible())
        page.locator("#detailStatus").select_option("reviewed")
        page.locator("#detailStatusSave").click()
        page.locator("tbody tr .p-reviewed").wait_for()
        page.locator("tbody tr [data-details]").click()
        self.assertIn("At review", page.locator("#detailDlg").inner_text())
        self.assertEqual(self.sandbox.rows()[0]["status"], "reviewed")
        self.assertEqual(self.errors, [])

    def test_compact_list_and_settings_categories(self):
        page = self.open()
        page.locator('#nav [data-s="apps"]').click()
        page.locator(".density-toggle").click()
        self.assertTrue(page.locator("html").evaluate("e=>e.classList.contains('compact-rows')"))
        page.locator("#settings").click()
        page.locator(".settings-tab[data-section='Alerts']").click()
        self.assertTrue(page.locator("#alertsSet").is_visible())
        self.assertTrue(page.locator("#themeSet").is_hidden())
        self.assertEqual(self.errors, [])

    def test_run_console_and_empty_state(self):
        page = self.open()
        page.evaluate("S.run={kind:'apply',done:false,results:[],pause:null,job:'Analyst | A'};S.screen='run';render()")
        self.assertTrue(page.locator("#runConsole").is_visible())
        self.assertIn("Automation active", page.locator("#runConsole").inner_text())
        page = self.open([])
        self.assertIn("Your pipeline starts here", page.locator(".empty-state").inner_text())
        self.assertEqual(self.errors, [])
