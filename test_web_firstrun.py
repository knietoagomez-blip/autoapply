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


if __name__ == "__main__":
    import unittest
    unittest.main()
