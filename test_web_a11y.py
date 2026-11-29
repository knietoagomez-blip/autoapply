"""Cross-screen visual accessibility checks for the HandsOff web app."""
import re
import unittest

from playwright.sync_api import sync_playwright

from test_approval import Base, row


def luminance(color):
    rgb = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    rgb = [v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4 for v in rgb]
    return .2126 * rgb[0] + .7152 * rgb[1] + .0722 * rgb[2]


def contrast(a, b):
    hi, lo = sorted((luminance(a), luminance(b)), reverse=True)
    return (hi + .05) / (lo + .05)


def theme_tokens(css, theme):
    dark, light = css.split(':root[data-theme="light"]', 1)
    base = dict(re.findall(r"--([a-z0-9-]+):\s*(#[0-9a-fA-F]{6})\b", dark))
    if theme == "light":
        base.update(dict(re.findall(r"--([a-z0-9-]+):\s*(#[0-9a-fA-F]{6})\b", light.split("}", 1)[0])))
    return base


class A11yBase(Base):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def open(self, scheme="dark"):
        box = self.box([row("A", "new"), row("B", "submitted")], setting="")
        web = self.web(box)
        # web.py imports paths.py in-process, where the host may have a release data dir set.
        # Keep this browser fixture rooted in its throwaway profile directory.
        web.m.DATA_ROOT = box.root
        web.m.PROFILES = box.root / "profiles"
        ctx = self.browser.new_context(viewport={"width": 1440, "height": 900}, color_scheme=scheme)
        self.addCleanup(ctx.close)
        page = ctx.new_page()
        page.goto(web.base)
        page.locator("#nav button").first.wait_for()
        page.wait_for_function("S.rows.length === 2")
        return page


class ContrastTokenTests(unittest.TestCase):
    def test_coral_text_and_icons_and_focus_tokens_meet_contrast(self):
        with open("webapp/app/theme.css", encoding="utf-8") as f:
            theme_css = f.read()
        with open("webapp/app/visual.css", encoding="utf-8") as f:
            visual_css = f.read()
        for theme in ("dark", "light"):
            tokens = theme_tokens(theme_css, theme)
            visual_base, visual_light = visual_css.split(':root[data-theme="light"]', 1)
            visual = dict(re.findall(r"--([a-z0-9-]+):\s*(#[0-9a-fA-F]{6})\b", visual_base))
            if theme == "light":
                visual.update(dict(re.findall(r"--([a-z0-9-]+):\s*(#[0-9a-fA-F]{6})\b", visual_light.split("}", 1)[0])))
            pairs_45 = (("accent", "bg"), ("accent", "panel"), ("accent", "accent-soft"),
                        ("side-accent", "side"), ("side-accent", "side-on"), ("brand-coral", "bg"),
                        ("accent-ink", "accent"), ("ok", "panel"))
            for fg, bg in pairs_45:
                self.assertGreaterEqual(contrast(tokens[fg], tokens[bg]), 4.5, f"{theme}: {fg} on {bg}")
            pairs_3 = (("accent", "bg"), ("accent", "panel"), ("accent", "accent-soft"),
                       ("side-accent", "side"), ("side-accent", "side-on"))
            for fg, bg in pairs_3:
                self.assertGreaterEqual(contrast(tokens[fg], tokens[bg]), 3.0, f"{theme}: {fg} icon on {bg}")
            for bg in ("bg", "panel", "side"):
                self.assertGreaterEqual(contrast(visual["focus-ring"], tokens[bg]), 3.0,
                                        f"{theme}: focus ring on {bg}")


class BrowserAccessibilityTests(A11yBase):
    def test_icon_only_buttons_have_accessible_names_on_each_screen(self):
        page = self.open()
        screens = page.locator("#nav button").evaluate_all("els=>els.map(b=>b.dataset.s).filter(Boolean)")
        unnamed = []
        for screen in screens:
            nav = page.locator(f'#nav button[data-s="{screen}"]')
            if nav.count():
                nav.click()
                page.wait_for_timeout(30)
            unnamed.extend(page.evaluate("""() => [...document.querySelectorAll('button')]
              .filter(b => { const r=b.getBoundingClientRect(),s=getComputedStyle(b); return r.width && r.height && s.display!=='none' && s.visibility!=='hidden'; })
              .filter(b => !/[\\p{L}\\p{N}]/u.test(b.textContent || '') &&
                !b.getAttribute('aria-label') && !b.getAttribute('aria-labelledby') && !b.title)
              .map(b => `${b.id || b.className || 'button'} on ${document.querySelector('#crumb')?.innerText || 'screen'}`)"""))
        self.assertEqual(unnamed, [])

    def test_keyboard_focus_is_visible_and_rows_show_focus_within(self):
        page = self.open()
        page.keyboard.press("Tab")  # switch Chromium to keyboard modality
        screens = page.locator("#nav button").evaluate_all("els=>els.map(b=>b.dataset.s).filter(Boolean)")
        for screen in screens:
            page.locator(f'#nav button[data-s="{screen}"]').click()
            page.wait_for_timeout(20)
            if screen == "doctor":  # it redraws when its checks arrive, which would remove the buttons mid-test
                page.locator("#drSum").wait_for()
            page.keyboard.press("Tab")  # navigation by click resets keyboard modality
            controls = page.locator("button:visible:not(:disabled), a[href]:visible, summary:visible")
            for i in range(controls.count()):
                control = controls.nth(i)
                check = """e=>{
                  e.focus({focusVisible:true});
                  const s=getComputedStyle(e);
                  return {visible:e.matches(':focus-visible'),width:s.outlineWidth,style:s.outlineStyle,
                    text:e.textContent,tag:e.tagName,cls:e.className};
                }"""
                style = control.evaluate(check)
                if not style["visible"]:
                    # a screen that finishes rendering after the click (Health check) can drop
                    # Chromium back to mouse modality on a busy machine; a key press restores it
                    page.keyboard.press("Shift")
                    style = control.evaluate(check)
                self.assertTrue(style["visible"], f"{screen} control {i} did not enter keyboard focus state: {style}")
                self.assertEqual((style["width"], style["style"]), ("3px", "solid"), f"{screen} control {i}")
        page.locator('#nav button[data-s="apps"]').click()
        page.locator(".apps tbody tr").first.wait_for()
        detail = page.locator(".apps tbody tr").first.locator(".detail-trigger")
        if detail.count():
            detail.focus()
            shadow = page.locator(".apps tbody tr").first.locator("td").first.evaluate("e=>getComputedStyle(e).boxShadow")
            self.assertNotEqual(shadow, "none")

    def test_reduced_motion_removes_interface_transitions_and_animations(self):
        page = self.open()
        page.emulate_media(reduced_motion="reduce")
        page.locator('#nav button[data-s="apps"]').click()
        page.locator(".apps tbody tr").first.wait_for()
        transition = page.locator(".btn").first.evaluate("e=>parseFloat(getComputedStyle(e).transitionDuration)")
        self.assertLessEqual(transition, .001)
        row_cell = page.locator(".apps tbody tr").first.locator("td").first
        row_cell.evaluate("e=>e.parentElement.classList.add('status-changed')")
        animation = row_cell.evaluate("e=>parseFloat(getComputedStyle(e).animationDuration)")
        self.assertLessEqual(animation, .001)
