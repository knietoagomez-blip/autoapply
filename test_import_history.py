"""Fix A2: importer, Gmail sync and tracker_review respect application history. Synthetic rows only."""
import csv
import io
import json, tempfile, unittest
from datetime import date
from contextlib import redirect_stdout
from pathlib import Path
import csvstore, protect
import email_integration as email
import importer
WD = "https://acme.wd1.myworkdayjobs.com/en-US/Campus/job/New-York/Summer-Analyst_{}"
TITLE = "2027 Summer Analyst - Credit"


def r(firm="Acme Capital", title=TITLE, url="", status="new", **extra):
    d = {c: "" for c in csvstore.COLS}
    d.update(firm=firm, title=title, url=url, status=status, approved_at="")
    d.update(extra)
    return d


def li(n):
    return f"https://www.linkedin.com/jobs/view/{n}"


TODAY = date(2026, 11, 26)


def run_plan(table, existing, actions=None):
    return importer.plan(table[0], table[1:], actions=actions, existing=existing, source="mine.csv", today=TODAY)


HEAD = ["Company", "Job title", "Location", "URL", "Date applied", "Status", "Comments"]


class ImporterTests(unittest.TestCase):
    def existing(self, status, **extra):
        return [r(url="https://acme.example/jobs/1", status=status, **extra)]

    def test_rejected_line_sets_outcome_on_unsent_row_and_skips_it(self):
        ex = self.existing("new")
        p = run_plan([HEAD, ["Acme Capital", TITLE, "", "https://acme.example/jobs/1", "", "Rejected", ""]], ex)
        self.assertEqual(p["counts"]["update"], 1)
        row = next(x for x in p["rows"] if x["url"] == "https://acme.example/jobs/1")
        self.assertEqual((row["status"], row["outcome"]), ("skipped", "rejected"))

    def test_rejected_line_sets_outcome_but_keeps_sent_status(self):
        ex = self.existing("submitted")
        p = run_plan([HEAD, ["Acme Capital", TITLE, "", "https://acme.example/jobs/1", "", "Rejected", ""]], ex)
        row = p["rows"][0]
        self.assertEqual((row["status"], row["outcome"]), ("submitted", "rejected"))

    def test_ghosted_line_does_not_set_outcome(self):
        ex = self.existing("new")
        p = run_plan([HEAD, ["Acme Capital", TITLE, "", "https://acme.example/jobs/1", "", "Ghosted", ""]], ex)
        row = p["rows"][0]
        self.assertEqual(row["status"], "skipped")
        self.assertNotEqual(row.get("outcome"), "rejected")

    def test_submitted_line_keeps_rejected_outcome(self):
        ex = self.existing("skipped", outcome="rejected")
        p = run_plan([HEAD, ["Acme Capital", TITLE, "", "https://acme.example/jobs/1", "", "Applied", ""]], ex)
        self.assertEqual(p["rows"][0]["outcome"], "rejected")

    def test_submitted_and_interviewing_rows_preserved_on_skip_line(self):
        for status in ("submitted", "submitted?", "check"):
            ex = self.existing(status)
            p = run_plan([HEAD, ["Acme Capital", TITLE, "", "https://acme.example/jobs/1", "", "Ghosted", ""]], ex)
            self.assertEqual(p["rows"][0]["status"], status)
        ex = self.existing("submitted", interviewing="yes")
        p = run_plan([HEAD, ["Acme Capital", TITLE, "", "https://acme.example/jobs/1", "", "Interviewing", ""]], ex)
        self.assertEqual((p["rows"][0]["status"], p["rows"][0]["interviewing"]), ("submitted", "yes"))

    def test_skipped_row_stays_skipped_on_skip_line(self):
        ex = self.existing("skipped")
        p = run_plan([HEAD, ["Acme Capital", TITLE, "", "https://acme.example/jobs/1", "", "Ghosted", ""]], ex)
        self.assertEqual(p["rows"][0]["status"], "skipped")

    def test_ambiguous_multi_location_changes_nothing(self):
        ex = [r(url=WD.format("R20001"), status="new", location="New York, NY"),
              r(url=WD.format("R20002").replace("New-York", "Chicago"), status="new", location="Chicago, IL")]
        before = [dict(x) for x in ex]
        p = run_plan([HEAD, ["Acme Capital", TITLE, "", "", "", "Applied", ""]], ex)
        self.assertEqual(p["counts"]["ambiguous"], 1)
        self.assertEqual(p["counts"]["add"], 0)
        self.assertEqual(p["items"][0]["result"], "ambiguous")
        self.assertIn("pick by hand", p["items"][0]["why"])
        self.assertEqual(p["rows"], before)

    def test_single_possible_match_still_updates(self):
        ex = [r(url="https://acme.example/jobs/1", status="new", location="New York, NY")]
        p = run_plan([HEAD, ["Acme Capital", TITLE, "New York, NY", "", "", "Applied", ""]], ex)
        self.assertEqual(p["counts"]["update"], 1)
        self.assertEqual(p["rows"][0]["status"], "submitted")

    def test_location_given_picks_one_of_two(self):
        ex = [r(url="https://acme.example/jobs/ny", status="new", location="New York, NY"),
              r(url="https://acme.example/jobs/ch", status="new", location="Chicago, IL")]
        p = run_plan([HEAD, ["Acme Capital", TITLE, "Chicago, IL", "", "", "Applied", ""]], ex)
        self.assertEqual(p["counts"]["ambiguous"], 0)
        self.assertEqual([x["status"] for x in p["rows"][:2]], ["new", "submitted"])
        self.assertEqual(len(p["rows"]), 2)


class ReviewAndImportConsistencyTests(unittest.TestCase):
    def review(self, status, outcome, **extra):
        import tracker_review
        rows = [r(url="https://acme.example/jobs/1", status=status, location="New York, NY", **extra)]
        conf = [{"firm": "Acme Capital", "title": TITLE, "location": "New York, NY", "date": "2026-10-20",
                 "outcome": outcome}]
        return [p for p in tracker_review.review(rows, conf, gated=False) if p["sure"] == "yes"]

    def test_rejection_on_sent_row_keeps_status_sets_outcome(self):
        for st in ("submitted", "submitted?", "check"):
            got = self.review(st, "rejected")
            self.assertEqual((got[0]["proposed"], got[0]["outcome"]), (st, "rejected"))

    def test_closed_and_withdrawn_set_no_outcome(self):
        for word in ("closed", "withdrawn"):
            got = self.review("new", word)
            self.assertEqual((got[0]["proposed"], got[0]["outcome"]), ("skipped", ""))
        self.assertEqual(self.review("submitted", "closed"), [])

    def test_real_rejection_wording_sets_outcome(self):
        for word in ("Declined", "not selected", "not moving forward", "unsuccessful", "turned down"):
            got = self.review("new", word)
            self.assertEqual(got[0]["outcome"], "rejected", word)

    def test_import_updates_every_same_job_row(self):
        a = r(url=WD.format("R40001"), status="new")
        b = r(url="https://acme.wd1.myworkdayjobs.com/Other/job/Boston/Summer-Analyst_R40001", status="skipped")
        c = r(url=WD.format("R40001"), status="submitted")
        p = run_plan([HEAD, ["Acme Capital", TITLE, "", WD.format("R40001"), "", "Rejected", ""]], [a, b, c])
        rows = {x["url"]: x for x in p["rows"]}
        self.assertEqual(rows[a["url"]]["outcome"], "rejected")
        self.assertEqual(rows[b["url"]]["outcome"], "rejected")
        self.assertEqual(rows[c["url"]]["status"], "submitted")
        self.assertEqual(len(p["rows"]), 3)

    def test_unmatched_rejected_line_adds_nothing(self):
        p = run_plan([HEAD, ["Zeta Co", "Other Role", "", "", "", "Rejected", ""]], [r(url=li(4400000001))])
        self.assertEqual(p["counts"]["add"], 0)
        self.assertEqual(len(p["rows"]), 1)


class FakeWeb:
    def __init__(self, folder, rows):
        self._folder, self.rows = folder, rows
        self.saved_user_cols = None

    def folder(self, name): return self._folder
    def tracker_file(self, name): return self._folder / "tracker.csv"
    def load_rows(self, path): return self.rows
    def save_rows(self, rows, path, user_cols=False):
        self.rows, self.saved_user_cols = rows, user_cols


class EmailMatchTests(unittest.TestCase):
    def accept(self, rows, company, role, kind="interview"):
        with tempfile.TemporaryDirectory() as d:
            web = FakeWeb(Path(d), rows)
            item = {"id": "one", "company": company, "role": role, "type": kind, "when": "Dec 3, 2026 at 2:30 PM ET",
                    "source": "x", "confidence": .95, "provider": "gmail"}
            (Path(d) / "email_suggestions.json").write_text(json.dumps([item]))
            email.review(web, "person", {"id": "one", "action": "accept"})
            self.assertTrue((Path(d) / "email_events.json").exists())  # event kept whatever the match
            return web

    def rows(self):
        return [r(firm="Acme Capital", title="Credit Summer Analyst", url="https://x.example/1", my_notes=""),
                r(firm="Acme Capital", title="Equity Research Summer Analyst", url="https://x.example/2", my_notes=""),
                r(firm="Beta Partners", title="Credit Summer Analyst", url="https://x.example/3", my_notes="")]

    def test_attaches_to_the_matching_role_not_the_first_row(self):
        web = self.accept(self.rows(), "Acme Capital", "Equity Research Summer Analyst")
        self.assertEqual(web.rows[0]["my_notes"], "")
        self.assertIn("Email interview", web.rows[1]["my_notes"])
        self.assertEqual(web.rows[1]["interviewing"], "yes")
        self.assertEqual(web.rows[2]["my_notes"], "")
        self.assertTrue(web.saved_user_cols)

    def test_no_row_for_other_role_at_same_firm(self):
        web = self.accept(self.rows(), "Acme Capital", "Treasury Analyst")
        self.assertTrue(all(not x["my_notes"] for x in web.rows))

    def test_ambiguous_attaches_to_none(self):
        rows = [r(firm="Acme Capital", title="Summer Analyst - Credit NYC", url="https://x.example/1", my_notes=""),
                r(firm="Acme Capital", title="Summer Analyst - Credit London", url="https://x.example/2", my_notes="")]
        web = self.accept(rows, "Acme Capital", "Credit Summer Analyst")
        self.assertTrue(all(not x["my_notes"] and not x.get("interviewing") for x in web.rows))

    def test_exact_title_wins_among_several(self):
        rows = [r(firm="Acme Capital", title="Credit Summer Analyst Program", url="https://x.example/1", my_notes=""),
                r(firm="Acme Capital", title="Credit Summer Analyst", url="https://x.example/2", my_notes="")]
        web = self.accept(rows, "Acme Capital", "Credit Summer Analyst")
        self.assertEqual(web.rows[0]["my_notes"], "")
        self.assertIn("Email interview", web.rows[1]["my_notes"])

    def test_tie_does_not_prefer_sent_row(self):
        rows = [r(firm="Acme Capital", title="Credit Summer Analyst NYC", url="https://x.example/1", my_notes=""),
                r(firm="Acme Capital", title="Credit Summer Analyst London", status="submitted",
                  url="https://x.example/2", my_notes="")]
        web = self.accept(rows, "Acme Capital", "Credit Summer Analyst")
        self.assertTrue(all(not x["my_notes"] for x in web.rows))

    def test_no_role_attaches_to_nothing_even_with_one_row(self):
        rows = [r(firm="Acme Capital", title="Credit Summer Analyst", url="https://x.example/1", my_notes="")]
        web = self.accept(rows, "Acme Capital", "")
        self.assertTrue(all(not x["my_notes"] for x in web.rows))

    def test_two_exact_titles_attach_to_none(self):
        rows = [r(firm="Acme Capital", title="Credit Summer Analyst", url="https://x.example/1", my_notes=""),
                r(firm="Acme Capital", title="Credit Summer Analyst", url="https://x.example/2", my_notes="")]
        web = self.accept(rows, "Acme Capital", "Credit Summer Analyst")
        self.assertTrue(all(not x["my_notes"] for x in web.rows))

    def test_other_firm_never_matches(self):
        web = self.accept(self.rows(), "Gamma Holdings", "Credit Summer Analyst")
        self.assertTrue(all(not x["my_notes"] for x in web.rows))


class TrackerReviewSaveTests(unittest.TestCase):
    """tracker_review.main --apply on a throwaway profile, in this process."""

    def test_sure_rejected_match_sets_outcome_and_keeps_it_after_save(self):
        import tracker_review
        proposals = tracker_review.review(
            [r(url="https://acme.example/jobs/1", location="New York, NY")],
            [{"firm": "Acme Capital", "title": TITLE, "location": "New York, NY", "date": "2026-10-20",
              "outcome": "rejected"}], gated=False)
        sure = [p for p in proposals if p["sure"] == "yes"]
        self.assertEqual(len(sure), 1)
        self.assertEqual((sure[0]["proposed"], sure[0]["outcome"]), ("skipped", "rejected"))
        self.assertIn("rejected", sure[0]["note"])

    def test_apply_end_to_end_keeps_outcome_on_disk(self):
        import shutil
        import subprocess
        import sys
        repo = Path(__file__).resolve().parent
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            for f in repo.glob("*.py"):
                shutil.copy(f, root / f.name)
            shutil.copy(repo / "firms.yaml", root / "firms.yaml")
            person = root / "profiles" / "tester"
            person.mkdir(parents=True)
            (person / "profile.yaml").write_text("first_name: Test\n")
            with (person / "tracker.csv").open("w", newline="", encoding="utf-8") as fh:
                w = csv.DictWriter(fh, fieldnames=csvstore.COLS)
                w.writeheader()
                w.writerow({c: r(url="https://acme.example/jobs/1", location="New York, NY").get(c, "") for c in csvstore.COLS})
            (root / "confirmed.csv").write_text(
                "firm,title,location,date,outcome\nAcme Capital,%s,\"New York, NY\",2026-10-20,rejected\n" % TITLE)
            res = subprocess.run([sys.executable, "-B", "tracker_review.py", "--profile", "tester",
                                  "--confirmed", "confirmed.csv", "--apply"], cwd=root,
                                 capture_output=True, text=True, timeout=60)
            self.assertEqual(res.returncode, 0, res.stderr)
            got = csvstore.load_rows(person / "tracker.csv")[0]
            self.assertEqual((got["status"], got["outcome"]), ("skipped", "rejected"))
            self.assertIn("rejected", got["notes"])

    def test_outcome_survives_save_with_user_cols(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "tracker.csv"
            fields = csvstore.COLS + ["approved_at", "outcome"]
            with f.open("w", newline="", encoding="utf-8") as fh:
                w = csv.DictWriter(fh, fieldnames=fields)
                w.writeheader()
                w.writerow({**r(url="https://acme.example/jobs/1"), "outcome": ""})
            rows = csvstore.load_rows(f)
            rows[0]["status"], rows[0]["outcome"] = "skipped", "rejected"
            csvstore.save_rows(rows, f, user_cols=True)
            got = csvstore.load_rows(f)[0]
            self.assertEqual((got["status"], got["outcome"]), ("skipped", "rejected"))



class ImportHistoryFollowUpTests(unittest.TestCase):
    def test_import_rejected_outcome_whatever_action_picked(self):
        ex = [r(url="https://acme.example/jobs/1", status="new")]
        for action in ("submitted", "interviewing", "skip"):
            p = run_plan([HEAD, ["Acme Capital", TITLE, "", "https://acme.example/jobs/1", "", "Rejected", ""]],
                         [dict(x) for x in ex], actions={"Rejected": action})
            row = p["rows"][0]
            self.assertEqual(row["outcome"], "rejected", action)
        sent = [r(url="https://acme.example/jobs/1", status="check")]
        p = run_plan([HEAD, ["Acme Capital", TITLE, "", "https://acme.example/jobs/1", "", "Rejected", ""]],
                     sent, actions={"Rejected": "submitted"})
        self.assertEqual((p["rows"][0]["status"], p["rows"][0]["outcome"]), ("check", "rejected"))

    def test_import_duplicate_rejected_line_marks_earlier_lines_rows(self):
        ex = [r(url="https://acme.example/jobs/1", status="submitted")]
        p = run_plan([HEAD,
                      ["Acme Capital", TITLE, "", "https://acme.example/jobs/1", "", "Applied", ""],
                      ["Acme Capital", TITLE, "", "https://acme.example/jobs/1", "", "Rejected", ""]], ex)
        self.assertEqual(p["items"][1]["result"], "update")  # the rejection counts as an update
        self.assertEqual((p["rows"][0]["status"], p["rows"][0]["outcome"]), ("submitted", "rejected"))

    def test_import_not_rejected_wording_sets_no_outcome(self):
        ex = [r(url="https://acme.example/jobs/1", status="new")]
        p = run_plan([HEAD, ["Acme Capital", TITLE, "", "https://acme.example/jobs/1", "", "not rejected", ""]],
                     ex, actions={"not rejected": "submitted"})
        self.assertEqual(p["rows"][0].get("outcome", ""), "")

    def test_review_non_rejection_keeps_old_behaviour_and_rejection_keeps_sent(self):
        import tracker_review
        def go(status, outcome):
            rows = [r(url="https://acme.example/jobs/1", status=status, location="New York, NY")]
            conf = [{"firm": "Acme Capital", "title": TITLE, "location": "New York, NY", "date": "2026-10-20",
                     "outcome": outcome}]
            return [p for p in tracker_review.review(rows, conf, gated=False) if p["sure"] == "yes"]
        self.assertEqual(go("check", "applied")[0]["proposed"], "submitted")  # as before this diff
        self.assertEqual(go("new", "Turned down")[0]["proposed"], "skipped")
        got = go("submitted?", "Not selected")
        self.assertEqual((got[0]["proposed"], got[0]["outcome"]), ("submitted?", "rejected"))
        self.assertEqual(go("new", "not rejected")[0]["proposed"], "submitted")

    def test_two_requisitions_in_one_file_are_not_duplicates(self):
        ex = [r(url=WD.format("R60001"), status="new"), r(url=WD.format("R60002"), status="new")]
        p = run_plan([HEAD,
                      ["Acme Capital", TITLE, "", WD.format("R60001"), "", "Applied", ""],
                      ["Acme Capital", TITLE, "", WD.format("R60002"), "", "Rejected", ""]], ex)
        self.assertEqual(p["counts"]["duplicate"], 0)
        rows = {x["url"]: x for x in p["rows"]}
        self.assertEqual(rows[WD.format("R60001")].get("outcome", ""), "")
        self.assertEqual(rows[WD.format("R60002")]["outcome"], "rejected")
        self.assertEqual(rows[WD.format("R60001")]["status"], "submitted")

    def test_two_new_links_same_title_both_added(self):
        p = run_plan([HEAD,
                      ["Zeta Co", "Summer Analyst", "", "https://zeta.example/a", "", "Applied", ""],
                      ["Zeta Co", "Summer Analyst", "", "https://zeta.example/b", "", "Applied", ""]], [])
        self.assertEqual((p["counts"]["add"], p["counts"]["duplicate"]), (2, 0))
        self.assertEqual(len(p["rows"]), 2)

    def test_duplicate_rejection_reaches_row_added_by_earlier_line(self):
        p = run_plan([HEAD,
                      ["Zeta Co", "Summer Analyst", "", "https://zeta.example/a", "", "Applied", ""],
                      ["Zeta Co", "Summer Analyst", "", "https://zeta.example/a", "", "Rejected", ""]], [])
        self.assertEqual((p["counts"]["add"], p["counts"]["update"]), (1, 1))
        self.assertEqual(len(p["rows"]), 1)
        self.assertEqual((p["rows"][0]["status"], p["rows"][0]["outcome"]), ("submitted", "rejected"))

    def test_duplicate_rejection_without_links_reaches_added_row(self):
        p = run_plan([HEAD,
                      ["Zeta Co", "Summer Analyst", "NYC", "", "", "Applied", ""],
                      ["Zeta Co", "Summer Analyst", "NYC", "", "", "Rejected", ""]], [])
        self.assertEqual(len(p["rows"]), 1)
        self.assertEqual(p["rows"][0]["outcome"], "rejected")
        self.assertEqual(p["counts"]["update"], 1)

    def test_duplicate_rejection_counts_as_update_for_existing_row(self):
        ex = [r(url="https://acme.example/jobs/1", status="submitted", outcome="")]
        p = run_plan([HEAD,
                      ["Acme Capital", TITLE, "", "https://acme.example/jobs/1", "", "Applied", ""],
                      ["Acme Capital", TITLE, "", "https://acme.example/jobs/1", "", "Rejected", ""]], ex)
        self.assertEqual(p["items"][1]["result"], "update")
        self.assertGreaterEqual(p["counts"]["update"], 1)

    def test_negated_status_is_not_a_skip_or_rejection(self):
        for word in ("not rejected", "never rejected", "no rejection yet"):
            self.assertEqual(importer.status_action(word)[0], "submitted", word)
            self.assertFalse(importer.status_rejected(word), word)
        for word in ("Rejected", "Interview - rejected", "not selected", "Declined"):
            self.assertEqual(importer.status_action(word)[0], "skip", word)
            self.assertTrue(importer.status_rejected(word), word)

    def test_recorded_notes_read_as_rejections_by_protect(self):
        self.assertTrue(protect.machine_note_rejects("applied 2026-10-20, rejected (confirmed by Gmail)"))
        self.assertTrue(protect.machine_note_rejects("applied 2026-10-20, Declined (confirmed by Gmail)"))
        self.assertTrue(protect.machine_note_rejects("imported from mine.csv (status: Rejected)"))
        self.assertFalse(protect.machine_note_rejects("confirmed by Gmail 2026-10-20"))
        self.assertTrue(protect.rejected(r(outcome="rejected")))
        p = run_plan([HEAD, ["Acme Capital", TITLE, "", "https://acme.example/jobs/1", "", "Rejected", ""]],
                     [r(url="https://acme.example/jobs/1")])
        self.assertTrue(protect.rejected(p["rows"][0]))


class A2FollowUp2Tests(unittest.TestCase):
    def test_possible_match_never_attaches_across_two_real_links(self):
        a, b = "https://acme.example/careers/role-a", "https://acme.example/careers/role-b"
        ex = [r(url=a, status="new", location="New York, NY")]
        p = run_plan([HEAD, ["Acme Capital", TITLE, "New York, NY", a, "", "Applied", ""],
                      ["Acme Capital", TITLE, "New York, NY", b, "", "Rejected", ""]], ex)
        self.assertEqual(p["items"][1]["result"], "ambiguous")
        self.assertNotEqual(p["rows"][0].get("outcome", ""), "rejected")

    def test_possible_match_not_taken_by_row_another_line_matched_as_same(self):
        a = "https://acme.example/careers/role-a"
        ex = [r(url=a, status="new")]
        p = run_plan([HEAD, ["Acme Capital", TITLE, "", a, "", "Applied", ""],
                      ["Acme Capital", TITLE, "", "", "", "Rejected", ""]], ex)
        self.assertEqual(p["items"][1]["result"], "ambiguous")
        self.assertNotEqual(p["rows"][0].get("outcome", ""), "rejected")

    def test_status_rejected_negations_and_own_refusals(self):
        for w in ("not been rejected", "has not been rejected", "hasn't been rejected", "not yet rejected",
                  "I turned down the offer", "I declined", "wasn't rejected"):
            self.assertFalse(importer.status_rejected(w), w)
        for w in ("Declined", "Rejected", "was rejected"):
            self.assertTrue(importer.status_rejected(w), w)

    def test_rejected_line_overridden_to_submitted_sets_outcome_on_new_row(self):
        p = run_plan([HEAD, ["Beta Partners", TITLE, "", "https://beta.example/j/1", "", "Rejected", ""]], [],
                     actions={"Rejected": "submitted"})
        self.assertEqual(p["items"][0]["result"], "add")
        self.assertEqual(p["rows"][-1]["outcome"], "rejected")

    def test_gmail_intern_level_must_agree(self):
        rows = [r(firm="Acme Capital", title="Credit Analyst", url="https://x.example/1")]
        self.assertIsNone(email._match_row(rows, "Acme Capital", "Credit Analyst Intern"))
        self.assertIsNone(email._match_row([r(firm="Acme Capital", title="Credit Analyst Intern", url="u")],
                                           "Acme Capital", "Credit Analyst"))
        self.assertIsNotNone(email._match_row([r(firm="Acme Capital", title="Credit Analyst Internship", url="u")],
                                              "Acme Capital", "Credit Analyst Intern"))

    def test_apply_keeps_web_edit_made_between_load_and_save(self):
        import tracker_review, paths
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "tracker.csv"
            fields = csvstore.COLS + ["approved_at", "outcome", "my_notes", "favorite"]
            with f.open("w", newline="", encoding="utf-8") as fh:
                w = csv.DictWriter(fh, fieldnames=fields)
                w.writeheader()
                w.writerow({**r(url="https://acme.example/jobs/1", location="New York, NY"), "my_notes": "", "favorite": ""})
            conf = Path(d) / "c.csv"
            conf.write_text("firm,title,location,date,outcome\nAcme Capital,%s,\"New York, NY\",2026-10-20,rejected\n" % TITLE)
            real_review = tracker_review.review

            class P:  # a fake person pointing at the temp tracker
                tracker = f
                dir = Path(d)
                profile = Path(d) / "none.yaml"
                def run_holder(self): return None
            def review_then_web_edit(rows, confirmed, gated):
                out = real_review(rows, confirmed, gated)
                disk = csvstore.load_rows(f)
                disk[0]["my_notes"], disk[0]["favorite"] = "call Sam", "yes"
                csvstore.save_rows(disk, f, user_cols=True)
                return out
            old_active, old_review = paths.ACTIVE, tracker_review.review
            paths.ACTIVE, tracker_review.review = P(), review_then_web_edit
            try:
                tracker_review.main(["--confirmed", str(conf), "--apply"])
            finally:
                paths.ACTIVE, tracker_review.review = old_active, old_review
            got = csvstore.load_rows(f)[0]
            self.assertEqual((got["status"], got["outcome"]), ("skipped", "rejected"))
            self.assertEqual((got["my_notes"], got["favorite"]), ("call Sam", "yes"))


class A2Round3Tests(unittest.TestCase):
    def test_linkless_rejected_before_same_link_line_is_order_independent(self):
        a = "https://acme.example/careers/role-a"
        ex = [r(url=a, status="new")]
        p = run_plan([HEAD, ["Acme Capital", TITLE, "", "", "", "Rejected", ""],
                      ["Acme Capital", TITLE, "", a, "", "Applied", ""]], ex)
        self.assertEqual(p["items"][0]["result"], "ambiguous")
        self.assertNotEqual(p["rows"][0].get("outcome", ""), "rejected")
        self.assertEqual(p["items"][1]["result"], "update")

    def test_protect_negation_across_words(self):
        import protect
        for w in ("imported (status: has not been rejected on 2026-10-20)", "was not yet rejected",
                  "hasn't been rejected on 2026-10-20"):
            self.assertFalse(protect.machine_note_rejects(w), w)
            self.assertFalse(protect.my_note_rejects(w), w)
        self.assertTrue(protect.machine_note_rejects("rejected on 2026-10-20"))
        self.assertTrue(protect.my_note_rejects("rejected on 2026-10-20"))

    def test_gmail_seniority_must_agree_both_ways(self):
        plain = [r(firm="Acme Capital", title="Credit Analyst", url="u1")]
        senior = [r(firm="Acme Capital", title="Senior Credit Analyst", url="u2")]
        self.assertIsNone(email._match_row(plain, "Acme Capital", "Senior Credit Analyst"))
        self.assertIsNone(email._match_row(senior, "Acme Capital", "Credit Analyst"))
        self.assertIsNone(email._match_row([r(firm="Acme Capital", title="Vice President, Credit", url="u")],
                                           "Acme Capital", "Credit"))
        self.assertIsNotNone(email._match_row(senior, "Acme Capital", "Senior Credit Analyst"))

    def _apply(self, status_on_disk, conf_outcome, initial="submitted"):
        import tracker_review, paths
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "tracker.csv"
            fields = csvstore.COLS + ["approved_at", "outcome"]
            with f.open("w", newline="", encoding="utf-8") as fh:
                w = csv.DictWriter(fh, fieldnames=fields)
                w.writeheader()
                w.writerow({**r(url="https://acme.example/jobs/1", location="New York, NY", status=initial),
                            "outcome": ""})
            conf = Path(d) / "c.csv"
            conf.write_text("firm,title,location,date,outcome\nAcme Capital,%s,\"New York, NY\",2026-10-20,%s\n"
                            % (TITLE, conf_outcome))
            real_review = tracker_review.review

            class P:
                tracker = f
                dir = Path(d)
                profile = Path(d) / "none.yaml"
                def run_holder(self): return None
            def review_then_edit(rows, confirmed, gated):
                out = real_review(rows, confirmed, gated)
                disk = csvstore.load_rows(f)
                disk[0]["status"], disk[0]["approved_at"] = status_on_disk, "2026-12-01"
                csvstore.save_rows(disk, f, user_cols=True)
                return out
            old_active, old_review = paths.ACTIVE, tracker_review.review
            paths.ACTIVE, tracker_review.review = P(), review_then_edit
            try:
                with redirect_stdout(io.StringIO()):
                    tracker_review.main(["--confirmed", str(conf), "--apply"])
            finally:
                paths.ACTIVE, tracker_review.review = old_active, old_review
            return csvstore.load_rows(f)[0]

    def test_outcome_only_proposal_does_not_replay_stale_status(self):
        got = self._apply("check", "rejected")
        self.assertEqual((got["status"], got["outcome"], got["approved_at"]), ("check", "rejected", "2026-12-01"))



class A2ClosingTests(unittest.TestCase):
    """Lead's closing fixes after round 3."""

    def test_linkedin_in_query_does_not_bypass_two_postings(self):
        ex = [r(url="https://acme.example/a", status="new")]
        p = run_plan([HEAD, ["Acme Capital", TITLE, "", "https://acme.example/b?source=linkedin.com", "", "Rejected", ""]], ex)
        self.assertEqual(p["items"][0]["result"], "ambiguous")
        self.assertEqual((p["rows"][0]["status"], p["rows"][0].get("outcome", "")), ("new", ""))
        self.assertTrue(importer._linkedin_host("https://www.linkedin.com/jobs/view/1"))
        self.assertFalse(importer._linkedin_host("https://acme.example/b?utm_source=linkedin.com"))

    def test_negation_span_does_not_swallow_a_real_rejection(self):
        for w in ("No response then rejected on 2026-10-20", "no idea why, rejected on 2026-10-20"):
            self.assertTrue(protect.machine_note_rejects(w), w)
            self.assertTrue(protect.my_note_rejects(w), w)
        for w in ("no rejection yet", "not rejected", "has not been rejected on 2026-10-20", "was not formally rejected"):
            self.assertFalse(protect.my_note_rejects(w), w)

    def test_importer_status_negation_matches_protect(self):
        self.assertTrue(importer.status_rejected("No response then rejected on 2026-10-20"))
        for w in ("not rejected", "has not been rejected", "hasn't been rejected", "I turned down the offer", "I declined"):
            self.assertFalse(importer.status_rejected(w), w)
        self.assertTrue(importer.status_rejected("Declined"))

    def test_gmail_staff_level(self):
        staff = [r(firm="Acme Capital", title="Staff Credit Analyst", url="u2")]
        self.assertIsNone(email._match_row(staff, "Acme Capital", "Credit Analyst"))

    def test_no_note_when_status_write_is_declined(self):
        got = A2Round3Tests._apply(self, "check", "rejected", initial="new")
        self.assertEqual(got["status"], "check")
        self.assertNotIn("confirmed by Gmail", got.get("notes", ""))

if __name__ == "__main__":
    unittest.main()
