"""Dec 3 job extras in the page (webapp/app/jobextras.js): favorites star and sort, role guess / filter / override,
outcome pill, Remove with Undo, contacts badge opening Firms, the roles question on Overview and in Profile, and
the Last run card gone. Made-up rows."""
import unittest

from test_approval import row
from test_web_alerts import Page as WebPage


def job(firm, status, title, found):
    r = row(firm, status)
    r.update(title=title, found=found)
    return r


def rows():
    return [job("Alpha", "new", "Summer 2027 Investment Banking Analyst", "2026-11-20"),
            job("Beta", "new", "2027 Sales & Trading Summer Analyst", "2026-11-22"),
            job("Gamma", "new", "Private Equity Intern 2027", "2026-11-21"),
            job("Delta", "submitted", "Quantitative Trading Intern", "2026-11-19"),
            job("Epsilon", "new", "Software Engineer Intern", "2026-11-18")]


class JobExtras(WebPage):
    def apps(self):
        w, page = self.open(rows())
        page.click('#nav [data-s="apps"]')
        page.wait_for_selector("#view table")
        return w, page

    def order(self, page):
        return page.evaluate("filtered().map(r=>r.firm)")

    def test_role_guess(self):
        w, page = self.apps()
        cases = {"Equity Research Summer Analyst": "Research", "Quant Strats Intern": "Quant",
                 "Global Markets Summer Analyst": "S&T", "M&A Summer Analyst": "IB",
                 "Private Equity Summer Associate Intern": "PE", "Asset Management Intern": "AM",
                 "Corporate Development Intern": "Corp Dev", "Management Consulting Intern": "Consulting",
                 "Credit Risk Intern": "Risk", "Leveraged Lending Intern": "Credit", "Technology Analyst": "SWE",
                 "Summer Intern": "Other"}
        got = page.evaluate("t=>t.map(x=>HO.role.guess({title:x,desk:''}))", list(cases))
        for (t, want), have in zip(cases.items(), got):
            with self.subTest(title=t):
                self.assertEqual(have, want)
        self.assertEqual(self.errors, [])

    def test_star_sorts_first_and_survives_reload(self):
        w, page = self.apps()
        self.assertEqual(self.order(page)[0], "Beta")
        page.click('#view tbody tr:has-text("Epsilon") .favstar')
        page.wait_for_function("S.rows.find(r=>r.firm==='Epsilon').favorite==='yes'")
        self.assertEqual(self.order(page)[0], "Epsilon")
        self.assertEqual(page.locator("#view tbody tr").first.locator(".favstar.on").count(), 1)
        self.assertEqual(w.box.rows()[4]["favorite"], "yes")
        page.select_option("#sort", "firm")
        self.assertEqual(self.order(page)[0], "Epsilon")
        self.assertEqual(self.errors, [])

    def test_role_filter_and_override(self):
        w, page = self.apps()
        page.select_option("#roleFilter", "IB")
        self.assertEqual(self.order(page), ["Alpha"])
        page.select_option("#roleFilter", "")
        page.evaluate("annotate(S.rows.find(r=>r.firm==='Epsilon').url,{role:'IB'})")
        page.wait_for_function("S.rows.find(r=>r.firm==='Epsilon').role==='IB'")
        page.select_option("#roleFilter", "IB")
        self.assertEqual(sorted(self.order(page)), ["Alpha", "Epsilon"])
        self.assertIn("IB", page.inner_text('#view tbody tr:has-text("Epsilon") .rolechip'))
        self.assertEqual(self.errors, [])

    def test_outcome_pill(self):
        w, page = self.apps()
        u = page.evaluate("S.rows.find(r=>r.firm==='Delta').url")
        page.evaluate("u=>annotate(u,{outcome:'superday'})", u)
        page.wait_for_selector('#view tbody tr:has-text("Delta") .out-superday')
        self.assertEqual(page.inner_text('#view tbody tr:has-text("Delta") .out-superday'), "Superday")
        self.assertEqual(self.errors, [])

    def test_remove_and_undo(self):
        w, page = self.apps()
        row_ = page.locator('#view tbody tr:has-text("Gamma")')
        row_.locator("details.more summary").click()
        row_.locator("[data-rm]").click()
        page.wait_for_function("!S.rows.some(r=>r.firm==='Gamma')")
        self.assertEqual(len(w.box.rows()), 4)
        page.click(".bulktoast button")
        page.wait_for_function("S.rows.some(r=>r.firm==='Gamma')")
        self.assertEqual([r["firm"] for r in w.box.rows()], ["Alpha", "Beta", "Gamma", "Delta", "Epsilon"])
        # bulk: tick two, Remove 2
        for f in ("Alpha", "Beta"):
            page.check(f'#view tbody tr:has-text("{f}") [data-u]')
        page.click("#bkRemove")
        page.wait_for_function("S.rows.length===3")
        self.assertEqual(self.errors, [])

    def test_contacts_badge_opens_firm(self):
        w, page = self.open(rows())
        w.call("/api/firms/annotate", {"firm": "Beta", "contacts": [{"name": "Pat"}, {"name": "Sam"}]})
        page.evaluate("HO.emit('person',S.person)")
        page.click('#nav [data-s="apps"]')
        badge = page.locator('#view tbody tr:has-text("Beta") [data-ctc]')
        badge.wait_for()
        self.assertEqual(badge.inner_text().strip(), "2")
        self.assertEqual(page.locator('#view tbody tr:has-text("Alpha") [data-ctc]').count(), 0)
        badge.click()
        page.wait_for_function("S.screen==='firms'")
        page.wait_for_function("document.querySelector('#firmTitle')?.innerText.includes('Beta')")
        self.assertEqual(self.errors, [])

    def test_roles_question_and_good_fits(self):
        w, page = self.open(rows())
        page.click('#nav [data-s="overview"]')
        page.wait_for_selector("#rolesAsk")
        page.click('#rolesAsk [data-pick="PE"]')
        page.click("#rolesSave")
        page.wait_for_function("!document.querySelector('#rolesAsk')")
        first = page.locator(".fits .fit h3").first.inner_text()
        self.assertIn("Private Equity", first)
        self.assertIn("New PE roles", page.inner_text(".fits .sub"))
        got = w.call("/api/prefs")[1]
        self.assertEqual((got["roles"], got["asked"]), (["PE"], True))
        page.click('#nav [data-s="profile"]')
        page.wait_for_selector('#rolesProfile [data-pick="PE"].on')
        page.click('#rolesProfile [data-pick="IB"]')
        page.wait_for_selector('#rolesProfile [data-pick="IB"].on')
        self.assertEqual(w.call("/api/prefs")[1]["roles"], ["IB", "PE"])
        self.assertEqual(self.errors, [])

    def test_last_run_card_gone(self):
        w, page = self.open(rows())
        self.assertFalse(page.evaluate("typeof RunSummary!=='undefined'||!!document.querySelector('.runsummary')"))


if __name__ == "__main__":
    unittest.main()
