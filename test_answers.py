"""profile_answers_first: answer order, the two protections, and the pause on previously-applied
and referral questions, on mock Workday and generic forms. With it off: compared with BASE.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from playwright.sync_api import sync_playwright

import answers
import generic
import workday

REPO = Path(__file__).resolve().parent
BASE = "eca0917"

RULES = [  # made-up answers, shaped like a real profile.yaml
    {"match": r"preferred name", "answer": "No"},
    {"match": r"(where|how) did you hear", "answer": "LinkedIn"},
    {"match": r"convicted|conviction|criminal|felony|misdemeanor|arrested|charged with|disciplinary|terminated|fired",
     "answer": "No"},
    {"match": r"pleaded (guilty|no contest)", "answer": "No"},
    {"match": r"sponsorship|visa", "answer": "No"},
    {"match": r"authori[sz]ed to work", "answer": "Yes"},
    {"match": r"previously (worked|been employed)|former (employee|worker)|currently employed by", "answer": "No"},
    {"match": r"relative|family member", "answer": "No"},
    {"match": r"willing to relocate", "answer": "PROFILE-WINS"},
]
BASIC = {"first_name": "Testy", "last_name": "Person", "email": "testy@example.com", "school": "Test U",
         "major": "Testing", "relocate": "Yes", "answers": RULES,
         "text_answers": [{"match": "where did you hear", "answer": "LinkedIn"}]}
ON = {**BASIC, "profile_answers_first": True}

WORK_YES = [
    "Are you authorized to work in the US without sponsorship?",
    "Are you legally authorized to work in the United States without visa sponsorship?",
    "Are you eligible to work in the United States without visa sponsorship?",
    "Are you eligible to work in the U.S. without the need for employer sponsorship?",
    "Are you able to work in the US without requiring sponsorship now or in the future?",
    "Are you legally permitted to work in this country without sponsorship?",
    "Can you work in the United States without sponsorship?",
    "Are you authorised to work in the United States without now or in the future requiring visa sponsorship?",
    "Are you authorized to work in the United States\nwithout sponsorship? *",
]
SPONSOR_NEEDED = [  # these ask whether sponsorship is needed: the profile's "No" must answer
    "Will you now or in the future require sponsorship?",
    "Do you require visa sponsorship to work in the United States?",
    "Will you require sponsorship? Answer No if you are authorized to work without sponsorship.",
    "Are you unable to work in the US without sponsorship?",
    "Are you not authorized to work in the US without sponsorship?",
]
CONSENT_YES = [
    "Are you willing to complete a criminal background check?",
    "Do you consent to a background check?",
    "Are you willing to undergo a pre-employment drug test?",
    "Do you agree to a credit check as part of the hiring process?",
    "I authorize the company to conduct a background investigation.",
    "Are you able to pass a drug screening?",
    "A background screening is required for this role. Do you consent?",
    "Will you be willing to submit to a criminal history check?",
]
CONVICTION = [
    "Have you ever been convicted of a felony?",
    "Have you been convicted of a crime? A background check will be conducted.",
    "Do you consent to a background check? Have you ever been convicted of a misdemeanor?",
    "Do you have a criminal record that would appear on a background check?",
    "Have you ever been arrested or charged with an offense that a background check may reveal?",
    "Have you ever pleaded guilty? Are you willing to undergo a background check?",
]
APPLIED = [
    "Have you previously applied to our company?",
    "Have you applied to Example Bank before?",
    "Have you ever applied for a position with us?",
    "Have you ever interned at Example Bank?",
    "Have you previously interned with us?",
    "Have you applied or interviewed with us in the past 12 months?",
    "Previous applications to this firm",
    "Have you previously worked for or applied to Example Bank?",  # an employment rule must not answer this
]
REFERRAL = [
    "Were you referred by a current employee?",
    "Were you referred by a family member or relative?",
    "Is this application an employee referral?",
    "Did someone refer you to this role?",
    "Referral name",
    "Referrer's email",
    "If you were referred, enter the full name of the person who referred you",
    "How did you hear about us? If an employee referred you, who referred you?",
]
NOT_GUARDED = [
    "How did you hear about us? (LinkedIn, Employee Referral, Other)",
    "What is your preferred name?",
    "What name do you prefer to be referred to as?",
    "Please list three references",
    "Please read the instructions before applying",
    "Are you currently employed by Example Bank?",
]


def ask(question, profile=ON):
    return workday.answer_for(question, workday.rules_for(profile))


class OrderTests(unittest.TestCase):
    def test_work_without_sponsorship_is_yes_even_though_profile_rules_also_match(self):
        for q in WORK_YES:
            with self.subTest(q=q):
                self.assertEqual(ask(q), "Yes")

    def test_asking_whether_sponsorship_is_needed_uses_the_profile(self):
        for q in SPONSOR_NEEDED:
            with self.subTest(q=q):
                self.assertEqual(ask(q), "No")

    def test_consent_to_checks_is_yes_even_without_any_profile_rules(self):
        for q in CONSENT_YES:
            with self.subTest(q=q):
                self.assertEqual(ask(q), "Yes")
                self.assertEqual(ask(q, {**ON, "answers": []}), "Yes")

    def test_conviction_questions_only_ever_get_the_profile_answer(self):
        for q in CONVICTION:
            with self.subTest(q=q):
                self.assertEqual(ask(q), "No")
                self.assertIsNone(ask(q, {**ON, "answers": []}))  # no protection, no default

    def test_conviction_words_never_reach_a_default_yes(self):
        for q in ["Have you ever failed a drug test?", "Any pre-employment convictions?",
                  "Have you ever committed an offence found by a credit check?"]:
            with self.subTest(q=q):
                self.assertIsNone(ask(q, {**ON, "answers": []}))

    def test_question_matching_a_protection_and_a_profile_rule(self):
        for q, word in [("Are you willing to complete a criminal background check?", "criminal"),
                        ("Are you authorized to work in the US without visa sponsorship?", "visa")]:
            with self.subTest(q=q):
                self.assertTrue(any(__import__("re").search(r["match"], q) and r["answer"] == "No"
                                    for r in RULES), word)  # a profile rule really does match
                self.assertEqual(answers.find(q, workday.rules_for(ON))["source"], "protection")
                self.assertEqual(ask(q), "Yes")

    def test_profile_beats_remaining_builtins_and_builtins_still_work(self):
        self.assertEqual(ask("Are you willing to relocate?"), "PROFILE-WINS")
        self.assertEqual(ask("Are you currently enrolled in a university program?"), "Yes")
        self.assertEqual(ask("Do you hold any FINRA licenses?"), "No")

    def test_previously_applied_and_referral_have_no_default(self):
        for q in APPLIED + REFERRAL:
            with self.subTest(q=q):
                self.assertTrue(answers.guarded(q), q)
                self.assertIsNone(ask(q))
                self.assertIsNone(ask(q, {**ON, "answers": []}))
                self.assertTrue(answers.needs_person(q, workday.rules_for(ON)))

    def test_ordinary_questions_are_not_guarded(self):
        for q in NOT_GUARDED:
            with self.subTest(q=q):
                self.assertEqual(answers.guarded(q), set())

    def test_a_profile_rule_about_the_subject_answers(self):
        mine = [{"match": "previously applied|applied .* before", "answer": "Yes"},
                {"match": r"\breferred\b|referral", "answer": "No"}]
        prof = {**ON, "answers": RULES + mine}
        self.assertEqual(ask("Have you previously applied to our company?", prof), "Yes")
        self.assertEqual(ask("Were you referred by a current employee?", prof), "No")
        self.assertEqual(ask("Were you referred by a family member or relative?", prof), "No")
        both = "Have you previously applied, and were you referred?"
        self.assertIsNone(ask(both, prof))  # no single rule is about both subjects

    def test_off_has_none_of_this(self):
        self.assertNotIsInstance(workday.rules_for(BASIC), answers.ProfileFirst)
        self.assertEqual(ask("Have you previously applied to our company?", BASIC), "No")

    def test_unclear_setting_is_an_error(self):
        for value in ("yes please", "false", 1):
            with self.assertRaises(ValueError):
                workday.rules_for({**BASIC, "profile_answers_first": value})

    def test_every_dropped_builtin_exists(self):
        patterns = {r["match"] for r in workday.rules_for(BASIC)}
        self.assertEqual(set(answers.DROPPED_BUILTINS) - patterns, set())


# ---------- mock forms ----------

def esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace('"', "&quot;")


class Forms:
    """Builds the markup each filler looks for."""

    def __init__(self, workday_style):
        self.wd, self.parts, self.n = workday_style, [], 0

    def wrap(self, inner):
        self.n += 1
        self.parts.append(f'<div data-automation-id="formField-{self.n}">{inner}</div>' if self.wd
                          else f"<div>{inner}</div>")
        return self

    def radio(self, key, q):
        opts = "".join(f'<label for="{key}{v}"><input type="radio" name="{key}" id="{key}{v}" value="{v}">{v}</label>'
                       for v in ("Yes", "No"))
        return self.wrap(f"<fieldset><legend>{esc(q)}</legend>{opts}</fieldset>")

    def dropdown(self, key, q):
        if self.wd:
            return self.wrap(f'<label>{esc(q)}</label><button type="button" aria-haspopup="listbox" id="{key}" '
                             f'onclick="openList(this)">Select One</button>')
        return self.wrap(f'<label for="{key}">{esc(q)}</label><select id="{key}" name="{key}">'
                         '<option value="">Select...</option><option>Yes</option><option>No</option></select>')

    def text(self, key, q, area=False):
        box = f'<textarea id="{key}" name="{key}"></textarea>' if area else f'<input type="text" id="{key}" name="{key}">'
        return self.wrap(f'<label for="{key}">{esc(q)}</label>{box}')

    def prompt(self, key, q):
        return self.wrap(f'<label for="{key}">{esc(q)}</label><div data-automation-id="multiSelectContainer">'
                         f'<input id="{key}"></div>')

    def pills(self, key, q):
        return self.wrap(f'<div id="{key}"><p>{esc(q)}</p><button type="button" onclick="pill(this)">Yes</button>'
                         '<button type="button" onclick="pill(this)">No</button></div>')

    def html(self, extra=""):
        return """<html><body><main><h1>Application Questions</h1><form onsubmit="return false">""" + \
            "".join(self.parts) + "</form>" + extra + """</main><script>
function pill(b){b.parentElement.dataset.picked=b.innerText;b.setAttribute('aria-pressed','true')}
function openList(btn){closeList();const u=document.createElement('ul');u.setAttribute('role','listbox');u.id='list';
 btn.setAttribute('aria-controls','list');
 for(const t of ['Yes','No']){const li=document.createElement('li');li.setAttribute('role','option');li.innerText=t;
 li.onclick=()=>{btn.innerText=t;closeList()};u.appendChild(li)}document.body.appendChild(u)}
function closeList(){const l=document.getElementById('list');if(l)l.remove()}
document.addEventListener('keydown',e=>{if(e.key==='Escape')closeList()})
</script></body></html>"""


READ_JS = """() => {
  const out = {};
  document.querySelectorAll('input[type=radio]').forEach(r => { out[r.name] = out[r.name] || ''; if (r.checked) out[r.name] = r.value; });
  document.querySelectorAll('select').forEach(s => out[s.id] = s.value);
  document.querySelectorAll('input[type=text], input:not([type]), textarea').forEach(i => out[i.id] = i.value);
  document.querySelectorAll('button[aria-haspopup]').forEach(b => out[b.id] = b.innerText === 'Select One' ? '' : b.innerText);
  document.querySelectorAll('div[id] > p').forEach(p => out[p.parentElement.id] = p.parentElement.dataset.picked || '');
  return out;
}"""

PROTECTED_Q = "Are you authorized to work in the US without visa sponsorship?"
CONSENT_Q = "Are you willing to complete a criminal background check?"
CONVICT_Q = "Have you ever been convicted of a felony?"
NEEDED_Q = "Will you now or in the future require visa sponsorship?"


def questions_form(wd):
    f = Forms(wd)
    f.radio("work", PROTECTED_Q).dropdown("consent", CONSENT_Q).radio("convict", CONVICT_Q)
    f.dropdown("needed", NEEDED_Q)
    return f


def guarded_form(wd):
    """Every field type, none marked required."""
    f = Forms(wd)
    f.dropdown("applied_drop", "Have you previously applied to our company?")
    f.radio("applied_radio", "Have you applied to Example Bank before?")
    f.text("applied_text", "If you have previously applied, when was that?")
    f.text("applied_area", "Describe any previous applications to our firm", area=True)
    f.dropdown("ref_drop", "Were you referred by a current employee?")
    f.radio("ref_radio", "Were you referred by a family member or relative?")
    f.text("ref_email", "Referrer's email")
    f.text("ref_name", "Full name of the person who referred you (school or university contact)")
    f.text("ref_area", "Employee referral details", area=True)
    if wd:
        f.prompt("ref_prompt", "Who referred you?")
    else:
        f.pills("applied_pill", "Have you ever interned with us before?")
    f.text("email", "Email").text("first", "First name")  # ordinary boxes still fill
    return f


GUARDED_KEYS = ["applied_drop", "applied_radio", "applied_text", "applied_area", "ref_drop", "ref_radio",
                "ref_email", "ref_name", "ref_area"]


class FormBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def setUp(self):
        answers.reset()
        workday.JOB["location"] = None

    def page(self, html):
        page = self.browser.new_page()
        page.set_default_timeout(5000)
        self.addCleanup(page.close)
        page.set_content(html)
        return page

    def fill(self, kind, form, profile, passes=2):
        """The real fill pass (twice, as the apply loops do). Returns (field values, pause messages)."""
        answers.reset()  # each mock is its own application
        page = self.page(form.html())
        pauses = []
        profile = {**profile, "resume_path": "/nonexistent/resume.pdf"}
        rules = workday.rules_for(profile)
        record = lambda pg, msg: pauses.append(msg)
        with patch.object(generic, "pause", record), patch.object(workday, "pause", record), \
                patch.object(workday, "fill_experience"), patch.object(workday, "fill_names"):
            tried = set()
            for _ in range(passes):
                if kind == "workday":
                    workday.fill_page(page, profile, rules, tried)
                else:
                    generic.fill_all(page, profile, rules, set())
        return page.evaluate(READ_JS), pauses


class FormTests(FormBase):
    def test_protections_and_profile_on_both_forms(self):
        for kind in ("workday", "generic"):
            with self.subTest(kind=kind):
                got, pauses = self.fill(kind, questions_form(kind == "workday"), ON)
                self.assertEqual({k: got[k] for k in ("work", "consent", "convict", "needed")},
                                 {"work": "Yes", "consent": "Yes", "convict": "No", "needed": "No"})
                self.assertEqual(pauses, [])

    def test_conviction_without_a_profile_rule_is_left_blank(self):
        for kind in ("workday", "generic"):
            with self.subTest(kind=kind):
                form = Forms(kind == "workday").radio(
                    "c1", "Have you been convicted of a crime? A background check will be conducted.")
                got, _ = self.fill(kind, form, {**ON, "answers": []})
                self.assertEqual(got["c1"], "")

    def test_applied_and_referral_pause_in_every_field_type_even_when_optional(self):
        for kind in ("workday", "generic"):
            with self.subTest(kind=kind):
                got, pauses = self.fill(kind, guarded_form(kind == "workday"), ON)
                extra = "ref_prompt" if kind == "workday" else "applied_pill"
                self.assertEqual({k: got[k] for k in GUARDED_KEYS + [extra]},
                                 {k: "" for k in GUARDED_KEYS + [extra]})
                text = "\n".join(pauses)
                for words in ["previously applied to our company", "applied to Example Bank before",
                              "previously applied, when was that", "previous applications to our firm",
                              "referred by a current employee", "family member or relative", "Referrer's email",
                              "person who referred you", "Employee referral details",
                              "Who referred you" if kind == "workday" else "interned with us before"]:
                    self.assertIn(words, text)
                for line in [x for x in text.splitlines() if x.startswith("      - ")]:
                    self.assertEqual(text.count(line), 1, line)  # asked once, not again on the second pass

    def test_ordinary_boxes_still_fill_in_the_generic_filler(self):
        got, _ = self.fill("generic", guarded_form(False), ON)
        self.assertEqual((got["email"], got["first"]), ("testy@example.com", "Testy"))

    def test_profile_rules_about_the_subject_fill_every_type_without_pausing(self):
        prof = {**ON,
                "answers": RULES + [{"match": "previously applied|applied .*before|interned with us", "answer": "Yes"},
                                    {"match": r"\breferred\b|referral", "answer": "No"}],
                "text_answers": [{"match": "previously applied|previous applications", "answer": "Fall 2025"},
                                 {"match": r"referr(ed|al|er)", "answer": "N/A"}]}
        for kind in ("workday", "generic"):
            with self.subTest(kind=kind):
                form = guarded_form(kind == "workday")
                if kind == "workday":
                    form.parts = [p for p in form.parts if "ref_prompt" not in p]  # needs a live search list
                got, pauses = self.fill(kind, form, prof)
                self.assertEqual(pauses, [])
                self.assertEqual([got[k] for k in GUARDED_KEYS],
                                 ["Yes", "Yes", "Fall 2025", "Fall 2025", "No", "No", "N/A", "N/A", "N/A"])
                if kind == "generic":
                    self.assertEqual(got["applied_pill"], "Yes")

    def test_dropdown_rules_do_not_fill_typed_boxes(self):
        prof = {**ON, "answers": RULES + [{"match": r"referral|referr", "answer": "No"}]}
        for kind in ("workday", "generic"):
            with self.subTest(kind=kind):
                form = Forms(kind == "workday").text("t", "Referral name")
                got, pauses = self.fill(kind, form, prof)
                self.assertEqual((got["t"], len(pauses)), ("", 1))

    def test_box_without_id_or_name_still_pauses(self):
        for kind in ("workday", "generic"):
            with self.subTest(kind=kind):
                form = Forms(kind == "workday")
                form.wrap('<label>Referral name<input type="text"></label>')
                _, pauses = self.fill(kind, form, ON)
                self.assertIn("Referral name", "".join(pauses))

    def test_wrapped_labels_and_placeholders_never_get_my_own_details(self):
        for kind in ("workday", "generic"):
            with self.subTest(kind=kind):
                form = Forms(kind == "workday")
                form.wrap('<label>Referrer email<input type="text" id="w1" name="email"></label>')
                form.wrap('<input type="text" id="w2" name="first_name" placeholder="First name of who referred you">')
                form.wrap('<input type="text" id="w3" name="email" aria-label="Referrer email address">')
                form.wrap('<label>Referral notes<textarea id="w4" name="school"></textarea></label>')
                got, pauses = self.fill(kind, form, ON)
                self.assertEqual([got[k] for k in ("w1", "w2", "w3", "w4")], ["", "", "", ""])
                for words in ("Referrer email", "who referred you", "Referrer email address", "Referral notes"):
                    self.assertIn(words, "".join(pauses))

    def test_wrapped_native_select_pauses(self):
        form = Forms(False)
        form.wrap('<label>Have you previously applied here?<select id="s" name="s"><option value="">Select...'
                  '</option><option>Yes</option><option>No</option></select></label>')
        got, pauses = self.fill("generic", form, ON)
        self.assertEqual(got["s"], "")
        self.assertIn("previously applied", "".join(pauses))

    def test_radios_without_a_legend_and_how_did_you_hear(self):
        form = Forms(False)
        form.wrap('<p>Have you previously applied here?</p><label for="a1"><input type="radio" name="a" id="a1" '
                  'value="Yes">Yes</label><label for="a2"><input type="radio" name="a" id="a2" value="No">No</label>')
        form.wrap('<fieldset><legend>How did you hear about us?</legend><label for="h1"><input type="radio" '
                  'name="h" id="h1" value="LinkedIn">LinkedIn</label><label for="h2"><input type="radio" name="h" '
                  'id="h2" value="Employee Referral">Employee Referral</label></fieldset>')
        got, pauses = self.fill("generic", form, ON)
        self.assertEqual((got["a"], got["h"]), ("", "LinkedIn"))
        self.assertEqual(len(pauses), 1)
        self.assertNotIn("hear about us", pauses[0])

    def test_generic_run_pauses_for_the_question_before_the_review_page(self):
        form = Forms(False).radio("r", "Were you referred by a current employee?")
        page = self.page(form.html('<button type="button">Submit</button>'))
        events = []
        with patch.object(generic, "pause", lambda pg, msg: events.append(msg)), \
                patch.object(generic, "wait_until_stable"):
            self.assertEqual(generic.apply_generic(page, dict(ON), False), "reviewed")
        self.assertEqual(len(events), 2)
        self.assertIn("referred by", events[0])
        self.assertIn("Review page", events[1])

    def test_workday_run_pauses_for_the_question_before_clicking_next_or_submit(self):
        form = Forms(True).radio("r", "Have you previously applied to our company?")
        page = self.page(form.html('<div><button data-automation-id="pageFooterNextButton" '
                                   'onclick="window.clicked=1">Submit</button></div>'))
        events = []
        with patch.object(workday, "pause", lambda pg, msg: events.append(msg)), \
                patch.object(workday, "start_application"), patch.object(workday, "authenticate"), \
                patch.object(workday, "fill_experience"), patch.object(workday, "fill_names"), \
                patch.object(workday, "check_review"):
            workday.run_steps(page, "https://example.com/job", {**ON, "resume_path": "x"}, False)
        self.assertIn("previously applied", events[0])
        self.assertIn("Review page", events[1])
        self.assertIsNone(page.evaluate("window.clicked || null"))

    def test_same_wording_on_a_later_step_asks_again_but_not_twice_on_one_step(self):
        for kind in ("workday", "generic"):
            with self.subTest(kind=kind):
                answers.reset()
                page = self.page(Forms(kind == "workday").text("t", "Referral name").html())
                pauses = []
                rules = workday.rules_for(ON)
                with patch.object(workday, "pause", lambda pg, m: pauses.append(m)), \
                        patch.object(generic, "pause", lambda pg, m: pauses.append(m)), \
                        patch.object(workday, "fill_experience"), patch.object(workday, "fill_names"):
                    def fill():
                        if kind == "workday":
                            workday.fill_page(page, {**ON, "resume_path": "x"}, rules, set())
                        else:
                            generic.fill_all(page, ON, rules, set())
                    fill()
                    fill()
                    self.assertEqual(len(pauses), 1)
                    page.evaluate("document.querySelector('h1').innerText = 'Additional Questions'")
                    fill()
                    self.assertEqual(len(pauses), 2)

    def test_a_new_application_asks_again(self):
        for _ in range(2):
            answers.reset()  # what apply_generic / apply_workday do first
            _, pauses = self.fill("generic", Forms(False).radio("r", "Were you referred?"), ON, passes=1)
            self.assertEqual(len(pauses), 1)


class WebRuleTesterTests(unittest.TestCase):
    """The web app's "Try a question" box must say what a run would really do."""

    def make_web(self, setting, ref=None):
        import shutil
        import yaml
        from test_approval import Sandbox, Web
        box = Sandbox([], setting="", ref=ref)
        self.addCleanup(box.close)
        shutil.rmtree(box.root / "playwright")  # the real workday.py needs the real package (no browser is used)
        if not ref:
            shutil.copy(REPO / "workday.py", box.root / "workday.py")
        else:
            real = subprocess.run(["git", "show", f"{ref}:workday.py"], cwd=REPO, capture_output=True, check=True)
            (box.root / "workday.py").write_bytes(real.stdout)
        (box.person / "profile.yaml").write_text(yaml.safe_dump({**BASIC, **setting}))
        web = Web(box)
        self.addCleanup(web.close)
        return web

    def ask_web(self, web, question):
        return web.call("/api/test-question", {"question": question})[1]["result"]

    def test_on(self):
        web = self.make_web({"profile_answers_first": True})
        got = self.ask_web(web, PROTECTED_Q)
        self.assertEqual((got["answer"], got["source"]), ("Yes", "protection"))
        self.assertEqual(self.ask_web(web, "Have you previously applied to us?"), {"pauses": True})
        got = self.ask_web(web, NEEDED_Q)
        self.assertEqual((got["answer"], got["builtin"], got["index"]), ("No", False, [r["match"] for r in RULES].index("sponsorship|visa")))
        self.assertTrue(web.call("/api/profile")[1]["profileFirst"])

    def test_off_replies_match_base(self):
        replies = []
        for ref in (BASE, None):
            web = self.make_web({}, ref=ref)
            replies.append([self.ask_web(web, q) for q in (PROTECTED_Q, NEEDED_Q, APPLIED[0], "zzz")]
                           + [web.call("/api/profile")[1]])
        # Basics boxes added since BASE (PR 78: address, school start, full degree) come back blank; nothing else may change.
        old, new = replies[0][-1]["basics"], replies[1][-1]["basics"]
        added = {k: v for k, v in new.items() if k not in old}
        self.assertEqual(set(added.values()), {""}, added)
        replies[1][-1]["basics"] = {k: v for k, v in new.items() if k in old}
        # Profile keys added since BASE (Nov 29: greetings) come back empty for this profile.
        extra = {k: replies[1][-1].pop(k) for k in list(replies[1][-1]) if k not in replies[0][-1]}
        self.assertFalse(any(extra.values()), extra)
        # The new per-person iCIMS key is visible as a set/unset flag, without changing answers.
        old_secrets, new_secrets = replies[0][-1]["secrets"], replies[1][-1]["secrets"]
        self.assertEqual({k: v for k, v in new_secrets.items() if k not in old_secrets},
                         {"ICIMS_PASSWORD": False, "ANTHROPIC_API_KEY": False})  # M0 added the AI key
        replies[1][-1]["secrets"] = {k: v for k, v in new_secrets.items() if k in old_secrets}
        self.assertEqual(replies[0], replies[1])


# ---------- with the setting off ----------

# Runs inside a folder holding one version of the code; prints everything observable as JSON.
DUMP = r'''
import json, sys
sys.path.insert(0, sys.argv[1]); sys.path.append(sys.argv[2])
import workday, generic
assert workday.__file__.startswith(sys.argv[1]) and generic.__file__.startswith(sys.argv[1])
import test_answers as t
from playwright.sync_api import sync_playwright
from unittest.mock import patch
out = {"rules": [], "answers": [], "forms": []}
questions = (t.WORK_YES + t.SPONSOR_NEEDED + t.CONSENT_YES + t.CONVICTION + t.APPLIED + t.REFERRAL + t.NOT_GUARDED
             + [r["match"] for r in workday.rules_for({"grad_year": 2028})])
full = {**t.BASIC, "grad_year": 2028, "grad_month": "May", "gpa": "3.5", "degree": "Bachelor", "state": "NJ",
        "country": "US", "county": "C", "phone_country": "United States"}
for extra in ({}, {"profile_answers_first": False}, {"profile_answers_first": None}):
    for prof in ({}, t.BASIC, full, {**full, "answers": []}):
        rules = workday.rules_for({**prof, **extra})
        out["rules"].append(json.dumps(rules))
        out["answers"].append([workday.answer_for(q, rules) for q in questions])
with sync_playwright() as p:
    browser = p.chromium.launch()
    for extra in ({}, {"profile_answers_first": False}):
        for kind in ("workday", "generic"):
            for make in (t.questions_form, t.guarded_form):
                page = browser.new_page(); page.set_default_timeout(3000)
                form = make(kind == "workday")
                if kind == "workday":
                    form.parts = [x for x in form.parts if "ref_prompt" not in x]
                page.set_content(form.html())
                prof = {**full, **extra, "resume_path": "/nonexistent"}
                rules = workday.rules_for(prof); pauses = []
                record = lambda pg, msg: pauses.append(msg)
                with patch.object(generic, "pause", record), patch.object(workday, "pause", record), \
                     patch.object(workday, "fill_experience"), patch.object(workday, "fill_names"):
                    tried = set()
                    for _ in range(2):
                        if kind == "workday": workday.fill_page(page, prof, rules, tried)
                        else: generic.fill_all(page, prof, rules, set())
                out["forms"].append({"kind": kind, "values": page.evaluate(t.READ_JS), "pauses": pauses,
                                     "page": page.content()})
                page.close()
    browser.close()
print("@@" + json.dumps(out, sort_keys=True))
'''


# Fields the base filled wrongly and later fixes changed on purpose: (form kind, field id)
INTENDED = {
    # "...referred you (school or university contact)" got the School name: School now needs a short label
    ("generic", "ref_name"),
}


def drop_intended(data):
    out = json.loads(data)
    for form in out["forms"]:
        for kind, key in INTENDED:
            if form["kind"] == kind:
                form["values"].pop(key, None)
    return json.dumps(out, sort_keys=True)


class UnchangedWhenOffTests(unittest.TestCase):
    def dump(self, code_dir):
        r = subprocess.run([sys.executable, "-B", "-c", DUMP, str(code_dir), str(REPO)],
                           cwd=code_dir, capture_output=True, text=True, timeout=300)
        self.assertEqual(r.returncode, 0, r.stderr[-3000:])
        printed, data = r.stdout.split("@@")
        return printed, data

    def test_rules_answers_and_filled_forms_are_identical_to_base(self):
        with tempfile.TemporaryDirectory() as tmp:
            old, new = Path(tmp).resolve() / "old", Path(tmp).resolve() / "new"
            old.mkdir()
            new.mkdir()
            tar = subprocess.run(["git", "archive", BASE], cwd=REPO, capture_output=True, check=True).stdout
            subprocess.run(["tar", "-x", "-C", str(old)], input=tar, check=True)
            for f in REPO.glob("*.py"):
                (new / f.name).write_bytes(f.read_bytes())
            self.assertFalse((old / "answers.py").exists())
            a, b = self.dump(old), self.dump(new)
        self.assertEqual(drop_intended(a[1]).encode(), drop_intended(b[1]).encode())  # byte for byte
        self.assertEqual(a[0], b[0])                    # and what was printed
        got = json.loads(b[1])
        self.assertEqual(len(got["forms"]), 8)
        self.assertTrue(all(any(f["values"].values()) for f in got["forms"]))  # the forms really were filled


if __name__ == "__main__":
    unittest.main()
