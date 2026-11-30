"""The location filter on Applications (webapp/app/location.js): how location text is grouped, filtering
together with the other filters, saved views, per-person restore and CSV export. Made-up rows."""
import json
import unittest

from test_approval import url
from test_ats import job
from test_web_alerts import Page as WebPage

PLACES = [("Alpha", "New York, NY"), ("Beta", "Jersey City, NJ"), ("Gamma", "Boston, MA; Austin, TX"),
          ("Delta", ""), ("Epsilon", "London"), ("Zeta", "Houston")]


def rows(ats=True, places=True):
    made = [job(firm, url=url(firm.lower()), found=f"2026-11-2{i}", location=where if places else "")
            for i, (firm, where) in enumerate(PLACES)]
    if ats:
        for r, name in zip(made, ("Workday", "Workday", "Lever", "Workday", "Lever", "Lever")):
            r["ats"] = name
    return made


class LocationPage(WebPage):
    def apps(self, **kw):
        w, page = self.open(rows(**kw))
        page.click('#nav [data-s="apps"]')
        page.wait_for_selector("#view table")
        return w, page

    def shown(self, page):
        return sorted(page.evaluate("filtered().map(r=>r.firm)"))

    def test_how_text_is_grouped(self):
        w, page = self.apps()
        cases = {
            "New York, NY": ["nyc", "NY"], "NYC": ["nyc", "NY"], "New York": ["nyc", "NY"],
            "New York City": ["nyc", "NY"], "New York City Metropolitan Area": ["nyc", "NY"],
            "Jersey City, NJ": ["nyc", "NJ"], "New York, United States": ["NY"], "Albany, NY": ["NY"],
            "Hoboken, NJ": ["NJ"], "Boston, MA, United States": ["MA"], "Boston, Massachusetts": ["MA"],
            "Hilton Head Island, South Carolina Area": ["SC"], "Texas": ["TX"], "Houston": ["TX"],
            "Atlanta": ["GA"], "Morristown": ["NJ"], "Chicago, IL (Hybrid)": ["IL"],
            "Washington, D.C.": ["DC"], "Washington, DC 20001": ["DC"], "Washington": ["other"],
            "New York, NY / Boston, MA": ["nyc", "NY", "MA"], "Austin, TX or Remote": ["TX"],
            "United States": ["other"], "Remote": ["other"], "London, UK": ["other"], "Toronto, ON": ["other"],
            "Springfield": ["other"], "constructor": ["other"], "": ["none"], "   ": ["none"],
        }
        got = page.evaluate("list=>list.map(HO.loc.groups)", list(cases))
        for (text, want), have in zip(cases.items(), got):
            with self.subTest(text=text):
                self.assertEqual(have, want)

    def test_filter_with_job_system_search_and_tab(self):
        w, page = self.apps()
        options = page.locator("#locFilter option").all_inner_texts()
        self.assertEqual(options, ["All locations", "New York City area (2)", "MA (1)", "NJ (1)", "NY (1)", "TX (2)",
                                   "Other (1)", "No location (1)"])
        page.select_option("#locFilter", "nyc")
        self.assertEqual(self.shown(page), ["Alpha", "Beta"])
        self.assertIn("Showing 2 of 6", page.inner_text("#view .tfoot"))
        self.assertEqual(page.locator("#view tbody tr").count(), 2)
        page.select_option("#locFilter", "TX")
        self.assertEqual(self.shown(page), ["Gamma", "Zeta"])
        page.select_option("#atsFilter", "Lever")
        page.evaluate("S.q='zeta';render()")
        self.assertEqual(self.shown(page), ["Zeta"])
        page.evaluate("S.q='';S.filter='submitted';render()")
        self.assertEqual(self.shown(page), [])
        page.evaluate("S.filter='all';render()")
        page.select_option("#atsFilter", "")
        page.select_option("#locFilter", "none")
        self.assertEqual(self.shown(page), ["Delta"])
        page.select_option("#locFilter", "")
        self.assertEqual(len(self.shown(page)), 6)
        self.assertEqual(self.errors, [])

    def test_saved_views_reload_and_missing_value(self):
        w, page = self.apps()
        page.evaluate("localSet('views_'+S.person,JSON.stringify([{name:'Plain',filter:'all',q:'',sort:'found'}]))")
        page.evaluate("render()")
        page.select_option("#locFilter", "MA")
        page.click("#vAdd")
        page.fill("#vName", "Boston side")
        page.click('#vForm button[type="submit"]')
        saved = json.loads(page.evaluate("localGet('views_'+S.person)"))
        self.assertEqual(saved[-1]["loc"], "MA")
        self.assertEqual(saved[0], {"name": "Plain", "filter": "all", "q": "", "sort": "found"})
        page.reload()
        page.wait_for_function("S.rows.length>0 && S.loc==='MA'")
        page.click('#nav [data-s="apps"]')
        self.assertEqual(self.shown(page), ["Gamma"])
        self.assertEqual(page.locator(".vchip.on .vc").all_inner_texts(), ["Boston side"])
        page.locator(".vc", has_text="Plain").click()
        self.assertEqual((page.evaluate("S.loc"), len(self.shown(page))), ("", 6))
        self.assertNotIn("loc", json.loads(page.evaluate("localGet('last_'+S.person)")))
        page.evaluate("S.loc='WY';render()")  # nothing there: still shown in the list, so it can be changed
        self.assertEqual(page.locator("#locFilter").input_value(), "WY")
        self.assertIn("WY (0)", page.locator("#locFilter option").all_inner_texts())
        page.evaluate("localStorage.removeItem('aa_last_'+S.person);HO.emit('person',S.person)")  # nothing saved: cleared
        self.assertEqual(page.evaluate("S.loc"), "")
        self.assertEqual(self.errors, [])

    def test_export_this_view_follows_the_filter(self):
        w, page = self.apps()
        page.select_option("#locFilter", "TX")
        text = page.evaluate("HO.export.toCsv(filtered(),{})")
        self.assertEqual([line.split(",")[0] for line in text.strip().split("\r\n")[1:]], ["Zeta", "Gamma"])
        self.assertIn('"Boston, MA; Austin, TX"', text)
        self.assertEqual(self.errors, [])

    def test_no_locations_no_filter_even_with_a_saved_one(self):
        w, page = self.apps(places=False)
        self.assertEqual(page.locator("#locFilter").count(), 0)
        page.evaluate("S.loc='NY';render()")
        self.assertEqual(len(self.shown(page)), 6)
        self.assertEqual(self.errors, [])

    def test_phone_width_and_both_themes(self):
        w, page = self.apps()
        page.set_viewport_size({"width": 390, "height": 800})
        for theme in ("light", "dark"):
            page.emulate_media(color_scheme=theme)
            # Read both boxes in one frame so the entrance animation cannot skew their positions.
            boxes = page.evaluate("""() => Object.fromEntries(['atsFilter', 'locFilter'].map(id => {
                const {x, y, width, height} = document.getElementById(id).getBoundingClientRect();
                return [id, {x, y, width, height}];
            }))""")
            box = boxes["locFilter"]
            self.assertTrue(box and box["x"] >= 0 and box["x"] + box["width"] <= 390, box)
            self.assertGreater(box["y"], boxes["atsFilter"]["y"])  # stacked
        self.assertEqual(page.get_by_label("Location").count(), 1)
        page.set_viewport_size({"width": 1280, "height": 800})
        boxes = page.evaluate("""() => Object.fromEntries(['atsFilter', 'locFilter'].map(id => {
            const {x, y, width, height} = document.getElementById(id).getBoundingClientRect();
            return [id, {x, y, width, height}];
        }))""")
        a, b = boxes["atsFilter"], boxes["locFilter"]
        self.assertLess(abs(a["y"] - b["y"]), 2)  # side by side
        self.assertEqual(self.errors, [])


del WebPage  # its own tests run in test_web_alerts.py


if __name__ == "__main__":
    unittest.main()
