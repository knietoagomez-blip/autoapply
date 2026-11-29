"""R15: confidence outlines at review pauses. Mock pages only, no network."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from playwright.sync_api import sync_playwright

import filled
import generic
import manual_submit

MOCKS = Path(__file__).parent / "mocks"
ROWS = [
    {"label": "First name", "kind": "text", "confidence": "high"},
    {"label": "School", "kind": "select", "confidence": "medium"},
    {"label": "Why us", "kind": "textarea", "confidence": "low"},
    {"label": "Phone", "kind": "text", "confidence": "high"},
    {"label": "Phone", "kind": "text", "confidence": "low"},
    {"label": "Authorized to work", "kind": "radio", "confidence": "high"},
    {"label": "Resume", "kind": "file", "confidence": "medium"},
    {"label": "Not on the page", "kind": "text", "confidence": "low"},
]
CONF = "e => e.getAttribute('data-aa-conf')"


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def setUp(self):
        self.page = self.browser.new_page()
        self.addCleanup(self.page.close)
        self.page.goto((MOCKS / "confidence.html").as_uri())

    def conf(self, sel, page=None):
        return (page or self.page).locator(sel).first.evaluate(CONF)

    def count(self, page=None):
        return (page or self.page).locator("[data-aa-conf]").count()


class Paint(Base):
    def test_marks_each_box(self):
        generic.paint_confidence(self.page, ROWS)
        self.assertEqual(self.conf("#fn"), "high")
        self.assertEqual(self.conf("#sch"), "medium")
        self.assertEqual(self.conf("#why"), "low")
        self.assertEqual(self.conf("#auth"), "high")
        self.assertEqual(self.conf("#fwrap"), "medium")
        self.assertIsNone(self.conf("#other"))

    def test_duplicate_labels_in_order(self):
        generic.paint_confidence(self.page, ROWS)
        self.assertEqual(self.conf("#ph1"), "high")
        self.assertEqual(self.conf("#ph2"), "low")

    def test_legend_visible_and_outline_drawn(self):
        generic.paint_confidence(self.page, ROWS)
        leg = self.page.locator('div[data-aa-conf="legend"]')
        self.assertTrue(leg.is_visible())
        self.assertEqual(self.page.locator("#fn").evaluate("e => getComputedStyle(e).outlineStyle"), "solid")

    def test_unmatched_only_paints_nothing(self):
        generic.paint_confidence(self.page, [{"label": "Nope", "kind": "text", "confidence": "high"}])
        self.assertEqual(self.count(), 0)
        self.assertEqual(self.page.locator("style[data-aa-conf]").count(), 0)

    def test_clear(self):
        generic.paint_confidence(self.page, ROWS)
        generic.clear_confidence(self.page)
        self.assertEqual(self.count(), 0)
        self.assertEqual(self.page.locator('div[data-aa-conf="legend"]').count(), 0)
        self.assertEqual(self.page.locator("style").evaluate_all(
            "s => s.filter(e => e.textContent.includes('data-aa-conf')).length"), 0, "style tag removed too")

    def test_clear_markers_clears(self):
        generic.paint_confidence(self.page, ROWS)
        generic.clear_markers(self.page)
        self.assertEqual(self.page.locator("[data-aa-conf]:not(style):not(div[data-aa-conf=legend])").count(), 0)
        self.assertFalse(self.page.locator('div[data-aa-conf="legend"]').is_visible())

    def test_safe_click_clears_first(self):
        generic.paint_confidence(self.page, ROWS)
        self.page.locator("#fn").evaluate("e => e.addEventListener('click', () => { window.__n = document.querySelectorAll('[data-aa-conf]').length })")
        generic.safe_click(self.page, self.page.locator("#fn"))
        self.assertEqual(self.page.evaluate("window.__n"), 0)


class InFrame(Base):
    def test_iframe(self):
        html = (MOCKS / "confidence_frame.html").read_text().replace("CONFIDENCE_SRC", (MOCKS / "confidence.html").as_uri())
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        outer = Path(tmp.name) / "outer.html"
        outer.write_text(html)
        self.page.goto(outer.as_uri())
        self.page.wait_for_selector("#app")
        self.page.wait_for_timeout(500)
        fr = self.page.frames[1]
        generic.paint_confidence(self.page, ROWS)
        self.assertEqual(fr.locator("#fn").evaluate(CONF), "high")
        self.assertEqual(fr.locator("#ph2").evaluate(CONF), "low")
        # also through a FramePage
        generic.clear_confidence(self.page)
        self.assertEqual(fr.locator("[data-aa-conf]").count(), 0)
        generic.paint_confidence(generic.FramePage(self.page, fr), ROWS)
        self.assertEqual(fr.locator("#why").evaluate(CONF), "low")
        generic.clear_confidence(generic.FramePage(self.page, fr))
        self.assertEqual(fr.locator("[data-aa-conf]").count(), 0)


class ReviewPause(Base):
    def setUp(self):
        super().setUp()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.during = None
        filled.start()
        for r in ROWS:
            filled.record(r["label"], "v", r["kind"], "profile:x" if r["confidence"] == "high" else "builtin:x")

    def run_pause(self, profile, raises=None):
        def fake_ask(msg):
            self.during = self.count()
            if raises:
                raise raises
        with mock.patch.object(generic, "ask_human", fake_ask), mock.patch.object(generic, "dump_fields"), \
                mock.patch.object(generic.live_thumb, "snap"), mock.patch.object(generic.learn, "capture", return_value={}), \
                mock.patch.object(generic.learn, "note_changes"), mock.patch.object(generic.paths, "ACTIVE", mock.MagicMock(dir=Path(self.tmp.name))):
            try:
                generic.review_pause(self.page, "review", profile)
            except manual_submit.SubmittedByHand:
                return "raised"

    def test_off_never_paints(self):
        self.run_pause({})
        self.assertEqual(self.during, 0)
        self.run_pause({"confidence_outlines": False})
        self.assertEqual(self.during, 0)

    def test_on_paints_then_clears(self):
        self.run_pause({"confidence_outlines": True})
        self.assertGreater(self.during, 0)
        self.assertEqual(self.count(), 0)

    def test_on_clears_when_submitted_by_hand(self):
        r = self.run_pause({"confidence_outlines": True}, raises=manual_submit.SubmittedByHand("x"))
        self.assertEqual(r, "raised")
        self.assertGreater(self.during, 0)
        self.assertEqual(self.count(), 0)

    def test_explicit_rows(self):
        def fake_ask(msg):
            self.during = self.count()
        with mock.patch.object(generic, "pause", lambda p, m: fake_ask(m)):
            generic.review_pause(self.page, "m", {"confidence_outlines": True},
                                 rows=[{"label": "First name", "kind": "text", "confidence": "low"}])
        self.assertGreater(self.during, 0)


class Setting(unittest.TestCase):
    def test_setting(self):
        self.assertFalse(filled.outline_setting({}))
        self.assertTrue(filled.outline_setting({"confidence_outlines": True}))
        with self.assertRaises(ValueError):
            filled.outline_setting({"confidence_outlines": "yes"})


if __name__ == "__main__":
    unittest.main()
