"""R2: the Question rules and Essays tabs edit profile.yaml (comments kept), refuse during a run, and the
tester follows the new order."""
import shutil
import unittest
from types import SimpleNamespace

import yaml
from playwright.sync_api import sync_playwright

from test_approval import REPO, Base, row

PROFILE = """first_name: Test
answers:  # my dropdown rules
  # sponsorship first
  - match: "(?i)sponsor"
    answer: "No"
  - match: "(?i)visa"
    answer: "Maybe"
text_answers: []
"""


class ProfileFormTests(Base):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def setUp(self):
        self.sandbox = self.box([row("A", "new")])
        # the coverage check and the tester run the real rules (workday.rules_for) in a child process
        shutil.copy(REPO / "workday.py", self.sandbox.root / "workday.py")
        with (self.sandbox.root / "playwright" / "sync_api.py").open("a") as fh:
            fh.write("\nclass TimeoutError(Exception):\n    pass\n")
        self.prof = self.sandbox.person / "profile.yaml"
        self.prof.write_text(PROFILE, encoding="utf-8")
        self.w = self.web(self.sandbox)

    def open(self, tab="rules", dark=False):
        page = self.browser.new_page(viewport={"width": 1280, "height": 1000}, color_scheme="dark" if dark else "light")
        self.addCleanup(page.close)
        self.errors = []
        page.on("pageerror", lambda e: self.errors.append(str(e)))
        page.goto(self.w.base)
        page.locator('#nav [data-s="profile"]').click()
        page.locator(f'[data-t="{tab}"]').click()
        page.locator("[data-pf-save]").wait_for()
        return page

    def test_reorder_save_keeps_comments_and_changes_first_match(self):
        page = self.open()
        page.locator("#tq").fill("Will you need a visa sponsorship?")
        page.locator("#tgo").click()
        page.locator(".tester .result", has_text="Your rule 1").wait_for()
        down = page.locator('[data-pf-down="answers:0"]')
        down.focus()
        page.keyboard.press("Enter")  # keyboard works: the rule moves down and focus follows it
        page.wait_for_function("() => document.activeElement?.dataset.pfDown === 'answers:1' || document.activeElement?.dataset.pfUp === 'answers:1'")
        self.assertEqual(page.locator('[data-pf-f="answers:0:match"]').input_value(), "(?i)visa")
        page.locator("[data-pf-save]").click()
        page.locator("#pfStatus", has_text="Saved in profile.yaml").wait_for()
        text = self.prof.read_text(encoding="utf-8")
        self.assertIn("answers:  # my dropdown rules\n", text)
        self.assertIn('  # sponsorship first\n  - match: "(?i)sponsor"', text)
        self.assertEqual([r["match"] for r in yaml.safe_load(text)["answers"]], ["(?i)visa", "(?i)sponsor"])
        self.assertTrue((self.sandbox.person / "profile.yaml.bak").exists())
        page.locator("#tq").fill("Will you need a visa sponsorship?")
        page.locator("#tgo").click()
        page.locator(".tester .result", has_text="Maybe").wait_for()
        self.assertEqual(self.errors, [])

    def test_invalid_pattern_is_refused_with_its_line(self):
        page = self.open()
        page.locator('[data-pf-add="answers"]').click()
        page.locator('[data-pf-f="answers:2:match"]').fill("(broken")
        page.locator('[data-pf-f="answers:2:answer"]').fill("Yes")
        # on a slow machine the startup "person" event can arrive now; it must not throw the edit away
        page.evaluate("HO.emit('person', S.person)")
        self.assertEqual(page.locator('[data-pf-f="answers:2:match"]').input_value(), "(broken")
        page.locator("[data-pf-save]").click()
        page.locator("#pfStatus", has_text="broken pattern").wait_for()
        self.assertIn("line 8", page.locator("#pfStatus").inner_text())
        self.assertEqual(self.prof.read_text(encoding="utf-8"), PROFILE)
        self.assertEqual(self.errors, [])

    def test_common_question_add_a_rule_and_never_answer(self):
        page = self.open(dark=True)
        page.locator(".pf-miss [data-pf-addq]").first.wait_for(timeout=30000)
        before = page.locator(".pf-cov b").inner_text()
        page.locator('.pf-miss [data-pf-addq="Are you willing to relocate?"]').click()
        answer = page.locator('[data-pf-f="answers:2:answer"]')
        answer.wait_for()
        page.wait_for_function("() => document.activeElement?.dataset.pfF === 'answers:2:answer'")
        self.assertIn("relocate", page.locator('[data-pf-f="answers:2:match"]').input_value())
        answer.fill("Yes")
        page.locator('[data-pf-add="never_answer"]').click()
        page.locator('[data-pf-f="never_answer:0:match"]').fill("(?i)expected salary")
        page.locator("[data-pf-save]").click()
        page.locator("#pfStatus", has_text="Saved in profile.yaml").wait_for()
        data = yaml.safe_load(self.prof.read_text(encoding="utf-8"))
        self.assertEqual(data["answers"][2]["answer"], "Yes")
        self.assertEqual(data["never_answer"], ["(?i)expected salary"])
        page.wait_for_function("b => document.querySelector('.pf-cov b')?.textContent !== b", arg=before, timeout=30000)
        self.assertEqual(self.errors, [])

    def test_essays_tab_saves(self):
        page = self.open("essays")
        page.locator('[data-pf-add="essays"]').click()
        page.locator('[data-pf-f="essays:0:keywords"]').fill("why, firm")
        page.locator('[data-pf-f="essays:0:answer"]').fill("Because the work fits.")
        page.locator("[data-pf-save]").click()
        page.locator("#pfStatus", has_text="Saved in profile.yaml").wait_for()
        data = yaml.safe_load(self.prof.read_text(encoding="utf-8"))
        self.assertEqual(data["essays"], [{"keywords": ["why", "firm"], "answer": "Because the work fits."}])
        self.assertIn("# sponsorship first", self.prof.read_text(encoding="utf-8"))
        self.assertEqual(self.errors, [])

    def test_refused_during_a_run_and_when_the_file_changed(self):
        status, view = self.w.call("/api/profile/rules")
        self.assertEqual(status, 200)
        body = {"base": view["base"], "answers": [{"orig": 1}, {"orig": 0}]}
        self.w.m.RUNS["tester"] = SimpleNamespace(done=False, state=lambda: {"done": False})
        try:
            status, out = self.w.call("/api/profile/rules", body)
        finally:
            self.w.m.RUNS.pop("tester", None)
        self.assertEqual(status, 409)
        self.assertIn("run", out["error"])
        self.prof.write_text(PROFILE + "# edited elsewhere\n", encoding="utf-8")
        status, out = self.w.call("/api/profile/rules", body)
        self.assertEqual(status, 409)
        self.assertIn("changed", out["error"])
        self.assertTrue(self.prof.read_text(encoding="utf-8").endswith("# edited elsewhere\n"))


if __name__ == "__main__":
    unittest.main()
