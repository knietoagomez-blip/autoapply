"""T17: location dropdowns fall back to the next of locations_ranked when the first isn't listed."""
import unittest

from playwright.sync_api import sync_playwright

import generic
import profile_fields

PROFILE = {"first_name": "Test", "last_name": "User", "locations_ranked": ["Charlotte", "New York", "Chicago"]}
PAGE = """
<label for="a">Preferred office location</label>
<select id="a"><option value="">Select...</option><option value="ny">New York</option><option value="chi">Chicago</option></select>
<label for="b">Location choice #2</label>
<select id="b"><option value="">Select...</option><option value="ny">New York</option><option value="chi">Chicago</option></select>
<label for="c">Third choice office location</label>
<select id="c"><option value="">Select...</option><option value="clt">Charlotte</option><option value="chi">Chicago</option></select>
"""


class RankedLocations(unittest.TestCase):
    def test_pick_option_fallback(self):
        profile_fields.rules(PROFILE)
        opts = [("", "Select..."), ("ny", "New York"), ("chi", "Chicago")]
        self.assertEqual(generic.pick_option(opts, "Charlotte"), "ny")
        self.assertIsNone(generic.pick_option([("", "Select..."), ("x", "Boston")], "Charlotte"))

    def test_no_list_no_change(self):
        profile_fields.rules({"locations_ranked": []})
        self.assertIsNone(generic.pick_option([("", "Select..."), ("ny", "New York")], "Charlotte"))

    def test_mock_page(self):
        with sync_playwright() as pw:
            b = pw.chromium.launch()
            page = b.new_page()
            page.set_content(PAGE)
            generic.fill_selects(page, generic.rules_for(dict(PROFILE)))
            got = [page.locator(f"#{i}").input_value() for i in "abc"]
            b.close()
        self.assertEqual(got, ["ny", "ny", "chi"])


if __name__ == "__main__":
    unittest.main()
