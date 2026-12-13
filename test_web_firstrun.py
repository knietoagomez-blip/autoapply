"""R5: the getting-started checklist follows profile, Doctor and tracker state."""
from playwright.sync_api import sync_playwright

from test_approval import Base


class WebFirstRun(Base):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def open(self, rows=None):
        box = self.box(rows or [], setting="")
        web = self.web(box)
        web.m.DATA_ROOT = box.root
        web.m.PROFILES = box.root / "profiles"
        page = self.browser.new_page(viewport={"width": 1440, "height": 900})
        self.addCleanup(page.close)
        apify = {"ready": False}
        page.route("**/api/doctor*", lambda route: route.fulfill(json={"checks": [
            {"id": "keys.apify", "status": "ok" if apify["ready"] else "warn"}
        ]}))
        page.goto(web.base)
        page.locator("#nav").wait_for()
        page.wait_for_function("S.person === 'tester' && S.rowsFor === 'tester'")
        page.locator(".firstrun-card").wait_for()
        return box, web, page, apify

    def test_fresh_profile_shows_zero_of_four_and_first_next_step(self):
        _, _, page, _ = self.open()
        card = page.locator(".firstrun-card")
        self.assertIn("0 of 4 steps done", card.inner_text())
        self.assertEqual(page.evaluate("HO.stepsForFirstRun().map(s=>s.done)"), [False, False, False, False])
        self.assertEqual(card.locator("[data-fr-next]").get_attribute("data-fr-next"), "profile")
        card.locator("[data-fr-toggle]").click()
        self.assertEqual(card.locator("[data-fr-toggle]").get_attribute("aria-expanded"), "true")
        card.locator("[data-fr-next]").click()
        page.wait_for_function("S.screen==='profile'")

    def test_each_step_uses_profile_file_key_and_tracker_state(self):
        _, _, page, apify = self.open()
        apify["ready"] = True
        page.evaluate("""()=>{
          S.profile={...S.profile,basics:{...S.profile.basics,first_name:'Test',last_name:'Person',email:'test@example.com'},
            files:{...S.profile.files,resume_path:{name:'resume.pdf',exists:true}}};
          S.rows=[{status:'new'}];S.rowsFor=S.person;render()
        }""")
        page.wait_for_function("HO.stepsForFirstRun().every(s=>s.done)")
        self.assertEqual(page.locator(".firstrun-card").count(), 0)

    def test_discover_and_idle_run_slots_offer_the_next_step(self):
        _, _, page, _ = self.open()
        page.locator('#nav [data-s="discover"]').click()
        discover = page.locator('.firstrun-empty[aria-label="Next step"]')
        discover.wait_for()
        self.assertIn("Add your details", discover.inner_text())
        page.locator('#nav [data-s="run"]').click()
        idle_run = page.locator('.firstrun-empty[aria-label="Next step"]')
        idle_run.wait_for()
        self.assertIn("Add your details", idle_run.inner_text())

    def test_dismissal_is_saved_per_profile_and_empty_applications_name_next_step(self):
        _, _, page, _ = self.open()
        page.locator('#nav [data-s="apps"]').click()
        note = page.locator('.firstrun-empty[aria-label="Next step"]')
        note.wait_for()
        self.assertIn("Add your details", note.inner_text())
        page.locator("[data-fr-dismiss]").click()
        self.assertEqual(page.evaluate("localStorage.getItem('aa_firstrun_hidden_tester')"), "1")
        self.assertEqual(page.locator(".firstrun-card").count(), 0)

    def test_checklist_returns_for_another_profile_key(self):
        _, _, page, _ = self.open()
        page.locator("[data-fr-dismiss]").click()
        page.evaluate("()=>{S.person='another';renderSide()}")
        self.assertEqual(page.locator(".firstrun-card").count(), 1)
        self.assertIn("0 of 4 steps done", page.locator(".firstrun-card").inner_text())

    def test_an_open_checklist_stays_open_when_the_sidebar_redraws(self):  # W2M review: late loads redraw the card
        _, _, page, _ = self.open()
        page.locator(".firstrun-card [data-fr-toggle]").click()
        page.evaluate("()=>renderSide()")
        self.assertEqual(page.locator(".firstrun-card [data-fr-toggle]").get_attribute("aria-expanded"), "true")
        self.assertTrue(page.locator("#firstrun-body").is_visible())

    # ---- M6: guided setup ----
    def test_card_offers_guided_setup_until_terms_are_accepted(self):
        _, web, page, _ = self.open()
        btn = page.locator(".firstrun-card [data-fr-guide]")
        page.locator(".firstrun-card [data-fr-toggle]").click()
        btn.wait_for()
        self.assertIn("Start guided setup", btn.inner_text())
        btn.click()
        dlg = page.locator("#guideDlg")
        dlg.wait_for()
        self.assertIn("Step 1 of 8", dlg.inner_text())
        self.assertIn("never submits", dlg.inner_text())
        self.assertIn("You are responsible for everything you submit", dlg.inner_text())
        nxt = dlg.locator("[data-g-next='1']")
        self.assertTrue(nxt.is_disabled())  # cannot go on without the box
        dlg.locator("#guideAck").check()
        nxt.click()
        dlg.get_by_text("Step 2 of 8").wait_for()
        self.assertRegex(page.evaluate("fetch('/api/prefs?person=tester',{headers:{'X-Token':TOKEN}}).then(r=>r.json()).then(j=>j.terms_ack)"),
                         r"^\d{4}-\d{2}-\d{2}$")
        dlg.locator("[data-g-close]").click()
        page.wait_for_function("document.querySelector('.firstrun-card [data-fr-guide]')===null")

    def test_resume_preview_saves_only_ticked_fields(self):
        from test_resume_import import PDF
        box, web, page, _ = self.open()
        page.evaluate("HO.setupGuide.open()")
        dlg = page.locator("#guideDlg")
        dlg.locator("#guideAck").check()
        dlg.locator("[data-g-next='1']").click()
        dlg.get_by_text("Step 2 of 8").wait_for()
        tmp = box.root / "upload-source.pdf"
        tmp.write_bytes(PDF)
        dlg.locator("#guideFile").set_input_files(str(tmp))
        dlg.locator("[data-g-v='email']").wait_for()
        self.assertEqual(dlg.locator("[data-g-v='email']").input_value(), "jordan.sample@example.test")
        self.assertTrue(dlg.locator("[data-g-f='first_name']").is_disabled())  # already filled in the sandbox profile
        dlg.locator("[data-g-f='gpa']").uncheck()
        dlg.locator("[data-g-apply]").click()
        dlg.get_by_text("Saved").wait_for()
        import yaml
        prof = yaml.safe_load((box.root / "profiles" / "tester" / "profile.yaml").read_text())
        self.assertEqual(prof["email"], "jordan.sample@example.test")
        self.assertFalse(prof.get("gpa"))


if __name__ == "__main__":
    import unittest
    unittest.main()
