"""R1 on Workday: criminal history, disability, salary, relatives and the never_answer list are only ever the
person's own answer. Mock page, made-up values, headless. Run: python test_workday_always_pause.py"""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import sync_playwright

import workday

MOCK = (Path(__file__).parent / "mocks" / "workday_pause.html").resolve().as_uri()
# broad rules that would answer the sensitive questions if nothing guarded them
BROAD = [{"match": r"widgets|travel|felony\b|employed|expectations|visa|commuting", "answer": "No"}]
PROFILE = {"first_name": "Test", "last_name": "Person", "city": "Newark", "state": "New Jersey", "grad_year": 2028,
           "grad_month": "May", "pronouns": "They/Them", "never_answer": ["visa"],
           "answers": [{"match": "enjoy building widgets", "answer": "Yes"}, {"match": "willing to travel", "answer": "Yes"}]}
HELD = ("salary expectations", "convicted of a felony", "relatives currently employed", "visa sponsorship")


class WorkdayAlwaysPause(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def setUp(self):
        workday.answers.reset()
        workday.UNSURE.clear()
        workday.RUN.clear()

    def run_steps(self, profile):
        """The real apply_workday and fill_page up to the mock's Submit button, which is never clicked."""
        page = self.browser.new_page()
        self.addCleanup(page.close)
        page.goto(MOCK)
        pauses = []

        def start(page, url):
            workday.JOB["location"] = "Newark, NJ"  # as start_application sets it

        with tempfile.TemporaryDirectory() as folder, patch.object(workday.paths.ACTIVE, "dir", Path(folder)), \
                patch.object(workday, "start_application", start), patch.object(workday, "authenticate"), \
                patch.object(workday, "check_review"), patch.object(workday, "dump_page"), \
                patch.object(workday, "pause", lambda page, msg: pauses.append(msg)):
            workday.apply_workday(page, "https://example.com/job",
                                  {**profile, "resume_path": str(Path(folder) / "none.pdf")})
        self.assertIsNone(page.evaluate("() => document.body.dataset.submitted || null"))
        got = {i: page.locator(f"#{i}").inner_text() for i in ("salary", "visa", "widgets", "commute")}
        got.update({n: page.evaluate("n => (document.querySelector(`input[name=${n}]:checked`) || {}).id || ''", n)
                    for n in ("crime", "rel", "travel")})
        got.update({i: page.locator(f"#{i}").input_value() for i in ("gm", "gy", "pronouns", "referral")})
        asked = [m for m in pauses if m.startswith("These questions need your own answer")]
        return got, asked, pauses

    def test_held_in_one_pause_and_everything_else_filled(self):
        for on in (False, True):
            with self.subTest(profile_answers_first=on):
                got, asked, _ = self.run_steps({**PROFILE, "profile_answers_first": on,
                                                "answers": PROFILE["answers"] + BROAD})
                self.assertEqual((got["salary"], got["visa"], got["rel"]), ("Select One", "Select One", ""), got)
                self.assertEqual((got["widgets"], got["travel"], got["pronouns"], got["gm"], got["gy"]),
                                 ("Yes", "travel-yes", "They/Them", "05", "2028"), got)
                self.assertEqual(len(asked), 1, asked)
                for words in ("salary expectations", "relatives currently employed", "visa sponsorship"):
                    self.assertIn(words, asked[0])

    def test_all_held_without_a_rule_about_the_subject(self):
        for on in (False, True):
            with self.subTest(profile_answers_first=on):
                got, asked, _ = self.run_steps({**PROFILE, "profile_answers_first": on})
                self.assertEqual((got["salary"], got["visa"], got["crime"], got["rel"]),
                                 ("Select One", "Select One", "", ""), got)
                self.assertEqual(len(asked), 1, asked)
                for words in HELD:
                    self.assertIn(words, asked[0])

    def test_a_rule_about_the_subject_answers_it(self):
        mine = PROFILE["answers"] + [{"match": "salary", "answer": "Negotiable"}]
        for on in (False, True):
            with self.subTest(profile_answers_first=on):
                got, asked, _ = self.run_steps({**PROFILE, "profile_answers_first": on, "answers": mine})
                self.assertEqual(got["salary"], "Negotiable")
                self.assertNotIn("salary", asked[0])

    def test_allow_auto_switches_a_category_off(self):
        got, asked, _ = self.run_steps({**PROFILE, "allow_auto": ["salary"],
                                        "answers": PROFILE["answers"] + [{"match": "expectations", "answer": "Negotiable"}]})
        self.assertEqual(got["salary"], "Negotiable")

    def test_never_answer_covers_the_fillers_that_dont_use_rules(self):
        got, asked, _ = self.run_steps({**PROFILE, "never_answer": ["commuting", "graduate", "pronouns"]})
        self.assertEqual((got["commute"], got["gm"], got["gy"], got["pronouns"]), ("Select One", "", "", ""), got)
        self.assertEqual(len(asked), 1, asked)
        for words in ("commuting distance", "expect to graduate", "Pronouns"):
            self.assertIn(words, asked[0])

    def test_without_never_answer_those_fillers_work_as_before(self):
        got, _, _ = self.run_steps({**PROFILE, "never_answer": []})
        self.assertEqual((got["commute"], got["gm"], got["pronouns"]), ("Yes", "05", "They/Them"), got)

    def test_referral_boxes_are_held_only_with_profile_answers_first(self):
        for on, held in ((False, False), (True, True)):
            with self.subTest(profile_answers_first=on):
                got, asked, _ = self.run_steps({**PROFILE, "profile_answers_first": on})
                self.assertEqual(got["referral"], "")
                self.assertEqual("who referred you" in asked[0], held, asked[0])

    def test_direct_profile_fields_with_never_patterns_are_held_and_preserved(self):
        page = self.browser.new_page()
        self.addCleanup(page.close)
        page.set_content('''
          <div data-automation-id="formField-legalNameSection_firstName"><label for="first">Legal First Name</label><input id="first" name="legalName--firstName"></div>
          <div data-automation-id="formField-legalNameSection_middleName"><label for="middle">Middle Name</label><input id="middle" name="legalName--middleName" value="Nina"></div>
          <div data-automation-id="formField-legalNameSection_lastName"><label for="last">Legal Last Name</label><input id="last" name="legalName--lastName" value="Prior"></div>
          <div data-automation-id="formField-addressSection_addressLine1"><label for="address">Address Line 1</label><input id="address" type="text"></div>
          <div data-automation-id="formField-phone-number"><label for="phone">Phone Number</label><input id="phone" type="tel"></div>
        ''')
        profile = {"first_name": "Nina", "middle_name": "", "last_name": "Person",
                   "address1": "1 Main St", "phone": "555-0100",
                   "never_answer": ["first name", "middle name", "last name", "address line 1", "phone number"]}
        notes = []
        workday.answers.reset()
        with patch.object(workday, "note", lambda *args: notes.append(args)):
            workday.fill_names(page, profile, set())
            workday.fill_text(page, profile)
        self.assertEqual([page.locator(f"#{i}").input_value() for i in ("first", "middle", "last", "address", "phone")],
                         ["", "Nina", "Prior", "", ""])
        self.assertFalse(notes)
        self.assertEqual(set(workday.answers.HELD),
                         {"Legal First Name", "Middle Name", "Legal Last Name", "Address Line 1", "Phone Number"})

    def test_learning_capture_blanks_blocked_value_but_keeps_label(self):
        page = self.browser.new_page()
        self.addCleanup(page.close)
        found = {"url": "", "fields": [{"label": "Company", "kind": "select", "options": ["A", "B"], "value": "A"},
                                         {"label": "Job Title", "kind": "select", "options": ["A", "B"], "value": "A"}]}
        workday.answers.reset()
        with patch.object(workday.learn, "capture", return_value=found):
            got = workday.workday_capture(page, workday.answers.settings({"never_answer": ["company"]}))
        self.assertEqual([(f["label"], f["value"]) for f in got["fields"]], [("Company", ""), ("Job Title", "A")])
        self.assertEqual(workday.answers.HELD, ["Company"])

    def test_unmatched_direct_address_patterns_keep_original_fill_and_notes(self):
        page = self.browser.new_page()
        self.addCleanup(page.close)
        page.set_content('''<div data-automation-id="formField-addressSection_addressLine1"><label for="address">Address Line 1</label><input id="address" type="text"></div>
          <div data-automation-id="formField-phone-number"><label for="phone">Phone Number</label><input id="phone" type="tel"></div>''')
        notes = []
        with patch.object(workday, "note", lambda *args: notes.append(args)):
            workday.fill_text(page, {"address1": "1 Main St", "phone": "555-0100",
                                     "never_answer": ["unrelated question"]})
        self.assertEqual((page.locator("#address").input_value(), page.locator("#phone").input_value()),
                         ("1 Main St", "555-0100"))
        self.assertEqual({args[0] for args in notes}, {"Address Line 1", "Phone Number"})

    def test_own_question_excludes_entry_text_and_unmatched_patterns_are_noop(self):
        page = self.browser.new_page()
        self.addCleanup(page.close)
        page.set_content('''<fieldset><legend>Company</legend>
          <div data-automation-id="formField-jobTitle"><input id="title" aria-label="Job Title" value="Engineer"></div>
          <span>Company: Example Corp</span></fieldset>''')
        field = page.locator("#title")
        self.assertEqual(workday.own_question(field), "Job Title")
        self.assertFalse(workday.field_blocked(field, workday.answers.settings({})))
        self.assertFalse(workday.field_blocked(field, workday.answers.settings({"never_answer": ["company"]})))

    def test_own_aria_label_wins_over_shared_fieldset_heading(self):
        page = self.browser.new_page()
        self.addCleanup(page.close)
        page.set_content('''<fieldset><legend>Company</legend>
          <div data-automation-id="formField-jobTitle"><input id="title" aria-label="Job Title"></div>
          <div data-automation-id="formField-company"><input aria-label="Company"></div></fieldset>''')
        field = page.locator("#title")
        self.assertEqual(workday.own_question(field), "Job Title")
        self.assertFalse(workday.field_blocked(field, workday.answers.settings({"never_answer": ["company"]})))

    def test_aria_labelledby_precedes_aria_label(self):
        page = self.browser.new_page()
        self.addCleanup(page.close)
        page.set_content('''<span id="companyLabel">Company</span>
          <div data-automation-id="formField-name"><input id="field" aria-label="Input" aria-labelledby="companyLabel"></div>''')
        field = page.locator("#field")
        settings = workday.answers.settings({"never_answer": ["company"]})
        self.assertEqual(workday.own_question(field), "Company")
        self.assertTrue(workday.field_blocked(field, settings))
        self.assertEqual(workday.answers.HELD, ["Company"])

    def test_shared_fieldset_legend_is_not_a_neighboring_field_label(self):
        page = self.browser.new_page()
        self.addCleanup(page.close)
        page.set_content('''<fieldset><legend>Company</legend>
          <input id="city" placeholder="City"><input id="company" placeholder="Company"></fieldset>''')
        city = page.locator("#city")
        self.assertEqual(workday.own_question(city, "City"), "City")
        self.assertFalse(workday.field_blocked(city, workday.answers.settings({"never_answer": ["company"]}), "City"))

    def test_dedicated_group_legend_labels_single_radio_and_date_groups(self):
        page = self.browser.new_page()
        self.addCleanup(page.close)
        page.set_content('''<fieldset id="authorization"><legend>Work Authorization</legend>
            <input type="radio" name="auth" value="yes"><input type="radio" name="auth" value="no"></fieldset>
          <fieldset id="graduation"><legend>Graduation Date</legend>
            <input data-automation-id="dateSectionMonth-input" placeholder="MM">
            <input data-automation-id="dateSectionDay-input" placeholder="DD">
            <input data-automation-id="dateSectionYear-input" placeholder="YYYY"></fieldset>''')
        self.assertEqual(workday.own_question(page.locator("#authorization")), "Work Authorization")
        self.assertEqual(workday.own_question(page.locator("#graduation")), "Graduation Date")

    def test_company_only_guard_leaves_title_and_dates_writable(self):
        page = self.browser.new_page()
        self.addCleanup(page.close)
        page.set_content('''
          <div role="group" aria-labelledby="job-panel"><div id="job-key">
            <div data-automation-id="formField-jobTitle"><label for="job-title">Job Title</label><input id="job-title"></div>
            <div data-automation-id="formField-companyName"><label for="job-company">Company</label><input id="job-company"></div>
            <div data-automation-id="formField-location"><label for="job-location">Location</label><input id="job-location"></div>
            <div data-automation-id="formField-currentlyWorkHere"><label for="job-current">I currently work here</label><input id="job-current" type="checkbox"></div>
            <div data-automation-id="formField-startDate"><label>From</label><input data-automation-id="dateSectionMonth-input"><input data-automation-id="dateSectionYear-input"></div>
            <div data-automation-id="formField-endDate"><label>To</label><input data-automation-id="dateSectionMonth-input"><input data-automation-id="dateSectionYear-input"></div>
          </div></div>
        ''')
        notes, blocked = [], set()
        job = {"title": "Engineer", "company": "Example Corp", "location": "Newark", "current": False,
               "from": "01/2020", "to": "01/2022"}
        with patch.object(workday, "note", lambda *args: notes.append(args)):
            bad = workday.add_job(page, "job-key", job, guard=workday.answers.settings({"never_answer": ["company"]}),
                                  blocked_out=blocked)
        self.assertEqual(page.locator("#job-title").input_value(), "Engineer")
        self.assertEqual(page.locator("#job-company").input_value(), "")
        self.assertEqual(page.locator('[data-automation-id="formField-startDate"] [data-automation-id="dateSectionYear-input"]').input_value(), "2020")
        self.assertEqual(page.locator('[data-automation-id="formField-endDate"] [data-automation-id="dateSectionYear-input"]').input_value(), "2022")
        self.assertIn("Company", blocked)
        self.assertNotIn("Company", [name for name, _ in bad])
        self.assertFalse(any(args[0] == "Engineer (Example Corp): Company" for args in notes))

    def test_blocked_company_is_excluded_when_another_required_field_fails(self):
        page = self.browser.new_page()
        self.addCleanup(page.close)
        page.set_content('''
          <div role="group" aria-labelledby="job-panel"><div id="job-key">
            <div data-automation-id="formField-jobTitle"><label>Job Title</label><input id="job-title" required readonly></div>
            <div data-automation-id="formField-companyName"><label>Company</label><input id="job-company"></div>
            <div data-automation-id="formField-currentlyWorkHere"><label for="job-current">I currently work here</label><input id="job-current" type="checkbox"></div>
            <div data-automation-id="formField-startDate"><label>From</label><input data-automation-id="dateSectionYear-input"></div>
            <div data-automation-id="formField-endDate"><label>To</label><input data-automation-id="dateSectionYear-input"></div>
          </div></div>
        ''')
        blocked = set()
        with patch.object(workday, "put_text", side_effect=RuntimeError("synthetic write failure")):
            bad = workday.add_job(page, "job-key", {"title": "Engineer", "company": "Example Corp", "current": False,
                                                      "from": "01/2020", "to": "01/2022"},
                                  guard=workday.answers.settings({"never_answer": ["company"]}), blocked_out=blocked)
        self.assertIn("Company", blocked)
        self.assertIn(("Job Title", True), bad)
        self.assertNotIn("Company", [name for name, _ in bad])
        self.assertNotIn("Company", [name for name, _ in workday.unstuck(workday.entry_panel(page, "job-key"),
                                                                        workday.job_boxes({"title": "Engineer", "company": "Example Corp", "current": False,
                                                                                          "from": "01/2020", "to": "01/2022"}), blocked)])

    def test_add_job_current_toggle_respects_protected_end_date(self):
        page = self.browser.new_page()
        self.addCleanup(page.close)
        page.set_content('''
          <div role="group" aria-labelledby="job-panel"><div id="job-key">
            <div data-automation-id="formField-jobTitle"><label>Job Title</label><input id="job-title"></div>
            <div data-automation-id="formField-companyName"><label>Company</label><input value="Example Corp"></div>
            <div data-automation-id="formField-currentlyWorkHere"><label for="job-current">I currently work here</label><input id="job-current" type="checkbox"></div>
            <div data-automation-id="formField-startDate"><label>From</label><input data-automation-id="dateSectionYear-input"></div>
            <div data-automation-id="formField-endDate"><label>To</label><input data-automation-id="dateSectionYear-input" value="2020"></div>
          </div></div>
        ''')
        blocked = set()
        job = {"title": "Engineer", "company": "Example Corp", "current": True, "from": "2020"}
        bad = workday.add_job(page, "job-key", job,
                              guard=workday.answers.settings({"never_answer": ["to"]}), blocked_out=blocked)
        self.assertFalse(page.locator("#job-current").is_checked())
        self.assertEqual(page.locator('[data-automation-id="formField-endDate"] input').input_value(), "2020")
        self.assertIn("I currently work here", blocked)
        self.assertNotIn(("I currently work here", True), bad)

    def test_current_toggle_cannot_hide_a_protected_end_date(self):
        for initial, desired in ((False, True), (True, False)):
            with self.subTest(initial=initial, desired=desired):
                page = self.browser.new_page()
                self.addCleanup(page.close)
                checked = "checked" if initial else ""
                page.set_content(f'''
                  <div role="group" aria-labelledby="job-panel">
                    <div data-automation-id="formField-jobTitle"><label>Job Title</label><input id="job-title" value="Engineer"></div>
                    <div data-automation-id="formField-companyName"><label>Company</label><input value="Example Corp"></div>
                    <div data-automation-id="formField-currentlyWorkHere"><label for="job-current">I currently work here</label><input id="job-current" type="checkbox" {checked}></div>
                    <div data-automation-id="formField-endDate"><label>To</label><input data-automation-id="dateSectionYear-input" value="2020"></div>
                  </div>
                ''')
                entry = page.evaluate(workday.ENTRIES_JS)["work"][0]
                problems, notes = [], []
                with patch.object(workday, "note", lambda *args: notes.append(args)):
                    workday.fix_entry(page, entry, "Engineer (Example Corp)", {"to": (None, 2022)}, desired, set(), problems,
                                      guard=workday.answers.settings({"never_answer": ["to"]}))
                self.assertEqual(page.locator("#job-current").is_checked(), initial)
                self.assertEqual(page.locator('[data-automation-id="formField-endDate"] input').input_value(), "2020")
                self.assertFalse(problems)
                self.assertFalse(notes)
                self.assertEqual(workday.answers.HELD, ["To"])

    def test_education_fields_are_guarded_independently(self):
        page = self.browser.new_page()
        self.addCleanup(page.close)
        page.set_content('''
          <div role="group" aria-labelledby="edu-panel"><div id="edu-key">
            <div data-automation-id="formField-schoolName"><label for="school">School or University</label><input id="school"></div>
            <div data-automation-id="formField-fieldOfStudy"><label for="major">Field of Study</label><input id="major"></div>
            <div data-automation-id="formField-gradeAverage"><label for="gpa">GPA</label><input id="gpa"></div>
          </div></div>
        ''')
        notes = []
        profile = {"school": "State University", "major": "Chemistry", "gpa": "4.0",
                   "never_answer": ["field of study", "gpa"]}
        with patch.object(workday, "note", lambda *args: notes.append(args)):
            workday.fill_education_boxes(page, {"panel": True, "key": "edu-key", "markup": ""}, profile, set(), [])
        self.assertEqual(page.locator("#school").input_value(), "State University")
        self.assertEqual((page.locator("#major").input_value(), page.locator("#gpa").input_value()), ("", ""))
        self.assertEqual([args[0] for args in notes], ["Education (State University): School or University"])
        self.assertEqual(set(workday.answers.HELD), {"Field of Study", "GPA"})

    def test_delete_entry_preserves_any_entry_with_a_protected_field(self):
        page = self.browser.new_page()
        self.addCleanup(page.close)
        page.set_content('''
          <div role="group" aria-labelledby="job-panel"><div id="job-key">
            <div data-automation-id="formField-jobTitle"><label>Job Title</label><input id="job-title" value="Engineer"></div>
            <div data-automation-id="formField-companyName"><label>Company</label><input value="Example Corp"></div>
            <button>Delete</button>
          </div></div>
        ''')
        entry = page.evaluate(workday.ENTRIES_JS)["work"][0]
        deleted = workday.delete_entry(page, entry, workday.answers.settings({"never_answer": ["company"]}))
        self.assertFalse(deleted)
        self.assertTrue(page.locator("#job-title").count())
        self.assertEqual(workday.answers.HELD, ["Company"])

    def test_add_missing_jobs_skips_a_protected_add_action_without_fill_error(self):
        page = self.browser.new_page()
        self.addCleanup(page.close)
        page.set_content('''<div role="group" aria-labelledby="Work-Experience-section">
          <button data-automation-id="add-button" aria-label="Work Experience" onclick="this.dataset.clicked='yes'">Add</button>
        </div>''')
        workday.add_missing_jobs(page, [{"title": "Engineer", "company": "Example Corp"}], set(),
                                 workday.answers.settings({"never_answer": ["work experience"]}))
        self.assertNotEqual(page.locator("button").get_attribute("data-clicked"), "yes")
        self.assertFalse(workday.UNSURE)
        self.assertEqual(workday.answers.HELD, ["Work Experience"])

    def test_protected_field_scan_fails_closed_on_dom_read_error(self):
        class BrokenField:
            def evaluate(self, *_args, **_kwargs):
                raise RuntimeError("detached")

        class BrokenContainer:
            def locator(self, *_args, **_kwargs):
                return self

            def all(self):
                return [BrokenField()]

        container = BrokenContainer()
        protected = workday.protected_fields(container, workday.answers.settings({"never_answer": ["company"]}))
        self.assertEqual(protected, [container])
        self.assertEqual(workday.answers.HELD, ["Could not verify protected fields before a Workday change"])

    def test_keep_languages_coalesces_new_guard_hold_before_next(self):
        page = self.browser.new_page()
        self.addCleanup(page.close)
        page.set_content('''<div role="group" aria-labelledby="Languages-section"><button aria-label="Language">Add</button></div>''')
        pauses = []
        profile = {"languages": [{"language": "Spanish"}], "never_answer": ["language"]}
        workday.answers.reset()
        with patch.object(workday, "pause", lambda p, msg: pauses.append(msg)):
            workday.keep_languages(page, profile, set(), workday.answers.settings(profile))
        self.assertEqual(len(pauses), 1)
        self.assertIn("Languages", pauses[0])
        self.assertEqual(page.locator("button").count(), 1)

    def test_blocked_fluent_checkbox_does_not_skip_proficiency_field(self):
        page = self.browser.new_page()
        self.addCleanup(page.close)
        page.set_content('''<div role="group" aria-labelledby="lang-panel">
          <div data-automation-id="formField-language"><button id="language" name="language" aria-haspopup="listbox">Spanish</button></div>
          <div data-automation-id="formField-native"><label for="fluent">I am fluent in this language</label><input id="fluent" name="native" type="checkbox"></div>
          <div data-automation-id="formField-proficiency"><label>Proficiency</label><button id="proficiency" aria-haspopup="listbox">Select One</button></div>
        </div>''')
        calls = []
        with patch.object(workday, "set_by_rule", lambda *args, **kwargs: calls.append(args[2])):
            workday.fill_languages(page, [{"language": "Spanish", "level": "highest"}], set(), [],
                                   workday.answers.settings({"never_answer": ["fluent"]}))
        self.assertEqual(calls, ["Spanish Proficiency"])
        self.assertEqual(workday.answers.HELD, ["I am fluent in this language"])


    def test_reparse_obeys_empty_section_labels(self):
        import tempfile

        page = self.browser.new_page()
        self.addCleanup(page.close)
        with tempfile.NamedTemporaryFile(suffix=".pdf") as resume:
            page.set_content(f'''<h2 id="Work-Experience-section">Work Experience</h2>
              <div role="group" aria-labelledby="Work-Experience-section"><p>Resume entries</p></div>
              <h2 id="Education-section">Education</h2><div role="group" aria-labelledby="Education-section"><p>Resume entries</p></div>
              <div data-automation-id="file-upload-item">{Path(resume.name).name}</div>''')
            profile = {"resume_path": resume.name}
            workday.reparse_resume(page, profile, workday.answers.settings({"never_answer": ["work experience"]}))
        self.assertNotIn("reparse", workday.RUN)
        self.assertEqual(workday.answers.HELD, ["Work Experience"])


if __name__ == "__main__":
    unittest.main()
