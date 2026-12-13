"""M1: class year / sponsorship filter, badges and settings in the page (webapp/app/jobtags.js). Made-up rows and tags."""
import json
import unittest

import job_tags
import prefs
from test_approval import row, echo_page_problems
from test_web_alerts import Page as WebPage

T = lambda **kw: {**{"class_years": [], "grad_years": [], "sponsorship": "", "us_auth_required": False}, **kw}
U = lambda n: f"https://x.example/job/{n}"


def rows():
    out = []
    for n, firm in enumerate(["Alpha", "Beta", "Gamma", "Delta"]):
        r = row(firm, "new")
        r.update(url=U(n), title=f"Summer 2027 Analyst {firm}", found=f"2026-11-{20 + n}")
        out.append(r)
    return out


TAGS = {U(0): T(class_years=["sophomore"]), U(1): T(class_years=["junior", "senior"], sponsorship="no"),
        U(2): T(sponsorship="no", us_auth_required=True)}   # Delta (3) has no tags at all


class JobTagsPage(WebPage):
    def apps(self, saved=None):
        box = self.box(rows(), setting="require_approval: false\n")
        job_tags.save_many(box.person, TAGS)
        if saved:
            prefs.save(box.person, saved)
        w = self.web(box)
        page = self.browser.new_page()
        self.addCleanup(page.close)
        self.errors = []
        page.on("pageerror", lambda e: self.errors.append(str(e)))
        echo_page_problems(page, self)
        page.goto(w.base)
        page.locator("#nav").wait_for()
        page.wait_for_function("S.rows.length>0")
        page.click('#nav [data-s="apps"]')
        page.wait_for_selector("#view table")
        page.wait_for_selector("#cyFilter")
        return w, page, box

    def firms(self, page):
        return page.evaluate("filtered().map(r=>r.firm)")

    def test_filter_hides_other_class_years_but_not_untagged(self):
        w, page, box = self.apps()
        self.assertEqual(sorted(self.firms(page)), ["Alpha", "Beta", "Delta", "Gamma"])
        page.select_option("#cyFilter", "sophomore")
        self.assertEqual(sorted(self.firms(page)), ["Alpha", "Delta", "Gamma"])  # Beta names juniors and seniors only
        page.select_option("#cyFilter", "senior")
        self.assertEqual(sorted(self.firms(page)), ["Beta", "Delta", "Gamma"])
        page.select_option("#cyFilter", "any")
        self.assertEqual(len(self.firms(page)), 4)
        self.assertEqual(self.errors, [])

    def test_badges(self):
        w, page, box = self.apps()
        text = page.locator("#view table").inner_text()
        self.assertIn("Sophomores", text)
        self.assertIn("Juniors, Seniors", text)
        self.assertIn("No sponsorship", text)
        self.assertIn("US work auth", text)

    def test_sponsor_checkbox_only_when_needed(self):
        w, page, box = self.apps()
        self.assertEqual(page.locator("#nosponFilter").count(), 0)
        w, page, box = self.apps(saved={"needs_sponsorship": True})
        self.assertEqual(page.locator("#nosponFilter").count(), 1)
        page.check("#nosponFilter")
        self.assertEqual(sorted(self.firms(page)), ["Alpha", "Delta"])
        page.uncheck("#nosponFilter")
        self.assertEqual(len(self.firms(page)), 4)

    def test_saved_class_year_is_the_starting_filter(self):
        w, page, box = self.apps(saved={"class_year": "senior"})
        self.assertEqual(page.input_value("#cyFilter"), "senior")
        self.assertEqual(sorted(self.firms(page)), ["Beta", "Delta", "Gamma"])
        page.select_option("#cyFilter", "any")
        self.assertEqual(len(self.firms(page)), 4)

    def test_filters_kept_in_saved_views(self):
        w, page, box = self.apps(saved={"needs_sponsorship": True})
        page.select_option("#cyFilter", "junior")
        page.check("#nosponFilter")
        page.click("#vAdd")
        page.fill("#vName", "My juniors")
        page.press("#vName", "Enter")
        views = json.loads(page.evaluate("localStorage.getItem('aa_views_'+S.person)"))
        saved = [v for v in views if v["name"] == "My juniors"][0]
        self.assertEqual((saved["cy"], saved["nospon"]), ("junior", True))
        page.select_option("#cyFilter", "any")
        page.uncheck("#nosponFilter")
        page.click("text=My juniors")
        self.assertEqual(page.input_value("#cyFilter"), "junior")
        self.assertTrue(page.is_checked("#nosponFilter"))

    def test_settings_save_prefs(self):
        w, page, box = self.apps()
        page.evaluate("openSettings('Job filters')")
        page.wait_for_selector("#jtClass")
        page.select_option("#jtClass", "junior")
        page.check("#jtSponsor")
        page.wait_for_function("!!document.querySelector('#toast.show')")
        page.wait_for_timeout(300)
        p = prefs.load(box.person)
        self.assertEqual((p["class_year"], p["needs_sponsorship"]), ("junior", True))


if __name__ == "__main__":
    unittest.main()
