"""M2: the inbox reader. Fictional emails (tests/fixtures/inbox/messages.json), fictional firms, example.com style addresses.

Rules under test: classify each kind; unique match only; auto-set only over a blank outcome or one HandsOff set itself;
a hand-set outcome is never overwritten; no downgrade; offer and "received" are suggestions; Undo; ledger caps and
permissions; the IMAP fallback opens INBOX read-only and fetches BODY.PEEK."""
import json
import os
import stat
import unittest
from pathlib import Path
from unittest.mock import patch

import assessment_dates
import inbox_outcomes as io_
import webext
from test_approval import Base, row, url

FIX = json.loads((Path(__file__).parent / "tests/fixtures/inbox/messages.json").read_text(encoding="utf-8"))


def msg(key, **over):
    m = {**FIX[key], **over}
    return (m["subject"], m["body"], m["sender"], m["received"], m["id"])


def sent_row(firm="Acme Capital", status="submitted", **extra):
    return row(firm, status, "", **extra)


class Mixin:
    def setup_web(self, rows, **kw):
        self.b = self.box(rows, setting=kw.pop("setting", ""))
        self.w = self.web(self.b)
        self.web_ = self.w.m
        self.name = "tester"

    def rows(self):
        blank = {"outcome": "", "interviewing": "", "my_notes": "", "favorite": ""}
        return {r["url"]: {**blank, **r} for r in self.web_.load_rows(self.web_.tracker_file(self.name))}

    def process(self, *msgs):
        return io_.process(self.web_, self.name, list(msgs))

    def ledger(self):
        return io_.load(self.web_.folder(self.name))

    def hand_set(self, u, outcome):
        self.web_.annotate(self.name, u, outcome=outcome)


class ClassifyTests(unittest.TestCase):
    def c(self, key):
        m = FIX[key]
        return io_.classify(m["subject"], m["body"], m["sender"], m["received"])

    def test_each_kind(self):
        for key, kind in (("offer", "offer"), ("rejected", "rejected"), ("superday", "superday"), ("first_round", "first_round"),
                          ("assessment", "assessment"), ("received", "received"), ("newsletter", None)):
            with self.subTest(key=key):
                self.assertEqual(self.c(key)["kind"], kind)

    def test_strength(self):
        self.assertEqual(self.c("rejected")["strength"], "strong")
        self.assertEqual(self.c("weak_rejected")["kind"], "rejected")
        self.assertEqual(self.c("weak_rejected")["strength"], "weak")  # subject says nothing about it

    def test_vendor_and_due_from_a_link(self):
        c = self.c("assessment")
        self.assertEqual((c["vendor"], c["due"], c["strength"]), ("HireVue", "2026-12-18", "strong"))

    def test_due_within_days_counts_from_the_received_date(self):
        c = self.c("assessment_rel")
        self.assertEqual((c["vendor"], c["due"]), ("Codility", "2026-12-12"))

    def test_precedence(self):
        text = "We are pleased to extend you an offer. Earlier you completed the online assessment. Unfortunately other roles closed."
        self.assertEqual(io_.classify("Your offer", text, "a@example.com")["kind"], "offer")
        self.assertEqual(io_.classify("Update", "Unfortunately we are not moving forward. Thanks for the first round interview.", "a@example.com")["kind"], "rejected")
        self.assertEqual(io_.classify("Superday", "The final round follows your first round interview.", "a@example.com")["kind"], "superday")

    def test_received_mail_that_promises_an_interview_is_only_received(self):
        self.assertEqual(self.c("received")["kind"], "received")


class MatchTests(Mixin, Base):
    def test_sender_name_domain_and_ats(self):
        self.setup_web([sent_row("Acme Capital"), sent_row("Birch Partners")])
        rows = list(self.rows().values())
        r, cands, _ = io_.match({**FIX["rejected"], "kind": "rejected"}, rows, self.web_.DATA_ROOT)
        self.assertEqual(r["firm"], "Acme Capital")
        # an ATS sender counts only when the firm name is in the subject or body
        r, _, _ = io_.match({**FIX["ats_rejected"], "kind": "rejected"}, rows, None)
        self.assertEqual(r["firm"], "Acme Capital")
        r, _, why = io_.match({**FIX["ats_other_firm"], "kind": "rejected"}, rows, None)
        self.assertIsNone(r)

    def test_only_sent_jobs_and_ambiguous_firm(self):
        self.setup_web([sent_row("Acme Capital", "new"), sent_row("Acme Capital", "skipped")])
        r, cands, _ = io_.match({**FIX["rejected"], "kind": "rejected"}, list(self.rows().values()), None)
        self.assertIsNone(r)
        self.assertEqual(cands, [])
        a, b = sent_row("Acme Capital"), sent_row("Acme Capital")
        a["url"], a["title"] = "https://example.com/a", "Investment Banking Summer Analyst"
        b["url"], b["title"] = "https://example.com/b", "Sales and Trading Summer Analyst"
        r, cands, _ = io_.match({**FIX["rejected"], "kind": "rejected"}, [a, b], None)
        self.assertIsNone(r)
        self.assertEqual(len(cands), 2)
        mail = {**FIX["rejected"], "body": FIX["rejected"]["body"] + " Your Sales and Trading application", "kind": "rejected"}
        r, _, _ = io_.match(mail, [a, b], None)
        self.assertEqual(r["url"], "https://example.com/b")

    def test_a_short_name_inside_a_longer_one_is_not_unique(self):
        a, b = sent_row("Acme"), sent_row("Acme Capital")
        r, _, _ = io_.match({**FIX["rejected"], "kind": "rejected"}, [a, b], None)
        self.assertEqual(r["firm"], "Acme Capital")


class AutoTests(Mixin, Base):
    def test_strong_unique_match_sets_the_outcome_and_the_ledger(self):
        self.setup_web([sent_row()])
        out = self.process(msg("rejected"))
        self.assertEqual(out, {"auto": 1, "suggested": 0})
        self.assertEqual(self.rows()[url("Acme Capital")]["outcome"], "rejected")
        e = self.ledger()["auto"][url("Acme Capital")]
        self.assertEqual((e["outcome"], e["prior"]), ("rejected", ""))
        self.assertEqual(oct(stat.S_IMODE(os.stat(self.web_.folder(self.name) / io_.NAME).st_mode)), "0o600")

    def test_first_round_also_sets_interviewing_only_when_blank(self):
        self.setup_web([sent_row()])
        self.process(msg("first_round"))
        r = self.rows()[url("Acme Capital")]
        self.assertEqual((r["outcome"], r["interviewing"]), ("first_round", "yes"))
        self.assertTrue(self.ledger()["auto"][url("Acme Capital")]["interviewing_set"])

    def test_hand_set_outcome_survives_and_the_email_becomes_a_suggestion(self):  # acceptance
        self.setup_web([sent_row(outcome="first_round")])
        out = self.process(msg("rejected"))
        self.assertEqual(out, {"auto": 0, "suggested": 1})
        self.assertEqual(self.rows()[url("Acme Capital")]["outcome"], "first_round")
        s = self.ledger()["suggestions"][0]
        self.assertEqual((s["kind"], s["url"]), ("rejected", url("Acme Capital")))

    def test_hand_set_survives_every_kind(self):
        for mine in ("assessment", "first_round", "superday", "offer", "rejected"):
            for key in ("rejected", "superday", "first_round", "assessment", "offer"):
                with self.subTest(mine=mine, email=key):
                    self.setup_web([sent_row(outcome=mine)])
                    self.process(msg(key))
                    self.assertEqual(self.rows()[url("Acme Capital")]["outcome"], mine)

    def test_a_value_set_by_a_person_after_ours_is_theirs(self):
        self.setup_web([sent_row()])
        self.process(msg("first_round"))
        self.hand_set(url("Acme Capital"), "assessment")  # the person changed it
        self.process(msg("superday", id="m-2"))
        self.assertEqual(self.rows()[url("Acme Capital")]["outcome"], "assessment")
        self.assertEqual(len(self.ledger()["suggestions"]), 1)

    def test_an_outcome_the_person_cleared_stays_blank(self):  # W2M review
        self.setup_web([sent_row()])
        self.process(msg("first_round"))
        self.hand_set(url("Acme Capital"), "")  # the person cleared HandsOff's value by hand
        self.process(msg("superday", id="m-2"))
        self.assertEqual(self.rows()[url("Acme Capital")]["outcome"], "")
        self.assertEqual(self.ledger()["suggestions"][0]["kind"], "superday")

    def test_a_hand_set_made_while_the_scan_reads_is_kept(self):  # W2M review: compare-and-set under web.LOCK
        self.setup_web([sent_row()])
        real = self.web_.load_rows

        def load_then_person_edits(path):
            rows = real(path)
            self.web_.load_rows = real
            self.hand_set(url("Acme Capital"), "first_round")  # lands after process() read the rows
            return rows
        self.web_.load_rows = load_then_person_edits
        out = self.process(msg("rejected"))
        self.assertEqual(out, {"auto": 0, "suggested": 1})
        self.assertEqual(self.rows()[url("Acme Capital")]["outcome"], "first_round")
        self.assertEqual(self.ledger()["auto"], {})

    def test_our_own_value_can_move_up_but_never_down(self):
        self.setup_web([sent_row()])
        self.process(msg("first_round"))
        self.process(msg("assessment", id="m-3"))  # lower: ignored
        self.assertEqual(self.rows()[url("Acme Capital")]["outcome"], "first_round")
        self.process(msg("superday"))
        self.assertEqual(self.rows()[url("Acme Capital")]["outcome"], "superday")
        self.process(msg("rejected"))
        self.assertEqual(self.rows()[url("Acme Capital")]["outcome"], "rejected")
        self.process(msg("superday", id="m-4"))  # nothing follows a rejection
        self.assertEqual(self.rows()[url("Acme Capital")]["outcome"], "rejected")

    def test_offer_and_received_are_only_suggestions(self):
        self.setup_web([sent_row("Acme Capital", "check")])
        out = self.process(msg("offer"), msg("received"))
        self.assertEqual(out, {"auto": 0, "suggested": 2})
        r = self.rows()[url("Acme Capital")]
        self.assertEqual((r["outcome"], r["status"]), ("", "check"))
        self.assertEqual({s["kind"] for s in self.ledger()["suggestions"]}, {"offer", "received"})

    def test_received_is_ignored_for_a_job_not_waiting_on_it(self):
        self.setup_web([sent_row("Acme Capital", "submitted")])
        self.assertEqual(self.process(msg("received")), {"auto": 0, "suggested": 0})

    def test_weak_wording_is_a_suggestion(self):
        self.setup_web([sent_row()])
        self.assertEqual(self.process(msg("weak_rejected")), {"auto": 0, "suggested": 1})
        self.assertEqual(self.rows()[url("Acme Capital")]["outcome"], "")

    def test_ambiguous_match_changes_nothing(self):
        a, b = sent_row("Acme Capital"), sent_row("Acme Capital")
        a["url"], b["url"] = "https://example.com/a", "https://example.com/b"
        self.setup_web([a, b])
        self.assertEqual(self.process(msg("rejected")), {"auto": 0, "suggested": 1})
        self.assertTrue(all(r["outcome"] == "" for r in self.rows().values()))
        self.assertEqual(len(self.ledger()["suggestions"][0]["candidates"]), 2)

    def test_switch_off_makes_everything_a_suggestion(self):
        self.setup_web([sent_row()])
        self.w.call("/api/prefs", {"inbox_auto": False})
        self.assertEqual(self.process(msg("rejected")), {"auto": 0, "suggested": 1})
        self.assertEqual(self.rows()[url("Acme Capital")]["outcome"], "")

    def test_a_message_is_read_once(self):
        self.setup_web([sent_row()])
        self.process(msg("rejected"))
        self.assertEqual(self.process(msg("rejected")), {"auto": 0, "suggested": 0})

    def test_assessment_due_date_goes_to_assessment_dates(self):
        self.setup_web([sent_row()])
        self.process(msg("assessment"))
        items = assessment_dates.load(self.web_.folder(self.name))["items"]
        self.assertEqual([(i["firm"], i["vendor"], i["due"], i["source"]) for i in items],
                         [("Acme Capital", "HireVue", "2026-12-18", "email")])
        self.assertEqual(self.rows()[url("Acme Capital")]["outcome"], "assessment")

    def test_ledger_caps(self):
        self.setup_web([sent_row()])
        many = [("x", "y", "n@example.com", "", f"id-{i}") for i in range(io_.SEEN_MAX + 50)]
        self.process(*many)
        self.assertEqual(len(self.ledger()["seen"]), io_.SEEN_MAX)
        self.assertEqual(self.ledger()["seen"][-1], f"id-{io_.SEEN_MAX + 49}")

    def test_tracker_other_columns_untouched(self):
        self.setup_web([sent_row(my_notes="mine", favorite="yes")])
        self.process(msg("rejected"))
        r = self.rows()[url("Acme Capital")]
        self.assertEqual((r["my_notes"], r["favorite"], r["status"]), ("mine", "yes", "submitted"))


class RoutesTests(Mixin, Base):
    def test_undo_restores_the_prior_value(self):
        self.setup_web([sent_row()])
        self.process(msg("first_round"))
        self.process(msg("superday"))
        got = self.w.call("/api/inbox")[1]
        self.assertEqual(len(got["auto_recent"]), 1)
        code, j = self.w.call("/api/inbox", {"id": got["auto_recent"][0]["id"], "action": "undo"})
        self.assertEqual(code, 200)
        self.assertEqual(self.rows()[url("Acme Capital")]["outcome"], "first_round")  # back to our earlier value
        self.assertEqual(j["auto_recent"][0]["outcome"], "first_round")
        code, j = self.w.call("/api/inbox", {"id": j["auto_recent"][0]["id"], "action": "undo"})
        r = self.rows()[url("Acme Capital")]
        self.assertEqual((r["outcome"], r["interviewing"]), ("", ""))
        self.assertEqual(j["auto_recent"], [])
        self.process(msg("rejected"))  # after an undo that job gets suggestions, not automatic changes
        self.assertEqual(self.rows()[url("Acme Capital")]["outcome"], "")

    def test_undo_refuses_when_the_cell_changed_since(self):
        self.setup_web([sent_row()])
        self.process(msg("rejected"))
        eid = self.w.call("/api/inbox")[1]["auto_recent"][0]["id"]
        self.hand_set(url("Acme Capital"), "offer")
        code, j = self.w.call("/api/inbox", {"id": eid, "action": "undo"})
        self.assertEqual(code, 409)
        self.assertEqual(self.rows()[url("Acme Capital")]["outcome"], "offer")

    def test_apply_and_dismiss(self):
        self.setup_web([sent_row(outcome="first_round")])
        self.process(msg("rejected"), msg("offer"))
        sugs = self.w.call("/api/inbox")[1]["suggestions"]
        by = {s["kind"]: s["id"] for s in sugs}
        self.assertEqual(self.w.call("/api/inbox", {"id": by["rejected"], "action": "apply"})[0], 200)
        r = self.rows()[url("Acme Capital")]
        self.assertEqual(r["outcome"], "rejected")
        self.assertNotIn(url("Acme Capital"), self.ledger()["auto"])  # now the person's own value
        j = self.w.call("/api/inbox", {"id": by["offer"], "action": "dismiss"})[1]
        self.assertEqual(j["suggestions"], [])
        self.assertEqual(self.w.call("/api/inbox", {"id": by["offer"], "action": "dismiss"})[0], 404)
        self.assertEqual(self.w.call("/api/inbox", {"id": "x", "action": "nope"})[0], 400)

    def test_apply_received_marks_submitted_and_picks_among_candidates(self):
        a, b = sent_row("Acme Capital", "check"), sent_row("Acme Capital", "manual")
        a["url"], b["url"] = "https://example.com/a", "https://example.com/b"
        self.setup_web([a, b])
        self.process(msg("received"))
        s = self.w.call("/api/inbox")[1]["suggestions"][0]
        self.assertEqual(self.w.call("/api/inbox", {"id": s["id"], "action": "apply"})[0], 400)  # which job?
        self.assertEqual(self.w.call("/api/inbox", {"id": s["id"], "action": "apply", "url": "https://example.com/zzz"})[0], 400)
        self.assertEqual(self.w.call("/api/inbox", {"id": s["id"], "action": "apply", "url": "https://example.com/b"})[0], 200)
        self.assertEqual(self.rows()["https://example.com/b"]["status"], "submitted")
        self.assertEqual(self.rows()["https://example.com/a"]["status"], "check")


class ScanAndImapTests(Mixin, Base):
    def test_scan_hands_messages_to_the_reader(self):
        import email_integration as ei
        self.setup_web([sent_row()])
        with patch.object(ei, "_load_token", lambda n, p: {"x": 1} if p == "gmail" else None), \
             patch.object(ei, "_access", lambda n, p: "tok"), \
             patch.object(ei, "_gmail_messages", lambda access, after: [msg("rejected")]):
            res = ei.scan(self.web_, self.name, {"days": 30})
        self.assertEqual(res["outcomes"], {"auto": 1, "suggested": 0})
        self.assertEqual(self.rows()[url("Acme Capital")]["outcome"], "rejected")

    def test_a_reader_error_never_breaks_the_scan(self):
        import email_integration as ei
        self.setup_web([sent_row()])
        with patch.object(ei, "_load_token", lambda n, p: {"x": 1} if p == "gmail" else None), \
             patch.object(ei, "_access", lambda n, p: "tok"), \
             patch.object(ei, "_gmail_messages", lambda access, after: [msg("rejected")]), \
             patch.object(io_, "process", side_effect=RuntimeError("boom")):
            res = ei.scan(self.web_, self.name, {"days": 30})
        self.assertEqual(res["outcomes"], {"auto": 0, "suggested": 0})

    def test_imap_is_read_only_and_peeks(self):
        self.setup_web([sent_row()])
        (self.web_.folder(self.name) / "secrets.env").write_text("EMAIL_APP_PASSWORD=abcd efgh\nEMAIL_ADDRESS=me@example.com\n")
        raw = (b"From: Acme Capital Recruiting <careers@acmecapital.example>\r\nSubject: Update on your application\r\n"
               b"Message-ID: <abc@example.com>\r\nDate: Mon, 7 Dec 2026 10:00:00 +0000\r\n\r\n"
               b"Unfortunately, we are not moving forward with your application.")
        calls = {}

        class Fake:
            def __init__(self, host): calls["host"] = host
            def login(self, u, p): calls["login"] = (u, p)
            def select(self, box, readonly=False): calls["select"] = (box, readonly)
            def search(self, *a): return "OK", [b"1"]
            def fetch(self, i, what): calls["fetch"] = what; return "OK", [(b"1", raw)]
            def logout(self): pass

        with patch.object(io_.imaplib, "IMAP4_SSL", Fake):
            msgs = io_.imap_messages(self.web_, self.name, 30)
        self.assertEqual(calls["select"], ("INBOX", True))
        self.assertEqual(calls["fetch"], "(BODY.PEEK[])")
        self.assertEqual(calls["login"][1], "abcdefgh")
        self.assertEqual(msgs[0][4], "<abc@example.com>")
        self.assertEqual(self.process(*msgs), {"auto": 1, "suggested": 0})
        self.assertTrue(io_.imap_available(self.web_, self.name))
        self.assertNotIn("abcdefgh", json.dumps(self.ledger()))


if __name__ == "__main__":
    unittest.main()
