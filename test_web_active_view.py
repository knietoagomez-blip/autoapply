"""Applications opens on the Active tab (everything but Ineligible and Skipped); All shows every row.
Made-up rows only. Run: python test_web_active_view.py"""
import unittest

from test_approval import url
from test_ats import job
from test_web_alerts import Page

STATUSES = ["new", "reviewed", "submitted", "skipped", "ineligible"]


def rows():
    return [job(f"Firm{i}", url=url(f"f{i}"), status=s, found=f"2026-11-2{i}") for i, s in enumerate(STATUSES)]


class ActiveView(Page):
    def apps(self):
        w, page = self.open(rows())
        page.click('#nav [data-s="apps"]')
        page.wait_for_selector("#view table")
        return w, page

    def shown(self, page):
        return sorted(page.evaluate("filtered().map(r=>r.status)"))

    def test_default_is_active_and_all_shows_everything(self):
        w, page = self.apps()
        self.assertEqual(page.evaluate("S.filter"), "active")
        self.assertEqual(self.shown(page), ["new", "reviewed", "submitted"])
        self.assertEqual(page.locator("#view tbody tr").count(), 3)
        self.assertEqual(page.locator(".tabsbar .tab.on").inner_text().split("\n")[0], "Active")
        page.click('.tabsbar [data-f="all"]')
        self.assertEqual(page.locator("#view tbody tr").count(), 5)
        page.click('.tabsbar [data-f="skipped"]')
        self.assertEqual(self.shown(page), ["skipped"])

    def test_clear_view_returns_to_active(self):
        w, page = self.apps()
        page.click('.tabsbar [data-f="all"]')
        page.fill("#q", "zzz-nothing")
        page.dispatch_event("#q", "input")
        page.click("[data-clear-view]")
        self.assertEqual(page.evaluate("S.filter"), "active")
        self.assertEqual(page.locator("#view tbody tr").count(), 3)

    def test_old_saved_all_restores_as_active_new_all_sticks(self):
        w, page = self.apps()
        page.evaluate("localStorage.setItem('aa_last_'+S.person,JSON.stringify({filter:'all',q:'',sort:'found'}));HO.emit('person',S.person)")
        self.assertEqual(page.evaluate("S.filter"), "active")
        page.evaluate("localStorage.setItem('aa_last_'+S.person,JSON.stringify({filter:'skipped',q:'',sort:'found'}));HO.emit('person',S.person)")
        self.assertEqual(page.evaluate("S.filter"), "skipped")
        page.click('.tabsbar [data-f="all"]')
        page.wait_for_function("JSON.parse(localStorage.getItem('aa_last_'+S.person)||'{}').filter==='all'")
        self.assertEqual(page.evaluate("JSON.parse(localStorage.getItem('aa_last_'+S.person)).v"), 2)
        page.reload()
        page.wait_for_function("S.rows.length>0")
        self.assertEqual(page.evaluate("S.filter"), "all")

    def test_overview_follows_the_active_tab(self):
        w, page = self.open(rows())
        page.wait_for_selector("#view")
        self.assertEqual(page.evaluate("S.filter"), "active")
        self.assertEqual(page.locator("#view .tabsbar .tab.on .c").inner_text(), "3")
        self.assertIn("of 3 in active", page.inner_text("#view .tfoot"))

    def test_person_without_saved_state_starts_on_active(self):
        w, page = self.apps()
        page.click('.tabsbar [data-f="skipped"]')
        page.fill("#q", "zzz-no-match")
        page.evaluate("localStorage.removeItem('aa_last_'+S.person);HO.emit('person',S.person)")
        self.assertEqual(page.evaluate("S.filter"), "active")
        # the page is redrawn with the defaults, not left showing the previous tab and search
        self.assertEqual(page.input_value("#q"), "")
        self.assertIn("on", page.locator('.tabsbar [data-f="active"]').get_attribute("class"))


if __name__ == "__main__":
    unittest.main()
