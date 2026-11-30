"""R18: the What's new card on the Overview."""
from unittest import mock

from playwright.sync_api import sync_playwright

import release_notes
from test_approval import Base, row

V = ["%012x" % i for i in range(1, 6)]
ENTRIES = [{"sha": V[i], "pr": i, "title": f"Title number {i}"} for i in range(4, -1, -1)]  # newest first


class WhatsNew(Base):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def open(self, init=None, route=True, reload_after=None):
        box = self.box([row("A", "new")], setting="require_approval: false\n")
        web = self.web(box)
        web.m.DATA_ROOT = box.root
        web.m.PROFILES = box.root / "profiles"
        if route:
            p = mock.patch.object(release_notes, "current", lambda root: ENTRIES)
            p.start()
            self.addCleanup(p.stop)
            p = mock.patch.object(release_notes, "version", lambda root: V[4])
            p.start()
            self.addCleanup(p.stop)
        else:
            p = mock.patch.object(release_notes, "handle_get", lambda w, n, a: (_ for _ in ()).throw(KeyError("x")))
            p.start()
            self.addCleanup(p.stop)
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

    def test_route_returns_entries(self):
        web, page = self.open()
        data = page.evaluate("api('/api/whatsnew')")
        self.assertEqual(data["version"], V[4])
        self.assertEqual(len(data["entries"]), 5)

    def test_first_load_stores_and_shows_nothing(self):
        _, page = self.open()
        page.wait_for_function("localStorage.getItem('aa_whatsnew_seen')")
        self.assertEqual(page.evaluate("localStorage.getItem('aa_whatsnew_seen')"), V[4])
        self.assertEqual(page.locator(".whatsnew").count(), 0)
        self.assertEqual(self.errors, [])

    def test_older_seen_lists_newer_titles_and_dismiss_sticks(self):
        _, page = self.open(init=f"try{{if(!localStorage.getItem('aa_whatsnew_seen'))localStorage.setItem('aa_whatsnew_seen','{V[1]}')}}catch(e){{}}")
        page.locator(".whatsnew").wait_for()
        text = page.locator(".whatsnew").inner_text()
        for n in (4, 3, 2):
            self.assertIn(f"Title number {n}", text)
        self.assertNotIn("Title number 1", text)
        page.locator(".wn-dismiss").click()
        self.assertEqual(page.locator(".whatsnew").count(), 0)
        self.assertEqual(page.evaluate("localStorage.getItem('aa_whatsnew_seen')"), V[4])
        page.reload()
        page.locator("#nav").wait_for()
        page.wait_for_function("S.rows.length>0")
        page.wait_for_timeout(300)
        self.assertEqual(page.locator(".whatsnew").count(), 0)
        self.assertEqual(self.errors, [])

    def test_missing_route_shows_nothing(self):
        _, page = self.open(route=False, init="try{localStorage.setItem('aa_whatsnew_seen','" + V[0] + "')}catch(e){}")
        page.wait_for_timeout(500)
        self.assertEqual(page.locator(".whatsnew").count(), 0)
        self.assertEqual(self.errors, [])


if __name__ == "__main__":
    import unittest
    unittest.main()
