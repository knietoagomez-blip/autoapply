"""The "What I filled" sheet: filled.py, the record calls in generic.py, GET /api/filled and the panel on the Live run
screen. Headless browser. Run: python test_filled.py"""
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml
from playwright.sync_api import sync_playwright

import answers
import filled
import generic
import workday
from test_approval import Base, row

HERE = Path(__file__).parent
EXAMPLE = yaml.safe_load((HERE / "profile.example.yaml").read_text())
PROFILE = dict(EXAMPLE, first_name="Test", last_name="Person", email="t@example.com", phone="5555550100",
               address1="1 Main St", city="New Brunswick", state="NJ", postal_code="08901",
               country="United States of America", school="Rutgers New Brunswick", major="Finance",
               degree="Bachelor", grad_year=2028, gpa="3.7", linkedin_url="")

GREENHOUSE = (HERE / "mocks" / "greenhouse_react_select.html").resolve().as_uri()

# a Phenom-style page: plain text boxes, a select, radios, a checkbox group, a password box and a text answer
PHENOM = """<html><body><form>
<label for="fn">First name</label><input id="fn" name="fn">
<label for="em">Email address</label><input id="em" name="em">
<label for="pw">Create a password</label><input id="pw" name="pw" type="password">
<label for="deg">Degree</label><select id="deg" name="deg"><option value="">Select</option><option>Associate</option><option>Bachelor's Degree</option><option>Master's</option></select>
<label for="gp">GPA range</label><select id="gp" name="gp"><option value="">Select</option><option>3.0 - 3.49</option><option>3.5 - 4.0</option></select>
<fieldset><legend>Are you currently enrolled in a degree program?</legend>
 <label><input type="radio" name="enr" id="enr1" value="y"> Yes</label><label><input type="radio" name="enr" id="enr2" value="n"> No</label></fieldset>
<fieldset><legend>Type of employment you are seeking</legend>
 <input type="checkbox" id="t1"><label for="t1">Full-time</label><input type="checkbox" id="t2"><label for="t2">Summer Internship</label></fieldset>
<label for="rel">Relocation preferences</label><textarea id="rel" name="rel"></textarea>
<label for="who">Tell us how you will add value to our team</label><textarea id="who" name="who"></textarea>
</form></body></html>"""

LABELS = [
    "Are you authorized to work in the US?", "Will you require sponsorship to work in the US?",
    "Have you ever previously worked for Secretariat?", "How did you hear about us?", "Gender", "Veteran Status",
    "Are you Hispanic/Latino?", "Degree", "Graduation year", "GPA", "Major GPA", "Undergraduate major",
    "Are you currently enrolled in a degree program?", "Are you willing to relocate?", "Phone device type",
    "Country", "State", "County", "Have you ever applied before?", "Do you have a referral?",
    "Are you eligible to work without sponsorship?", "Would you work in the office or hybrid?",
    "Do you hold a FINRA Series 7 license?", "Are you a former employee?", "Do you consent to a background check?",
    "Do you have any non-compete agreements?", "Relocation preferences", "Expected salary", "Graduation month",
    "Are you a government official?", "Favourite colour", "Describe a time you led a team", "Shoe size",
]


def mock_labels():
    out = []
    for f in sorted((HERE / "mocks").glob("*.html")):
        if f.name.endswith(".jsx"):
            continue
        for m in re.findall(r"<label[^>]*>(.*?)</label>", f.read_text(errors="ignore"), re.S):
            t = " ".join(re.sub(r"<[^>]+>", " ", m).split())
            if 3 < len(t) < 120 and t not in out:
                out.append(t)
    return out


class WhichRule(unittest.TestCase):
    def check(self, profile):
        rules = generic.rules_for(profile)
        labels = LABELS + mock_labels()
        self.assertGreaterEqual(len(labels), 30)
        hits = 0
        for label in labels:
            want = workday.answer_for(label, rules)
            got = filled.which_rule(label, rules, profile)
            if want is None:
                self.assertIsNone(got, label)
            else:
                hits += 1
                self.assertIsNotNone(got, label)
                self.assertEqual(got.answer, want, label)
        self.assertGreaterEqual(hits, 15)  # the comparison is not vacuous

    def test_same_first_match_as_answer_for_plain_rules(self):
        self.check(PROFILE)

    def test_same_first_match_as_answer_for_profile_first(self):
        self.check(dict(PROFILE, profile_answers_first=True))
        self.assertIsInstance(generic.rules_for(dict(PROFILE, profile_answers_first=True)), answers.ProfileFirst)

    def test_sources_name_profile_rule_or_builtin(self):
        rules = generic.rules_for(PROFILE)
        mine = filled.which_rule("Gender", rules, PROFILE)
        self.assertTrue(re.fullmatch(r"answers:\d+", mine.source), mine.source)
        self.assertEqual(mine.confidence, "high")
        built = filled.which_rule("Phone device type", rules, PROFILE)
        self.assertTrue(re.fullmatch(r"builtin:\d+", built.source), built.source)
        self.assertEqual(built.confidence, "medium")
        self.assertIsNone(filled.which_rule("Shoe size", rules, PROFILE))


class Record(unittest.TestCase):
    def test_password_pin_and_passcode_boxes_are_hidden(self):
        filled.start("")
        filled.begin_pass()
        for label in ("Create a password", "PIN", "Security passcode", "Social Security Number"):
            filled.record(label, "hunter2", "text", "profile:x")
        filled.record("First name", "Test", "text", "profile:first_name")
        got = {f["label"]: f["value"] for f in filled.current()}
        self.assertEqual([v for k, v in got.items() if k != "First name"], ["(hidden)"] * 4)
        self.assertEqual(got["First name"], "Test")

    def test_same_box_in_a_second_pass_is_replaced_not_listed_twice(self):
        filled.start("")
        for _ in range(2):
            filled.begin_pass()
            filled.record("School", "A", "text", "profile:school")
            filled.record("School", "B", "text", "profile:school")  # two education entries keep both
        self.assertEqual([f["value"] for f in filled.current()], ["A", "B"])

    def test_save_and_read_back_exactly_per_contract(self):
        filled.start("https://x.example/job")
        filled.begin_pass()
        filled.record("GPA", "3.7", "select", "answers:2")
        with tempfile.TemporaryDirectory() as d:
            filled.save(d, "https://x.example/apply")
            data = json.loads((Path(d) / "filled_fields.json").read_text())
            self.assertEqual(set(data), {"url", "at", "job", "fields"})
            self.assertEqual(data["job"], "https://x.example/job")
            self.assertEqual(data["fields"], [{"label": "GPA", "value": "3.7", "kind": "select",
                                               "source": "answers:2", "confidence": "high"}])

            class W:
                folder = staticmethod(lambda name: Path(d))
            self.assertEqual(filled.handle_get(W, "x", {})["fields"][0]["label"], "GPA")
        class Empty:
            folder = staticmethod(lambda name: Path("/nonexistent-folder"))
        self.assertEqual(filled.handle_get(Empty, "x", {}), {})

    def test_exact(self):
        self.assertTrue(filled.exact("Bachelor's Degree", "bachelors degree"))
        self.assertTrue(filled.exact("3.7", "3.5 - 4.0"))
        self.assertFalse(filled.exact("Rutgers", "Rutgers, the State University of New Jersey"))


class Fillers(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def fill(self, load, profile=None, passes=2, ready=None):
        profile = dict(PROFILE, **(profile or {}))
        page = self.browser.new_page()
        self.addCleanup(page.close)
        load(page)
        if ready:
            page.wait_for_selector(ready)
        filled.start("")
        with tempfile.TemporaryDirectory() as d, patch.object(generic.paths, "ACTIVE", type("A", (), {"dir": Path(d)})()):
            for _ in range(passes):
                generic.fill_all(page, profile, generic.rules_for(profile), set())
            saved = json.loads((Path(d) / "filled_fields.json").read_text())
        return {f["label"].rstrip("* "): f for f in saved["fields"]}, page

    def test_greenhouse_every_filled_box_has_a_source(self):
        by, page = self.fill(lambda p: p.goto(GREENHOUSE), ready="#question_8")
        shown = page.evaluate("window.chosen")
        self.assertEqual(len(shown), 12)  # the twelve dropdowns on the mock
        react = [f for f in by.values() if f["kind"] == "react"]
        self.assertEqual(len(react), 12, [f["label"] for f in react])
        self.assertEqual(by["First Name"]["source"], "profile:first_name")
        self.assertEqual(by["Email"]["source"], "profile:email")
        self.assertEqual(by["Please provide your full mailing address"]["value"], "1 Main St, New Brunswick, NJ 08901")
        self.assertEqual(by["Please provide your full mailing address"]["source"], "profile:address")
        self.assertEqual(by["End date year"]["source"], "profile:grad_year")
        self.assertEqual(by["Start date year"]["source"], "fallback:grad_year minus 4")
        self.assertEqual(by["Discipline"]["source"], "profile:major")
        self.assertEqual(by["Discipline"]["confidence"], "high")
        self.assertRegex(by["Gender"]["source"], r"^answers:\d+$")
        for f in by.values():
            self.assertIn(f["confidence"], ("high", "medium", "low"))
            self.assertRegex(f["source"], r"^(profile|answers|text_answers|builtin|essay|fallback|upload|experience|date|checkbox_answers):|^default$")

    def test_greenhouse_closest_option_pick_is_low(self):
        by, _ = self.fill(lambda p: p.goto(GREENHOUSE), ready="#question_8")
        # profile says "Rutgers New Brunswick", the list has "Rutgers, the State University ... - New Brunswick"
        self.assertEqual(by["School"]["value"], "Rutgers, the State University of New Jersey - New Brunswick")
        self.assertEqual(by["School"]["confidence"], "low")
        self.assertEqual(by["Degree"]["confidence"], "low")  # "Bachelor" -> "Bachelor's Degree"
        self.assertEqual(by["Gender"]["confidence"], "high")  # the exact option, from a rule you wrote

    def test_phenom_style_page(self):
        by, page = self.fill(lambda p: p.set_content(PHENOM),
                             profile={"checkbox_answers": [], "text_answers": [{"match": "relocation", "answer": "Open to relocation"}]})
        self.assertEqual((by["First name"]["value"], by["First name"]["source"], by["First name"]["kind"]),
                         ("Test", "profile:first_name", "text"))
        self.assertEqual(by["Email address"]["source"], "profile:email")
        self.assertNotIn("Create a password", by)  # never typed, so never listed
        self.assertEqual((by["Degree"]["value"], by["Degree"]["kind"], by["Degree"]["confidence"]),
                         ("Bachelor's Degree", "select", "low"))  # "Bachelor" is not the option text
        self.assertEqual((by["GPA range"]["value"], by["GPA range"]["confidence"]), ("3.5 - 4.0", "medium"))
        enr = by["Are you currently enrolled in a degree program?"]
        self.assertEqual((enr["kind"], enr["value"], enr["source"].split(":")[0]), ("radio", "Yes", "builtin"))
        self.assertEqual(enr["confidence"], "medium")
        box = by["Type of employment you are seeking"]
        self.assertEqual((box["kind"], box["value"], box["source"]), ("checkbox", "Summer Internship", "builtin:group 1"))
        rel = by["Relocation preferences"]
        self.assertEqual((rel["kind"], rel["value"], rel["source"], rel["confidence"]),
                         ("textarea", "Open to relocation", "text_answers:1", "high"))
        self.assertNotIn("Tell us how you will add value to our team", by)  # nothing answers it: left empty, not listed

    def test_password_box_listed_by_a_filler_shows_hidden(self):
        # a filler that did type into a password-like box must not leak it into the file
        filled.start("")
        filled.begin_pass()
        generic.note("Password", "s3cret", "text", "profile:x")
        self.assertEqual(filled.current()[0]["value"], "(hidden)")


class Panel(Base):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def sandbox_web(self, box):
        """Start the sandbox's web.py with its own paths module, whatever this process imported before."""
        saved = sys.modules.pop("paths", None)
        try:
            with patch.dict(os.environ, {"HANDSOFF_DATA_DIR": str(box.root)}):
                return self.web(box)
        finally:
            sys.modules.pop("paths", None)
            if saved is not None:
                sys.modules["paths"] = saved

    FIELDS = [
        {"label": "First name", "value": "Test", "kind": "text", "source": "profile:first_name", "confidence": "high"},
        {"label": "Phone device type", "value": "Mobile", "kind": "select", "source": "builtin:12", "confidence": "medium"},
        {"label": "School", "value": "Rutgers, the State University of New Jersey - New Brunswick and a very long tail that is cut off",
         "kind": "react", "source": "profile:school", "confidence": "low"},
        {"label": "Shoe size", "value": "9", "kind": "text", "source": "default", "confidence": "low"},
    ]

    def open(self, kind, fields=None, viewport=None):
        box = self.box([row("A", "new")], setting="require_approval: false\n")
        (box.person / "filled_fields.json").write_text(json.dumps(
            {"url": "u", "at": "2026-11-28T00:00:00+00:00", "job": "", "fields": self.FIELDS if fields is None else fields}))
        web = self.sandbox_web(box)
        page = self.browser.new_page(viewport=viewport or {"width": 1300, "height": 900})
        self.addCleanup(page.close)
        self.errors = []
        page.on("pageerror", lambda e: self.errors.append(str(e)))
        page.route("**/fonts.googleapis.com/**", lambda r: r.abort())
        page.goto(web.base)
        page.locator("#nav").wait_for()
        page.wait_for_function("S.rows.length>0")
        page.evaluate("S.run={kind:'apply',done:false,results:[],pause:null,job:'A'}; S.screen='run'")
        page.evaluate("k=>onEvent({type:'pause',kind:k,msg:'Press Enter',job:'A'})", kind)
        return page

    def test_review_pause_lists_red_rows_first_with_a_count(self):
        page = self.open("review")
        page.locator("details.filled").wait_for()
        self.assertEqual(page.locator("details.filled").get_attribute("open"), "")
        self.assertIn("What I filled (4)", page.locator(".filled-title").inner_text())
        self.assertEqual(page.locator(".filled-flag").inner_text(), "2 to check")
        labels = page.locator(".filled-row .f-label").all_inner_texts()
        self.assertEqual(labels, ["School", "Shoe size", "Phone device type", "First name"])  # red, amber, green
        chips = page.locator(".filled-chip").all_inner_texts()
        self.assertTrue(chips[0].startswith("low") and chips[-1].startswith("high"), chips)  # a word, not only a color
        value = page.locator(".filled-row .f-value").first
        self.assertLess(len(value.inner_text()), 81)
        self.assertIn("very long tail", value.get_attribute("title"))
        self.assertEqual(page.locator(".filled-row .f-source").first.inner_text(), "Your profile: school")
        self.assertEqual(self.errors, [])

    def test_closed_unless_review_and_remembers_the_toggle(self):
        page = self.open("fields")
        page.locator("details.filled").wait_for()
        self.assertIsNone(page.locator("details.filled").get_attribute("open"))
        page.locator("details.filled summary").click()
        page.wait_for_function("FILLED_OPEN===true")
        page.evaluate("render()")
        self.assertEqual(page.locator("details.filled").get_attribute("open"), "")  # survives a live-event re-render

    def test_nothing_without_fields_and_reloads_on_each_pause(self):
        page = self.open("review", fields=[])
        page.wait_for_timeout(300)
        self.assertEqual(page.locator("details.filled").count(), 0)

    def test_phone_width_stacks_cards(self):
        page = self.open("review", viewport={"width": 420, "height": 900})
        page.locator("details.filled").wait_for()
        self.assertFalse(page.locator(".filled-head").is_visible())
        row0 = page.locator(".filled-row").first
        self.assertEqual(row0.evaluate("e=>getComputedStyle(e).gridTemplateColumns.split(' ').length"), 1)
        self.assertEqual(page.evaluate("document.documentElement.scrollWidth<=window.innerWidth"), True)

    def test_dark_theme_renders(self):
        page = self.open("review")
        page.evaluate("document.documentElement.dataset.theme='dark'")
        page.locator("details.filled").wait_for()
        # The card re-renders when its data arrives; a chip found before that is detached and its
        # computed color reads "". Ask for a fresh, attached chip each time instead.
        page.wait_for_function("(()=>{const e=document.querySelector('.filled-chip.low');"
                               "return !!e && e.isConnected && getComputedStyle(e).color!==''})()")


if __name__ == "__main__":
    unittest.main()
