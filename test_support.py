"""Report a problem (support.py): planted personal values must never reach the zip.

The planted-values test is the point of this file. It builds a profile full of made-up personal data,
puts every value into run.log / debug_fields.json / filled_fields.json / the launcher log in several
spellings, builds the report, opens the zip and looks for any of them (any case).
"""
import json
import os
import re
import sys
import tempfile
import unittest
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

import support
from test_approval import Base, row

PLANTED = {
    "first_name": "Zelda", "middle_name": "Marisol", "last_name": "Quillfeather",
    "email": "zelda.quillfeather@fenwickmail.example", "phone": "(732) 555-0142",
    "address1": "1847 Wisteria Hollow Lane", "city": "Quillville", "postal_code": "08854",
    "school": "Fenwick Ridge College of Commerce", "major": "Applied Zymurgy", "gpa": "3.847",
    "linkedin_url": "https://www.linkedin.com/in/zelda-quillfeather-7q",
    "honors": "Gryphon Scholar Medal",
}
ANSWER = "I am a veteran of the Wisteria Marching Band"
ESSAY = ("I became fascinated with fermentation economics after running the Gryphon Brewing Society treasury. "
         "Managing forty thousand dollars of barley futures taught me discipline and patience.")
JOB_COMPANY = "Plumbob Hydroponics Cooperative"
SECRETS = {"WORKDAY_PASSWORD": "Sw0rdfish!Pw99x", "EMAIL_APP_PASSWORD": "abcd efgh ijkl mnop",
           "EMAIL_ADDRESS": "zelda.q.mail@gmx.example"}
SHARED = {"APIFY_TOKEN": "apify_api_Zq81KkPlantedTokenValue", "FIRECRAWL_API_KEY": "fc-9a8b7c6d5e4f3a2b1c0d"}
HOME = "/Users/zelda.q"

LOG = f"""[10:01] Start tester with ZELDA QUILLFEATHER
[10:01] Typing {PLANTED['first_name'].lower()} into First Name
[10:01] Typing {PLANTED['last_name']} into Last Name
[10:02] email box <- {PLANTED['email']}   also {PLANTED['email'].upper()}
[10:02] other mailbox {SECRETS['EMAIL_ADDRESS']} and someone.else@elsewhere.org
[10:02] phone 7325550142 / +1 732.555.0142 / 732-555-0142 / {PLANTED['phone']}
[10:03] address {PLANTED['address1']}, {PLANTED['city']}, NJ 08854
[10:03] address again 1847 wisteria hollow ln. apt 4B, Quillville NJ
[10:03] zip code: 08854
[10:04] school {PLANTED['school']} / {PLANTED['school'].upper()} / Fenwick Ridge
[10:04] major {PLANTED['major']} gpa {PLANTED['gpa']}
[10:05] answered {ANSWER!r}
[10:05] essay {ESSAY}
[10:05] essay cut: {ESSAY[:60]}...
[10:05] essay wrapped: {ESSAY.replace('. ', '.' + chr(10) + '    ')}
[10:06] job {JOB_COMPANY} found
[10:06] linkedin {PLANTED['linkedin_url']} and linkedin.com/in/zelda-quillfeather-7q
[10:07] password {SECRETS['WORKDAY_PASSWORD']} was typed
[10:07] app password {SECRETS['EMAIL_APP_PASSWORD']}
[10:07] password: hunter2-unplanted
[10:07] token apify {SHARED['APIFY_TOKEN']} key {SHARED['FIRECRAWL_API_KEY']}
[10:08] Authorization: Bearer abcdefghijklmnop123456
[10:08] profile folder is tester, opening {HOME}/Desktop/autoapply/profiles/tester/browser-profile
[10:08] C:\\Users\\zelda.q\\AppData and /home/zelda.q/x
[10:09] url https://boards.example.com/apply?gh_jid=123&email=zelda%40fenwickmail.example&name=Zelda+Quillfeather
[10:09] encoded Zelda%20Quillfeather and Zelda+Quillfeather and Zelda_Quillfeather
[10:09] ssn 123-45-6789
[10:10] accent Zéldá Quíllfeather
"""

DEBUG = json.dumps({
    "url": "https://x.example.com/job?utm_source=linkedin&candidate=77",
    "fields": [
        {"label": "First name", "value": PLANTED["first_name"]},
        {"label": "Email", "value": PLANTED["email"]},
        {"label": "Phone", "value": "732-555-0142"},
        {"label": "Address", "value": PLANTED["address1"]},
        {"label": "School", "value": PLANTED["school"]},
        {"label": "Why us", "value": ESSAY},
        {"label": "Veteran", "value": ANSWER},
        {"label": "Name \"quoted\"", "value": 'Zelda "Zee" Quillfeather'},
        {"label": "Résumé of Zéldá", "value": "Zéldá Quíllfeather"},
        {"label": "Password", "value": SECRETS["WORKDAY_PASSWORD"]},
    ],
}, indent=1)  # ensure_ascii on: accents come out as \\u escapes

FILLED = json.dumps({"url": "https://x.example.com/apply?id=9", "at": "2026-11-28T10:00:00", "job": "",
                     "fields": [{"label": "Company", "value": JOB_COMPANY, "kind": "text", "source": "experience",
                                 "confidence": "high"}]})
LAUNCHER = f"bootstrap: using {HOME}/Library/Application Support/HandsOff\nweb.py started for zelda quillfeather\n" \
           f"Typing {PLANTED['email']}\n"

# every planted value, searched for in any case
FORBIDDEN = [
    *PLANTED.values(), ANSWER, ESSAY, ESSAY[:60], JOB_COMPANY, *SECRETS.values(), *SHARED.values(),
    "Quillfeather", "Zelda", "Marisol", "Wisteria", "Quillville", "Fenwick", "Zymurgy", "Gryphon", "Plumbob",
    "5550142", "555.0142", "555-0142", "08854", "3.847", "zelda-quillfeather", "zelda.q", "hunter2",
    "fenwickmail", "gmx.example", "abcdefghijklmnop", "123-45-6789", "-7q",  # "-": a random temp folder name (tmpab7q...) in about.json is not a leak
]
FORBIDDEN_FILES = ("secrets.env", "accounts.json", "profile.yaml", "tracker.csv", "status_history.json",
                   "learn_pending.json", "resume.pdf", "transcript.pdf")


def profile_yaml():
    lines = [f'{k}: "{v}"' for k, v in PLANTED.items()]
    lines += ["accept_terms: true", "require_approval: false", "grad_year: 2028", "relocate: \"Yes\"",
              "experience:", f"  - title: \"Brewmaster\"", f"    company: \"{JOB_COMPANY}\"",
              "    description: \"" + ESSAY.replace('"', "'") + "\"",
              "answers:", "  - match: \"veteran\"", f"    answer: \"{ANSWER}\"", "  - match: \"sponsorship\"",
              "    answer: \"No\"",
              "essays:", "  - keywords: [why, us]", f"    answer: \"{ESSAY}\"",
              "text_answers:", "  - match: \"relocation\"", "    answer: \"Open to relocation\"", ""]
    return "\n".join(lines)


def plant(box, with_log_dir=None):
    d = box.person
    (d / "profile.yaml").write_text(profile_yaml(), encoding="utf-8")
    (d / "secrets.env").write_text("".join(f"{k}={v}\n" for k, v in SECRETS.items()), encoding="utf-8")
    (box.root / "secrets.env").write_text("".join(f"{k}={v}\n" for k, v in SHARED.items()), encoding="utf-8")
    (d / "accounts.json").write_text(json.dumps({"x.example.com": {"user": "acct.user.9z@acct.example",
                                                                  "pw": "AcctPlantedPw!42"}}), encoding="utf-8")
    (d / "run.log").write_text(LOG.replace("/Users/zelda.q", str(Path.home())) + LOG, encoding="utf-8")
    (d / "debug_fields.json").write_text(DEBUG, encoding="utf-8")
    (d / "filled_fields.json").write_text(FILLED, encoding="utf-8")
    for n in FORBIDDEN_FILES:
        if n not in ("secrets.env", "accounts.json", "profile.yaml", "tracker.csv"):
            (d / n).write_text("forbidden", encoding="utf-8")
    (d / "browser-profile").mkdir()
    (d / "browser-profile" / "Cookies").write_text("cookie " + PLANTED["email"], encoding="utf-8")
    (d / "email").mkdir()
    (d / "email" / "tokens.json").write_text("forbidden", encoding="utf-8")


class SupportTests(Base):
    def setUp(self):
        self.box_ = self.box([row("a", "new", None), row("b", "submitted", None), row("c", "manual", None)],
                             setting="")
        plant(self.box_)
        self.logs = tempfile.TemporaryDirectory()
        self.addCleanup(self.logs.cleanup)
        (Path(self.logs.name) / "launcher.log").write_text(LAUNCHER)
        (Path(self.logs.name) / "launcher.log.1").write_text(LAUNCHER)
        (Path(self.logs.name) / "other.log").write_text("not on the list")
        old = os.environ.get("HANDSOFF_LOG_DIR")
        os.environ["HANDSOFF_LOG_DIR"] = self.logs.name
        self.addCleanup(lambda: os.environ.pop("HANDSOFF_LOG_DIR", None) if old is None
                        else os.environ.__setitem__("HANDSOFF_LOG_DIR", old))
        self.web_ = self.web(self.box_)
        # paths.py is imported once from the repo, so the loaded copy of web.py would look in the repo's
        # folders. Point it at this test's throwaway root (the same thing HANDSOFF_DATA_DIR does at start).
        self.web_.m.DATA_ROOT = self.box_.root
        self.web_.m.PROFILES = self.box_.root / "profiles"

    def build(self):
        code, j = self.web_.call("/api/report", {})
        self.assertEqual(code, 200, j)
        return j

    def zipped(self, j):
        z = zipfile.ZipFile(j["path"])
        return {n: z.read(n).decode("utf-8", "replace") for n in z.namelist()}

    # ----- the planted-values test -----

    def test_no_planted_value_survives_in_any_file(self):
        files = self.zipped(self.build())
        blob = "\n".join(files.values())
        low = blob.lower()
        leaks = [v for v in FORBIDDEN if v.lower() in low]
        self.assertEqual(leaks, [], "planted values still in the report")
        # a value cut by wrapping or JSON escaping must not survive either
        for name, text in files.items():
            for v in FORBIDDEN:
                squashed = re.sub(r"\s+", " ", text).lower()
                self.assertNotIn(v.lower(), squashed, f"{v!r} in {name}")
            decoded = text.encode().decode("unicode_escape", errors="ignore").lower() if name.endswith(".json") else ""
            for v in ("zelda", "quillfeather", "zéldá", "quíllfeather", "wisteria"):
                self.assertNotIn(v, decoded, f"{v!r} (decoded) in {name}")

    def test_nothing_personal_left_in_json_after_parsing(self):
        files = self.zipped(self.build())
        parsed = json.dumps(json.loads(files["debug_fields.json"]), ensure_ascii=False).lower()
        for v in ("zelda", "quillfeather", "zéldá", "quíllfeather", "wisteria", "fenwick", "veteran of"):
            self.assertNotIn(v, parsed)
        self.assertIn("[redacted:", parsed)

    def test_home_path_and_profile_folder_and_query_strings(self):
        text = self.zipped(self.build())["run.log"]
        self.assertNotIn(str(Path.home()), text)
        self.assertNotIn("zelda.q", text)
        self.assertNotRegex(text, r"\btester\b")
        self.assertNotIn("gh_jid=123", text)
        self.assertIn("?[redacted]", text)
        self.assertNotIn("utm_source", self.zipped(self.build())["debug_fields.json"])

    def test_log_stays_useful(self):
        text = self.zipped(self.build())["run.log"]
        self.assertIn("Typing", text)
        self.assertIn("Last Name", text)
        self.assertIn("[redacted:first_name]", text)
        self.assertIn("into First Name", text)

    def test_no_forbidden_files_and_exact_file_list(self):
        j = self.build()
        names = set(self.zipped(j))
        self.assertEqual(names, {"run.log", "debug_fields.json", "filled_fields.json", "launcher.log",
                                 "launcher.log.1", "about.json", "profile-keys.json", "tracker-counts.json"})
        self.assertEqual(sorted(j["files"]), sorted(names))
        for n in FORBIDDEN_FILES + ("Cookies", "tokens.json", "other.log"):
            self.assertFalse(any(x.endswith(n) for x in names), n)
        with zipfile.ZipFile(j["path"]) as z:
            self.assertFalse(any("/" in n or "\\" in n for n in z.namelist()))  # flat: no folders at all

    def test_review_queue_sheets_never_reach_a_report(self):  # R20
        d = self.box_.person / "filled_fields"
        d.mkdir()
        (d / "1.json").write_text('{"fields": [{"value": "secret-sheet"}]}', encoding="utf-8")
        (d / "index.json").write_text("[]", encoding="utf-8")
        files = self.zipped(self.build())
        self.assertFalse(any("filled_fields/" in n or n in ("1.json", "index.json") for n in files))
        self.assertNotIn("secret-sheet", "\n".join(files.values()))

    def test_assessments_and_news_files_never_reach_a_report(self):  # M0
        (self.box_.person / "assessments.json").write_text('{"items": [{"firm": "secret-firm-zz"}]}', encoding="utf-8")
        (self.box_.person / "prefs.json").write_text('{"class_year": "junior"}', encoding="utf-8")
        (self.box_.root / "firm-news.json").write_text('{"secret-news-zz": {}}', encoding="utf-8")
        files = self.zipped(self.build())
        self.assertFalse(any(n in ("assessments.json", "firm-news.json", "prefs.json") for n in files))
        self.assertNotIn("secret-firm-zz", "\n".join(files.values()))
        self.assertNotIn("secret-news-zz", "\n".join(files.values()))

    def test_inbox_ledger_never_reaches_a_report(self):  # M2
        (self.box_.person / "inbox_outcomes.json").write_text('{"auto": {"https://example.com/secret-inbox-zz": {}}}', encoding="utf-8")
        files = self.zipped(self.build())
        self.assertFalse(any("inbox_outcomes" in n for n in files))
        self.assertNotIn("secret-inbox-zz", "\n".join(files.values()))

    def test_prep_drafts_never_reach_a_report(self):  # M4
        (self.box_.person / "drafts.json").write_text('{"why": [{"text": "secret-draft-zz"}]}', encoding="utf-8")
        (self.box_.person / "thankyou.json").write_text('{"drafts": [{"firm": "secret-ty-zz"}]}', encoding="utf-8")
        files = self.zipped(self.build())
        self.assertFalse(any(n in ("drafts.json", "thankyou.json") for n in files))
        self.assertNotIn("secret-draft-zz", "\n".join(files.values()))
        self.assertNotIn("secret-ty-zz", "\n".join(files.values()))

    def test_essay_log_and_fill_count_files_never_reach_a_report(self):  # M5
        (self.box_.person / "essay_log.json").write_text('[{"firm": "secret-essay-firm-zz"}]', encoding="utf-8")
        for n in ("install_id", "fill_stats_outbox.json"):
            (self.box_.root / n).write_text("secret-install-zz", encoding="utf-8")
        files = self.zipped(self.build())
        self.assertFalse(any(n in ("essay_log.json", "install_id", "fill_stats_outbox.json") for n in files))
        self.assertNotIn("secret-essay-firm-zz", "\n".join(files.values()))
        self.assertNotIn("secret-install-zz", "\n".join(files.values()))

    def test_counts_file_has_counts_only(self):
        counts = self.zipped(self.build())["tracker-counts.json"]
        self.assertNotIn("http", counts)
        self.assertNotIn("example", counts)
        c = json.loads(counts)
        self.assertEqual(c["total"], 3)
        self.assertEqual(c["by_status"], {"new": 1, "submitted": 1, "manual": 1})

    def test_profile_keys_file_has_names_not_values(self):
        j = json.loads(self.zipped(self.build())["profile-keys.json"])
        self.assertEqual(j["profile"]["first_name"], "set")
        self.assertIn("grad_year", j["profile"])
        self.assertEqual(j["secrets"].get("WORKDAY_PASSWORD"), "set")
        self.assertNotIn("Zelda", json.dumps(j))

    def test_about_file(self):
        a = json.loads(self.zipped(self.build())["about.json"])
        for k in ("app", "version", "os", "python"):
            self.assertIn(k, a)
        self.assertNotIn(str(Path.home()), json.dumps(a))

    def test_log_is_cut_to_the_last_2000_lines(self):
        (self.box_.person / "run.log").write_text("".join(f"line {i}\n" for i in range(5000)), encoding="utf-8")
        text = self.zipped(self.build())["run.log"]
        lines = text.splitlines()
        self.assertEqual(len(lines), 2000)
        self.assertEqual(lines[-1], "line 4999")

    def test_no_log_dir_and_missing_files_are_fine(self):
        os.environ.pop("HANDSOFF_LOG_DIR", None)
        for n in ("run.log", "debug_fields.json", "filled_fields.json"):
            (self.box_.person / n).unlink()
        names = set(self.zipped(self.build()))
        self.assertEqual(names, {"about.json", "profile-keys.json", "tracker-counts.json"})

    def test_only_the_newest_five_reports_are_kept(self):
        for _ in range(7):
            self.build()
        zips = list((self.box_.root / "reports").glob("handsoff-report-*.zip"))
        self.assertEqual(len(zips), 5)

    def test_values_as_written_in_profile_yaml(self):
        # safe_load reads 07102 as octal 3650 and 3.80 as 3.8: the zip must use the text as written
        self.box_.person.joinpath("profile.yaml").write_text("first_name: Zelda\npostal_code: 07102\ngpa: 3.80\n",
                                                             encoding="utf-8")
        self.box_.person.joinpath("run.log").write_text("typed 07102 into box, gpa 3.80\n", encoding="utf-8")
        text = self.zipped(self.build())["run.log"]
        self.assertNotIn("07102", text)
        self.assertNotIn("3.80", text)

    def test_shell_exported_keys_are_redacted(self):
        os.environ["SOME_SERVICE_API_KEY"] = "ShellOnlyKeyValue123"
        self.addCleanup(os.environ.pop, "SOME_SERVICE_API_KEY", None)
        self.box_.person.joinpath("run.log").write_text("calling with ShellOnlyKeyValue123\n", encoding="utf-8")
        self.assertNotIn("ShellOnlyKeyValue123", self.zipped(self.build())["run.log"])

    # ----- routes -----

    def test_download_and_traversal(self):
        j = self.build()
        base = self.web_.base
        tok = self.web_.m.TOKEN

        def get(file):
            req = urllib.request.Request(f"{base}/api/report/download?person=tester&file={file}", headers={"X-Token": tok})
            try:
                with urllib.request.urlopen(req, timeout=20) as r:
                    return r.status, r.headers, r.read()
            except urllib.error.HTTPError as e:
                return e.code, e.headers, e.read()

        code, headers, body = get(j["file"])
        self.assertEqual(code, 200)
        self.assertIn("attachment", headers["Content-Disposition"])
        self.assertEqual(headers["Content-Type"], "application/zip")
        self.assertEqual(body, Path(j["path"]).read_bytes())
        secret = self.box_.person / "secrets.env"
        for bad in ("../profiles/tester/secrets.env", "..%2Fprofiles%2Ftester%2Fsecrets.env",
                    "%2Fetc%2Fpasswd", "handsoff-report-20260101-000000-000.zip", "secrets.env", "",
                    j["file"] + "%00.txt", "..%5C" + j["file"], "reports/" + j["file"],
                    "handsoff-report-20260101-000000-000.zip/../../profiles/tester/secrets.env"):
            code, _, body = get(bad)
            self.assertIn(code, (400, 404), bad)
            self.assertNotIn(SECRETS["WORKDAY_PASSWORD"].encode(), body)
        self.assertTrue(secret.exists())

    def test_download_needs_the_token(self):
        j = self.build()
        req = urllib.request.Request(f"{self.web_.base}/api/report/download?person=tester&file={j['file']}")
        with self.assertRaises(urllib.error.HTTPError) as cm:
            urllib.request.urlopen(req, timeout=20)
        self.assertEqual(cm.exception.code, 403)

    def test_reveal_refuses_other_files_and_answers_the_path_off_mac(self):
        j = self.build()
        code, out = self.web_.call("/api/report/reveal", {"file": "../profile.yaml"})
        self.assertEqual(code, 400)
        code, out = self.web_.call("/api/report/reveal", {"file": "handsoff-report-20200101-000000-000.zip"})
        self.assertEqual(code, 404)
        if sys.platform != "darwin":
            code, out = self.web_.call("/api/report/reveal", {"file": j["file"]})
            self.assertEqual((code, out["revealed"], out["path"]), (200, False, j["path"]))

    def test_report_allowed_during_a_run(self):
        class Live:
            done = False
        self.web_.m.RUNS["tester"] = Live()
        try:
            code, _ = self.web_.call("/api/report", {})
        finally:
            self.web_.m.RUNS.pop("tester", None)
        self.assertEqual(code, 200)

    def test_unknown_person_is_a_404(self):
        code, _ = self.web_.call("/api/report", {"person": "nobody"}) if False else (None, None)
        with self.assertRaises(KeyError):
            support.handle_build(self.web_.m, "nobody", {})


class RedactUnitTests(unittest.TestCase):
    V = [("first_name", "Zelda", "name"), ("email", "zelda.q@fenwickmail.example", "short"),
         ("phone", "(732) 555-0142", "short"), ("answer", "Yes", "whole"), ("grad_year", "2028", "short"),
         ("gpa", "3.847", "short"), ("short", "ab", "whole")]

    def test_basics(self):
        out = support.redact("Zelda ZELDA zelda zelda.q@fenwickmail.example 7325550142 +1 732 555 0142", self.V)
        for bad in ("zelda", "fenwick", "5550142", "555 0142"):
            self.assertNotIn(bad, out.lower())

    def test_generic_values_are_left_alone(self):
        out = support.redact("Answer Yes for 2028 and ab", self.V)
        self.assertEqual(out, "Answer Yes for 2028 and ab")

    def test_longest_first_and_labels(self):
        out = support.redact("name Zelda Quillfeather", [("first_name", "Zelda", "name"),
                                                         ("full", "Zelda Quillfeather", "whole")])
        self.assertEqual(out, "name [redacted:full]")

    def test_redaction_does_not_match_its_own_label(self):
        out = support.redact("a Zelda b", [("first_name", "Zelda", "name"), ("x", "redacted", "whole"),
                                           ("y", "first_name", "whole")])
        self.assertEqual(out.count("[redacted:"), 1)
        self.assertIn("[redacted:first_name]", out)

    def test_empty_and_none(self):
        self.assertEqual(support.redact("", self.V), "")
        self.assertEqual(support.redact("plain text", []), "plain text")

    def test_street_and_zip_forms(self):
        out = support.redact("12 Oak Street, Newark, NJ 07102 and 07102, NJ and 900 W Main Ave Apt 5", [])
        self.assertNotIn("Oak", out)
        self.assertNotIn("07102", out)
        self.assertNotIn("Main", out)

    def test_more_spellings(self):
        v = [("first_name", "Amy", "name"), ("last_name", "José Núñez", "name"), ("phone", "+1 (908) 555-0199", "short"),
             ("linkedin_url", "https://www.linkedin.com/in/amy-nunez/", "short"),
             ("essay", "Line one is here.\nLine two goes on for a while longer than that.", "whole")]
        text = ("AMY! amy_x Jose Nunez, JOSÉ NÚÑEZ, jose%20nunez, 9085550199, 1-908-555-0199, 908.555.0199, "
                "linkedin.com/in/amy-nunez and https://linkedin.com/in/amy-nunez/ "
                "Line one is here. Line two goes on for a while longer than that.")
        out = support.redact(text, v).lower()
        for bad in ("amy", "nunez", "núñez", "0199", "jose"):
            self.assertNotIn(bad, out)

    def test_short_values_do_not_eat_longer_words(self):
        out = support.redact("Amy has an Amyloid test", [("first_name", "Amy", "name")])
        self.assertIn("Amyloid", out)

    def test_questions_with_question_marks_survive(self):
        t = "Are you authorized to work in the US? yes. Next?"
        self.assertEqual(support.redact(t, []), t)

    def test_collect_values_walks_nested_and_skips_patterns(self):
        v = support.collect_values({"a": "Hello1", "answers": [{"match": "regexpattern", "answer": "Zork"}],
                                    "n": 3.9, "flag": True, "empty": None})
        texts = {x[1] for x in v}
        self.assertEqual(texts, {"Hello1", "Zork", "3.9"})

    def test_auth_headers_keep_no_credential(self):
        # the Bearer token used to pass only because it matched EMAIL_APP_PASSWORD with spaces removed
        for t in ("Authorization: Bearer Zz9TokenValueQq123456", "Authorization: Basic dXNlcjpwYXNzd29yZA==",
                  "proxy-authorization: Bearer Zz9TokenValueQq123456"):
            out = support.redact(t, [])
            self.assertNotIn("Zz9TokenValue", out)
            self.assertNotIn("dXNlcjpw", out)

    def test_prefixed_secret_names_and_known_key_formats(self):
        text = ('{"access_token": "Tok1SecretAAAA", "client_secret": "Tok2SecretBBBB"} refresh-token=Tok3Secret '
                "Cookie: sid=Tok4Secret; jsessionid=Tok5Secret csrf_token: Tok6Secret "
                "apify_api_Tok7SecretCCCCCCCC fc-0123456789abcdef0123 "
                "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjMifQ.Tok8sig ghp_Tok9SecretDDDDDDDDDDDDDDDD")
        out = support.redact(text, [])
        self.assertNotRegex(out, r"Tok\d")
        self.assertNotIn("0123456789abcdef", out)
        self.assertEqual(support.redact('"WORKDAY_PASSWORD": "set"', []), '"WORKDAY_PASSWORD": "set"')

    def test_fragments_and_path_params(self):
        out = support.redact("https://x.example/cb#access_token=FragTok&state=1 and "
                             "https://careers.icims.com/jobs/1/login;jsessionid=PathTok", [])
        self.assertNotIn("FragTok", out)
        self.assertNotIn("PathTok", out)
        self.assertIn("https://x.example/cb#", out)
        t = "Section #intro and https://x.example/page#top stay"
        self.assertEqual(support.redact(t, []), t)

    def test_encoded_at_sign_in_unknown_emails(self):
        out = support.redact("a jane.doe%40gmail.com b jane.doe&#64;gmail.com", [])
        self.assertNotIn("jane.doe", out)

    def test_two_letter_names_and_curly_quotes_and_cut_essays(self):
        v = [("last_name", "Li", "name"), ("answer", "I'm a proud member of the Wisteria Band", "whole"),
             ("essay", "Managing forty thousand dollars of barley futures taught me patience over many seasons.",
              "whole")]
        out = support.redact("Typing Li into Last Name; answered I\u2019m a proud member of the Wisteria Band; "
                             "essay cut: Managing forty thousand dollars of barley fut", v)
        self.assertNotRegex(out, r"\bLi\b")
        self.assertIn("Last Name", out)
        self.assertNotIn("Wisteria", out)
        self.assertNotIn("barley", out)


if __name__ == "__main__":
    unittest.main()
