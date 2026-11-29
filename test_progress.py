"""R23: run progress strip. step_of, emit, web.py's @@progress handling, the strip on the page,
and generic.apply_generic's emits on a mock form. Mocks only, no network."""
import contextlib
import io
import json
import os
import sys
import time
import unittest
from unittest import mock

from playwright.sync_api import sync_playwright

import generic
import progress
from test_approval import Base, row


def captured(fn, web):
    env = {"HANDSOFF_WEB": "1"} if web else {}
    buf = io.StringIO()
    with mock.patch.dict(os.environ, env, clear=False), contextlib.redirect_stdout(buf):
        if not web:
            os.environ.pop("HANDSOFF_WEB", None)
        fn()
    return buf.getvalue()


class StepOf(unittest.TestCase):
    def test_cases(self):
        for text, want in [("Step 2 of 5", (2, 5)), ("Page 3 of 4", (3, 4)), ("2 / 6", (2, 6)),
                           ("Step 2/5", (2, 5)), ("Question 2 of 15", (2, 15)),
                           ("Step 7 of 5", (None, None)), ("Step 1 of 40", (None, None)),
                           ("Step 0 of 4", (None, None)), ("1 of 1", (None, None)),
                           ("no numbers here", (None, None)), ("", (None, None)), (None, (None, None)),
                           ("12/25/2026", (None, None))]:
            with self.subTest(text=text):
                self.assertEqual(progress.step_of(text), want)

    def test_list_takes_first_sane(self):
        self.assertEqual(progress.step_of(["Apply now", "Step 9 of 3", "Step 2 of 4"]), (2, 4))


class Emit(unittest.TestCase):
    def test_silent_without_web(self):
        self.assertEqual(captured(lambda: progress.emit("filling", 2, 5), False), "")

    def test_line_with_web(self):
        out = captured(lambda: progress.emit("filling", 2, 5), True)
        self.assertEqual(out, '@@progress {"stage": "filling", "page": 2, "total": 5}\n')

    def test_page_only_and_bad_total(self):
        self.assertEqual(json.loads(captured(lambda: progress.emit("filling", 2), True).split(" ", 1)[1]),
                         {"stage": "filling", "page": 2})
        self.assertNotIn("total", captured(lambda: progress.emit("filling", 6, 5), True))

    def test_bad_stage_prints_nothing_and_never_raises(self):
        self.assertEqual(captured(lambda: progress.emit("bogus", 1, 2), True), "")
        self.assertEqual(captured(lambda: progress.emit(None), True), "")
        self.assertEqual(captured(lambda: progress.emit("filling", "x", object()), True),
                         '@@progress {"stage": "filling"}\n')


FORM = """<h2>Step 2 of 5</h2><div class="progress">Step 2 of 5</div>
<label>First name <input name="first_name" id="f"></label><button>Submit</button>"""


class GenericEmits(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def run_generic(self, web):
        page = self.browser.new_page()
        self.addCleanup(page.close)
        page.set_content(FORM)

        def go():
            with mock.patch.object(generic, "pause"), mock.patch.object(generic, "ask_human"), \
                    mock.patch.object(generic, "wait_until_stable"), mock.patch.object(page, "wait_for_timeout"):
                generic.apply_generic(page, {"first_name": "Test", "last_name": "User"})
        return captured(go, web)

    def test_stages_in_order_with_real_step_numbers(self):
        out = self.run_generic(True)
        lines = [json.loads(l.split(" ", 1)[1]) for l in out.splitlines() if l.startswith("@@progress ")]
        self.assertEqual([l["stage"] for l in lines], ["opening", "filling", "review", "done"])
        self.assertEqual((lines[1]["page"], lines[1]["total"]), (2, 5))

    def test_silent_when_not_from_web(self):
        self.assertNotIn("@@progress", self.run_generic(False))


FAKE = r'''
import sys
for l in sys.argv[1:]:
    print(l, flush=True)
'''


class WebSide(Base):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def test_run_parses_resets_and_hides_lines(self):
        import web
        r = web.Run("tester", "apply", [sys.executable, "-c", FAKE,
                    "== Firm | Role | NY",
                    '@@progress {"stage": "opening"}',
                    '@@progress {"stage": "filling", "page": 2, "total": 5}',
                    "@@progress not json",
                    "  hello"])
        deadline = time.time() + 10
        while not r.done and time.time() < deadline:
            time.sleep(0.05)
        self.assertTrue(r.done)
        kinds = [(e["type"], e.get("text") or e.get("progress")) for e in r.events]
        texts = [e["text"] for e in r.events if e["type"] == "line"]
        self.assertNotIn('@@progress {"stage": "opening"}', texts)
        self.assertIn({"stage": "filling", "page": 2, "total": 5}, [k[1] for k in kinds if k[0] == "progress"])
        self.assertIsNone(r.state()["progress"])  # cleared at the end

    def test_state_and_reset_on_next_job(self):
        import web
        r = web.Run("tester", "apply", [sys.executable, "-c", "import time; time.sleep(30)"])
        self.addCleanup(r.stop, 1)
        r._line('@@progress {"stage": "filling", "page": 2, "total": 5}')
        self.assertEqual(r.state()["progress"], {"stage": "filling", "page": 2, "total": 5})
        self.assertFalse([e for e in r.events if e["type"] == "line"])
        r._line("== Next | Job | LA")
        self.assertIsNone(r.state()["progress"])

    def test_strip_shows_page_of_total(self):
        box = self.box([row("A", "new")], setting="require_approval: false\n")
        web = self.web(box)
        web.m.DATA_ROOT = box.root
        web.m.PROFILES = box.root / "profiles"
        page = self.browser.new_page()
        self.addCleanup(page.close)
        page.goto(web.base)
        page.locator("#nav").wait_for()
        page.wait_for_function("S.rows.length>0")
        page.evaluate("()=>{S.run={kind:'apply',done:false,results:[],pause:null};onEvent({type:'start'});go('run')}")
        page.evaluate("()=>onEvent({type:'job',job:'A | Role A | NY'})")
        page.evaluate("()=>onEvent({type:'progress',progress:{stage:'filling',page:2,total:5}})")
        page.wait_for_selector(".run-progress")
        txt = page.locator(".run-progress").inner_text()
        self.assertIn("Page 2 of 5", txt)
        self.assertIn("Opening", txt)
        self.assertEqual(page.locator(".run-progress li.active").inner_text(), "Page 2 of 5")
        self.assertEqual(page.locator(".run-progress [aria-live=polite]").count(), 1)
        page.evaluate("()=>onEvent({type:'pause',kind:'review',msg:'x'})")
        self.assertIn("Page 2 of 5", page.locator(".run-progress").inner_text())  # strip stays while paused
        page.evaluate("()=>onEvent({type:'job',job:'B | Role B | NY'})")
        page.wait_for_function("!document.querySelector('.run-progress')")


if __name__ == "__main__":
    unittest.main()
