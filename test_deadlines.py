"""T41: closing dates (deadlines.py, find_jobs.py's one call, webapp/app/deadlines.js)."""
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import sync_playwright

import csvstore
import deadlines
import find_jobs as f
from test_approval import Base, row

TODAY = date(2026, 11, 27)

CASES = [
    ("Apply by January 15, 2027.", "", "2027-01-15"),
    ("Apply by Jan 15 2027", "", "2027-01-15"),
    ("Please apply by 15 January 2027 to be considered", "", "2027-01-15"),
    ("Application deadline: 1/15/2027", "", "2027-01-15"),
    ("Application deadline: 01/15/27", "", "2027-01-15"),
    ("Application deadline 2027-01-15", "", "2027-01-15"),
    ("Applications close on December 4, 2026", "", "2026-12-04"),
    ("Applications are due Dec. 4, 2026", "", "2026-12-04"),
    ("Closing date: 4th December 2026", "", "2026-12-04"),
    ("Posting end date: 12/04/2026", "", "2026-12-04"),
    ("We are accepting applications until Dec 10, 2026.", "", "2026-12-10"),
    ("Role is open until December 31, 2026", "", "2026-12-31"),
    ("Deadline to apply: Dec 4, 2026", "", "2026-12-04"),
    ("Apply before Dec 4", "", "2026-12-04"),                  # no year: next Dec 4
    ("Apply by Jan 5", "", "2027-01-05"),                      # no year, year rolls over
    ("Apply by Jan 5", "2026-12-20", "2027-01-05"),            # posted in December
    ("Apply by Dec 4", "2026-11-20", "2026-12-04"),
    ("Apply by January 15, 2027. Apply by Dec 20, 2026.", "", "2026-12-20"),  # earliest wins
    ("APPLY BY DEC 4, 2026", "", "2026-12-04"),
    # traps: dates that are not the close date
    ("Start date: January 15, 2027", "", ""),
    ("Program begins June 1, 2027. Apply early.", "", ""),
    ("Application deadline and start date: June 1, 2027", "", ""),
    ("Applications close. Start date: Jan 5, 2027", "", ""),
    ("Class of 2028. Apply by graduation, May 2028", "", ""),
    ("Posted on November 20, 2026", "", ""),
    ("Summer 2027 (June 1 - August 13, 2027). Apply soon.", "", ""),
    ("Applications may close on short notice. Program starts June 1 2027", "", ""),
    # out of range
    ("Apply by November 1, 2026", "", ""),                     # past
    ("Apply by December 1, 2028", "", ""),                     # more than 400 days away
    ("Apply by February 30, 2027", "", ""),                    # not a real date
    ("", "", ""),
    ("We love interns. No deadline mentioned.", "", ""),
]


class ParserTests(unittest.TestCase):
    def test_table(self):
        for text, posted, want in CASES:
            with self.subTest(text=text, posted=posted):
                self.assertEqual(deadlines.find_close_date(text, posted, TODAY), want)

    def test_yesterday_still_counts_but_two_days_ago_does_not(self):
        self.assertEqual(deadlines.find_close_date("Apply by Nov 26, 2026", "", TODAY), "2026-11-26")
        self.assertEqual(deadlines.find_close_date("Apply by Nov 25, 2026", "", TODAY), "")

    def test_html_whitespace_and_newlines(self):
        self.assertEqual(deadlines.find_close_date("Application\n  deadline:\n\nJan 15,\n2027", "", TODAY), "2027-01-15")

    def test_none_is_safe(self):
        self.assertEqual(deadlines.find_close_date(None, None, TODAY), "")


class R:
    def raise_for_status(self):
        pass


class Person:
    def __init__(self, root):
        self.tracker = root / "tracker.csv"
        self.profile = root / "profile.yaml"
        self.label = lambda: "tester"

    def run_holder(self):
        return None


class FindJobsTests(unittest.TestCase):
    def add(self, jobs):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        person = Person(Path(tmp.name))
        csvstore.save_rows([], person.tracker)
        with patch.object(f.paths, "ROOT", Path(tmp.name)), patch("builtins.print"):
            f.add_to_tracker(person, [("Acme", jobs, "Acme")], {"year": "2027", "title_any_of": "summer|intern"})
        return person.tracker.read_text(), csvstore.load_rows(person.tracker)

    def job(self, n, desc):
        title = ["2027 Investment Banking Summer Analyst", "2027 Private Equity Summer Intern", "2027 Sales & Trading Summer Analyst"][n - 1]
        return {"title": title, "location": ["New York", "Boston", "Chicago"][n - 1], "posted": "",
                "url": f"https://x.com/job/{n}", "desc": desc}

    def test_closes_only_when_a_date_was_found(self):
        soon = date.today().replace(year=date.today().year + 1, month=1, day=15)
        text, rows = self.add([self.job(1, f"Great role. Apply by {soon:%B} {soon.day}, {soon.year}."), self.job(2, "Great role.")])
        got = {r["url"]: r for r in rows}
        self.assertEqual(got["https://x.com/job/1"]["closes"], soon.isoformat())
        self.assertEqual(got["https://x.com/job/2"]["closes"], "")

    def test_no_dates_means_no_new_column(self):
        text, rows = self.add([self.job(1, "Great role."), self.job(2, "")])
        self.assertNotIn("closes", text.splitlines()[0].split(","))
        self.assertEqual(len(rows), 2)

    def test_the_users_own_date_wins_on_an_existing_row(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        person = Person(Path(tmp.name))
        csvstore.save_rows([{"url": "https://x.com/job/1", "firm": "Acme", "title": "2027 Investment Banking Summer Analyst", "status": "new", "closes": "2026-12-31"}], person.tracker)
        soon = date.today().replace(year=date.today().year + 1, month=1, day=15)
        with patch.object(f.paths, "ROOT", Path(tmp.name)), patch("builtins.print"):
            f.add_to_tracker(person, [("Acme", [self.job(1, f"Apply by {soon:%B} {soon.day}, {soon.year}")], "Acme")],
                             {"year": "2027", "title_any_of": "summer|intern"})
        rows = csvstore.load_rows(person.tracker)
        self.assertEqual((len(rows), rows[0]["closes"]), (1, "2026-12-31"))


NOW = datetime(2026, 12, 1, 10, 0)  # fixed page clock
STUB = """()=>{window.__n=[];
  window.Notification=function(t,o){window.__n.push([t,o&&o.body])};Notification.permission="granted";
  Object.defineProperty(document,"hidden",{get:()=>true})}"""


class PageTests(Base):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def open(self, rows, theme=None, viewport=None, init=None):
        box = self.box(rows, setting="")
        self.web_ = self.web(box)
        self.box_ = box
        page = self.browser.new_page(viewport=viewport or {"width": 1440, "height": 900})
        self.addCleanup(page.close)
        self.errors = []
        page.on("pageerror", lambda e: self.errors.append(str(e)))
        page.clock.set_fixed_time(NOW)
        page.add_init_script(f"({STUB})()" + (f";{init}" if init else ""))
        if theme:
            page.add_init_script(f"try{{localStorage.setItem('aa_theme','{theme}')}}catch(e){{}}")
        page.goto(self.web_.base)
        page.locator("#nav button").first.wait_for()
        return page

    def badges(self, page):
        page.locator('#nav [data-s="apps"]').click()
        page.locator("tbody tr").first.wait_for()
        return {r.locator(".s").first.inner_text().split(" · ")[0]: r.locator(".pill.dl").first.inner_text() if r.locator(".pill.dl").count() else None
                for r in page.locator("tbody tr").all()}

    def rows(self):
        return [row("Ten", "new", closes="2026-12-11"), row("Five", "new", closes="2026-12-06"),
                row("Two", "new", closes="2026-12-03"), row("Tomorrow", "new", closes="2026-12-02"),
                row("Today", "new", closes="2026-12-01"), row("Gone", "new", closes="2026-11-30"),
                row("Sent", "submitted", closes="2026-12-02"), row("Skipped", "skipped", closes="2026-12-02"),
                row("None", "new")]

    def test_badges_text_and_colors(self):
        page = self.open(self.rows())
        b = self.badges(page)
        self.assertEqual(b["Ten"], "Closes in 10 days")
        self.assertEqual(b["Five"], "Closes in 5 days")
        self.assertEqual(b["Two"], "Closes in 2 days")
        self.assertEqual(b["Tomorrow"], "Closes tomorrow")
        self.assertEqual(b["Today"], "Closes today")
        self.assertEqual(b["Gone"], "Closed Nov 30?")
        for name in ("Sent", "Skipped", "None"):
            self.assertIsNone(b[name], name)
        cls = lambda n: page.locator("tbody tr", has_text=f"Role {n}").locator(".pill.dl").get_attribute("class")
        self.assertIn("dl-ok", cls("Ten"))
        self.assertIn("dl-warn", cls("Five"))
        self.assertIn("dl-bad", cls("Two"))
        self.assertIn("dl-bad", cls("Tomorrow"))
        self.assertIn("dl-bad", cls("Today"))
        self.assertIn("dl-past", cls("Gone"))
        self.assertEqual(self.errors, [])

    def test_set_change_and_clear_with_the_dialog(self):
        page = self.open([row("A", "new"), row("B", "submitted")])
        page.locator('#nav [data-s="apps"]').click()
        page.locator("tbody tr").first.wait_for()
        tr = page.locator("tbody tr", has_text="Role A")
        self.assertEqual(tr.locator(".pill.dl").count(), 0)
        tr.locator("summary").click()
        page.locator("details.more[open]").wait_for()
        page.locator("details.more[open] [data-dl]").click()
        self.assertEqual(page.locator("#dlTitle").inner_text(), "Closing date")
        page.fill("#dlDate", "2026-12-04")
        page.locator("#dlSave").click()
        page.locator("tbody tr", has_text="Role A").locator(".pill.dl").wait_for()
        self.assertEqual(self.box_.rows()[0]["closes"], "2026-12-04")
        self.assertEqual(page.locator("tbody tr", has_text="Role A").locator(".pill.dl").inner_text(), "Closes in 3 days")
        page.locator("tbody tr", has_text="Role A").locator("summary").click()
        page.locator("details.more[open]").wait_for()
        self.assertEqual(page.locator("details.more[open] [data-dl]").inner_text().strip(), "Change closing date")
        page.locator("details.more[open] [data-dl]").click()
        self.assertEqual(page.input_value("#dlDate"), "2026-12-04")
        page.locator("#dlClear").click()
        page.wait_for_function("document.querySelectorAll('.pill.dl').length===0")
        self.assertEqual(self.box_.rows()[0]["closes"], "")
        self.assertEqual(self.errors, [])

    def test_closing_soon_card_order_and_hidden_when_empty(self):
        page = self.open(self.rows())
        card = page.locator(".dlcard")
        card.wait_for()
        names = [t.strip() for t in card.locator(".dlrow .t").all_inner_texts()]
        # within 14 days, unsent, soonest first, at most 5
        self.assertEqual(names, ["Role Today", "Role Tomorrow", "Role Two", "Role Five", "Role Ten"])
        self.assertIn("today", card.locator(".dlrow .s").first.inner_text())
        self.assertIn("in 5 days", card.locator(".dlrow .s").nth(3).inner_text())
        self.assertEqual(card.locator("button[disabled]").count(), 0)
        page2 = self.open([row("A", "new"), row("B", "new", closes="2027-03-01")])
        self.assertEqual(page2.locator(".dlcard").count(), 0)

    def test_the_card_caps_at_five(self):
        page = self.open([row(f"F{i}", "new", closes=f"2026-12-0{i + 2}") for i in range(7)])
        page.locator(".dlcard").wait_for()
        self.assertEqual(page.locator(".dlcard .dlrow").count(), 5)

    def test_the_card_apply_button_is_off_during_a_run(self):
        page = self.open([row("A", "new", closes="2026-12-03")])
        page.locator(".dlcard").wait_for()
        page.evaluate("S.run={kind:'apply',done:false,results:[],pause:null};render()")
        self.assertTrue(page.locator(".dlcard button").is_disabled())

    def test_published_for_the_sidebar_card(self):
        page = self.open(self.rows())
        page.locator(".dlcard").wait_for()
        got = page.evaluate("HO.data.closingSoon.map(r=>r.firm)")
        self.assertEqual(got, ["Today", "Tomorrow", "Two", "Five"])  # next 7 days, unsent

    def test_one_reminder_a_day(self):
        page = self.open([row("Citi", "new", closes="2026-12-03"), row("Lazard", "new", closes="2026-12-02"),
                          row("Far", "new", closes="2026-12-20")])
        page.wait_for_function("window.__n.length>0")
        self.assertEqual(page.evaluate("__n"), [["2 postings close soon", "Lazard, Citi: by Dec 3"]])
        page.evaluate("loadTracker()")  # tracker events again: still just one for the day
        page.wait_for_timeout(300)
        self.assertEqual(len(page.evaluate("__n")), 1)
        page.reload()
        page.locator("#nav button").first.wait_for()
        page.wait_for_timeout(300)
        self.assertEqual(page.evaluate("localStorage.getItem('aa_deadline_ping_tester')"), "2026-12-01")
        self.assertEqual(len(page.evaluate("__n")), 0)  # new page load, stub reset, key remembered
        self.assertEqual(self.errors, [])

    def test_no_reminder_when_nothing_closes_within_three_days(self):
        page = self.open([row("A", "new", closes="2026-12-10"), row("B", "submitted", closes="2026-12-02")])
        page.wait_for_timeout(400)
        self.assertEqual(page.evaluate("__n"), [])
        self.assertIsNone(page.evaluate("localStorage.getItem('aa_deadline_ping_tester')"))

    def test_no_dates_means_nothing_changes(self):
        page = self.open([row("A", "new"), row("B", "new")])
        self.badges(page)
        self.assertEqual(page.locator(".pill.dl").count(), 0)
        self.assertEqual(page.locator(".dlcard").count(), 0)
        self.assertEqual(self.errors, [])

    def test_screenshots(self):
        import os
        out = os.environ.get("DEADLINES_SHOTS")
        if not out:
            self.skipTest("set DEADLINES_SHOTS to a folder to save screenshots")
        for theme in ("dark", "light"):
            page = self.open(self.rows(), theme=theme)
            page.locator(".dlcard").wait_for()
            page.wait_for_timeout(1200)  # entrance animation
            page.locator(".dlcard").scroll_into_view_if_needed()
            page.screenshot(path=f"{out}/f-closing-soon-{theme}.png")
            self.badges(page)
            page.wait_for_timeout(1200)
            page.screenshot(path=f"{out}/f-badges-{theme}.png")
            page.locator("tbody tr", has_text="Role Ten").locator("summary").click()
            page.locator("details.more[open] [data-dl]").click()
            page.wait_for_timeout(400)
            page.screenshot(path=f"{out}/f-dialog-{theme}.png")
        page = self.open(self.rows(), viewport={"width": 390, "height": 844})
        page.locator(".dlcard").wait_for()
        page.wait_for_timeout(1200)
        page.locator(".dlcard").scroll_into_view_if_needed()
        page.screenshot(path=f"{out}/f-closing-soon-phone.png")

if __name__ == "__main__":
    unittest.main()
