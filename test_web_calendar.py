"""R22: the Calendar screen shows a month grid, moves between months with the buttons and PageUp / PageDown,
and its Export .ics link downloads the feed."""
import unittest
from datetime import date

from playwright.sync_api import sync_playwright

import firm_notes
from test_approval import Base, row

MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September",
          "October", "November", "December"]


def month_after(d, n):
    m = d.month - 1 + n
    return date(d.year + m // 12, m % 12 + 1, 1)


class CalendarScreenTests(Base):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def open(self, dark=False):
        nxt = month_after(date.today(), 1)
        self.when = nxt.replace(day=12).isoformat()
        self.b = self.box([row("Example Capital", "new", closes=self.when)])
        firm_notes.save(self.b.person, "Example Capital", {"interviews": [{"date": nxt.replace(day=20).isoformat(), "note": "Superday"}]})
        self.w = self.web(self.b)
        page = self.browser.new_page(color_scheme="dark" if dark else "light", accept_downloads=True)
        self.addCleanup(page.close)
        self.errors = []
        page.on("pageerror", lambda e: self.errors.append(str(e)))
        page.goto(self.w.base)
        page.locator('#nav [data-s="calendar"]').click()
        page.locator(".cal-grid").wait_for()
        page.locator(".cal-empty").wait_for()  # wait for the event request, not just the initial loading view
        return page, nxt

    def title(self, d):
        return f"{MONTHS[d.month - 1]} {d.year}"

    def test_empty_month_then_buttons_and_keys(self):
        page, nxt = self.open()
        today = date.today()
        self.assertEqual(page.locator("#calTitle").inner_text(), self.title(today))
        self.assertIn("Nothing this month", page.locator("#calPanel").inner_text())
        self.assertEqual(page.locator(".cal-today").count(), 1)
        page.locator('[data-cal="1"]').click()
        page.locator("#calTitle", has_text=self.title(nxt)).wait_for()
        self.assertTrue(page.locator('[data-cal="1"]').evaluate("el => el === document.activeElement"))
        self.assertEqual(page.locator(".cal-grid .cal-ev").count(), 2)
        self.assertIn("Deadline: Example Capital", page.locator(".cal-list").inner_text())
        self.assertIn("Superday", page.locator(".cal-list").inner_text())
        page.locator("#calPanel").focus()
        page.keyboard.press("PageDown")
        page.locator("#calTitle", has_text=self.title(month_after(today, 2))).wait_for()
        page.keyboard.press("PageUp")
        page.keyboard.press("PageUp")
        page.locator("#calTitle", has_text=self.title(today)).wait_for()
        page.locator('[data-cal="-1"]').click()
        page.locator("#calTitle", has_text=self.title(month_after(today, -1))).wait_for()
        page.locator('[data-cal="0"]').click()
        page.locator("#calTitle", has_text=self.title(today)).wait_for()
        self.assertEqual(self.errors, [])

    def test_assessment_event_renders_with_its_label_and_prep_link(self):
        import assessment_dates
        nxt = month_after(date.today(), 1)
        self.b = self.box([row("Example Capital", "new")])
        assessment_dates.add(self.b.person, {"url": "https://x.test/a", "firm": "Example Capital", "vendor": "HireVue",
                                             "due": nxt.replace(day=14).isoformat()})
        self.w = self.web(self.b)
        page = self.browser.new_page()
        self.addCleanup(page.close)
        self.errors = []
        page.on("pageerror", lambda e: self.errors.append(str(e)))
        page.goto(self.w.base)
        page.locator('#nav [data-s="calendar"]').click()
        page.locator(".cal-empty").wait_for()
        page.locator('[data-cal="1"]').click()
        page.locator("#calTitle", has_text=self.title(nxt)).wait_for()
        self.assertIn("Assessment due: Example Capital", page.locator(".cal-grid .cal-assessment").first.inner_text())
        self.assertIn("Assessment due: Example Capital (HireVue)", page.locator(".cal-list").inner_text())
        self.assertEqual(page.locator(".cal-list a.cal-prep").get_attribute("href"), assessment_dates.PREP_LINKS["HireVue"])
        # a later feature can hide kinds and add its own
        page.evaluate("HO.calendarFilter.push(e=>e.kind!=='assessment')")
        page.locator('[data-cal="0"]').click()
        page.locator('[data-cal="1"]').click()
        page.locator("#calTitle", has_text=self.title(nxt)).wait_for()
        self.assertEqual(page.locator(".cal-grid .cal-ev").count(), 0)
        self.assertEqual(page.evaluate("(()=>{HO.calendarKind('zz','Zed');return typeof HO.calendarKind})()"), "function")
        self.assertEqual(self.errors, [])

    def test_opens_toggle_hides_and_shows_estimated_openings(self):
        import json
        import tempfile
        from pathlib import Path

        import opens_soon
        import prefs
        nxt = month_after(date.today(), 1)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        f = Path(tmp.name) / "early.json"
        f.write_text(json.dumps({"version": 1, "entries": [{
            "id": "acme-insight", "firm": "Example Capital", "program": "Insight Day", "kind": "insight", "class_years": ["sophomore"],
            "last_open": None, "last_open_month": None, "last_close": None, "next_open": nxt.replace(day=12).isoformat(),
            "url": "https://example.com/insight", "source_url": "https://example.com/s", "verified_on": "2026-12-11", "note": ""}]}))
        old = opens_soon.FILE
        opens_soon.FILE = f
        self.addCleanup(setattr, opens_soon, "FILE", old)
        self.b = self.box([row("Example Capital", "new")])
        self.w = self.web(self.b)
        page = self.browser.new_page()
        self.addCleanup(page.close)
        self.errors = []
        page.on("pageerror", lambda e: self.errors.append(str(e)))
        page.goto(self.w.base)
        page.locator('#nav [data-s="calendar"]').click()
        page.locator("#opensToggle").wait_for()
        self.assertIn("Estimated from last year", page.locator("#calPanel").inner_text())
        page.locator('[data-cal="1"]').click()
        page.locator("#calTitle", has_text=self.title(nxt)).wait_for()
        self.assertIn("Opens (stated by the firm): Example Capital Insight Day", page.locator(".cal-list").inner_text())
        page.locator("#opensToggle").uncheck()
        page.locator("#calTitle", has_text=self.title(nxt)).wait_for()
        self.assertEqual(page.locator(".cal-grid .cal-opens").count(), 0)
        self.assertEqual(page.evaluate("localStorage.getItem('aa_opens')"), "0")
        page.locator("#opensToggle").check()
        self.assertEqual(page.locator(".cal-grid .cal-opens").count(), 1)
        # with the toggle on and no tracker match for another person's firm, nothing else appears
        self.assertEqual(prefs.load(self.b.person)["opens_all"], False)
        self.assertEqual(self.errors, [])

    def test_export_link_downloads_ics_dark(self):
        page, _ = self.open(dark=True)
        with page.expect_download() as dl:
            page.locator("#calIcs").click()
        with open(dl.value.path(), "rb") as fh:
            body = fh.read().decode("utf-8")
        self.assertTrue(body.startswith("BEGIN:VCALENDAR\r\n"))
        self.assertEqual(body.count("BEGIN:VEVENT"), 2)
        self.assertIn(f"DTSTART;VALUE=DATE:{self.when.replace('-', '')}", body)
        self.assertEqual(self.errors, [])


if __name__ == "__main__":
    unittest.main()
