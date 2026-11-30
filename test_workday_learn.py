"""Learning the answers picked by hand at a Workday pause (learn.py through workday.pause), on mock pages with
made-up values. Headless, no network. Run: python test_workday_learn.py"""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml
from playwright.sync_api import sync_playwright

import learn
import manual_submit
import workday


def drop(bid, label, wrap=""):
    inner = (f'<div data-automation-id="formField-{bid}"><label>{label}*</label>'
             f'<button type="button" id="{bid}" aria-haspopup="listbox" data-options="Yes|No|Female|Fluent">Select One</button></div>')
    return f'<div role="group" aria-labelledby="{wrap}">{inner}</div>' if wrap else inner


SKIPPED = {
    "applied": "Have you previously applied to this company?",
    "referral": "Were you referred by a current employee?",
    "crime": "Have you ever been convicted of a felony?",
    "disability": "Do you have a disability?",
    "salary": "What is your desired salary?",
    "commute": "Are you located within commuting distance of this office?",
    "former": "Are you a former employee of this firm?",
    "worked": "Have you worked for our company before?",
    "office": "Which office location do you prefer?",
}
FORM = ("<h1>Application Questions</h1>"
        + drop("widget", "Do you enjoy building widgets?") + drop("gender", "Gender")
        + "".join(drop(k, v) for k, v in SKIPPED.items())
        + drop("degreedrop", "Degree", "Education-1-panel") + drop("level", "Overall level", "Languages-section")
        + '<fieldset><legend>Do you like spreadsheet puzzles?*</legend>'
          '<input type="radio" name="puz" id="p-y"><label for="p-y">Yes</label>'
          '<input type="radio" name="puz" id="p-n"><label for="p-n">No</label></fieldset>'
        + '<label for="sel">Preferred widget finish</label><select id="sel" name="sel"><option value="">Select</option>'
          '<option value="1">Matte</option></select>'
        + '<div data-automation-id="formField-ta"><label for="ta">Why do you want this widget job?</label><textarea id="ta"></textarea></div>'
        + '<div data-automation-id="formField-tx"><label for="tx">Favorite widget nickname</label><input id="tx" type="text"></div>'
        + '<div data-automation-id="formField-cb"><label for="cb">Search widget catalog</label><input id="cb" role="combobox"></div>'
        + '<div data-automation-id="formField-pw"><label for="pw">Portal password</label><input id="pw" type="password"></div>')

PICK = """([id, text]) => { const b = document.getElementById(id); b.textContent = text; }"""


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
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.folder = Path(self._tmp.name)
        for target, name, value in ((workday.paths.ACTIVE, "dir", self.folder),
                                    (workday.paths.ACTIVE, "debug", self.folder / "debug_fields.json")):
            p = patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.profile = {"first_name": "Test", "answers": []}
        workday.JOB.update(sheet=True, learn=True, profile=self.profile)
        self.addCleanup(workday.JOB.update, sheet=False, learn=False, profile=None)
        self.page = self.browser.new_page()
        self.addCleanup(self.page.close)
        self.page.set_content(FORM)

    def pause(self, act=None, msg="Check this step"):
        with patch.object(workday, "ask_human", lambda m: act() if act else None):
            workday.pause(self.page, msg)

    def pick(self, bid, text):
        self.page.evaluate(PICK, [bid, text])

    def learned(self):
        return {i["label"]: i["answer"] for i in learn.load(self.folder)["items"]}

    def pending(self):
        return self.folder / learn.PENDING


class Learning(Base):
    def test_hand_picks_become_suggestions(self):
        def act():
            self.pick("widget", "Yes")
            self.pick("gender", "Female")
            self.page.check("#p-n")
            self.page.select_option("#sel", "1")
        self.pause(act)
        self.assertEqual(self.learned(), {"Do you enjoy building widgets?": "Yes", "Gender": "Female",
                                          "Do you like spreadsheet puzzles?": "No", "Preferred widget finish": "Matte"})

    def test_typed_text_and_passwords_are_never_offered(self):
        def act():
            self.page.fill("#ta", "Because widgets. " * 40)
            self.page.fill("#tx", "Widgy")
            self.page.fill("#cb", "round")
            self.page.fill("#pw", "made-up-secret-123")
        self.pause(act)
        self.assertEqual(self.learned(), {})
        self.assertNotIn("made-up-secret-123", self.pending().read_text())
        self.assertIn("Why do you want this widget job?", learn.load(self.folder)["labels"])  # still known to patterns

    def test_sensitive_and_firm_specific_questions_and_profile_sections_are_left_out(self):
        def act():
            for bid in (*SKIPPED, "degreedrop", "level"):
                self.pick(bid, "Yes")
        self.pause(act)
        self.assertEqual(self.learned(), {})

    def test_nothing_is_learned_when_the_step_changes(self):
        def act():
            self.pick("widget", "Yes")
            self.page.evaluate("() => document.querySelector('h1').textContent = 'Voluntary Disclosures'")
        self.pause(act)
        self.assertFalse(self.pending().exists())

    def test_a_redraw_with_new_ids_is_not_a_hand_pick(self):
        self.pick("widget", "Yes")  # filled before the pause
        self.page.check("#p-y")

        def redraw():
            self.page.evaluate("""() => {
              const f = document.getElementById('widget').closest('[data-automation-id]');
              f.setAttribute('data-automation-id', 'formField-redrawn'); f.querySelector('button').id = 'new-id';
              document.querySelectorAll('input[type=radio]').forEach(r => r.name = 'new-name'); }""")
        self.pause(redraw)
        self.assertEqual(self.learned(), {})

    def test_not_outside_the_application_steps(self):
        workday.JOB.update(learn=False)  # sign-in, or a generic run using workday.pause
        self.pause(lambda: self.pick("widget", "Yes"))
        self.assertFalse(self.pending().exists())

    def test_sign_in_and_code_pages_are_never_read(self):
        form = self.page.content()
        auth = '<button data-automation-id="signInSubmitButton">Sign In</button>'
        for before, during in ((auth, ""), ("", auth)):  # on screen before, or appearing during the pause
            with self.subTest(before=bool(before)):
                self.page.set_content(form + before)
                self.pause(lambda: (self.pick("widget", "Yes"),
                                    during and self.page.evaluate("h => document.body.insertAdjacentHTML('beforeend', h)", during)))
                self.assertFalse(self.pending().exists())
        self.page.set_content(form)
        with patch.object(workday, "is_code_page", return_value=True):
            self.pause(lambda: self.pick("widget", "Yes"))
        self.assertFalse(self.pending().exists())

    def test_stops_come_straight_through(self):
        for stop in (manual_submit.SubmittedByHand("made up"), SystemExit(143), KeyboardInterrupt(), EOFError()):
            with self.subTest(type(stop).__name__):
                def act(stop=stop):
                    self.pick("widget", "Yes")
                    raise stop
                with self.assertRaises(type(stop)) as got:
                    self.pause(act)
                self.assertIs(got.exception, stop)
                self.assertFalse(self.pending().exists())

    def test_a_stop_while_reading_afterwards_comes_through_too(self):
        real, calls = workday.workday_capture, []

        def capture(page, guard=None):
            calls.append(1)
            if len(calls) == 2:
                raise SystemExit(143)  # the app was closed
            return real(page, guard)
        with patch.object(workday, "workday_capture", capture):
            with self.assertRaises(SystemExit):
                self.pause()

    def test_broken_learning_never_breaks_a_pause(self):
        for target, name in ((learn, "capture"), (learn, "note_changes"), (workday, "workday_capture"), (workday, "signature")):
            with self.subTest(name), patch.object(target, name, side_effect=RuntimeError("boom")), \
                    patch.object(workday, "dump_page"):
                asked = []
                self.pause(lambda: asked.append(self.pick("widget", "Yes")))
                self.assertEqual(len(asked), 1)

    def test_capture_works_under_a_policy_that_blocks_eval(self):
        html = ("<script>window.E=(()=>{try{eval('1');return 'ran'}catch(e){return 'blocked'}})()</script>"
                + FORM + "")
        self.page.route("**/*", lambda r: r.fulfill(
            body=html, content_type="text/html", headers={"Content-Security-Policy": "script-src 'self' 'unsafe-inline'"})
            if r.request.url.startswith("https://wd.example.test/") else r.abort())
        self.page.goto("https://wd.example.test/job")
        self.assertEqual(self.page.evaluate("window.E"), "blocked")  # the policy really is on
        self.assertTrue(learn.capture(self.page)["fields"])
        self.pause(lambda: (self.pick("widget", "Yes"), self.page.select_option("#sel", "1")))
        self.assertEqual(self.learned(), {"Do you enjoy building widgets?": "Yes", "Preferred widget finish": "Matte"})

    def test_a_saved_suggestion_answers_the_next_workday_form(self):
        self.pause(lambda: self.pick("widget", "Yes"))
        [item] = learn.load(self.folder)["items"]
        saved = yaml.safe_load(learn.insert_entries("first_name: Test\n", item["block"], [item]))
        fresh = self.browser.new_page()
        self.addCleanup(fresh.close)
        fresh.set_content("""<div data-automation-id="formField-w"><label>Do you enjoy building widgets?*</label>
          <button type="button" aria-haspopup="listbox" onclick="
            if (!document.querySelector('[role=listbox]')) { const l = document.createElement('div'); l.setAttribute('role','listbox');
              const o = document.createElement('div'); o.setAttribute('role','option'); o.textContent='Yes';
              o.onclick = () => { this.textContent = 'Yes'; l.remove(); }; l.appendChild(o); document.body.appendChild(l); }">Select One</button></div>""")
        workday.fill_dropdowns(fresh, workday.rules_for(saved))
        self.assertEqual(fresh.locator("button").inner_text(), "Yes")


class Flags(unittest.TestCase):
    def test_learning_starts_only_after_sign_in_and_ends_with_the_job(self):
        seen = {}

        def authenticate(*a, **k):
            seen["during sign-in"] = bool(workday.JOB.get("learn"))

        def after_sign_in(page):
            seen["after"] = bool(workday.JOB.get("learn"))
            raise manual_submit.SubmittedByHand("made up")

        with tempfile.TemporaryDirectory() as folder, patch.object(workday.paths.ACTIVE, "dir", Path(folder)), \
                patch.object(workday, "start_application"), patch.object(workday, "authenticate", authenticate), \
                patch.object(workday, "check_too_many", after_sign_in):
            from unittest.mock import MagicMock
            with self.assertRaises(manual_submit.SubmittedByHand):
                workday.apply_workday(MagicMock(), "https://example.com/job", {"city": "", "state": ""})
        self.assertEqual(seen, {"during sign-in": False, "after": True})
        self.assertFalse(workday.JOB.get("learn") or workday.JOB.get("sheet") or workday.JOB.get("profile"))


if __name__ == "__main__":
    unittest.main()
