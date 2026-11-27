"""T11: date fields (native date/month inputs, placeholder boxes, month/day/year dropdowns). Made-up values."""
import datetime
import unittest

from playwright.sync_api import sync_playwright

import dates
import generic

PROFILE = {"first_name": "Test", "last_name": "User", "grad_year": 2028, "grad_month": "May",
           "available_from": "06/01/2027"}

PAGE = """
<label for="g">Expected graduation date</label><input id="g" type="date">
<label for="gm">Graduation month</label><input id="gm" type="month">
<label for="s">Available start date</label><input id="s" type="text" placeholder="MM/DD/YYYY">
<label for="dob">Date of birth</label><input id="dob" type="date">
<fieldset><legend>When do you expect to graduate?</legend>
  <select name="grad_month"><option value="">Month</option><option value="1">January</option><option value="5">May</option></select>
  <select name="grad_day"><option value="">Day</option><option value="1">1</option><option value="15">15</option></select>
  <select name="grad_year"><option value="">Year</option><option>2027</option><option>2028</option></select>
</fieldset>
<label for="name">First name</label><input id="name" type="text">
"""


class Rules(unittest.TestCase):
    def test_parse(self):
        d = datetime.date(2027, 6, 1)
        for t in ("06/01/2027", "2027-06-01", "June 1, 2027", "Jun 2027", "6/2027", d):
            self.assertEqual(dates.parse(t), d, t)
        self.assertIsNone(dates.parse("soon"))

    def test_wanted(self):
        self.assertEqual(dates.wanted("Expected Graduation Date", PROFILE), datetime.date(2028, 5, 1))
        self.assertEqual(dates.wanted("Earliest start date you are available", PROFILE), datetime.date(2027, 6, 1))
        self.assertIsNone(dates.wanted("Date of birth", PROFILE))
        self.assertIsNone(dates.wanted("Today's date", PROFILE))
        self.assertIsNone(dates.wanted("Available start date", {"grad_year": 2028}))  # no available_from

    def test_formats(self):
        d = datetime.date(2027, 6, 1)
        self.assertEqual(dates.formatted(d, "MM/DD/YYYY"), "06/01/2027")
        self.assertEqual(dates.formatted(d, "MM/YYYY"), "06/2027")
        self.assertEqual(dates.formatted(d, "YYYY-MM-DD"), "2027-06-01")
        self.assertEqual(dates.formatted(d, "DD/MM/YYYY"), "01/06/2027")


class MockPage(unittest.TestCase):
    def test_fill(self):
        with sync_playwright() as pw:
            b = pw.chromium.launch()
            page = b.new_page()
            page.set_content(PAGE)
            dates.fill_dates(page, PROFILE, generic.LABEL_JS)
            v = lambda sel: page.locator(sel).input_value()
            got = {k: v(s) for k, s in {"g": "#g", "gm": "#gm", "s": "#s", "dob": "#dob", "name": "#name",
                                       "m": "[name=grad_month]", "d": "[name=grad_day]", "y": "[name=grad_year]"}.items()}
            b.close()
        self.assertEqual(got, {"g": "2028-05-01", "gm": "2028-05", "s": "06/01/2027", "dob": "", "name": "",
                               "m": "5", "d": "1", "y": "2028"})

    def test_nothing_without_profile_dates(self):
        with sync_playwright() as pw:
            b = pw.chromium.launch()
            page = b.new_page()
            page.set_content(PAGE)
            self.assertEqual(dates.fill_dates(page, {"first_name": "Test"}, generic.LABEL_JS), 0)
            b.close()


if __name__ == "__main__":
    unittest.main()
