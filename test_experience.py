"""Browser tests for correcting legal names, work dates and education dates.
The My Experience mock is based on how Workday usually builds it, NOT on a captured page.
The name fields copy Hyperion's real markup. Runs headless. Run: python test_experience.py"""
import json
import unittest
from unittest.mock import patch

from playwright.sync_api import sync_playwright

import workday

PROFILE = {
    "first_name": "Alex", "last_name": "Garcia Moreno", "school": "Example University", "school_start": 2024,
    "grad_year": 2028, "grad_month": "May", "resume_path": "r.pdf",
    "experience": [
        {"title": "Peer Instructor", "company": "State Global | School of Arts & Sciences",
         "from": "09/2026", "to": "11/2026", "current": False},
        {"title": "Mentor & Tutor", "company": "State TRIO | Upward Bound Math & Science",
         "from": "09/2024", "to": "05/2026", "current": False},
        {"title": "Resident Assistant & Teaching Assistant", "company": "Tech TRIO | Upward Bound & Talent Search",
         "from": "06/2025", "to": "08/2025", "current": False},
    ],
}

# Date boxes keep their own state and only listen to the keyboard, so just setting .value doesn't count
SCRIPT = """<script>
window.keys = 0; window.submitted = 0;
document.querySelectorAll('input[role=spinbutton]').forEach(box => {
  const width = box.dataset.automationId === 'dateSectionYear-input' ? 4 : 2;
  box.state = box.getAttribute('value') || '';
  box.onkeydown = e => {
    if (e.key === 'Tab') return;
    e.preventDefault();
    if (box.dataset.stuck) return;
    if (e.key === 'Backspace') box.state = '';
    else if (/^[0-9]$/.test(e.key)) { window.keys++; box.state = (box.state + e.key).slice(-width); }
    box.value = box.state;
  };
  box.oninput = () => box.value = box.state;
});
document.querySelectorAll('[data-automation-id="formField-currentlyWorkHere"] input').forEach(cb => {
  const to = () => cb.closest('.entry').querySelector('[data-automation-id="formField-endDate"]');
  const sync = () => to().style.display = cb.checked ? 'none' : '';
  cb.onchange = sync; sync();
});
</script>"""


def field(aid, label, inner):
    return f'<div data-automation-id="formField-{aid}"><label>{label}<abbr>*</abbr></label><div>{inner}</div></div>'


def text(value):
    return f'<input type="text" value="{value}">'


def segment(kind, value, stuck=False):
    return (f'<input role="spinbutton" aria-label="{kind}" data-automation-id="dateSection{kind}-input" '
            f'value="{value}"{" data-stuck=1" if stuck else ""}>')


def month_year(value, stuck=False):
    month, year = value.split("/") if value else ("", "")
    return segment("Month", month, stuck) + segment("Year", year, stuck)


def job(n, title, company, start, end, current=False, stuck=False):
    return (f'<div role="group" class="entry" id="job{n}"><h4>Work Experience {n}</h4>'
            + field("jobTitle", "Job Title", text(title)) + field("companyName", "Company", text(company))
            + field("currentlyWorkHere", "I currently work here",
                    f'<input type="checkbox"{" checked" if current else ""}>')
            + field("startDate", "From", month_year(start, stuck))
            + field("endDate", "To", month_year(end)) + "</div>")


def school(n, name, start, end):
    return (f'<div role="group" class="entry" id="edu{n}"><h4>Education {n}</h4>'
            + field("schoolName", "School or University", text(name))
            + field("firstYearAttended", "From", segment("Year", start))
            + field("lastYearAttended", "To (Actual or Expected)", segment("Year", end)) + "</div>")


def experience_page(jobs, schools=""):
    return (f'<h2>My Experience</h2><div><h3>Work Experience</h3>{jobs}</div>'
            f'<div><h3>Education</h3>{schools}</div>' + SCRIPT)


class ExperienceBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def setUp(self):
        workday.WARNINGS.clear()
        workday.NOTES.clear()
        workday.UNSURE.clear()
        workday.RUN.clear()
        self.page = self.browser.new_page()
        self.addCleanup(self.page.close)
        patcher = patch.object(workday, "pause")
        self.pause = patcher.start()
        self.addCleanup(patcher.stop)
        self.tried = set()

    def fix(self, html, profile=PROFILE):
        self.page.set_content(html)
        workday.fill_experience(self.page, profile, self.tried)


class ExperienceTests(ExperienceBase):
    def dates(self, entry):
        """What Workday would actually save: the boxes' own state, not what they display."""
        return self.page.evaluate("""id => [...document.querySelectorAll('#' + id + ' [data-automation-id^="formField"]')]
          .filter(f => /Date|YearAttended/.test(f.dataset.automationId) && f.getClientRects().length)
          .map(f => [...f.querySelectorAll('input')].map(i => i.state ?? i.value).map(Number).join('/'))""", entry)

    def checked(self, entry):
        return self.page.is_checked(f"#{entry} input[type=checkbox]")

    # ---- names ----

    def name_page(self, first, middle, last, heading="My Information"):
        def legal(part, label, value):
            return (f'<div data-automation-id="formField-legalName--{part}"><label for="name--legalName--{part}">{label}'
                    f'</label><input type="text" id="name--legalName--{part}" name="legalName--{part}" value="{value}"></div>')
        self.page.set_content(f'<h2>{heading}</h2>' + legal("firstName", "First Name", first)
                              + legal("middleName", "Middle Name", middle) + legal("lastName", "Last Name", last))
        workday.fill_names(self.page, PROFILE, set())
        return [self.page.input_value(f"[name='legalName--{p}']") for p in ("firstName", "middleName", "lastName")]

    def test_wrong_prefilled_names_are_replaced(self):
        self.assertEqual(self.name_page("ALEX G", "", "Moreno"), ["Alex", "", "Garcia Moreno"])
        self.pause.assert_not_called()

    def test_part_of_last_name_in_middle_name_is_cleared(self):
        self.assertEqual(self.name_page("Alex", "Garcia", "Moreno"), ["Alex", "", "Garcia Moreno"])

    def test_unrelated_middle_name_is_kept_with_warning(self):
        self.assertEqual(self.name_page("Alex", "Quinn", "Moreno")[1], "Quinn")
        self.assertIn("Quinn", workday.WARNINGS[0])

    def test_other_peoples_name_boxes_are_not_overwritten(self):
        self.page.set_content('<h2>Application Questions</h2><label for=r>First Name</label><input id=r value="Sam">'
                              '<label for=s>Last Name</label><input id=s value="Lee">')
        workday.fill_names(self.page, PROFILE, set())
        self.assertEqual([self.page.input_value("#r"), self.page.input_value("#s")], ["Sam", "Lee"])

    # ---- work ----

    OK_SCHOOL = school(1, "Example University", "2024", "2028")

    def test_wrong_work_dates_and_current_box_are_corrected(self):
        self.fix(experience_page(
            job(1, "Peer Instructor", "State Global", "01/2026", "", current=True)
            + job(2, "Mentor &amp; Tutor", "State TRIO | Upward Bound Math &amp; Science", "09/2024", "09/2024")
            + job(3, "Resident Assistant and Teaching Assistant", "Tech TRIO", "06/2024", "08/2024"), self.OK_SCHOOL))
        self.assertFalse(self.checked("job1"))
        self.assertEqual(self.dates("job1"), ["9/2026", "11/2026"])
        self.assertEqual(self.dates("job2"), ["9/2024", "5/2026"])
        self.assertEqual(self.dates("job3"), ["6/2025", "8/2025"])
        self.pause.assert_not_called()
        self.assertEqual(workday.WARNINGS, [])

    def test_current_job_is_ticked_and_gets_no_end_date(self):
        profile = {"experience": [{"title": "Analyst Intern", "company": "Acme", "from": "02/2026", "current": True}]}
        self.fix(experience_page(job(1, "Analyst Intern", "Acme", "02/2025", "03/2025")), profile)
        self.assertTrue(self.checked("job1"))
        self.assertEqual(self.dates("job1"), ["2/2026"])
        self.pause.assert_not_called()

    def test_correct_dates_are_not_retyped(self):
        self.fix(experience_page(job(1, "Peer Instructor", "School of Arts &amp; Sciences", "09/2026", "11/2026")))
        self.assertEqual(self.page.evaluate("window.keys"), 0)

    def test_unlisted_entry_is_kept_untouched_with_warning(self):
        self.fix(experience_page(job(1, "Barista", "Coffee Co", "01/2020", "02/2020")
                                 + job(2, "Peer Instructor", "State Global", "01/2026", "02/2026"), self.OK_SCHOOL))
        self.assertEqual(self.page.locator("#job1").count(), 1)
        self.assertEqual(self.dates("job1"), ["1/2020", "2/2020"])
        self.assertEqual(self.dates("job2"), ["9/2026", "11/2026"])
        self.assertTrue(any("Barista" in w for w in workday.WARNINGS))
        self.assertTrue(any("Mentor & Tutor" in u and "isn't on the page" in u for u in workday.UNSURE))
        self.pause.assert_not_called()

    def test_title_or_company_alone_is_not_a_match(self):
        self.fix(experience_page(job(1, "Peer Instructor", "Another College", "01/2020", "02/2020")
                                 + job(2, "Cashier", "State Global", "01/2021", "02/2021")))
        self.assertEqual(self.page.evaluate("window.keys"), 0)

    def test_duplicate_entries_are_left_alone(self):
        self.fix(experience_page(job(1, "Peer Instructor", "State Global", "01/2020", "02/2020") * 1
                                 + job(2, "Peer Instructor", "State Global", "03/2020", "04/2020")))
        self.assertEqual(self.page.evaluate("window.keys"), 0)
        self.assertTrue(any("more than once" in w for w in workday.WARNINGS))

    def test_plain_date_boxes_without_entry_groups(self):
        def flat(title, company):
            return (f'<div id="job">' + field("jobTitle", "Job Title", text(title))
                    + field("companyName", "Company", text(company))
                    + field("startDate", "From", '<input type=text placeholder="MM/YYYY" value="01/2020">')
                    + field("endDate", "To", '<input type=text placeholder="MM/YYYY">') + "</div>")
        self.fix(experience_page(flat("Peer Instructor", "State Global")))
        self.assertEqual([i.input_value() for i in self.page.locator("[placeholder='MM/YYYY']").all()],
                         ["09/2026", "11/2026"])

    def test_date_that_will_not_stick_pauses_once(self):
        html = experience_page(job(1, "Peer Instructor", "State Global", "01/2020", "11/2026", stuck=True))
        self.fix(html)
        self.pause.assert_called_once()
        self.assertIn("From date", self.pause.call_args.args[1])
        self.assertIn("formField-startDate", workday.NOTES[0]["entry_markup"])
        workday.fill_experience(self.page, PROFILE, self.tried)  # next loop: don't type over a fix made by hand
        self.pause.assert_called_once()

    def test_unreadable_my_experience_is_listed_and_dumped_not_paused(self):
        with patch.object(workday, "dump_page") as dump:
            self.fix('<h2>My Experience</h2><h3>Work Experience</h3><div class=mystery>?</div><h3>Education</h3><div>?</div>')
        self.pause.assert_not_called()
        self.assertTrue(any("work entries" in u for u in workday.UNSURE))
        self.assertTrue(any("education entries" in u for u in workday.UNSURE))
        dump.assert_called()  # the markup is still saved for "check debug"

    def test_other_pages_are_ignored(self):
        self.fix('<ol><li>My Information</li><li>My Experience</li></ol><h2>My Information</h2><input value=x>')
        self.pause.assert_not_called()
        self.assertEqual(workday.WARNINGS, [])

    # ---- education ----

    def test_education_years_are_corrected_and_other_school_left(self):
        self.fix(experience_page("", school(1, "Example University - Main Campus", "2024", "2024")
                                 + school(2, "Example High School", "2020", "2024")))
        self.assertEqual(self.dates("edu1"), ["2024", "2028"])
        self.assertEqual(self.dates("edu2"), ["2020", "2024"])
        self.assertTrue(any("High School" in w for w in workday.WARNINGS))

    def test_single_education_entry_with_empty_school_is_filled(self):
        self.fix(experience_page("", school(1, "", "", "")))
        self.assertEqual(self.dates("edu1"), ["2024", "2028"])

    def test_education_with_months_uses_grad_month_and_keeps_start_month(self):
        html = ('<div role=group id=edu1>' + field("schoolName", "School or University", text("Example University"))
                + field("firstYearAttended", "From", month_year("08/2024"))
                + field("lastYearAttended", "To (Actual or Expected)", month_year("08/2024")) + "</div>")
        self.fix(experience_page("", html))
        self.assertEqual(self.dates("edu1"), ["8/2024", "5/2028"])

    # ---- the whole step ----

    def test_whole_step_fixes_then_stops_at_review_with_warnings(self):
        self.page.set_content(experience_page(
            job(1, "Peer Instructor", "State Global", "01/2020", "02/2020") + job(2, "Barista", "Coffee Co", "01/2020", "02/2020"),
            school(1, "Example University", "2024", "2024"))
            + """<button data-automation-id="pageFooterNextButton" onclick="
                 window.saved = [...document.querySelectorAll('[role=spinbutton]')].map(i => i.state).join();
                 document.body.innerHTML = '<h2>Review</h2><button data-automation-id=pageFooterNextButton onclick=window.submitted=1>Submit</button>'">Save and Continue</button>""")
        with patch.object(workday, "start_application"), patch.object(workday, "authenticate"):
            self.assertEqual(workday.run_steps(self.page, "u", PROFILE, False), "reviewed")
        self.assertEqual(self.page.evaluate("window.saved"), "09,2026,11,2026,01,2020,02,2020,2024,2028")
        self.assertEqual(self.page.evaluate("window.submitted || 0"), 0)
        self.pause.assert_called_once()
        self.assertIn("Review page", self.pause.call_args.args[1])
        self.assertIn("Barista", self.pause.call_args.args[1])


# ---- My Experience as Hyperion really builds it: numbered panels with Delete buttons, education with no
# dates, languages. Structure copied from a captured page; names, data and dropdown options are made up.

PANEL_JS = """<script>
window.deleted = []; window.picks = {}; let uid = 100;
const renumber = () => document.querySelectorAll('[aria-labelledby="Work-Experience-section"] > [role=group]')
  .forEach((p, i) => { p.setAttribute('aria-labelledby', `Work-Experience-${i+1}-panel`); const h = p.querySelector('h5');
                       h.id = `Work-Experience-${i+1}-panel`; h.innerText = `Work Experience ${i+1}`; });
document.addEventListener('click', e => {
  const b = e.target.closest('button'); if (!b) return;
  if (b.innerText.trim() === 'Delete') {
    const panel = b.closest('[role=group]'), drop = () => {
      window.deleted.push(panel.querySelector('input').value + ' @ ' + panel.querySelectorAll('input')[1].value);
      panel.remove(); renumber(); };
    if (window.BROKEN_DELETE) return;
    if (!window.CONFIRM) return drop();
    const d = document.createElement('div'); d.setAttribute('role', 'dialog');
    d.innerHTML = '<p>Delete?</p><button type=button>Cancel</button><button type=button>OK</button>';
    d.lastChild.onclick = ev => { ev.stopPropagation(); d.remove(); drop(); };
    document.body.appendChild(d);
  } else if (b.getAttribute('aria-haspopup') === 'listbox') {
    document.querySelectorAll('.popup').forEach(p => p.remove());
    const kind = b.name === 'degree' ? 'degree' : b.name === 'language' ? 'language' : 'level';
    const ul = document.createElement('ul'); ul.className = 'popup'; ul.setAttribute('role', 'listbox');
    ul.style = 'height:200px;overflow:auto';
    window.OPTIONS[kind].forEach(text => { const li = document.createElement('li'); li.setAttribute('role', 'option');
      li.style.height = '24px'; li.innerHTML = `<div>${text}</div>`;
      li.onclick = () => { b.innerText = text; window.picks[b.id] = text; ul.remove(); }; ul.appendChild(li); });
    document.body.appendChild(ul);  // like Workday: drawn outside the field, with no link to the button
  } else if (b.dataset.automationId === 'add-button' && b.closest('[aria-labelledby="Languages-section"]')) {
    const n = ++uid; b.insertAdjacentHTML('beforebegin', window.NEW_LANGUAGE.replaceAll('NUM', n));
  }
});
document.addEventListener('keydown', e => { if (e.key === 'Escape') document.querySelectorAll('.popup').forEach(p => p.remove()); });
</script>"""

LEVELS = ["Comprehension", "Overall", "Reading", "Speaking", "Writing"]
OPTIONS = {
    "degree": ["Select One", "Associate of Science", "BA", "BSc(Mini)", "BSc(Hons)", "Bachelor of Science",
               "Bachelor of Science Minor", "Master of Science"],
    "language": ["Select One"] + [f"Language {n}" for n in range(30)] + ["English", "Spanish"],
    "level": ["Select One", "Not Applicable", "1 - Beginner", "2 - Intermediate", "3 - Advanced", "4 - Fluent"],
}


def drop(button_id, name, value):
    return f'<button type="button" aria-haspopup="listbox" name="{name}" id="{button_id}">{value}</button>'


def panel(kind, n, inner):
    return (f'<div role="group" aria-labelledby="{kind}-{n}-panel"><h5 id="{kind}-{n}-panel">{kind} {n}</h5>'
            f'<button type="button">Delete</button><div>{inner}</div></div>')


def work(n, title, company):
    def box(aid, label, value):
        return field(aid, label, f'<input type="text" id="workExperience-{n}--{aid}" value="{value}">')
    return panel("Work-Experience", n, box("jobTitle", "Job Title", title) + box("companyName", "Company", company)
                 + field("currentlyWorkHere", "I currently work here", '<input type="checkbox">')
                 + field("startDate", "From", month_year("01/2020")) + field("endDate", "To", month_year("02/2020")))


def study(n, name, degree):
    pill = ('<ul role="listbox" data-automation-id="selectedItemList"><li data-automation-id="menuItem">'
            '<div role="option" data-automation-id="selectedItem">Finance</div></li></ul>')
    return panel("Education", n,
                 field("schoolName", "School or University", f'<input type="text" id="education-{n}--schoolName" value="{name}">')
                 + field("degree", "Degree", drop(f"education-{n}--degree", "degree", degree))
                 + field("fieldOfStudy", "Field of Study", pill))


def language(n, name="Select One"):
    fields = field("language", "Language", drop(f"language-{n}--language", "language", name))
    fields += (f'<div data-automation-id="formField-native"><label for="language-{n}--native">I am fluent in this language.'
               f'</label><input type="checkbox" id="language-{n}--native" name="native"></div>')
    for k, label in enumerate(LEVELS):
        fields += field(f"x{k}", label, drop(f"language-{n}--x{k}", f"x{k}", "Select One"))
    return panel("Languages", n, fields)


def section(name, inner, add=True):
    return (f'<div role="group" aria-labelledby="{name}-section"><h4 id="{name}-section">{name.replace("-", " ")}</h4>'
            f'{inner}{"<button type=button data-automation-id=add-button>Add Another</button>" if add else ""}</div>')


EXTRAS = {"school": "Example University", "school_start": 2024, "grad_year": 2028, "grad_month": "May",
          "degree_full": "Bachelor of Science", "remove_unlisted_experience": True,
          "languages": [{"language": "English", "level": "highest"}, {"language": "Spanish", "level": "highest"}],
          "experience": [
              {"title": "Peer Instructor", "company": "State Global | School of Arts", "from": "09/2026", "to": "11/2026"},
              {"title": "Mentor & Tutor", "company": "State TRIO | Upward Bound", "from": "09/2024", "to": "05/2026"}]}

JUNK = [("", "Trading Simulator Remote"), ("Consulting Team Member", "Business School x Learning Lab"), ("Founder", "NJ")]
REAL = [("Peer Instructor", "State Global | School of Arts"), ("Mentor & Tutor", "State TRIO | Upward Bound")]


class HyperionExperienceTests(ExperienceBase):
    def load(self, jobs=JUNK + REAL, schools=None, languages=None, options=None, profile=EXTRAS, **flags):
        works = "".join(work(20 + n, *j) for n, j in enumerate(jobs))
        html = ('<h2>My Experience</h2>' + section("Work-Experience", works)
                + section("Education", schools if schools is not None else study(84, "Example Business School", "BSc(Mini)"))
                + ("" if languages == "none" else section("Languages", languages if languages is not None
                                                          else language(57, "English") + language(58, "Spanish"))))
        setup = {"OPTIONS": {**OPTIONS, **(options or {})}, "NEW_LANGUAGE": language("NUM"), **flags}
        script = "".join(f"<script>window.{k} = {json.dumps(v)};</script>" for k, v in setup.items())
        self.page.set_content(html + script + SCRIPT + PANEL_JS)
        workday.DELETED.clear()
        workday.fill_experience(self.page, profile, self.tried)

    def jobs_on_page(self):
        return self.page.evaluate("""[...document.querySelectorAll('[aria-labelledby="Work-Experience-section"] > [role=group]')]
          .map(p => [...p.querySelectorAll('input')].slice(0, 2).map(i => i.value).join(' @ '))""")

    def language_state(self):
        return self.page.evaluate("""[...document.querySelectorAll('[aria-labelledby="Languages-section"] > [role=group]')]
          .map(p => { const b = [...p.querySelectorAll('button[aria-haspopup]')].map(x => x.innerText);
                      return [b[0], p.querySelector('input[type=checkbox]').checked, [...new Set(b.slice(1))].join('/')]; })""")

    def test_whole_page(self):
        self.load()
        self.pause.assert_not_called()  # includes: no education dates asked, so no pause about them
        self.assertEqual(self.jobs_on_page(), [" @ ".join(j) for j in REAL])
        self.assertEqual(len(workday.DELETED), 3)
        self.assertEqual(self.page.input_value("#education-84--schoolName"), "Example Business School")
        self.assertEqual(self.page.inner_text("#education-84--degree"), "Bachelor of Science")
        self.assertEqual(self.language_state(), [["English", True, "4 - Fluent"], ["Spanish", True, "4 - Fluent"]])
        self.assertEqual(self.page.evaluate("[...document.querySelectorAll('[role=spinbutton]')].map(i=>i.state).join()"),
                         "09,2026,11,2026,09,2024,05,2026")

    def test_delete_confirmation_is_accepted(self):
        self.load(CONFIRM=True)
        self.assertEqual(len(self.jobs_on_page()), 2)

    def test_choice_off_deletes_nothing(self):
        self.load(profile={**EXTRAS, "remove_unlisted_experience": False})
        self.assertEqual(len(self.jobs_on_page()), 5)
        self.assertTrue(any("Founder" in w for w in workday.WARNINGS))

    def test_empty_experience_list_deletes_nothing(self):
        self.load(profile={**EXTRAS, "experience": []})
        self.assertEqual(len(self.jobs_on_page()), 5)

    def test_nothing_matching_deletes_and_adds_nothing(self):
        with patch.object(workday, "dump_page"):
            self.load(jobs=JUNK)
        self.assertEqual(len(self.jobs_on_page()), 3)
        self.pause.assert_not_called()
        self.assertTrue(any("nothing was deleted" in u for u in workday.UNSURE))
        self.assertTrue(any("didn't add 'Peer Instructor'" in u for u in workday.UNSURE))

    def test_garbled_copy_of_a_missing_job_is_kept(self):
        self.load(jobs=[REAL[0], ("Mentor & Tutor", "NJ"), JUNK[2]])
        self.assertEqual(self.jobs_on_page(), [" @ ".join(REAL[0]), "Mentor & Tutor @ NJ"])
        self.assertTrue(any("filled in wrong" in w for w in workday.WARNINGS))

    def test_delete_that_does_nothing_is_listed_once(self):
        with patch.object(workday, "dump_page"):
            self.load(BROKEN_DELETE=True)
            workday.fill_experience(self.page, EXTRAS, self.tried)
        self.assertEqual(len(self.jobs_on_page()), 5)
        self.pause.assert_not_called()
        self.assertEqual(len([u for u in workday.UNSURE if "couldn't delete" in u]), 3)

    def test_education_without_matching_degree_pauses_and_records_options(self):
        self.load(options={"degree": ["Select One", "BSc(Mini)", "Associate of Science", "BA Minor"]})
        self.assertEqual(self.page.inner_text("#education-84--degree"), "BSc(Mini)")
        self.assertIn("couldn't choose Degree", self.pause.call_args.args[1])
        self.assertIn("Associate of Science", workday.NOTES[0]["options_seen"])

    def test_only_my_schools_degree_is_changed(self):
        self.load(schools=study(84, "Example University", "BSc(Mini)") + study(85, "Other High School", "BA"))
        self.assertEqual(self.page.inner_text("#education-84--degree"), "Bachelor of Science")
        self.assertEqual(self.page.inner_text("#education-85--degree"), "BA")

    def test_missing_languages_are_added(self):
        self.load(languages="")
        self.pause.assert_not_called()
        self.assertEqual(self.language_state(), [["English", True, "4 - Fluent"], ["Spanish", True, "4 - Fluent"]])

    def test_empty_language_entry_is_used_before_adding(self):
        self.load(languages=language(57, "English") + language(58))
        self.assertEqual([row[0] for row in self.language_state()], ["English", "Spanish"])

    def test_no_languages_section_is_ignored(self):
        self.load(languages="none")
        self.pause.assert_not_called()

    def test_unknown_level_scale_pauses_and_stays_blank(self):
        self.load(options={"level": ["Select One", "Not Applicable", "Good", "Okay"]})
        self.assertEqual({row[2] for row in self.language_state()}, {"Select One"})
        self.pause.assert_called_once()
        self.assertIn("Good", workday.NOTES[0]["options_seen"])

    def test_level_order(self):
        pick = workday.highest_level
        self.assertEqual(pick(["", "Not Applicable", "Advanced", "Expert", "Fluent", "Native"]), "Native")
        self.assertEqual(pick(["Advanced", "Expert", "Fluent"]), "Fluent")
        self.assertEqual(pick(["Beginner", "Advanced", "Expert"]), "Expert")
        self.assertEqual(pick(["Near Native", "Native or Bilingual", "Non-Native"]), "Native or Bilingual")
        self.assertEqual(pick(["Non-native", "Advanced"]), "Advanced")
        self.assertEqual(pick(["N/A", "1 - Low", "5 - Top", "3 - Mid"]), "5 - Top")
        self.assertIsNone(pick(["Select One", "Not applicable", ""]))
        self.assertIsNone(pick(["Good", "Okay"]))

    def test_degree_choice(self):
        pick = lambda *o: workday.best_degree(list(o), "Bachelor of Science")
        self.assertEqual(pick("BSc(Mini)", "BS", "Bachelor of Science"), "Bachelor of Science")
        self.assertEqual(pick("BSc(Mini)", "Bachelor of Science (BS)", "BA"), "Bachelor of Science (BS)")
        self.assertEqual(pick("BSc(Mini)", "BSc(Hons)", "BSc", "BA"), "BSc")
        self.assertEqual(pick("B.S.", "BSc"), "B.S.")
        self.assertEqual(pick("Associate's Degree", "Bachelor's Degree", "Master's Degree"), "Bachelor's Degree")
        self.assertIsNone(pick("BSc(Mini)", "BSc(Hons)", "Minor in Science", "Associate of Science",
                               "Bachelor of Arts", "Bachelor of Science in Nursing"))


if __name__ == "__main__":
    unittest.main()
