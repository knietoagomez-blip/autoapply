"""T42: keyboard shortcuts and the ? sheet, driven in a real headless browser against a throwaway copy."""
import unittest

from playwright.sync_api import sync_playwright

from test_approval import Base, row, echo_page_problems


class KeysTests(Base):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def open(self, rows=None):
        self.sandbox = self.box(rows or [row("A", "new"), row("B", "new"), row("C", "new")])
        web = self.web(self.sandbox)
        page = self.browser.new_page()
        self.addCleanup(page.close)
        self.errors = []
        page.on("pageerror", lambda e: self.errors.append(str(e)))
        echo_page_problems(page, self)
        page.goto(web.base)
        page.locator("#nav button").first.wait_for()
        page.locator('#nav [data-s="apps"]').click()
        page.locator("tbody tr").first.wait_for()
        page.locator("body").click(position={"x": 5, "y": 5})  # keys go to the page, not to a box
        return page

    def urls(self, page):
        return page.evaluate("[...document.querySelectorAll('#view tbody tr')].map(t=>t.querySelector('[data-int]').dataset.int)")

    def focused(self, page):
        return page.evaluate("[...document.querySelectorAll('#view tbody tr.kfocus')].map(t=>t.querySelector('[data-int]').dataset.int)")

    def test_g_then_letter_goes_to_a_screen(self):
        page = self.open()
        page.keyboard.press("g")
        page.keyboard.press("o")
        self.assertEqual(page.evaluate("S.screen"), "overview")
        page.keyboard.press("g")
        page.keyboard.press("a")
        self.assertEqual(page.evaluate("S.screen"), "apps")
        page.keyboard.press("g")
        page.keyboard.press("r")
        self.assertEqual(page.evaluate("S.screen"), "run")
        self.assertEqual(self.errors, [])

    def test_g_sequence_times_out(self):
        page = self.open()
        page.keyboard.press("g")
        page.wait_for_timeout(1500)
        page.keyboard.press("o")
        self.assertEqual(page.evaluate("S.screen"), "apps")

    def test_slash_focuses_search_and_typing_there_does_nothing(self):
        page = self.open()
        page.keyboard.press("/")
        self.assertEqual(page.evaluate("document.activeElement.id"), "q")
        page.keyboard.type("gjj?x")
        self.assertEqual(page.locator("#q").input_value(), "gjj?x")
        self.assertEqual(page.evaluate("S.screen"), "apps")
        self.assertFalse(page.evaluate("!!document.querySelector('#keysDlg[open]')"))
        self.assertEqual(self.focused(page), [])

    def test_j_k_move_and_x_ticks_the_second_row(self):
        page = self.open()
        urls = self.urls(page)
        page.keyboard.press("j")
        page.keyboard.press("j")
        self.assertEqual(self.focused(page), [urls[1]])
        self.assertEqual(page.locator("tbody tr.kfocus").get_attribute("aria-selected"), "true")
        page.keyboard.press("x")
        self.assertEqual(page.evaluate("[...S.selected]"), [urls[1]])
        page.keyboard.press("x")
        self.assertEqual(page.evaluate("[...S.selected]"), [])
        page.keyboard.press("k")
        self.assertEqual(self.focused(page), [urls[0]])
        page.keyboard.press("k")
        self.assertEqual(self.focused(page), [urls[0]])  # stops at the top

    def test_enter_and_o_open_the_posting(self):
        page = self.open()
        urls = self.urls(page)
        page.evaluate("const w=window.open;window.__opened=[];window.open=(...a)=>{window.__opened.push(a[0]);return w.apply(window,a)}")
        page.keyboard.press("j")
        with page.expect_popup() as p:
            page.keyboard.press("Enter")
        self.assertEqual(page.evaluate("window.__opened.filter(Boolean)"), [urls[0]])
        p.value.close()
        with page.expect_popup() as p:
            page.keyboard.press("o")
        p.value.close()

    def test_m_n_i_use_the_focused_row(self):
        page = self.open()
        page.keyboard.press("j")
        page.keyboard.press("m")
        self.assertTrue(page.locator("tbody tr.kfocus details.more").evaluate("d=>d.open"))
        page.keyboard.press("Escape")
        self.assertFalse(page.locator("tbody tr details.more[open]").count())
        self.assertEqual(self.focused(page), [])  # Esc clears the row too
        page.keyboard.press("j")
        page.keyboard.press("n")
        self.assertTrue(page.evaluate("document.querySelector('#noteDlg').open"))
        page.keyboard.press("Escape")
        self.assertFalse(page.evaluate("document.querySelector('#noteDlg').open"))
        first = self.urls(page)[0]
        page.keyboard.press("i")
        try:
            page.wait_for_function("document.querySelector('tbody tr .p-int')", timeout=10000)
        except Exception:  # say what the page looked like (this failed only on the Mac runner)
            state = page.evaluate("""()=>({active:document.activeElement&&document.activeElement.outerHTML.slice(0,200),
              dialogs:[...document.querySelectorAll('dialog[open]')].map(d=>d.id),focused:[...document.querySelectorAll('tr.kfocus')].length,
              int:[...document.querySelectorAll('tbody tr [data-int]')].map(b=>b.outerHTML.slice(0,160))})""")
            self.fail(f"i didn't mark the row: {state} errors={self.errors}")
        self.assertEqual(self.focused(page), [first])  # focus survived the re-render
        self.assertEqual(self.errors, [])

    def test_number_keys_switch_tabs(self):
        page = self.open()
        page.keyboard.press("2")
        self.assertEqual(page.evaluate("S.filter"), page.locator(".tabsbar .tab").nth(1).get_attribute("data-f"))
        page.keyboard.press("1")
        self.assertEqual(page.evaluate("S.filter"), page.locator(".tabsbar .tab").first.get_attribute("data-f"))

    def test_question_mark_lists_every_key_including_registered_ones(self):
        page = self.open()
        page.evaluate("HO.key('e','Export the tracker',()=>{window.__e=(window.__e||0)+1},{group:'Tracker'})")
        page.keyboard.press("?")
        dlg = page.locator("#keysDlg")
        self.assertTrue(dlg.evaluate("d=>d.open"))
        self.assertEqual(dlg.locator("h2").inner_text(), "Keyboard shortcuts")
        text = dlg.inner_text().lower()
        for want in ("go to", "overview", "next job", "continue a paused run", "tracker", "export the tracker"):
            self.assertIn(want, text)
        self.assertTrue(dlg.locator("dl dt").count() > 15)
        page.keyboard.press("Escape")
        self.assertFalse(dlg.evaluate("d=>d.open"))
        page.keyboard.press("e")
        self.assertEqual(page.evaluate("window.__e"), 1)  # a registered key runs
        self.assertEqual(self.errors, [])

    def test_keys_are_off_while_a_dialog_is_open_or_a_modifier_is_held(self):
        page = self.open()
        page.keyboard.press("?")
        page.keyboard.press("g")
        page.keyboard.press("o")
        self.assertEqual(page.evaluate("S.screen"), "apps")
        page.keyboard.press("Escape")
        page.keyboard.press("Control+j")
        self.assertEqual(self.focused(page), [])

    def test_c_continues_only_with_the_continue_button(self):
        page = self.open()
        page.evaluate("""document.body.insertAdjacentHTML('beforeend','<button id="cont" onclick="window.__c=(window.__c||0)+1">Continue</button><button id="skip" onclick="window.__s=1">Skip</button>')""")
        page.keyboard.press("c")
        self.assertEqual(page.evaluate("[window.__c,window.__s||0]"), [1, 0])
        page.evaluate("document.querySelector('#cont').remove()")
        page.keyboard.press("c")
        self.assertEqual(page.evaluate("[window.__c,window.__s||0]"), [1, 0])  # never Skip

    def test_t_uses_the_theme_toggle_if_present(self):
        page = self.open()
        page.keyboard.press("t")  # no HO.theme yet: nothing happens, no error
        page.evaluate("HO.theme={toggle(){window.__t=1}}")
        page.keyboard.press("t")
        self.assertEqual(page.evaluate("window.__t"), 1)
        self.assertEqual(self.errors, [])

    def test_help_screen_has_a_shortcuts_line(self):
        page = self.open()
        page.locator('.sidelink:has-text("How it works")').click()
        page.locator("#keysOpen").click()
        self.assertTrue(page.evaluate("document.querySelector('#keysDlg').open"))


if __name__ == "__main__":
    unittest.main()
