"""Browser tests for adding work and education entries on an empty My Experience page, re-uploading the
resume, the commute question, required-only pauses and the review summary. Page structure copies Hyperion's
(empty page and filled entry); data, dropdown options and click behaviour are made up.
Runs headless. Run: python test_add_entries.py"""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import workday
from test_experience import ExperienceBase, OPTIONS, PANEL_JS, drop, field, language, section, text

# Date boxes only listen to the keyboard, including boxes added later
KEYS_JS = """<script>
document.addEventListener('keydown', e => {
  const box = e.target; if (box.getAttribute('role') !== 'spinbutton' || e.key === 'Tab') return;
  e.preventDefault();
  const width = box.dataset.automationId === 'dateSectionYear-input' ? 4 : 2;
  if (e.key === 'Backspace') box.state = '';
  else if (/^[0-9]$/.test(e.key)) box.state = ((box.state || '') + e.key).slice(-width);
  box.value = box.state || '';
}, true);
</script>"""

# Add buttons, the school / field of study search boxes (results only after Enter), and the resume box
ADD_JS = """<script>
window.snapshots = []; window.uploads = []; window.deletes = 0; let next = 0;
const snapshot = () => [...document.querySelectorAll('[aria-labelledby="Work-Experience-section"] > [role=group]')]
  .map(p => [...p.querySelectorAll('input,textarea')].map(i => i.type === 'checkbox' ? i.checked : (i.state ?? i.value)).join('|'));
const addEntry = (kind, template) => {
  const sec = document.querySelector(`[aria-labelledby="${kind}-section"]`), button = [...sec.querySelectorAll('[data-automation-id=add-button]')].pop();
  button.insertAdjacentHTML('beforebegin', template.replaceAll('NUM', ++next)); button.innerText = 'Add Another';
};
document.addEventListener('click', e => {
  const b = e.target.closest('button'); if (!b) return;
  const sec = b.closest('[role=group][aria-labelledby$="-section"]');
  if (b.dataset.automationId === 'add-button' && sec && sec.getAttribute('aria-labelledby') !== 'Languages-section') {
    const kind = sec.getAttribute('aria-labelledby').replace('-section', '');
    if (kind === 'Work-Experience') window.snapshots.push(snapshot());
    addEntry(kind, kind === 'Education' ? window.NEW_STUDY : window.NEW_WORK);
  }
  if (b.dataset.automationId === 'delete-file') { window.deletes++; if (!window.KEEP_FILE) b.closest('[data-automation-id=file-upload-item]').remove(); }
});
document.addEventListener('change', e => {
  const box = e.target;
  if (box.type === 'file') {
    window.uploads.push(box.files[0].name);
    if (window.UPLOAD_FAILS) return;
    document.getElementById('files').innerHTML = window.FILE_ITEM;
    if (window.PARSED) setTimeout(() => window.PARSED.forEach(h => addEntry('Work-Experience', h)), 1500);
  }
  if (box.type === 'checkbox' && box.name === 'currentlyWorkHere')
    box.closest('[role=group]').querySelector('[data-automation-id=formField-endDate]').style.display = box.checked ? 'none' : '';
});
document.addEventListener('input', e => {  // a company box that throws away what's typed
  if (window.REVERT && e.target.id.endsWith(window.REVERT.id) && window.REVERT.times-- > 0) setTimeout(() => e.target.value = '', 100);
});
document.addEventListener('keydown', e => {
  const input = e.target; if (e.key !== 'Enter' || !input.dataset.search) return;
  window.enters = (window.enters || 0) + 1;
  document.querySelectorAll('.popup').forEach(p => p.remove());
  const ul = document.createElement('div'); ul.className = 'popup'; ul.setAttribute('role', 'listbox');
  window.SEARCH[input.dataset.search].forEach(name => {
    const o = document.createElement('div'); o.setAttribute('role', 'option'); o.innerHTML = `<div data-automation-id="promptOption">${name}</div>`;
    o.onclick = () => { input.closest('[data-automation-id=multiSelectContainer]').querySelector('.chosen').innerHTML =
      `<ul data-automation-id="selectedItemList"><li data-automation-id="menuItem"><div data-automation-id="selectedItem">${name}</div></li></ul>`; ul.remove(); };
    ul.appendChild(o);
  });
  document.body.appendChild(ul);
});
</script>"""

JOBS = [
    {"title": "Peer Instructor", "company": "State Global | School of Arts", "location": "Springfield, NJ",
     "from": "09/2026", "to": "11/2026", "current": False, "description": ""},
    {"title": "Mentor & Tutor", "company": "State TRIO | Upward Bound", "location": "Springfield, NJ",
     "from": "09/2024", "to": "05/2026", "current": False, "description": "Tutored students.\nRan a lab."},
    {"title": "Analyst Intern", "company": "Acme", "from": "06/2026", "current": True},
]


def box(n, aid, label, value="", required=True):
    star = "<abbr>*</abbr>" if required else ""
    inner = (f'<textarea id="x-{n}--{aid}">{value}</textarea>' if aid == "roleDescription"
             else f'<input type="text" id="x-{n}--{aid}" value="{value}">')
    return f'<div data-automation-id="formField-{aid}"><label>{label}{star}</label><div>{inner}</div></div>'


def date(aid, label):
    segments = "".join(f'<input role="spinbutton" aria-label="{k}" data-automation-id="dateSection{k}-input">'
                       for k in ("Month", "Year"))
    return field(aid, label, segments)


def work_panel(n="NUM", title="", company=""):
    return (f'<div role="group" aria-labelledby="Work-Experience-{n}-panel"><h5>Work Experience {n}</h5>'
            '<button type="button">Delete</button><div>'
            + box(n, "jobTitle", "Job Title", title) + box(n, "companyName", "Company", company)
            + box(n, "location", "Location", required=False)
            + '<div data-automation-id="formField-currentlyWorkHere"><label>I currently work here</label>'
              '<input type="checkbox" name="currentlyWorkHere"></div>'
            + date("startDate", "From") + date("endDate", "To")
            + box(n, "roleDescription", "Role Description", required=False) + "</div></div>")


def search_box(n, aid, label, kind, required=True):
    star = "<abbr>*</abbr>" if required else ""
    return (f'<div data-automation-id="formField-{aid}"><label>{label}{star}</label><div data-automation-id="multiSelectContainer">'
            f'<input id="x-{n}--{aid}" data-search="{kind}" placeholder="Search"><div class="chosen"></div></div></div>')


def study_panel(school="text", gpa=False, dates=False):
    inner = (box("NUM", "schoolName", "School or University") if school == "text"
             else search_box("NUM", "school", "School or University", "school"))
    inner += field("degree", "Degree", drop("x-NUM--degree", "degree", "Select One"))
    inner += search_box("NUM", "fieldOfStudy", "Field of Study", "study", required=False)
    if gpa:
        inner += box("NUM", "gradeAverage", "Overall Result (GPA)", required=False)
    if dates:
        inner += (field("firstYearAttended", "From", '<input role="spinbutton" aria-label="Year" data-automation-id="dateSectionYear-input">')
                  + field("lastYearAttended", "To (Actual or Expected)", '<input role="spinbutton" aria-label="Year" data-automation-id="dateSectionYear-input">'))
    return ('<div role="group" aria-labelledby="Education-NUM-panel"><h5>Education NUM</h5>'
            f'<button type="button">Delete</button><div>{inner}</div></div>')


class AddBase(ExperienceBase):
    def setUp(self):
        super().setUp()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.resume = Path(folder.name) / "Alex_Resume.pdf"
        self.resume.write_bytes(b"%PDF-1.4 test")
        self.profile = {"school": "Example University", "degree_full": "Bachelor of Science", "major": "Finance",
                        "gpa": "3.5", "school_start": 2024, "grad_year": 2028, "grad_month": "May",
                        "remove_unlisted_experience": True, "experience": JOBS, "resume_path": str(self.resume),
                        "languages": [{"language": "English", "level": "highest"}, {"language": "Spanish", "level": "highest"}]}
        dumps = patch.object(workday, "dump_page")
        self.dump = dumps.start()
        self.addCleanup(dumps.stop)

    def load(self, works="", study=None, attached=True, languages=None, extra="", **flags):
        item = (f'<div data-automation-id="file-upload-item"><div data-automation-id="file-upload-item-name">{self.resume.name}</div>'
                f'<button type="button" data-automation-id="delete-file" aria-label="Delete {self.resume.name}">x</button></div>')
        html = ('<h2>My Experience</h2>' + section("Work-Experience", works, add=False)[:-6]
                + '<button type="button" data-automation-id="add-button">Add</button></div>'
                + section("Education", "", add=False)[:-6] + '<button type="button" data-automation-id="add-button">Add</button></div>'
                + section("Languages", languages if languages is not None else language(57, "English") + language(58, "Spanish"))
                + f'<h4>Resume/CV</h4><input type="file" data-automation-id="file-upload-input-ref"><div id="files">{item if attached else ""}</div>'
                + extra)
        setup = {"NEW_WORK": work_panel(), "NEW_STUDY": study or study_panel(), "FILE_ITEM": item,
                 "OPTIONS": OPTIONS, "NEW_LANGUAGE": language("NUM"),
                 "SEARCH": {"study": ["Accounting", "Finance", "Finance and Banking"],
                            "school": ["Rutgers University - Camden", "Rutgers Business School",
                                       "Rutgers, The State University of New Jersey"]}, **flags}
        script = "".join(f"<script>window.{k} = {json.dumps(v)};</script>" for k, v in setup.items())
        self.page.set_content(html + script + KEYS_JS + ADD_JS + PANEL_JS)

    def run_fill(self):
        workday.fill_experience(self.page, self.profile, self.tried)

    def jobs_on_page(self):
        return self.page.evaluate("""[...document.querySelectorAll('[aria-labelledby="Work-Experience-section"] > [role=group]')]
          .map(p => { const v = a => { const f = p.querySelector(`[data-automation-id="formField-${a}"]`);
                        if (!f || !f.getClientRects().length) return null;
                        const c = f.querySelector('input[type=checkbox]'); if (c) return c.checked;
                        const s = [...f.querySelectorAll('[role=spinbutton]')]; if (s.length) return s.map(i => Number(i.state)).join('/');
                        return f.querySelector('input,textarea').value; };
                      return ['jobTitle','companyName','location','currentlyWorkHere','startDate','endDate','roleDescription'].map(v); })""")

    def pill(self, aid):
        return self.page.locator(f'[data-automation-id="formField-{aid}"] [data-automation-id="selectedItem"]').all_inner_texts()


EXPECTED = [
    ["Peer Instructor", "State Global | School of Arts", "Springfield, NJ", False, "9/2026", "11/2026", ""],
    ["Mentor & Tutor", "State TRIO | Upward Bound", "Springfield, NJ", False, "9/2024", "5/2026", "Tutored students.\nRan a lab."],
    ["Analyst Intern", "Acme", "", True, "6/2026", None, ""],
]


class AddEntryTests(AddBase):
    def test_empty_page_is_filled_from_the_profile(self):
        self.load()
        self.run_fill()
        self.assertEqual(self.jobs_on_page(), EXPECTED)
        self.assertEqual(self.page.input_value("[id$='--schoolName']"), "Example University")
        self.assertEqual(self.page.inner_text("[id$='--degree']"), "Bachelor of Science")
        self.assertEqual(self.pill("fieldOfStudy"), ["Finance"])
        self.assertEqual(self.page.locator("[data-automation-id=formField-gradeAverage]").count(), 0)
        self.pause.assert_not_called()

    def test_each_entry_is_complete_before_the_next_add(self):
        self.load()
        self.run_fill()
        snapshots = self.page.evaluate("window.snapshots")
        self.assertEqual([len(s) for s in snapshots], [0, 1, 2])
        self.assertIn("State Global", snapshots[1][0])
        self.assertIn("9|2024|5|2026", snapshots[2][1].replace("09", "9").replace("05", "5"))

    def test_running_again_adds_nothing(self):
        self.load()
        self.run_fill()
        self.tried.clear()
        self.run_fill()
        self.assertEqual(len(self.jobs_on_page()), 3)
        self.assertEqual(self.page.locator('[aria-labelledby="Education-section"] > [role=group]').count(), 1)

    def test_only_missing_jobs_are_added(self):
        self.load(works=work_panel(90, "Mentor &amp; Tutor", "State TRIO"))
        self.run_fill()
        self.assertEqual([row[0] for row in self.jobs_on_page()], ["Mentor & Tutor", "Peer Instructor", "Analyst Intern"])

    def test_required_value_that_does_not_stick_pauses_and_stops_adding(self):
        self.load(REVERT={"id": "--companyName", "times": 99})
        self.run_fill()
        self.assertEqual(len(self.jobs_on_page()), 1)
        self.assertIn("Company", self.pause.call_args_list[0].args[1])
        self.assertTrue(any("didn't add 'Analyst Intern'" in u for u in workday.UNSURE))

    def test_after_a_hand_fix_the_rest_are_added(self):
        self.load(REVERT={"id": "--companyName", "times": 1})
        self.pause.side_effect = lambda page, msg: page.locator("[id$='--companyName']").first.fill(JOBS[0]["company"])
        self.run_fill()
        self.assertEqual(self.jobs_on_page(), EXPECTED)
        self.pause.assert_called_once()

    def test_optional_value_that_does_not_stick_is_listed_without_pausing(self):
        self.load(REVERT={"id": "--location", "times": 99})
        self.run_fill()
        self.pause.assert_not_called()
        self.assertEqual(len(self.jobs_on_page()), 3)
        self.assertTrue(any("Location didn't stick" in u for u in workday.UNSURE))

    def test_rutgers_search_picks_the_main_university_and_says_so(self):
        self.profile["school"] = "Rutgers University"
        self.load(study=study_panel(school="search", gpa=True, dates=True))
        self.run_fill()
        self.assertEqual(self.pill("school"), ["Rutgers, The State University of New Jersey"])
        self.assertEqual(self.page.input_value("[id$='--gradeAverage']"), "3.5")
        self.assertEqual(self.page.evaluate("[...document.querySelectorAll('[data-automation-id*=YearAttended] input')].map(i=>i.state)"),
                         ["2024", "2028"])
        self.assertTrue(any("School or University set to" in u for u in workday.UNSURE))
        self.pause.assert_not_called()

    def test_only_other_campuses_is_not_guessed_and_pauses_because_required(self):
        self.profile["school"] = "Rutgers University"
        self.load(study=study_panel(school="search"),
                  SEARCH={"school": ["Rutgers University - Camden", "Rutgers University - Newark"], "study": ["Finance"]})
        self.run_fill()
        self.assertEqual(self.pill("school"), [])
        self.assertIn("School or University", self.pause.call_args.args[1])

    def test_missing_field_of_study_is_optional(self):
        self.load(SEARCH={"study": ["Accounting"], "school": []})
        self.run_fill()
        self.pause.assert_not_called()
        self.assertTrue(any("Field of Study" in u for u in workday.UNSURE))

    def test_school_choice(self):
        pick = lambda *o: workday.best_school(list(o), "Rutgers University")
        self.assertEqual(pick("Rutgers University - Camden", "Rutgers University"), "Rutgers University")
        self.assertEqual(pick("Rutgers University - Newark", "Rutgers University - New Brunswick"),
                         "Rutgers University - New Brunswick")
        self.assertIsNone(pick("Rutgers University - Camden", "Rutgers University - Newark"))
        self.assertIsNone(pick("Princeton University"))


class ResumeTests(AddBase):
    def test_attached_resume_is_uploaded_again_and_parsed(self):
        parsed = [work_panel(f"p{k}", j["title"].replace("&", "&amp;"), j["company"]) for k, j in enumerate(JOBS)]
        self.load(PARSED=parsed)
        self.run_fill()
        self.assertEqual(self.page.evaluate("[window.deletes, window.uploads]"), [1, [self.resume.name]])
        self.assertEqual(len(self.jobs_on_page()), 3)           # parsed entries, none added twice
        self.assertEqual(self.page.evaluate("window.snapshots.length"), 0)

    def test_without_parsing_it_falls_back_to_adding_and_uploads_only_once(self):
        self.load()
        self.run_fill()
        self.tried.clear()
        self.run_fill()
        self.assertEqual(self.page.evaluate("window.deletes"), 1)
        self.assertEqual(self.jobs_on_page(), EXPECTED)

    def test_resume_left_alone_when_there_are_entries(self):
        self.load(works=work_panel(90, "Peer Instructor", "State Global"))
        self.run_fill()
        self.assertEqual(self.page.evaluate("window.deletes"), 0)

    def test_never_deleted_without_the_local_file(self):
        self.load()
        self.resume.unlink()
        self.run_fill()
        self.assertEqual(self.page.evaluate("window.deletes"), 0)

    def test_failed_removal_does_not_upload_a_second_copy(self):
        self.load(KEEP_FILE=True)
        self.run_fill()
        self.assertEqual(self.page.evaluate("window.uploads"), [])

    def test_failed_upload_pauses_because_a_resume_is_required(self):
        self.load(UPLOAD_FAILS=True)
        locator_type = type(self.page.locator("x"))
        with patch.object(locator_type, "wait_for", side_effect=TimeoutError("no upload")):
            workday.reparse_resume(self.page, self.profile)
        self.assertIn("resume", self.pause.call_args.args[1].lower())


class CommuteTests(AddBase):
    def tearDown(self):
        workday.JOB.update(location=None, home_near=False)

    def test_which_places_are_near_linden(self):
        near = ["New York - WeWork", "New York, NY", "US - NY - New York", "Jersey City, New Jersey", "Newark, NJ",
                "White Plains, NY", "locations\nNew York\nJersey City, NJ"]
        far = ["Chicago, IL", "US - TX - Dallas", "Buffalo, New York", "Albany, NY", "Camden, NJ", "Pittsford, New York",
               "Boston", "London", "Newark, DE", "Stamford, CT", "Charlotte, North Carolina"]
        unknown = ["", "Remote", "Somewhere, NJ", "New Jersey", "Anytown, New York", "locations\nNew York, NY\nChicago, IL"]
        for places, kind in ((near, "near"), (far, "far"), (unknown, None)):
            for place in places:
                with self.subTest(place=place):
                    self.assertEqual(workday.commute_kind(place), kind)

    def test_option_choice(self):
        q = "Do you live within a commutable distance, or will you be relocating?"
        options = ["Select One", "No, I will not relocate", "I live within commutable distance", "I will be relocating"]
        self.assertEqual(workday.commute_choice(q, options, "near", True), 2)
        self.assertEqual(workday.commute_choice(q, options, "far", True), 3)
        self.assertIsNone(workday.commute_choice(q, options, "far", False))
        self.assertIsNone(workday.commute_choice(q, options, None, True))
        self.assertIsNone(workday.commute_choice(q, ["Yes", "No"], "near", True))  # Yes to which half?
        self.assertEqual(workday.commute_choice("Do you live within a commutable distance?", ["Yes", "No"], "far", True), 1)
        both = ["Yes, I am within a commutable distance", "No, I am not within commutable distance but will be relocating"]
        self.assertEqual((workday.commute_choice(q, both, "near", True), workday.commute_choice(q, both, "far", True)), (0, 1))

    def question(self, star="*"):
        return (f'<fieldset><legend>Do you live within a commutable distance or will you be relocating?{star}</legend>'
                '<input type=radio name=c id=a><label for=a>I am within commutable distance</label>'
                '<input type=radio name=c id=b><label for=b>I will be relocating</label></fieldset>')

    def answer(self, location, html, home_near=True):
        workday.JOB.update(location=location, home_near=home_near)
        self.page.set_content(html)
        # your own profile rule stays; the job's location decides
        workday.fill_radios(self.page, [{"match": "commutable distance", "answer": "commutable distance"}], "Yes")
        return [self.page.is_checked("#a"), self.page.is_checked("#b")]

    def test_job_location_decides_not_the_fixed_rule(self):
        self.assertEqual(self.answer("New York - WeWork", self.question()), [True, False])
        self.assertEqual(self.answer("Chicago, IL", self.question()), [False, True])
        self.pause.assert_not_called()

    def test_unknown_location_pauses_only_if_required(self):
        self.assertEqual(self.answer("Remote", self.question("")), [False, False])
        self.pause.assert_not_called()
        self.assertTrue(any("commute" in u for u in workday.UNSURE))
        self.assertEqual(self.answer("Remote", self.question("*")), [False, False])
        self.pause.assert_called_once()

    def test_someone_living_elsewhere_is_not_answered_by_this_rule(self):
        self.assertEqual(self.answer("New York, NY", self.question(), home_near=False), [False, False])

    def test_dropdown_form(self):
        workday.JOB.update(location="Dallas, TX", home_near=True)
        self.page.set_content('<div data-automation-id="formField-q"><label>Do you live within a commutable distance / will you be relocating?*</label>'
                              + drop("q", "q", "Select One") + "</div>" + "<script>window.OPTIONS=" + json.dumps(
                                  {"level": ["Select One", "Within commutable distance", "I will be relocating"]}) + ";</script>" + PANEL_JS)
        workday.fill_dropdowns(self.page, [], set(), "Yes")
        self.assertEqual(self.page.inner_text("#q"), "I will be relocating")

    def test_job_location_comes_from_the_posting_or_its_address(self):
        self.page.set_content('<div data-automation-id="locations">locations\nNew York - WeWork</div>')
        self.assertIn("New York - WeWork", workday.job_location(self.page, "x"))
        self.page.set_content("<p>nothing</p>")
        self.assertEqual(workday.commute_kind(workday.job_location(
            self.page, "https://x.wd3.myworkdayjobs.com/en-US/Site/job/New-York---WeWork/Intern_R1")), "near")
        self.assertEqual(workday.job_location(self.page, "https://x.com/en-US/Site/job/Intern_R1"), "")


class PauseAndSummaryTests(AddBase):
    def test_only_required_boxes_pause(self):
        def dropdown(star):
            return (f'<div data-automation-id="formField-q"><label>Favorite level?{star}</label>' + drop("q", "q", "Select One")
                    + "</div><script>window.OPTIONS={level:['Select One','Alpha']};</script>" + PANEL_JS)
        rules = [{"match": "favorite", "answer": "Zulu"}]
        self.page.set_content(dropdown(""))
        workday.fill_dropdowns(self.page, rules, set())
        self.pause.assert_not_called()
        self.assertIn("Favorite level", workday.review_summary())
        self.page.set_content(dropdown("*"))
        workday.fill_dropdowns(self.page, rules, set())
        self.pause.assert_called_once()

    def test_blank_boxes_are_found(self):
        self.page.set_content(field("a", "Gender", "x").replace("<abbr>*</abbr>", "") .replace(">x<", ">" + drop("g", "g", "Select One") + "<")
                              + field("b", "Phone", text("")) + field("c", "City", text("here")))
        self.assertEqual(sorted(workday.blank_boxes(self.page)), ["Gender", "Phone (required)"])

    def test_language_that_vanished_is_added_again_before_next(self):
        self.load(languages=language(58, "Spanish"))
        workday.keep_languages(self.page, self.profile, {("language", "English")})
        self.assertEqual(sorted(self.page.locator("button[name=language]").all_inner_texts()), ["English", "Spanish"])

    def test_review_page_missing_a_language_is_reported(self):
        workday.RUN.add("languages-page")
        # "English" in the site's own language menu must not count
        self.page.set_content('<button>English</button><div role=group><h4>Languages</h4><p>Spanish</p></div>')
        workday.check_review(self.page, self.profile)
        self.assertEqual(workday.UNSURE, ["the review page doesn't show the language English"])

    def test_whole_step_ends_at_review_with_a_summary_and_never_submits(self):
        self.load(extra="""<div data-automation-id="formField-pron"><label>Pronouns</label><button type="button" aria-haspopup="listbox" id="pron">Select One</button></div>
          <button data-automation-id="pageFooterNextButton" onclick="document.body.innerHTML =
          '<h2>Review</h2><div role=group><h4>Languages</h4>Spanish</div><button data-automation-id=pageFooterNextButton onclick=window.submitted=1>Submit</button>'">Save and Continue</button>""")
        with patch.object(workday, "start_application"), patch.object(workday, "authenticate"):
            self.assertEqual(workday.run_steps(self.page, "u", self.profile, False), "reviewed")
        self.assertEqual(self.page.evaluate("window.submitted || 0"), 0)
        self.pause.assert_called_once()
        message = self.pause.call_args.args[1]
        self.assertIn("Review page", message)
        self.assertIn("left blank: Pronouns", message)
        self.assertIn("doesn't show the language English", message)


del ExperienceBase  # so unittest doesn't also collect anything from the other file

if __name__ == "__main__":
    unittest.main()
