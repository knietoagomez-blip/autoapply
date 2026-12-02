"""T36: full-app theme (System / Light / Dark, sidebar included) and the sidebar "This week" card."""
import json
import unittest
from datetime import datetime

from playwright.sync_api import sync_playwright

from test_approval import Base, row

DARK_SIDE, LIGHT_SIDE = "rgb(14, 15, 16)", "rgb(238, 241, 245)"


WED = datetime(2027, 1, 13, 12, 0, 0)  # a Wednesday


def job(sent, approx=False):
    return {"seen": sent, "status": "submitted", "changed": sent, "sent": sent, "approx": approx}


class ThemeBase(Base):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def open(self, rows=None, history=None, scheme="light", width=1440, height=900, init=None, now=None):
        box = self.box(rows or [row("A", "new"), row("B", "new")], setting="")
        if history is not None:
            (box.person / "status_history.json").write_text(json.dumps({"version": 1, "first_sent": None, "jobs": history}))
        web = self.web(box)
        self.ctx = self.browser.new_context(viewport={"width": width, "height": height}, color_scheme=scheme)
        self.addCleanup(self.ctx.close)
        page = self.ctx.new_page()
        if now:
            page.clock.set_fixed_time(now)
        self.errors = []
        page.on("pageerror", lambda e: self.errors.append(str(e)))
        if init:
            page.add_init_script(init)
        page.goto(web.base)
        page.locator("#nav button").first.wait_for()
        return page

    def theme(self, page):
        return page.evaluate("document.documentElement.dataset.theme")

    def side_bg(self, page):
        return page.locator("aside").evaluate("e=>getComputedStyle(e).backgroundColor")


class ThemeTests(ThemeBase):
    def test_system_follows_the_computer_live_and_default_is_system(self):
        page = self.open(scheme="dark")
        self.assertEqual((self.theme(page), page.evaluate("HO.theme.get()")), ("dark", "system"))
        self.assertEqual(self.side_bg(page), DARK_SIDE)
        page.emulate_media(color_scheme="light")
        page.wait_for_function("document.documentElement.dataset.theme==='light'")
        self.assertEqual(self.side_bg(page), LIGHT_SIDE)
        self.assertEqual(self.errors, [])

    def test_dark_choice_darkens_the_sidebar_and_survives_reload(self):
        page = self.open(scheme="light")
        page.locator("#settings").click()
        page.locator('input[name="themeMode"][value="dark"]').check(force=True)
        self.assertEqual((self.theme(page), self.side_bg(page)), ("dark", DARK_SIDE))
        self.assertEqual(page.evaluate("localStorage.getItem('aa_theme')"), "dark")
        page.reload()
        page.locator("#nav button").first.wait_for()
        self.assertEqual((self.theme(page), self.side_bg(page)), ("dark", DARK_SIDE))
        page.emulate_media(color_scheme="light")  # an explicit choice ignores the computer
        self.assertEqual(self.theme(page), "dark")
        self.assertEqual(self.errors, [])

    def test_back_to_system_forgets_the_choice(self):
        page = self.open(scheme="light", init="localStorage.setItem('aa_theme','dark')")
        self.assertEqual(self.theme(page), "dark")
        page.locator("#settings").click()
        self.assertTrue(page.locator('input[name="themeMode"][value="dark"]').is_checked())
        page.locator('input[name="themeMode"][value="system"]').check(force=True)
        self.assertEqual(self.theme(page), "light")
        self.assertIsNone(page.evaluate("localStorage.getItem('aa_theme')"))

    def test_old_light_value_still_opens_light_on_a_dark_computer(self):
        page = self.open(scheme="dark", init="localStorage.setItem('aa_theme','light')")
        self.assertEqual((self.theme(page), self.side_bg(page)), ("light", LIGHT_SIDE))

    def test_sidelink_toggles_and_shows_the_current_mode(self):
        page = self.open(scheme="dark")
        self.assertIn("Dark mode", page.locator("#theme").inner_text())
        page.locator("#theme").click()
        self.assertEqual(self.theme(page), "light")
        self.assertIn("Light mode", page.locator("#theme").inner_text())
        self.assertEqual(page.evaluate("HO.theme.get()"), "light")
        page.evaluate("HO.theme.toggle()")
        self.assertEqual(self.theme(page), "dark")
        page.evaluate("HO.theme.set('bogus')")  # ignored
        self.assertEqual(page.evaluate("HO.theme.get()"), "dark")

    def test_sidebar_has_no_leftover_light_colors_in_dark(self):
        page = self.open(scheme="dark")
        page.locator(".who > summary").click()
        menu = page.locator(".who .menu").evaluate("e=>getComputedStyle(e).backgroundColor")
        card = page.locator("#cheer").evaluate("e=>getComputedStyle(e).backgroundColor")
        self.assertEqual((menu, card), ("rgb(29, 31, 32)", "rgb(26, 27, 28)"))


class ContrastTests(unittest.TestCase):
    """Text contrast (WCAG ratio) of the theme tokens: body and muted text need 4.5:1 on their own backgrounds."""

    @staticmethod
    def lum(hex_):
        c = [int(hex_[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        c = [x / 12.92 if x <= .03928 else ((x + .055) / 1.055) ** 2.4 for x in c]
        return .2126 * c[0] + .7152 * c[1] + .0722 * c[2]

    def ratio(self, a, b):
        la, lb = sorted((self.lum(a), self.lum(b)), reverse=True)
        return (la + .05) / (lb + .05)

    def test_every_text_pair_is_at_least_4_5(self):
        import re
        css = open("webapp/app/theme.css").read()
        blocks = {"dark": css.split(':root[data-theme="light"]')[0], "light": css.split(':root[data-theme="light"]')[1].split("}")[0]}
        tok = {"dark": dict(re.findall(r"--([a-z0-9-]+):\s*(#[0-9a-fA-F]{6})\b", blocks["dark"]))}
        tok["light"] = {**tok["dark"], **dict(re.findall(r"--([a-z0-9-]+):\s*(#[0-9a-fA-F]{6})\b", blocks["light"]))}
        pairs = [("ink", "bg"), ("ink", "panel"), ("muted", "bg"), ("muted", "panel"), ("muted", "panel2"),
                 ("side-ink", "side"), ("side-muted", "side"), ("side-muted", "side-card"), ("side-ink", "side-card"),
                 ("side-accent", "side"), ("side-accent", "side-on"), ("side-hot-ink", "side-accent")]
        for theme, t in tok.items():
            for fg, bg in pairs:
                r = self.ratio(t[fg], t[bg])
                print(f"{theme:5} {fg:12} on {bg:10} {r:5.2f}")
                self.assertGreaterEqual(r, 4.5, f"{theme}: {fg} on {bg} = {r:.2f}")


class WeekCardTests(ThemeBase):
    def card(self, page):
        page.locator("#weekCard .wkbig").wait_for()
        page.wait_for_function("!document.querySelector('#weekCard .wkbig').textContent.includes('Loading')")
        return page.locator("#weekCard").inner_text()

    def test_sent_today_and_yesterday_shows_progress_and_streak(self):
        page = self.open(history={"u1": job("2027-01-13"), "u3": job("2027-01-12"), "old": job("2026-12-01")}, now=WED)
        text = self.card(page)
        self.assertIn("2 of 5 sent", text)
        self.assertIn("2-day streak", text)
        self.assertEqual(page.locator("#weekCard .wkdots i.on").count(), 2)
        self.assertEqual(self.errors, [])

    def test_stats_function_week_streak_and_approx(self):
        page = self.open()
        r = page.evaluate("""()=>{const t=new Date(2027,0,13);  // a Wednesday
          const h={jobs:{a:{sent:'2027-01-13'},b:{sent:'2027-01-12'},c:{sent:'2027-01-11',approx:true},d:{sent:'2027-01-10'},e:{sent:'2027-01-05'}}};
          return [HO.weekStats(h,t),HO.weekStats({jobs:{a:{sent:'2027-01-12'}}},t),HO.weekStats({jobs:{}},t),HO.weekStats({jobs:{a:{sent:'2027-01-11'}}},new Date(2027,0,17))]}""")
        # week Mon 11 to Sun 17: a, b, c count (approx too); d is the Sunday before; streak ignores approx c
        self.assertEqual((r[0]["week"], r[0]["streak"]), (3, 2))
        self.assertEqual(r[0]["dots"][-1], True)
        self.assertEqual((r[1]["week"], r[1]["streak"]), (1, 1))  # sent yesterday still counts, today not yet
        self.assertEqual((r[2]["week"], r[2]["streak"]), (0, 0))
        self.assertEqual(r[3]["week"], 1)  # Sunday belongs to the week that started Monday the 11th

    def test_no_history_says_start_a_streak(self):
        page = self.open(history={})
        text = self.card(page)
        self.assertIn("0 of 5 sent", text)
        self.assertIn("Start a streak today.", text)

    def test_goal_setting_changes_the_card_and_is_per_person(self):
        page = self.open(history={"u1": job("2027-01-13")})
        self.card(page)
        page.evaluate("openSettings('Goals & runs')")
        page.locator("#goalIn").fill("3")
        page.locator("#goalIn").dispatch_event("change")
        self.assertIn("of 3 sent", page.locator("#weekCard").inner_text())
        self.assertEqual(page.evaluate("localStorage.getItem('aa_goal_tester')"), "3")
        page.locator("#goalIn").fill("99")
        page.locator("#goalIn").dispatch_event("change")
        self.assertEqual(page.locator("#goalIn").input_value(), "50")
        page.reload()
        page.locator("#nav button").first.wait_for()
        self.assertIn("of 50 sent", self.card(page))

    def test_next_line_apply_running_and_nothing_queued(self):
        page = self.open(history={})
        self.assertIn("Role A", self.card(page))
        page.evaluate("S.run={kind:'apply',done:false,results:[],pause:null};renderSide()")
        self.assertIn("running now", page.locator("#weekCard").text_content().lower())
        page.evaluate("S.run.pause={kind:'captcha',message:'x'};renderSide()")
        self.assertIn("needs you", page.locator("#weekCard").text_content().lower())
        page.evaluate("S.run=null;S.rows=S.rows.map(r=>({...r,status:'skipped'}));renderSide()")
        self.assertIn("nothing queued", page.locator("#weekCard").text_content().lower())

    def test_closing_soon_line_only_when_published(self):
        page = self.open(history={})
        self.card(page)
        self.assertNotIn("closing", page.locator("#weekCard").text_content().lower())
        page.evaluate("HO.data.closingSoon=[{url:'a'},{url:'b'}];renderSide()")
        self.assertIn("2 closing this week", page.locator("#weekCard").text_content().lower())
        page.evaluate("HO.data.closingSoon=[];renderSide()")
        self.assertNotIn("closing", page.locator("#weekCard").text_content().lower())

    def test_hidden_on_a_narrow_window_and_clear_of_the_cheer_card(self):
        page = self.open(history={}, width=800, height=700)
        self.assertTrue(page.locator("#sideCard").is_hidden())
        page.set_viewport_size({"width": 1280, "height": 720})
        self.card(page)
        a, b = page.locator("#sideCard").bounding_box(), page.locator("#cheer").bounding_box()
        self.assertLess(a["height"], 230)
        self.assertLessEqual(a["y"] + a["height"], b["y"] + 1)

    def test_card_follows_the_theme(self):
        page = self.open(history={}, scheme="dark")
        self.card(page)
        dark = page.locator("#sideCard").evaluate("e=>getComputedStyle(e).backgroundColor")
        page.locator("#theme").click()
        light = page.locator("#sideCard").evaluate("e=>getComputedStyle(e).backgroundColor")
        self.assertEqual((dark, light), ("rgb(26, 27, 28)", "rgb(225, 228, 233)"))


if __name__ == "__main__":
    unittest.main()
