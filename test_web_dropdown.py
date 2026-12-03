"""T5: selects open a HandsOff-styled list (webapp/app/dropdown.js) instead of the system menu, and picking from
it works exactly like a native pick (value + change event), by mouse and keyboard, also inside a dialog."""
import unittest

from test_approval import row
from test_web_alerts import Page as WebPage


class Dropdown(WebPage):
    def apps(self):
        w, page = self.open([row("Alpha", "new"), row("Beta", "submitted")])
        page.click('#nav [data-s="apps"]')
        page.wait_for_selector("#view table")
        return w, page

    def test_mouse_pick_sets_value_and_fires_change(self):
        w, page = self.apps()
        page.click("#sort")
        menu = page.locator(".hsel-menu")
        menu.wait_for()
        self.assertEqual(menu.get_attribute("role"), "listbox")
        self.assertIn("Newest found", menu.locator(".hsel-opt.sel").inner_text())
        self.assertEqual(page.evaluate("document.activeElement.id"), "sort")
        menu.locator(".hsel-opt", has_text="Firm A to Z").click()
        self.assertEqual(page.locator(".hsel-menu").count(), 0)
        page.wait_for_function("S.sort==='firm'")
        self.assertEqual(page.evaluate("document.querySelector('#sort').value"), "firm")
        self.assertEqual(self.errors, [])

    def test_keyboard_open_move_typeahead_escape(self):
        w, page = self.apps()
        page.focus("#sort")
        page.keyboard.press("Enter")
        page.locator(".hsel-menu").wait_for()
        page.keyboard.press("ArrowDown")
        self.assertIn("Front office first", page.locator(".hsel-opt.on").inner_text())
        page.keyboard.press("Escape")
        self.assertEqual(page.locator(".hsel-menu").count(), 0)
        self.assertEqual(page.evaluate("S.sort"), "found")  # Escape changes nothing
        page.keyboard.press(" ")
        page.keyboard.type("st")
        self.assertIn("Status", page.locator(".hsel-opt.on").inner_text())
        page.keyboard.press("Enter")
        page.wait_for_function("S.sort==='status'")
        self.assertEqual(self.errors, [])

    def test_click_outside_closes_and_native_api_still_works(self):
        w, page = self.apps()
        page.click("#sort")
        page.locator(".hsel-menu").wait_for()
        page.mouse.click(5, 5)
        self.assertEqual(page.locator(".hsel-menu").count(), 0)
        page.select_option("#sort", "firm")  # tests and scripts that set the select directly keep working
        page.wait_for_function("S.sort==='firm'")
        self.assertEqual(self.errors, [])

    def test_inside_a_modal_dialog_shows_on_top(self):
        w, page = self.apps()
        page.evaluate("""()=>{const d=document.createElement('dialog');d.id='t';d.innerHTML='<select id="ts" class="sel"><option>One</option><option>Two</option></select>';
          document.body.append(d);d.showModal();window.__ch=0;d.querySelector('select').onchange=()=>__ch++}""")
        page.click("#ts")
        opt = page.locator(".hsel-opt", has_text="Two")
        opt.click()  # would fail if the list were hidden under the dialog
        self.assertEqual(page.evaluate("[document.querySelector('#ts').value, __ch, document.querySelector('#t').open]"), ["Two", 1, True])
        page.click("#ts")
        page.keyboard.press("Escape")  # closes the list, not the dialog
        self.assertTrue(page.evaluate("document.querySelector('#t').open"))
        self.assertEqual(self.errors, [])


if __name__ == "__main__":
    unittest.main()
