"""R24: live browser picture (live_thumb.py, webapp/app/thumb.js). Mock pages only, no network."""
import json
import tempfile
import time
import unittest
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from types import SimpleNamespace

from playwright.sync_api import sync_playwright

import live_thumb
from test_approval import Base, row

PAGE = "<html><body><h1>Hello</h1><input type=text></body></html>"
PW_PAGE = "<html><body><input type=password></body></html>"
JPEG = b"\xff\xd8\xff\xe0fake-jpeg\xff\xd9"


class Snap(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        live_thumb.configure(True)
        self.page = self.browser.new_page()
        self.addCleanup(self.page.close)

    def test_writes_picture_and_info(self):
        self.page.set_content(PAGE)
        live_thumb.snap(self.page, self.dir)
        self.assertTrue((self.dir / "live.jpg").read_bytes().startswith(b"\xff\xd8"))
        info = json.loads((self.dir / "live.json").read_text())
        self.assertIn("t", info)
        self.assertNotIn("hidden", info)
        self.assertFalse((self.dir / "live.jpg.tmp").exists())

    def test_throttle_and_force(self):
        self.page.set_content(PAGE)
        live_thumb.snap(self.page, self.dir)
        t1 = json.loads((self.dir / "live.json").read_text())["t"]
        time.sleep(0.05)
        live_thumb.snap(self.page, self.dir)
        self.assertEqual(json.loads((self.dir / "live.json").read_text())["t"], t1)
        live_thumb.snap(self.page, self.dir, force=True)
        self.assertGreater(json.loads((self.dir / "live.json").read_text())["t"], t1)

    def test_password_page_gets_placeholder_only(self):
        self.page.set_content(PAGE)
        live_thumb.snap(self.page, self.dir, force=True)
        self.assertTrue((self.dir / "live.jpg").exists())
        self.page.set_content(PW_PAGE)
        live_thumb.snap(self.page, self.dir, force=True)
        self.assertFalse((self.dir / "live.jpg").exists())
        self.assertEqual(json.loads((self.dir / "live.json").read_text())["hidden"], "password")

    def test_hidden_password_box_does_not_hide(self):
        self.page.set_content('<input type=password style="display:none"><p>x</p>')
        live_thumb.snap(self.page, self.dir, force=True)
        self.assertTrue((self.dir / "live.jpg").exists())

    def test_frame_page_uses_the_real_tab(self):
        self.page.set_content(PAGE)

        class Wrapper:  # shaped like generic.FramePage
            def __init__(self, p):
                self._page = p

            def __getattr__(self, n):
                raise AttributeError(n)
        live_thumb.snap(Wrapper(self.page), self.dir, force=True)
        self.assertTrue((self.dir / "live.jpg").exists())

    def test_disabled_writes_nothing(self):
        self.page.set_content(PAGE)
        live_thumb.configure(False)
        live_thumb.snap(self.page, self.dir, force=True)
        self.assertEqual(list(self.dir.iterdir()), [])

    def test_clear(self):
        self.page.set_content(PAGE)
        live_thumb.snap(self.page, self.dir, force=True)
        live_thumb.clear(self.dir)
        self.assertEqual(list(self.dir.iterdir()), [])
        live_thumb.clear(self.dir)  # twice is fine

    def test_never_raises_with_a_closed_page(self):
        p = self.browser.new_page()
        p.close()
        live_thumb.snap(p, self.dir, force=True)
        live_thumb.snap(None, self.dir, force=True)
        live_thumb.snap(p, self.dir / "nope", force=True)
        self.assertFalse((self.dir / "live.jpg").exists())


class Route(Base):
    def setUp(self):
        self.b = self.box([row("a", "new", None)], setting="")
        self.w = self.web(self.b)
        self.w.m.DATA_ROOT = self.b.root
        self.w.m.PROFILES = self.b.root / "profiles"

    def get(self, path, token=True):
        req = urllib.request.Request(self.w.base + path, headers={"X-Token": self.w.m.TOKEN} if token else {})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.status, r.headers, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.headers, e.read()

    def run_on(self):
        self.w.m.RUNS["tester"] = SimpleNamespace(done=False, state=lambda: {"done": False})
        self.addCleanup(self.w.m.RUNS.pop, "tester", None)

    def test_404_without_a_run(self):
        (self.b.person / "live.jpg").write_bytes(JPEG)
        code, _, _ = self.get("/api/live-thumb?person=tester")
        self.assertEqual(code, 404)
        code, _, body = self.get("/api/live-thumb?person=tester&info=1")
        self.assertEqual(json.loads(body), {"run": False})

    def test_image_with_a_run(self):
        self.run_on()
        (self.b.person / "live.jpg").write_bytes(JPEG)
        (self.b.person / "live.json").write_text(json.dumps({"t": 5, "url_host": "x.example"}))
        code, h, body = self.get("/api/live-thumb?person=tester")
        self.assertEqual((code, body), (200, JPEG))
        self.assertEqual(h["Content-Type"], "image/jpeg")
        self.assertEqual(h["Cache-Control"], "no-store")
        code, _, body = self.get("/api/live-thumb?person=tester&info=1")
        self.assertEqual(json.loads(body), {"run": True, "t": 5, "url_host": "x.example"})

    def test_no_picture_is_404(self):
        self.run_on()
        self.assertEqual(self.get("/api/live-thumb?person=tester")[0], 404)

    def test_unknown_person_and_missing_token(self):
        self.run_on()
        (self.b.person / "live.jpg").write_bytes(JPEG)
        self.assertEqual(self.get("/api/live-thumb?person=nobody")[0], 404)
        self.assertEqual(self.get("/api/live-thumb?person=tester", token=False)[0], 403)
        self.assertEqual(self.get("/api/live-thumb?person=tester&token=wrong", token=False)[0], 403)


class Report(Base):
    def test_zip_never_has_live_files(self):
        b = self.box([row("a", "new", None)], setting="")
        w = self.web(b)
        w.m.DATA_ROOT = b.root
        w.m.PROFILES = b.root / "profiles"
        (b.person / "live.jpg").write_bytes(JPEG)
        (b.person / "live.json").write_text("{}")
        code, j = w.call("/api/report", {})
        self.assertEqual(code, 200, j)
        with zipfile.ZipFile(j["path"]) as z:
            names = z.namelist()
        self.assertFalse([n for n in names if n.startswith("live")], names)


class Page(Base):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def test_card_shows_image_then_hides_when_setting_off(self):
        b = self.box([row("A", "new")], setting="require_approval: false\n")
        w = self.web(b)
        w.m.DATA_ROOT = b.root
        w.m.PROFILES = b.root / "profiles"
        w.m.RUNS["tester"] = SimpleNamespace(done=False, state=lambda: {"done": False})
        self.addCleanup(w.m.RUNS.pop, "tester", None)
        # a real, tiny JPEG so the browser decodes it
        pg = self.browser.new_page()
        pg.set_content(PAGE)
        (b.person / "live.jpg").write_bytes(pg.screenshot(type="jpeg", quality=40))
        pg.close()
        (b.person / "live.json").write_text(json.dumps({"t": time.time(), "url_host": "jobs.example"}))
        page = self.browser.new_page()
        self.addCleanup(page.close)
        page.goto(w.base)
        page.locator("#nav").wait_for()
        page.wait_for_function("S.rows.length>0")
        page.evaluate("()=>{S.run={kind:'apply',done:false,results:[],pause:null};onEvent({type:'start'});go('run')}")
        page.wait_for_selector("#liveThumb", state="attached")
        page.wait_for_selector("#liveThumb img")
        self.assertTrue(page.locator("#liveThumb img").get_attribute("src").startswith("blob:"))
        self.assertIn("jobs.example", page.locator("#liveThumb").inner_text().lower())
        page.locator("#liveThumb .thumb-open").click()
        page.wait_for_selector("#thumbDlg[open] img")
        page.locator("#thumbClose").click()
        # password placeholder
        (b.person / "live.jpg").unlink()
        (b.person / "live.json").write_text(json.dumps({"t": time.time(), "hidden": "password"}))
        page.evaluate("()=>{localSet('live_thumb','0');go('run')}")
        page.wait_for_function("!document.getElementById('liveThumb')")
        page.evaluate("()=>{localSet('live_thumb','1');go('run')}")
        page.wait_for_function("document.getElementById('liveThumb')&&document.getElementById('liveThumb').innerText.includes('password')")
        # run over: no card
        page.evaluate("()=>{S.run.done=true;go('run')}")
        page.wait_for_function("!document.getElementById('liveThumb')")


if __name__ == "__main__":
    unittest.main()
