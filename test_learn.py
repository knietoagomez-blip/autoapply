"""T8: learn.py, answers typed by hand at a pause. Mock pages and made-up answers only.
Runs headless with its own browser. Run: python test_learn.py"""
import json
import re
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml
from playwright.sync_api import sync_playwright

import generic
import learn
import manual_submit
import web
from test_approval import row

HERE = Path(__file__).parent
MOCK = (HERE / "mocks" / "learn_pause.html").resolve().as_uri()
EXAMPLE = yaml.safe_load((HERE / "profile.example.yaml").read_text())
PROFILE = dict(EXAMPLE, first_name="Test", last_name="Person", email="t@example.test",
               answers=[{"match": "18 years", "answer": "Yes"}])
LONG = "I like watching the tape and building models. " * 10

PROFILE_YAML = '''# my answers
first_name: "Test"
email: "t@example.test"

# dropdowns and radios, first match wins
answers:
  # background
  - match: "18 years"
    answer: "Yes"   # keep this comment

text_answers:
  - match: "relocation"
    answer: "Open"
essays: []
# the end
'''


def snap(url="https://jobs.example.test/apply", **fields):
    return {"url": url, "fields": [dict({"key": k, "kind": "text", "label": k, "value": ""}, **v) for k, v in fields.items()]}


class Pages(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def page(self, url=MOCK):
        p = self.browser.new_page()
        self.addCleanup(p.close)
        p.goto(url)
        return p

    def tmp(self):
        d = Path(tempfile.mkdtemp())
        return d


class RuleTests(Pages):
    def test_rule_matches_its_own_label_and_no_other_mock_label(self):
        labels = []
        for f in sorted((HERE / "mocks").glob("*.html")):
            labels += [learn.clean_label(x["label"], x.get("options")) for x in learn.capture(self.page(f.resolve().as_uri()))["fields"]]
        labels = sorted({l for l in labels if l and not learn.norm(l).isdigit()})
        self.assertGreater(len(labels), 30)
        good = 0
        for label in labels:
            others = [o for o in labels if learn.norm(o) != learn.norm(label)]
            r = learn.rule_for(label, others)
            if r["match"]:
                self.assertTrue(re.search(r["match"], label, re.I | re.M), (label, r))
            if r["ok"]:
                good += 1
                self.assertEqual([o for o in others if re.search(r["match"], o, re.I | re.M)], [], (label, r["match"]))
                self.assertGreaterEqual(r["words"], 2, label)
            else:  # flagged only for a real reason: one distinctive word, or another label would also match
                self.assertTrue(r["hits"] or r["words"] < 2, (label, r))
        self.assertGreater(good, 30)

    def test_rule_shape_and_flags(self):
        r = learn.rule_for("Are you willing to relocate for this internship?")
        self.assertEqual(r["match"], "relocate.{0,40}internship")  # the two longest words, in label order
        self.assertTrue(r["ok"])
        self.assertFalse(learn.rule_for("Office")["ok"])           # one word
        self.assertFalse(learn.rule_for("???")["ok"])
        # a near twin makes the first try ambiguous; it grows until they differ, else it is flagged
        twin = ["Preferred office location in the United States"]
        r = learn.rule_for("Preferred office location in Europe", twin)
        self.assertEqual([h for h in r["hits"]], [])
        self.assertTrue(r["ok"])
        self.assertFalse(learn.rule_for("Preferred office location", ["Preferred office location in Europe"])["ok"])

    def test_check_match(self):
        learn.check_match("bloomberg", "Experience with Bloomberg?", ["Why us?"])
        for bad in ("", "(", "zzz", "why"):
            with self.assertRaises(ValueError, msg=bad):
                learn.check_match(bad, "Experience with Bloomberg?", ["Why us?"])


class NoteChanges(Pages):
    def run_note(self, before, after, profile=PROFILE, d=None):
        d = d or self.tmp()
        return d, learn.note_changes(d, before, after, None, profile)

    def test_select_text_radio_and_essay_become_suggestions(self):
        b = snap(office={"kind": "select", "label": "Which office would you prefer?", "options": ["New York", "Chicago"]},
                 cnt={"kind": "textarea", "label": "How many internships have you completed?"},
                 bbg={"kind": "radio", "label": "Do you have experience with the Bloomberg Terminal? Yes No", "options": ["Yes", "No"]},
                 why={"kind": "textarea", "label": "Why do you want to join our trading desk?"})
        a = json.loads(json.dumps(b))
        a["fields"][0]["value"] = "Chicago"
        a["fields"][1]["value"] = "2"
        a["fields"][2]["value"] = "Yes"
        a["fields"][3]["value"] = LONG
        d, new = self.run_note(b, a)
        by = {i["field"]: i for i in new if i["kind"] != "essay"}
        by["essay"] = [i for i in new if i["kind"] == "essay"][0]
        by["text"] = by.pop("textarea")
        self.assertEqual(set(by), {"select", "text", "radio", "essay"})
        self.assertEqual((by["select"]["block"], by["select"]["answer"], by["select"]["kind"]), ("answers", "Chicago", "answer"))
        self.assertEqual(by["text"]["block"], "text_answers")
        self.assertEqual(by["radio"]["label"], "Do you have experience with the Bloomberg Terminal?")
        self.assertEqual((by["essay"]["kind"], by["essay"]["block"]), ("essay", "essays"))
        self.assertTrue(by["essay"]["keywords"])
        stored = learn.load(d)
        self.assertEqual(len(stored["items"]), 4)
        for i in new:
            self.assertTrue(re.search(i["match"], i["label"], re.I | re.M), i)

    def test_never_suggested(self):
        b = snap(pw={"label": "Create a password", "secret": True}, fn={"label": "First name"}, em={"label": "Email address"},
                 ssn={"label": "Social security number"}, crim={"kind": "select", "label": "Do you have a pending criminal charge?"},
                 prev={"kind": "select", "label": "Have you previously applied to our firm?"},
                 ref={"label": "Who referred you to us?"}, same={"label": "Some untouched box", "value": "kept"})
        a = json.loads(json.dumps(b))
        for f in a["fields"]:
            f["value"] = f["value"] or "Typed By Hand"
        a["fields"][0]["value"] = "(hidden)"
        a["fields"][3]["value"] = "123-45-6789"
        _, new = self.run_note(b, a)
        self.assertEqual(new, [])

    def test_always_pause_subjects_are_never_offered(self):
        import answers
        import learn
        for q in ("Do you have a disability?", "What are your salary expectations?",
                  "Do you have any relatives currently employed by Example Bank?", "Have you ever been convicted of a felony?"):
            self.assertTrue(learn._never(q), q)
        self.assertFalse(learn._never("Do you hold a security clearance?"))
        self.assertTrue(learn._never("Do you hold a security clearance?", answers.settings({"never_answer": ["clearance"]})))
        self.assertFalse(learn._never("Are you willing to relocate?"))

    def test_plain_text_boxes_are_not_offered_because_fill_text_would_never_use_the_rule(self):
        b = snap(x={"label": "How many internships have you completed?"})
        a = snap(x={"label": "How many internships have you completed?", "value": "3"})
        self.assertEqual(self.run_note(b, a)[1], [])

    def test_a_different_page_is_ignored(self):
        b = snap(x={"label": "How many internships have you completed?"})
        a = snap("https://jobs.example.test/apply/step2", x={"label": "How many internships have you completed?", "value": "3"})
        self.assertEqual(self.run_note(b, a)[1], [])

    def test_same_answer_the_rules_already_give_is_not_offered(self):
        b = snap(age={"kind": "select", "label": "Are you at least 18 years of age?"})
        a = json.loads(json.dumps(b))
        a["fields"][0]["value"] = "Yes"
        self.assertEqual(self.run_note(b, a)[1], [])
        a["fields"][0]["value"] = "No"
        _, new = self.run_note(b, a)
        self.assertEqual((new[0]["kind"], new[0]["old_answer"], new[0]["old_source"]), ("override", "Yes", "profile"))

    def test_deduped_by_label_and_capped(self):
        d = self.tmp()
        for n in (1, 2):
            b = snap(x={"kind": "textarea", "label": "How many internships have you completed?"})
            a = snap(x={"kind": "textarea", "label": "How many internships have you completed?", "value": str(n)})
            learn.note_changes(d, b, a, None, PROFILE)
        items = learn.load(d)["items"]
        self.assertEqual([i["answer"] for i in items], ["2"])
        for n in range(230):
            lab = f"Question number {n} about widget{n}x gadget{n}y"
            learn.note_changes(d, snap(x={"kind": "textarea", "label": lab}), snap(x={"kind": "textarea", "label": lab, "value": "v"}), None, PROFILE)
        self.assertEqual(len(learn.load(d)["items"]), learn.MAX_ITEMS)
        self.assertLessEqual(len(learn.load(d)["labels"]), learn.MAX_LABELS)

    def test_capture_reads_the_real_mock(self):
        page = self.page()
        got = {f["label"]: f for f in learn.capture(page)["fields"]}
        self.assertTrue(got["Create a password"]["secret"] if "Create a password" in got else True)
        self.assertNotIn("Upload your resume", got)
        self.assertEqual(got["Which office would you prefer?"]["kind"], "select")
        bbg = [f for f in got.values() if f["kind"] == "radio"][0]
        self.assertEqual(bbg["options"], ["Yes", "No"])
        page.fill("#pw", "made-up-Secret-1")
        pw = [f for f in learn.capture(page)["fields"] if f["key"] == "pw"][0]
        self.assertEqual(pw["value"], "(hidden)")


class EndToEnd(Pages):
    def hand(self, page, boom=None):
        def ask(msg):
            if boom:
                raise boom
            page.select_option("#off", label="Boston")
            page.fill("#cnt", "3")
            page.fill("#pw", "made-up-Secret-1")
            page.fill("#fn", "Someone")
            page.fill("#why", LONG)
            page.check("input[name=bbg][value=y]")
        return ask

    def test_pause_learns_and_a_submit_by_hand_still_propagates(self):
        page = self.page()
        d = self.tmp()
        with patch.object(generic.paths.ACTIVE, "dir", d), patch.object(generic.paths.ACTIVE, "debug", d / "debug_fields.json"), \
                patch.object(learn, "_profile", lambda: PROFILE), patch.object(generic, "ask_human", self.hand(page)):
            generic.pause(page, "Fill the rest")
        items = {SaveTests.key(i): i for i in learn.load(d)["items"]}
        self.assertEqual(set(items), {"select", "text", "radio", "essay"})
        self.assertEqual(items["select"]["answer"], "Boston")
        self.assertNotIn("Secret", (d / "learn_pending.json").read_text())
        self.assertNotIn("Someone", (d / "learn_pending.json").read_text())
        self.assertTrue((d / "debug_fields.json").exists())
        # a submit by hand leaves no notes and is not swallowed
        page = self.page()
        d2 = self.tmp()
        boom = manual_submit.SubmittedByHand("done") if "SubmittedByHand" in dir(manual_submit) else None
        with patch.object(generic.paths.ACTIVE, "dir", d2), patch.object(generic.paths.ACTIVE, "debug", d2 / "debug_fields.json"), \
                patch.object(learn, "_profile", lambda: PROFILE), patch.object(generic, "ask_human", self.hand(page, boom)):
            with self.assertRaises(BaseException) as cm:
                generic.pause(page, "Fill the rest")
        self.assertIsInstance(cm.exception, manual_submit.SubmittedByHand)
        self.assertFalse((d2 / "learn_pending.json").exists())

    def test_learning_failure_never_breaks_the_run(self):
        page = self.page()
        d = self.tmp()
        with patch.object(generic.paths.ACTIVE, "dir", d), patch.object(generic.paths.ACTIVE, "debug", d / "debug_fields.json"), \
                patch.object(learn, "note_changes", side_effect=RuntimeError("boom")), patch.object(generic, "ask_human", lambda m: None):
            generic.pause(page, "x")


class StubWeb:
    LOCK = threading.Lock()

    def __init__(self, folder):
        self._folder = folder
        self.running = False

    def folder(self, name):
        return self._folder

    def check_idle(self, name):
        if self.running:
            raise ValueError("A run is going for this person.")

    def save_profile(self, name, raw):
        with patch.object(web, "folder", lambda n: self._folder):
            web.save_profile(name, raw)


class SaveTests(Pages):
    def setUp(self):
        self.d = self.tmp()
        (self.d / "profile.yaml").write_text(PROFILE_YAML, encoding="utf-8")
        self.web = StubWeb(self.d)

    def pending(self, page=None):
        page = page or self.page()
        before = learn.capture(page)
        page.select_option("#off", label="Chicago")
        page.fill("#cnt", "2")
        page.check("input[name=bbg][value=y]")
        page.fill("#why", LONG)
        page.select_option("#age", label="No")
        before2 = json.loads(json.dumps(before))
        learn.note_changes(self.d, before2, learn.capture(page), None, PROFILE)
        return {self.key(i): i for i in learn.load(self.d)["items"]}

    @staticmethod
    def key(i):
        return i["kind"] if i["kind"] in ("override", "essay") else ("text" if i["field"] == "textarea" else i["field"])

    def test_save_writes_text_and_keeps_comments(self):
        items = self.pending()
        pick = [{"id": items["select"]["id"]}, {"id": items["text"]["id"]}, {"id": items["essay"]["id"]}]
        out = learn.handle_save(self.web, "x", {"items": pick})
        self.assertEqual(out["saved"], 3)
        raw = (self.d / "profile.yaml").read_text(encoding="utf-8")
        for keep in ("# my answers", "# dropdowns and radios, first match wins", "# background", "# keep this comment", "# the end"):
            self.assertIn(keep, raw)
        self.assertTrue((self.d / "profile.yaml.bak").exists())
        data = yaml.safe_load(raw)
        self.assertEqual(data["answers"][0]["match"], "18 years")           # order kept, new rule appended
        self.assertEqual(data["answers"][-1]["answer"], "Chicago")
        self.assertEqual(data["text_answers"][-1]["answer"], "2")
        self.assertEqual(data["essays"][0]["answer"], LONG.strip())
        self.assertEqual(data["essays"][0]["keywords"], items["essay"]["keywords"])
        # the saved ones left the pending file; the others stay
        self.assertEqual(len(learn.load(self.d)["items"]), len(items) - 3)

    def test_second_fill_uses_the_saved_rules(self):
        items = self.pending()
        learn.handle_save(self.web, "x", {"items": [{"id": items["select"]["id"]}, {"id": items["text"]["id"]}]})
        profile = dict(PROFILE, **yaml.safe_load((self.d / "profile.yaml").read_text(encoding="utf-8")))
        page = self.page()
        generic.fill_selects(page, generic.rules_for(profile))
        generic.fill_text(page, profile)
        generic.fill_textareas(page, profile)
        self.assertEqual(page.eval_on_selector("#off", "e => e.options[e.selectedIndex].text"), "Chicago")
        self.assertEqual(page.input_value("#cnt"), "2")
        self.assertEqual(page.input_value("#ssn"), "")   # nothing else learned itself

    def test_missing_blocks_are_created_and_inline_empty_lists_replaced(self):
        (self.d / "profile.yaml").write_text("first_name: \"T\"\nanswers: []  # none yet\n", encoding="utf-8")
        items = self.pending()
        learn.handle_save(self.web, "x", {"items": [{"id": items["select"]["id"]}, {"id": items["text"]["id"]}]})
        raw = (self.d / "profile.yaml").read_text(encoding="utf-8")
        self.assertIn("# none yet", raw)
        data = yaml.safe_load(raw)
        self.assertEqual((data["answers"][0]["answer"], data["text_answers"][0]["answer"]), ("Chicago", "2"))

    def test_override_goes_first_and_builtin_override_needs_profile_first(self):
        items = self.pending()
        ov = items["override"]
        self.assertEqual(ov["old_source"], "profile")
        learn.handle_save(self.web, "x", {"items": [{"id": ov["id"], "match": "at least.{0,20}years"}]})
        data = yaml.safe_load((self.d / "profile.yaml").read_text(encoding="utf-8"))
        self.assertEqual((data["answers"][0]["answer"], data["answers"][1]["match"]), ("No", "18 years"))
        # a built-in answer comes first unless profile_answers_first is on
        item = dict(ov, id="b1", old_source="builtin", label="Do you have any conflicts of interest here?",
                    match="conflicts.{0,40}interest", words=2, ok=True)
        st = learn.load(self.d)
        st["items"].append(item)
        learn._write(self.d, st)
        with self.assertRaises(ValueError):
            learn.handle_save(self.web, "x", {"items": [{"id": "b1"}]})
        (self.d / "profile.yaml").write_text("profile_answers_first: true\nanswers: []\n", encoding="utf-8")
        learn.handle_save(self.web, "x", {"items": [{"id": "b1"}]})

    def test_never_while_a_run_is_going_and_bad_patterns_are_refused(self):
        items = self.pending()
        before = (self.d / "profile.yaml").read_bytes()
        self.web.running = True
        for fn, args in ((learn.handle_save, {"items": [{"id": items["select"]["id"]}]}), (learn.handle_ignore, {"ids": [items["select"]["id"]]})):
            with self.assertRaises(ValueError):
                fn(self.web, "x", args)
        self.web.running = False
        self.assertEqual((self.d / "profile.yaml").read_bytes(), before)
        sid = items["select"]["id"]
        for bad in ("(", "zzz-not-there", "internships|office"):    # broken / not its question / also matches another question
            with self.assertRaises(ValueError, msg=bad):
                learn.handle_save(self.web, "x", {"items": [{"id": sid, "match": bad}]})
        self.assertEqual((self.d / "profile.yaml").read_bytes(), before)
        self.assertIn(sid, [i["id"] for i in learn.load(self.d)["items"]])

    def test_ignore_test_and_list_routes(self):
        items = self.pending()
        listing = learn.handle_list(self.web, "x", {})
        self.assertEqual(listing["count"], len(items))
        self.assertTrue(all("ok" in i for i in listing["items"]))
        sel = items["select"]
        t = learn.handle_test(self.web, "x", {"match": "office", "label": sel["label"]})
        self.assertTrue(t["valid"] and t["matches_own"])
        self.assertFalse(learn.handle_test(self.web, "x", {"match": "(", "label": sel["label"]})["valid"])
        out = learn.handle_ignore(self.web, "x", {"ids": [sel["id"]]})
        self.assertNotIn(sel["id"], [i["id"] for i in out["items"]])

    def test_routes_are_registered(self):
        import webext
        for m, p in (("GET", "/api/learn"), ("POST", "/api/learn/save"), ("POST", "/api/learn/ignore"), ("POST", "/api/learn/test")):
            mod, fn = webext.ROUTES[(m, p)].rsplit(".", 1)
            self.assertTrue(callable(getattr(learn, fn)))


from test_web_alerts import Page as WebPage  # noqa: E402  (the app page over a sandbox, as the other web tests do)

LABELS = ["How many internships have you completed?", "Describe your interest in derivatives trading"]


class LearnPage(WebPage):
    def pending(self, box, labels=LABELS):
        for n, lab in enumerate(labels):
            learn.note_changes(box.person, snap(x={"kind": "textarea", "label": lab}),
                               snap(x={"kind": "textarea", "label": lab, "value": f"answer {n}"}), None, {})

    def open_with(self, labels=LABELS):
        box = self.box([row("A", "new")], setting="require_approval: false\n")
        self.pending(box, labels)
        # the sandbox web.py reads its folders from paths.py, which PR 78 pointed at the real checkout
        p = patch.multiple(generic.paths, DATA_ROOT=box.root, PROFILES=box.root / "profiles")
        p.start()
        self.addCleanup(p.stop)
        w = self.web(box)
        page = self.browser.new_page()
        self.addCleanup(page.close)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(w.base)
        page.locator("#nav").wait_for()
        page.wait_for_function("S.rows.length>0")
        self.errors = errors
        return box, w, page

    def test_card_edit_check_save_and_ignore(self):
        box, w, page = self.open_with()
        page.locator(".learn").wait_for()
        self.assertIn("Save 2 answers for next time?", page.inner_text(".learn h3"))
        rule = page.locator(".lr-rule").first
        rule.fill("zzz-nothing")
        page.wait_for_function("document.querySelector('.lr-check').textContent.includes(\"doesn't match\")")
        self.assertTrue(page.locator('[data-learn="save"]').first.is_disabled())
        rule.fill("internships")
        page.wait_for_function("document.querySelector('.lr-check').classList.contains('ok')")
        page.locator('[data-learn="save"]').first.click()
        page.wait_for_function("document.querySelector('.learn h3').textContent.includes('Save 1 answer ')")
        saved = yaml.safe_load((box.person / "profile.yaml").read_text())
        self.assertEqual(saved["text_answers"][0]["answer"], "answer 0")
        self.assertEqual(saved["text_answers"][0]["match"], "internships")
        page.locator('[data-learn="ignore"]').first.click()
        page.wait_for_function("!document.querySelector('.learn')")
        self.assertEqual(learn.load(box.person)["items"], [])
        self.assertEqual(self.errors, [])

    def test_run_slots_and_no_saving_during_a_run(self):
        box, w, page = self.open_with()
        page.evaluate("S.run={kind:'apply',done:true,results:[],pause:null,code:0};go('run')")
        page.locator(".learn").wait_for()
        self.assertEqual(page.locator(".needs.done").count(), 1)
        page.evaluate("S.run={kind:'apply',done:false,results:[],pause:null}")
        page.evaluate("HO.emit('run-event',{type:'start'})")
        # a pause comes up after one more answer was typed in the run
        learn.note_changes(box.person, snap(x={"kind": "textarea", "label": "Why this desk in particular?"}),
                           snap(x={"kind": "textarea", "label": "Why this desk in particular?", "value": "Because"}), None, {})
        page.evaluate("HO.emit('run-event',{type:'resume'})")
        page.evaluate("S.run.pause={type:'pause',kind:'review',msg:'check it'};render()")
        page.wait_for_selector(".learn-note", timeout=6000)
        self.assertIn("You changed 1 answer so far in this run", page.inner_text(".learn-note"))
        self.assertEqual(page.locator(".learn").count(), 0)  # no card to press Save on while the run is going
        self.assertEqual(self.errors, [])


class Safety(unittest.TestCase):
    """Review fixes: rules that are too broad, keyword essays, and profile.yaml edits that would read back wrong."""
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        (self.d / "profile.yaml").write_text(PROFILE_YAML, encoding="utf-8")
        self.web = StubWeb(self.d)

    def put(self, *items, labels=()):
        learn._write(self.d, {"items": list(items), "labels": list(labels)})

    def item(self, label, answer, **kw):
        r = learn.rule_for(label, [])
        return dict({"id": learn.hashlib.sha1(learn.norm(label).encode()).hexdigest()[:10], "kind": "answer",
                     "block": "answers", "field": "select", "label": label, "answer": answer,
                     "match": r["match"], "words": r["words"]}, **kw)

    def test_broad_patterns_refused_even_with_no_other_question_seen(self):
        label = "Have you ever studied abroad?"
        for broad in (".*", "you", "have you ever", "(?:)", "ever"):
            with self.assertRaises(ValueError, msg=broad):
                learn.check_match(broad, label, [])
        learn.check_match("studied.{0,40}abroad", label, [])  # a specific one still passes
        self.put(self.item(label, "No"))
        before = (self.d / "profile.yaml").read_bytes()
        with self.assertRaises(ValueError):
            learn.handle_save(self.web, "x", {"items": [{"id": self.item(label, "No")["id"], "match": "have you ever"}]})
        self.assertEqual((self.d / "profile.yaml").read_bytes(), before)
        self.assertFalse(learn.handle_test(self.web, "x", {"match": ".*", "label": label})["valid"])

    def test_keyword_essay_checked_by_its_keywords(self):
        label = "Why do you want to work here?"
        other = "Here at our firm, what work do you want to do?"
        it = self.item(label, LONG.strip(), kind="essay", block="essays", field="textarea",
                       keywords=learn._pick(learn._words(label), 3))
        self.assertTrue(learn.evaluate(dict(it, keywords=[]), [other])["ok"])   # the pattern alone looks fine
        self.assertFalse(learn.evaluate(it, [other])["ok"])                    # the keywords that get saved don't
        self.put(it, labels=[label, other])
        with self.assertRaises(ValueError):
            learn.handle_save(self.web, "x", {"items": [{"id": it["id"]}]})

    def test_essay_override_saved_as_a_pattern_so_it_wins(self):
        import essays
        old = {"match": "want to work here", "answer": "Old essay. " * 40}
        prof = dict(PROFILE, essays=[old])
        f = {"kind": "textarea", "key": "w", "label": "Why do you want to work here at the bank?"}
        it = learn._item(f, f["label"], LONG.strip(), prof, [])
        self.assertEqual((bool(it.get("old_answer")), it.get("keywords")), (True, None))
        raw = learn.insert_entries("essays:\n" + learn._entry(dict(old, block="essays", use_match=True), 2), "essays", [it], top=True)
        self.assertEqual(essays.find(f["label"], yaml.safe_load(raw))["answer"], LONG.strip())

    def test_profile_that_would_read_back_wrong_is_not_saved(self):
        label = "Which office location do you prefer for the summer?"
        for raw, answer in (('"answers":\n  - match: "18 years"\n    answer: "Yes"\n', "Chicago"),  # quoted key
                            ("\ufeffanswers:\n  - match: x\n    answer: y\n", "Chicago"),         # byte order mark
                            (PROFILE_YAML, "Chi\x85cago")):                                       # NEL
            (self.d / "profile.yaml").write_text(raw, encoding="utf-8")
            self.put(self.item(label, answer))
            with self.assertRaises(ValueError, msg=repr(raw[:12])):
                learn.handle_save(self.web, "x", {"items": [{"id": self.item(label, answer)["id"]}]})
            self.assertEqual((self.d / "profile.yaml").read_text(encoding="utf-8"), raw)
        (self.d / "profile.yaml").write_text(PROFILE_YAML, encoding="utf-8")
        self.put(self.item(label, "Chicago"))
        self.assertEqual(learn.handle_save(self.web, "x", {"items": [{"id": self.item(label, "Chicago")["id"]}]})["saved"], 1)


if __name__ == "__main__":
    unittest.main()
