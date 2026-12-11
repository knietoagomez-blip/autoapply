"""T35: the web app's extension points (HO slots, events, Settings), /app/ files, /api/history route, closes column."""
import re
import unittest
import urllib.error
import urllib.request

from playwright.sync_api import sync_playwright

import csvstore
from test_approval import Base, REPO, row, echo_page_problems

JS_NAMES = "theme sidebar charts celebrate logos bulk views export notify retry deadlines keys settings accounts details runconsole density focus palette ats programs email learn report howitworks doctor filled followup location version season thumb firstrun queue whatsnew secrets-move profileform profilecard scholarships gaps firms movemac calendar jobextras dropdown aikey jobtags inbox earlycal prep applybetter setupguide".split()
CSS_NAMES = "theme sidebar charts celebrate logos bulk views notify retry deadlines keys settings accounts details runconsole density focus palette visual ats programs email learn report doctor howitworks filled followup location version season thumb firstrun queue whatsnew secrets-move profileform profilecard scholarships gaps firms movemac calendar jobextras dropdown aikey jobtags inbox earlycal prep applybetter setupguide".split()
SLOTS = ["side-card", "overview-actions", "overview-after-stats", "overview-side", "apps-actions", "apps-above-table",
         "row-lead", "row-badges", "row-menu", "help", "settings", "discover-empty", "run-empty", "fits-head", "profile-side"]


def get(web, path):
    try:
        with urllib.request.urlopen(web.base + path, timeout=15) as r:
            return r.status, r.headers, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers, e.read()


class AppFileTests(Base):
    def test_server_queue_holds_a_whole_page_load(self):
        # ~60 files at once; macOS resets connections past the listen queue (5 by default) -> a script silently missing
        web = self.web(self.box([row("A", "new")]))
        self.assertGreaterEqual(web.srv.request_queue_size, 64)
        self.assertTrue(web.srv.daemon_threads)

    def test_page_links_every_app_file_and_each_is_served(self):
        web = self.web(self.box([row("A", "new")]))
        html = get(web, "/")[2].decode()
        js = re.findall(r'<script src="(/app/[a-z0-9-]+\.js)"', html)
        css = re.findall(r'<link rel="stylesheet" href="(/app/[a-z0-9-]+\.css)"', html)
        self.assertEqual(js, [f"/app/{n}.js" for n in JS_NAMES])  # fixed load order
        self.assertEqual(css, [f"/app/{n}.css" for n in CSS_NAMES])
        for p in js + css:
            code, h, body = get(web, p)
            self.assertEqual(code, 200, p)
            self.assertEqual(h["Content-Type"], "text/javascript; charset=utf-8" if p.endswith(".js") else "text/css; charset=utf-8")
            self.assertEqual(h["Cache-Control"], "no-cache")
            self.assertTrue(body.strip(), p)

    def test_nothing_else_under_app_is_served(self):
        web = self.web(self.box([row("A", "new")]))
        for p in ("/app/../web.py", "/app/%2e%2e/web.py", "/app/x.py", "/app/sub/x.js", "/app/", "/app/missing.js",
                  "/app/THEME.js", "/app/.env", "/app/theme.js/x"):
            self.assertIn(get(web, p)[0], (403, 404), p)

    def test_route_table_needs_token_and_unbuilt_routes_say_not_available(self):
        web = self.web(self.box([row("A", "new")]))
        self.assertEqual(get(web, "/api/history?person=tester")[0], 403)  # no token
        self.assertEqual(web.call("/api/bulk", {"urls": [], "action": "skip"})[0], 400)  # real since T39
        code, j = web.call("/api/logo")
        self.assertEqual((code, j["error"]), (400, "Which firm?"))  # real since T38 (chunk C)


class ClosesTests(Base):
    def test_annotate_closes(self):
        box = self.box([row("a", "new")], setting="")
        web = self.web(box)
        u = box.rows()[0]["url"]
        code, j = web.call("/api/tracker")
        self.assertNotIn("closes", j["rows"][0])
        self.assertEqual(web.call("/api/annotate", {"url": u, "closes": "2027-01-15"})[0], 200)
        self.assertEqual(box.rows()[0]["closes"], "2027-01-15")
        for bad in ("2027-02-30", "Jan 15", "2027-1-5", "2027-01-15x", 5, "20270115"):
            code, j = web.call("/api/annotate", {"url": u, "closes": bad})
            self.assertEqual((code, j["error"]), (400, "Use a date like 2027-01-15."), bad)
        self.assertEqual(box.rows()[0]["closes"], "2027-01-15")
        self.assertEqual(web.call("/api/annotate", {"url": u, "closes": ""})[0], 200)  # clears
        self.assertEqual(box.rows()[0]["closes"], "")

    def test_a_run_save_does_not_undo_it(self):
        box = self.box([row("a", "new")], setting="")
        web = self.web(box)
        u = box.rows()[0]["url"]
        stale = csvstore.load_rows(box.tracker)  # a run loads the tracker...
        web.call("/api/annotate", {"url": u, "closes": "2027-03-01"})  # ...the user sets a date...
        stale[0]["status"] = "reviewed"
        csvstore.save_rows(stale, box.tracker)  # ...the run saves
        self.assertEqual((box.rows()[0]["status"], box.rows()[0]["closes"]), ("reviewed", "2027-03-01"))


class HookTests(Base):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def open(self, rows=None, init=None):
        box = self.box(rows or [row("A", "new"), row("B", "submitted")], setting="")
        web = self.web(box)
        page = self.browser.new_page(viewport={"width": 1440, "height": 900}, color_scheme="dark")
        self.addCleanup(page.close)
        self.errors, self.logs = [], []
        page.on("pageerror", lambda e: self.errors.append(str(e)))
        echo_page_problems(page, self)
        page.on("console", lambda m: self.logs.append(m.text) if m.type == "error" else None)
        # These tests pin the bare foundation, so a feature that adds its own tiles and settings is served empty here.
        page.route("**/app/logos.*", lambda r: r.fulfill(status=200, body="", content_type="text/css" if r.request.url.endswith(".css") else "text/javascript"))
        if init:
            page.add_init_script(init)
        page.goto(web.base)
        page.locator("#nav button").first.wait_for()
        page.wait_for_function("S.person === 'tester' && S.rows.length === 2")
        page.wait_for_function("typeof S.viewKey === 'string'")
        return page

    def test_loads_clean_and_looks_like_before(self):
        page = self.open()
        self.assertEqual(page.title(), "HandsOff")
        self.assertEqual(page.evaluate("document.documentElement.dataset.theme"), "dark")
        self.assertIn("This week", page.locator("#sideCard").text_content())  # chunk A's card (the only side-card slot)
        page.evaluate("HO.slots['overview-after-stats']=[];render()")  # chunk B fills this slot with charts
        self.assertEqual(page.locator(".after-stats").count(), 0)
        page.evaluate("HO.slots['row-lead']=[];render()")  # logos and the favorites star fill this slot
        self.assertEqual(page.locator(".rowlead").count(), 0)
        page.locator("#theme").click()
        self.assertEqual(page.evaluate("document.documentElement.dataset.theme"), "light")
        self.assertIn("Light mode", page.locator("#theme").inner_text())
        self.assertEqual(self.errors, [])

    def test_every_slot_shows_where_it_belongs(self):
        page = self.open()
        page.evaluate("""()=>{for(const n of %r)HO.slot(n,ctx=>`<i class="t-slot" data-n="${n}" data-ctx='${JSON.stringify(Object.keys(ctx))}'>x</i>`)}""" % SLOTS)
        page.evaluate("render()")
        at = lambda n: page.locator(f'[data-n="{n}"]')
        self.assertEqual(page.locator("#sideCard").is_visible(), True)
        self.assertEqual(at("side-card").count(), 1)
        self.assertEqual(page.locator("#sideCard").evaluate("e=>e.nextElementSibling.id"), "cheer")
        self.assertEqual(at("overview-actions").count(), 1)
        self.assertEqual(page.locator(".after-stats [data-n='overview-after-stats']").count(), 1)
        self.assertEqual(page.locator(".side-col [data-n='overview-side']").count(), 1)
        # Applications
        page.locator('#nav [data-s="apps"]').click()
        page.locator("tbody tr").first.wait_for()
        for n in ("apps-actions", "apps-above-table"):
            self.assertEqual(at(n).count(), 1, n)
        self.assertEqual(page.locator(".panel.apps > [data-n='apps-above-table'], .panel.apps [data-n='apps-above-table']").count(), 1)
        self.assertEqual(at("row-lead").count(), 2)  # one per row
        self.assertEqual(page.locator("td .rowlead > i[data-n='row-lead'] + .rowmain .t").count(), 2)
        self.assertEqual(page.locator("td [data-n='row-badges']").count(), 2)
        self.assertEqual(page.locator("tbody tr").first.locator("[data-n='row-lead']").get_attribute("data-ctx"), '["row","full"]')
        page.locator("tbody tr").first.locator("summary").click()
        self.assertEqual(page.locator("details.more[open] .menu [data-n='row-menu']").count(), 1)
        self.assertEqual(page.locator("details.more[open] .menu [data-n='row-menu']").get_attribute("data-ctx"), '["row","busy"]')
        page.keyboard.press("Escape")
        # Discover and idle Live run
        page.locator('#nav [data-s="discover"]').click()
        self.assertEqual(at("discover-empty").count(), 1)
        page.locator('#nav [data-s="run"]').click()
        self.assertEqual(at("run-empty").count(), 1)
        # Help and Settings
        page.locator('[data-s="help"]').click()
        self.assertEqual(at("help").count(), 1)
        page.locator("#settings").click()
        self.assertEqual(page.locator("#settingsDlg [data-n='settings']").count(), 1)
        self.assertEqual(self.errors, [])

    def test_a_slot_that_throws_never_breaks_the_page(self):
        page = self.open()
        page.evaluate("""()=>{for(const n of %r)HO.slot(n,()=>{throw new Error("boom "+n)});
          HO.on("render",()=>{throw new Error("hook boom")});HO.on("side",()=>{throw new Error("hook boom")})}""" % SLOTS)
        page.evaluate("render()")
        page.locator('#nav [data-s="apps"]').click()
        page.locator("tbody tr").first.wait_for()
        page.locator("tbody tr").first.locator("summary").click()
        page.locator("#settings").click()
        self.assertIn("Appearance", page.locator("#settingsBody").inner_text())  # the others' slots still show
        self.assertNotIn("boom", page.locator("#settingsBody").inner_text())
        self.assertIn("Desktop alerts", page.locator("#settingsBody").text_content())  # chunk E fills the slot
        self.assertEqual(page.locator("tbody tr").count(), 2)
        self.assertEqual(self.errors, [])
        self.assertTrue(any("boom" in m for m in self.logs))  # logged, not swallowed silently

    def test_slot_order(self):
        page = self.open()
        page.evaluate("""()=>{HO.slot("overview-actions",()=>"<b id=o2>2</b>",60);HO.slot("overview-actions",()=>"<b id=o1>1</b>",10);HO.slot("overview-actions",()=>"<b id=o0>0</b>")}""")
        page.evaluate("render()")
        ids = page.locator(".hero .row").first.evaluate("e=>[...e.querySelectorAll('b')].map(b=>b.id)")
        self.assertEqual(ids, ["o1", "o0", "o2"])

    def test_events_fire(self):
        page = self.open()
        page.evaluate("""()=>{window.__ev=[];for(const n of ["render","side","tracker","person","run-event","run-end","settings-save","settings-open"])
          HO.on(n,(...a)=>__ev.push([n,n==="tracker"?[a[0].length,a[1].length]:n==="render"||n==="person"?a[0]:null]))}""")
        page.evaluate("render()")
        ev = lambda: page.evaluate("__ev")
        self.assertIn(["render", "overview"], ev())
        self.assertTrue(any(e[0] == "side" for e in ev()))
        page.evaluate("loadTracker()")
        page.wait_for_function("__ev.some(e=>e[0]==='tracker')")
        self.assertIn(["tracker", [2, 2]], ev())  # the previous rows are passed in
        page.evaluate("switchPerson(S.person)")
        page.wait_for_function("__ev.some(e=>e[0]==='person')")
        self.assertIn(["person", "tester"], ev())
        self.assertIn(["tracker", [0, 2]], ev())  # a person switch starts from []
        page.evaluate("onEvent({type:'line'})")
        self.assertTrue(any(e[0] == "run-event" for e in ev()))
        page.evaluate("S.run={kind:'apply',done:false,results:[],pause:null};onEvent({type:'end',code:0})")
        page.wait_for_function("__ev.some(e=>e[0]==='run-end')")
        page.locator("#settings").click()
        self.assertTrue(any(e[0] == "settings-open" for e in ev()))
        page.locator("#setClose").click()  # every setting saves on change; closing marks the end
        page.wait_for_function("__ev.some(e=>e[0]==='settings-save')")  # the dialog's close event is queued
        self.assertTrue(page.locator("#settingsDlg").evaluate("d=>!d.open"))
        self.assertEqual(self.errors, [])

    def test_settings_dialog_opens_and_shows_the_empty_text(self):
        page = self.open()
        page.evaluate("HO.slots={};render()")  # features register their own slots; this test is about the empty state
        page.locator("#settings").click()
        self.assertTrue(page.locator("#settingsDlg").evaluate("d=>d.open"))
        self.assertEqual(page.locator("#settingsBody").inner_text(), "Nothing to set yet.")
        page.locator("#setClose").click()
        self.assertTrue(page.locator("#settingsDlg").evaluate("d=>!d.open"))
        names = page.locator(".sidelink").evaluate_all("els=>els.map(e=>e.textContent.trim())")
        self.assertEqual(names[names.index("Settings") + 1], "How it works")  # sits above How it works

    def test_key_registry_and_data(self):
        page = self.open()
        self.assertEqual(page.evaluate("HO.keys.length"), 0)
        page.evaluate("HO.key('e','Export',()=>1,{group:'Tracker'})")
        self.assertEqual(page.evaluate("HO.keys[0].label+HO.keys[0].group"), "ExportTracker")
        self.assertEqual(page.evaluate("typeof HO.data+typeof HO.notify"), "objectfunction")

    def test_history_helper_is_cached_until_the_tracker_changes(self):
        page = self.open()
        n = page.evaluate("""async()=>{HO._h=null;let c=0;const f=window.fetch;window.fetch=(...a)=>{if(String(a[0]).includes("/api/history"))c++;return f(...a)};
          await HO.history();await HO.history();const a=c;await loadTracker();await HO.history();return [a,c]}""")
        self.assertEqual(n, [1, 2])
        h = page.evaluate("HO.history()")
        self.assertEqual(len(h["jobs"]), 2)

    def test_notify_and_theme_were_moved_not_lost(self):
        page = self.open()
        self.assertEqual(page.evaluate("[typeof alertUser,typeof notify,typeof applyTheme,typeof HO.notify]"),
                         ["function", "function", "function", "function"])
        page.evaluate("localStorage.setItem('aa_theme','light')")
        page.reload()
        page.locator("#nav button").first.wait_for()
        self.assertEqual(page.evaluate("document.documentElement.dataset.theme"), "light")
        self.assertEqual(self.errors, [])


if __name__ == "__main__":
    unittest.main()
