"""Fix A: protect application history (protect.py and its callers). Synthetic rows only."""
import csv
import json
import tempfile
import unittest
from datetime import date
from pathlib import Path

import approval
import csvstore
import dedupe
import protect
from test_approval import Base, row as appr_row, url as appr_url

WD = "https://acme.wd1.myworkdayjobs.com/en-US/Campus/job/New-York/Summer-Analyst_{}"
TITLE = "2027 Summer Analyst - Credit"


def r(firm="Acme Capital", title=TITLE, url="", status="new", **extra):
    d = {c: "" for c in csvstore.COLS}
    d.update(firm=firm, title=title, url=url, status=status, approved_at="")
    d.update(extra)
    return d


def li(n):
    return f"https://www.linkedin.com/jobs/view/{n}"


class OwnAndHistoryBlockTests(unittest.TestCase):
    def test_rejected_outcome_blocks(self):
        self.assertTrue(protect.own_block(r(url=li(4400000001), outcome="rejected")))

    def test_rejected_note_blocks(self):
        note = "applied 2026-10-24, rejected Oct 29 (confirmed by Gmail)"
        self.assertTrue(protect.own_block(r(url=li(4400000001), notes=note)))
        self.assertTrue(protect.own_block(r(url=li(4400000001), my_notes="Not selected for next round")))

    def test_not_rejected_note_does_not_block(self):
        for text in ("not rejected, still waiting", "never rejected", "unrejectedly odd", "projected start"):
            self.assertIsNone(protect.own_block(r(url=li(4400000001), notes=text)), text)

    def test_sent_status_and_sent_history_block(self):
        self.assertTrue(protect.own_block(r(url=li(4400000001), status="submitted")))
        self.assertTrue(protect.own_block(r(url=li(4400000001), status="check")))
        u = li(4400000002)
        self.assertTrue(protect.own_block(r(url=u), sent_urls={u}))
        self.assertTrue(protect.own_block(r(url=u), sent_urls={u + "?trk=abc"}))  # same canonical link
        self.assertIsNone(protect.own_block(r(url=u), sent_urls={li(4400000003)}))

    def test_clean_row_has_no_block(self):
        self.assertIsNone(protect.own_block(r(url=li(4400000001))))

    def test_same_requisition_under_another_url_is_a_hard_block(self):
        old = r(url=WD.format("R20001"), status="skipped", outcome="rejected")
        new = r(url=WD.format("R20001") + "?source=LinkedIn", location="NY")
        new2 = r(url="https://acme.wd1.myworkdayjobs.com/Other/job/Boston/Summer-Analyst_R20001")
        rows = [old, new2]
        self.assertTrue(protect.history_block(new2, rows))
        self.assertTrue(protect.history_block(new, [old, new]))

    def test_same_canonical_url_is_a_hard_block(self):
        old = r(url=li(4400000001), outcome="rejected")
        new = r(url="https://linkedin.com/jobs/view/4400000001?trk=abc")
        self.assertTrue(protect.history_block(new, [old, new]))

    def test_two_requisition_ids_at_one_firm_are_not_blocked(self):
        old = r(url=WD.format("R20001"), status="skipped", outcome="rejected")
        new = r(url=WD.format("R20002"))
        self.assertIsNone(protect.history_block(new, [old, new]))
        self.assertIsNone(protect.possible_history(new, [old, new]))


class AliasAndSameUrlTests(unittest.TestCase):
    def test_sent_history_matches_requisition_alias(self):
        sent = {WD.format("R30001")}
        alias = "https://acme.wd1.myworkdayjobs.com/Other/job/Boston/Summer-Analyst_R30001"
        self.assertTrue(protect.own_block(r(url=alias), sent_urls=sent))
        self.assertTrue(protect.own_block(r(url=alias), sent_urls=frozenset(sent)))  # cached path
        other = "https://acme.wd1.myworkdayjobs.com/Other/job/Boston/Summer-Analyst_R30002"
        self.assertIsNone(protect.own_block(r(url=other), sent_urls=sent))

    def test_other_row_with_same_raw_url_blocks(self):
        old = r(url=li(4400000001), outcome="rejected")
        new = r(url=li(4400000001))
        self.assertTrue(protect.history_block(new, [old, new]))
        self.assertIsNone(protect.history_block(old if False else r(url=li(4400000005)), [old]))

    def test_same_url_row_is_not_a_weak_match(self):
        old = r(url=li(4400000001), outcome="rejected")
        new = r(url=li(4400000001))
        self.assertIsNone(protect.possible_history(new, [old, new]))


class PossibleHistoryTests(unittest.TestCase):
    def test_new_linkedin_id_same_title_is_possible_not_hard(self):
        old = r(url=li(4400000001), outcome="rejected")
        new = r(url=li(4400000999))
        rows = [old, new]
        self.assertIsNone(protect.history_block(new, rows))
        self.assertIs(protect.possible_history(new, rows), old)

    def test_other_title_or_firm_is_not_flagged(self):
        old = r(url=li(4400000001), outcome="rejected")
        self.assertIsNone(protect.possible_history(r(url=li(2), title="Sales Intern"), [old]))
        self.assertIsNone(protect.possible_history(r(firm="Beta Partners", url=li(3)), [old]))

    def test_clean_twin_is_not_flagged(self):
        old = r(url=li(4400000001), status="skipped")
        self.assertIsNone(protect.possible_history(r(url=li(4400000999)), [old]))

    def test_cleared_twin_is_not_flagged_again(self):
        old = r(url=li(4400000001), outcome="rejected")
        new = r(url=li(4400000999), approved_despite=old["url"])
        self.assertIsNone(protect.possible_history(new, [old, new]))

    def test_possible_duplicate_of_does_not_clear_a_rejected_twin(self):
        old = r(url=li(4400000001), outcome="rejected")
        new = r(url=li(4400000999), possible_duplicate_of=old["url"])
        self.assertIs(protect.possible_history(new, [old, new]), old)


class ApprovalTests(unittest.TestCase):
    def test_rejected_outcome_blocks_approve_even_with_override(self):
        rows = [r(url=li(1), status="review", outcome="rejected")]
        done, refused = approval.approve(rows, [li(1)], override=True)
        self.assertEqual(done, [])
        self.assertEqual(rows[0]["status"], "review")
        self.assertFalse(refused[0][1].startswith(approval.OVERRIDE_PREFIX))

    def test_rejected_note_blocks_approve(self):
        rows = [r(url=li(1), status="review", notes="applied 2026-10-24, rejected Oct 29 (confirmed by Gmail)")]
        done, refused = approval.approve(rows, [li(1)], override=True)
        self.assertEqual((done, rows[0]["status"]), ([], "review"))
        self.assertEqual(len(refused), 1)

    def test_not_rejected_note_does_not_block_approve(self):
        rows = [r(url=li(1), status="review", notes="not rejected, waiting")]
        done, refused = approval.approve(rows, [li(1)])
        self.assertEqual((done, refused), ([li(1)], []))

    def test_sent_history_blocks_approve(self):
        rows = [r(url=li(1), status="review")]
        done, refused = approval.approve(rows, [li(1)], override=True, sent_urls={li(1)})
        self.assertEqual(done, [])
        self.assertEqual(len(refused), 1)

    def test_same_requisition_other_row_rejected_blocks_approve(self):
        rows = [r(url=WD.format("R20001"), status="skipped", outcome="rejected"),
                r(url=WD.format("R20001") + "?source=x#a", status="review")]
        rows[1]["url"] = "https://acme.wd1.myworkdayjobs.com/Other/job/Boston/Summer-Analyst_R20001"
        done, refused = approval.approve(rows, [rows[1]["url"]], override=True)
        self.assertEqual(done, [])
        self.assertEqual(rows[1]["status"], "review")

    def test_skipped_needs_override_and_override_approves(self):
        rows = [r(url=li(1), status="skipped")]
        done, refused = approval.approve(rows, [li(1)])
        self.assertEqual(done, [])
        self.assertTrue(refused[0][1].startswith(approval.OVERRIDE_PREFIX))
        self.assertEqual(rows[0]["status"], "skipped")
        done, refused = approval.approve(rows, [li(1)], override=True)
        self.assertEqual((done, refused), ([li(1)], []))
        self.assertEqual(rows[0]["status"], "new")
        self.assertTrue(rows[0]["approved_at"])
        self.assertEqual(rows[0].get("possible_duplicate_of", ""), "")  # no twin: nothing recorded

    def test_possible_twin_needs_override_and_records_it(self):
        old = r(url=li(4400000001), status="skipped", outcome="rejected")
        new = r(url=li(4400000999), status="review")
        rows = [old, new]
        done, refused = approval.approve(rows, [new["url"]])
        self.assertEqual(done, [])
        self.assertTrue(refused[0][1].startswith(approval.OVERRIDE_PREFIX))
        self.assertEqual(new["status"], "review")
        done, refused = approval.approve(rows, [new["url"]], override=True)
        self.assertEqual((done, refused), ([new["url"]], []))
        self.assertEqual(new["status"], "new")
        self.assertEqual(new["approved_despite"], old["url"])
        self.assertEqual(new.get("possible_duplicate_of", ""), "")
        # the recorded twin is honoured, so the job isn't flagged again
        self.assertIsNone(protect.possible_history(new, rows))

    def test_two_requisitions_approve_normally(self):
        rows = [r(url=WD.format("R20001"), status="skipped", outcome="rejected"),
                r(url=WD.format("R20002"), status="review")]
        done, refused = approval.approve(rows, [rows[1]["url"]])
        self.assertEqual((done, refused), ([rows[1]["url"]], []))

    def test_refusal_blocks_rejected_in_every_mode(self):
        for mode in approval.ALLOWED:
            status = approval.ALLOWED[mode][0]
            rows = [r(url=li(1), status=status, approved_at="2026-11-26T10:00:00-05:00", outcome="rejected")]
            self.assertTrue(approval.refusal(rows, li(1), mode), mode)
            rows = [r(url=li(1), status=status, approved_at="2026-11-26T10:00:00-05:00",
                      notes="rejected Oct 29")]
            self.assertTrue(approval.refusal(rows, li(1), mode), mode)

    def test_refusal_blocks_sent_history_and_other_row_rejection(self):
        rows = [r(url=li(1), status="new", approved_at="2026-11-26T10:00:00-05:00")]
        self.assertTrue(approval.refusal(rows, li(1), "url", {li(1)}))
        rows = [r(url=WD.format("R20001"), status="skipped", outcome="rejected"),
                r(url="https://acme.wd1.myworkdayjobs.com/Other/job/Boston/Summer-Analyst_R20001",
                  status="new", approved_at="2026-11-26T10:00:00-05:00")]
        self.assertTrue(approval.refusal(rows, rows[1]["url"], "batch"))

    def test_refusal_allows_a_clean_approved_row(self):
        rows = [r(url=li(1), status="new", approved_at="2026-11-26T10:00:00-05:00")]
        self.assertIsNone(approval.refusal(rows, li(1), "batch"))

    def test_select_refuses_rejected_in_every_mode(self):
        for mode in approval.ALLOWED:
            status = approval.ALLOWED[mode][0]
            good = r(firm="Beta Partners", title="Trading Intern", url=li(2), status=status,
                     approved_at="2026-11-26T10:00:00-05:00")
            bad = r(url=li(1), status=status, approved_at="2026-11-26T10:00:00-05:00", outcome="rejected")
            jobs, refused = approval.select([bad, good], mode)
            self.assertEqual([j["url"] for j in jobs], [li(2)], mode)
            self.assertEqual([u for u, _ in refused], [li(1)], mode)


class DedupeTests(unittest.TestCase):
    def test_rejected_twin_counts_as_handled(self):
        old = r(url=li(4400000001), status="new", outcome="rejected")
        new = r(url=li(4400000999))
        kind, hit = dedupe.already_handled(new, [old, new])
        self.assertEqual(kind, "possible")
        self.assertIs(hit, old)

    def test_rejected_note_twin_counts_as_handled(self):
        old = r(url=li(4400000001), status="new", notes="applied 2026-10-24, rejected Oct 29")
        kind, _ = dedupe.already_handled(r(url=li(4400000999)), [old])
        self.assertEqual(kind, "possible")

    def test_unrejected_twin_is_not_handled(self):
        old = r(url=li(4400000001), status="new")
        self.assertEqual(dedupe.already_handled(r(url=li(4400000999)), [old]), (None, None))


class WebApproveOverrideTests(Base):
    def rows(self):
        a = appr_row("a", "review")
        old = appr_row("old", "skipped", outcome="rejected")
        for x in (a, old):
            x["firm"], x["title"] = "Acme Capital", "Summer Analyst"
        return [a, old, appr_row("skip", "skipped")]

    def test_override_flows_through_api_approve(self):
        b = self.box(self.rows())
        w = self.web(b)
        # skipped row: refused without override, with the override prefix
        code, t = w.call("/api/approve", {"urls": [appr_url("skip")]})
        self.assertEqual(code, 200)
        self.assertEqual(t["done"], 0)
        self.assertTrue(str(t["refused"][0]).count(approval.OVERRIDE_PREFIX) >= 1)
        self.assertEqual(b.rows()[2]["status"], "skipped")
        # a truthy string is not the boolean override
        code, t = w.call("/api/approve", {"urls": [appr_url("skip")], "override": "true"})
        self.assertEqual(t["done"], 0)
        # real override approves it
        code, t = w.call("/api/approve", {"urls": [appr_url("skip")], "override": True})
        self.assertEqual(t["done"], 1)
        self.assertEqual(b.rows()[2]["status"], "new")
        # possible twin of the rejected row: needs override, then records the twin
        code, t = w.call("/api/approve", {"urls": [appr_url("a")]})
        self.assertEqual(t["done"], 0)
        code, t = w.call("/api/approve", {"urls": [appr_url("a")], "override": True})
        self.assertEqual(t["done"], 1)
        got = b.rows()[0]
        self.assertEqual((got["status"], got["approved_despite"]), ("new", appr_url("old")))

    def test_override_never_approves_a_rejected_row(self):
        b = self.box(self.rows())
        w = self.web(b)
        code, t = w.call("/api/approve", {"urls": [appr_url("old")], "override": True})
        self.assertEqual(t["done"], 0)
        self.assertEqual(b.rows()[1]["status"], "skipped")


class FixARound3Tests(unittest.TestCase):
    def test_approve_without_override_refuses_when_only_possible_duplicate_of_points_at_rejected_twin(self):
        old = r(url=li(4400000001), status="skipped", outcome="rejected")
        new = r(url=li(4400000999), status="review", possible_duplicate_of=old["url"])
        done, refused = approval.approve([old, new], [new["url"]])
        self.assertEqual(done, [])
        self.assertTrue(refused[0][1].startswith(approval.OVERRIDE_PREFIX))

    def test_dedupe_rejected_twin_only_cleared_by_approved_despite(self):
        old = r(url=li(4400000001), status="skipped", outcome="rejected")
        flagged = r(url=li(4400000999), possible_duplicate_of=old["url"])
        self.assertEqual(dedupe.already_handled(flagged, [old, flagged])[0], "possible")
        cleared = r(url=li(4400000999), approved_despite=old["url"])
        self.assertEqual(dedupe.already_handled(cleared, [old, cleared]), (None, None))

    def test_dedupe_ordinary_handled_twin_still_cleared_by_possible_duplicate_of(self):
        old = r(url=li(4400000001), status="reviewed")
        job = r(url=li(4400000999), possible_duplicate_of=old["url"])
        self.assertEqual(dedupe.already_handled(job, [old, job]), (None, None))

    def test_is_rejection_wording(self):
        for t in ("Rejected", "application declined", "declined by the firm", "declined your application",
                  "Not selected", "not moving forward", "not moving on", "Unsuccessful",
                  "turned down by employer", "Denied", "Rejection email", "no longer under consideration"):
            self.assertTrue(protect.is_rejection(t), t)
            self.assertTrue(protect.REJECTED_NOTE.search(t), t)  # the gate uses the same matcher
        for t in ("", None, "not rejected", "never rejected", "not unsuccessful", "not turned down",
                  "ghosted", "closed", "applied", "I declined the interview", "declined their offer",
                  "declined", "position has been filled", "position filled"):
            self.assertFalse(protect.is_rejection(t), t)
            self.assertFalse(protect.rejected(r(notes=t or "")), t)
        self.assertIs(protect.REJECTED_NOTE, protect._REJECTION)

    def test_gate_and_matcher_agree_on_notes(self):
        for t in ("turned down by employer", "denied", "not moving on"):
            self.assertTrue(protect.own_block(r(url=li(1), my_notes=t)), t)
            self.assertIsNone(protect.own_block(r(url=li(1), notes=t)), t)  # machine notes: recorded outcomes only
        for t in ("declined the interview", "I declined their offer"):
            self.assertIsNone(protect.own_block(r(url=li(1), my_notes=t)), t)

    def test_every_block_note_is_neutral(self):
        whys = ["you were rejected from this job", "this job is already 'submitted'",
                "this job is already 'check'", "this job was already sent (status history)",
                "a note says you were rejected (my_notes)",
                "you were rejected from this job (other row for the same job: https://x/rejected)",
                "this job is already 'submitted' under another URL"]
        for why in whys:
            note = protect.block_note(why)
            self.assertFalse(protect.is_rejection(note), note)
            self.assertIsNone(protect.own_block(r(url=li(1), notes=note)), note)
        self.assertIn("no offer", protect.block_note(whys[0]))
        self.assertIn("already sent", protect.block_note(whys[1]))


class TwinClearingTests(unittest.TestCase):
    def test_possible_duplicate_of_still_clears_sent_twins(self):
        for status in ("reviewed", "submitted", "submitted?", "check"):
            old = r(url=li(4400000001), status=status)
            job = r(url=li(4400000999), possible_duplicate_of=old["url"])
            self.assertEqual(dedupe.already_handled(job, [old, job]), (None, None), status)

    def test_sent_history_only_twin_unchanged_from_head(self):
        old = r(url=li(4400000001), status="new")
        job = r(url=li(4400000999), possible_duplicate_of=old["url"])
        self.assertEqual(dedupe.already_handled(job, [old, job]), (None, None))

    def test_possible_duplicate_of_does_not_clear_rejected_twins(self):
        for extra in ({"outcome": "rejected"}, {"notes": "applied, rejected Oct 29"},
                      {"my_notes": "rejected by email"},
                      {"status": "submitted", "outcome": "rejected"}):
            old = r(url=li(4400000001), **{"status": "new", **extra})
            job = r(url=li(4400000999), possible_duplicate_of=old["url"])
            self.assertEqual(dedupe.already_handled(job, [old, job])[0], "possible", extra)
            ok = r(url=li(4400000999), approved_despite=old["url"])
            self.assertEqual(dedupe.already_handled(ok, [old, ok]), (None, None), extra)

    def test_rejected_helper(self):
        self.assertTrue(protect.rejected(r(outcome="rejected")))
        self.assertTrue(protect.rejected(r(notes="rejected Oct 29")))
        self.assertFalse(protect.rejected(r(status="submitted")))
        self.assertFalse(protect.rejected(r(notes="not rejected")))


class TwinOverrideSetTests(unittest.TestCase):
    def test_possible_duplicate_of_clears_a_sent_twin_in_possible_history(self):
        for status in ("submitted", "submitted?", "check"):
            old = r(url=li(4400000001), status=status)
            new = r(url=li(4400000999), status="review", possible_duplicate_of=old["url"])
            self.assertIsNotNone(protect.possible_history(r(url=li(7)), [old]))  # an unmarked row is flagged
            self.assertIsNone(protect.possible_history(new, [old, new]), status)
            done, refused = approval.approve([old, new], [new["url"]])
            self.assertEqual((done, refused), ([new["url"]], []), status)
            self.assertNotIn("approved_despite", {k: v for k, v in new.items() if v} )

    def test_sent_twin_without_marker_still_needs_override(self):
        old = r(url=li(4400000001), status="submitted")
        new = r(url=li(4400000999), status="review")
        done, refused = approval.approve([old, new], [new["url"]])
        self.assertTrue(refused[0][1].startswith(approval.OVERRIDE_PREFIX))

    def test_two_rejected_twins_one_override_clears_both(self):
        a = r(url=li(4400000001), status="skipped", outcome="rejected")
        b = r(url=li(4400000002), status="skipped", my_notes="rejected by email")
        new = r(url=li(4400000999), status="review")
        rows = [a, b, new]
        done, refused = approval.approve(rows, [new["url"]])
        self.assertEqual(done, [])
        done, refused = approval.approve(rows, [new["url"]], override=True)
        self.assertEqual(done, [new["url"]])
        self.assertEqual(set(new["approved_despite"].split()), {a["url"], b["url"]})
        self.assertIsNone(protect.possible_history(new, rows))
        self.assertEqual(dedupe.already_handled(new, rows), (None, None))
        # a second override (a third twin appears) keeps the first two
        c = r(url=li(4400000003), status="skipped", outcome="rejected")
        rows.append(c)
        new["status"] = "review"
        self.assertIs(protect.possible_history(new, rows), c)
        self.assertEqual(dedupe.already_handled(new, rows)[1], c)
        approval.approve(rows, [new["url"]], override=True)
        self.assertEqual(set(new["approved_despite"].split()), {a["url"], b["url"], c["url"]})
        self.assertIsNone(protect.possible_history(new, rows))


class LandingRefusalTests(unittest.TestCase):
    CO = "https://acme.wd1.myworkdayjobs.com/en-US/Campus/job/New-York/Summer-Analyst_R100"

    def test_resolved_url_matching_a_rejected_or_sent_row_is_refused(self):
        import apply
        job = r(url=li(4400000001), status="new")
        old = r(url=self.CO, status="skipped", outcome="rejected")
        why = apply.landing_refusal(job, self.CO, [job, old], frozenset())
        self.assertTrue(why and "rejected" in why)
        sent = r(url=self.CO + "?utm_source=x", status="submitted")
        self.assertTrue(apply.landing_refusal(job, self.CO, [job, sent], frozenset()))
        self.assertTrue(apply.landing_refusal(job, self.CO, [job], frozenset([self.CO])))  # status history
        self.assertTrue(apply.landing_refusal(job, self.CO, [job], frozenset(), memory_rows=[job, old]))

    def test_clean_landing_is_allowed_and_job_is_unchanged(self):
        import apply
        job = r(url=li(4400000001), status="new")
        other = r(url=self.CO.replace("R100", "R200"), status="submitted")
        self.assertIsNone(apply.landing_refusal(job, self.CO, [job, other], frozenset()))
        self.assertEqual(job["url"], li(4400000001))


class NoteBlockOnDiskTests(unittest.TestCase):
    def test_only_note_changes_and_disk_status_kept(self):
        import apply
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "tracker.csv"
            u = li(4400000001)
            def load():
                with open(path, newline="") as f:
                    return list(csv.DictReader(f))
            def save(rows):
                with open(path, "w", newline="") as f:
                    w = csv.DictWriter(f, fieldnames=["url", "status", "notes"])
                    w.writeheader()
                    w.writerows(rows)
            save([{"url": u, "status": "new", "notes": ""}, {"url": "x", "status": "new", "notes": ""}])
            snapshot = load()  # the run's in-memory rows
            save([{"url": u, "status": "submitted", "notes": ""}, {"url": "x", "status": "skipped", "notes": ""}])
            job = snapshot[0]
            apply.note_block_on_disk(load, save, job, "you were rejected from this job")
            apply.note_block_on_disk(load, save, job, "you were rejected from this job")  # once only
            got = load()
            self.assertEqual([x["status"] for x in got], ["submitted", "skipped"])
            self.assertEqual(got[0]["notes"].count("no offer"), 1)
            self.assertIsNone(protect.own_block({"url": u, "status": "new", "notes": got[0]["notes"]}))
            self.assertEqual(got[1]["notes"], "")
            self.assertEqual(job["notes"].count("no offer"), 1)
            self.assertEqual(job["status"], "new")  # memory snapshot never written back


class Round3NoteTests(unittest.TestCase):
    def test_machine_text_in_notes_does_not_block(self):
        for text in ("error: Permission denied", "net::ERR_ACCESS_DENIED", "Promise rejected", "Rejected cookies",
                     "application was unsuccessful, try again",
                     "https://example.com/jobs/rejection-analyst",
                     "https://example.com/rejected-by-denied"):
            self.assertIsNone(protect.own_block(r(url=li(7), notes=text)), text)
            self.assertFalse(protect.rejected(r(url=li(7), notes=text)), text)

    def test_my_notes_own_refusal_does_not_block(self):
        for text in ("I turned down the offer", "I declined", "declined the interview"):
            self.assertIsNone(protect.own_block(r(url=li(7), my_notes=text)), text)

    def test_recorded_outcomes_block(self):
        self.assertTrue(protect.own_block(r(url=li(7), notes="applied 2026-10-24, rejected Oct 29 (confirmed by Gmail)")))
        self.assertTrue(protect.own_block(r(url=li(7), notes="status: rejected")))
        self.assertTrue(protect.own_block(r(url=li(7), my_notes="Rejected")))
        self.assertTrue(protect.own_block(r(url=li(7), my_notes="got rejected after superday")))
        self.assertTrue(protect.own_block(r(url=li(7), outcome="rejected", notes="error: Permission denied")))

    def test_block_note_is_neutral(self):
        self.assertFalse(protect.is_rejection(protect.block_note("a note says you were rejected")))


class ConfirmedNoteAndNegationTests(unittest.TestCase):
    U = li(7)

    def test_confirmed_declined_note_is_sent_and_rejected(self):
        row = r(url=self.U, status="skipped", notes="applied 2026-10-24, declined (confirmed by Gmail)")
        self.assertTrue(protect.rejected(row))
        self.assertTrue(protect.own_block(row))
        self.assertTrue(protect.machine_note_sent(row["notes"]))
        rows = [row]
        approved, refused = approval.approve(rows, [self.U], override=True)
        self.assertEqual((approved, len(refused)), ([], 1))

    def test_confirmed_declined_refused_in_every_mode(self):
        row = r(url=self.U, status="skipped", approved_at="2026-11-26T10:00:00-05:00",
                notes="applied 2026-10-24, declined (confirmed by Gmail)")
        for mode in approval.ALLOWED:
            self.assertTrue(approval.refusal([row], self.U, mode), mode)
        self.assertEqual(row["status"], "skipped")

    def test_confirmed_without_outcome_is_sent_not_rejected(self):
        row = r(url=self.U, status="skipped", notes="applied 2026-10-24 (confirmed by Gmail)")
        self.assertEqual(protect.own_block(row), "already sent (confirmed by Gmail)")
        self.assertFalse(protect.rejected(row))

    def test_block_note_matches_neither(self):
        for why in ("already sent (confirmed by Gmail)", "a note says you were rejected (notes)"):
            row = r(url=self.U, notes=protect.block_note(why))
            self.assertIsNone(protect.own_block(row))
            self.assertFalse(protect.rejected(row))

    def test_negated_dated_outcome_does_not_match(self):
        for text in ("not rejected on 2026-10-29", "never rejected Oct 29", "no rejected 2026-10-29"):
            self.assertIsNone(protect.own_block(r(url=self.U, notes=text)), text)
        self.assertTrue(protect.own_block(r(url=self.U, notes="rejected on 2026-10-29")))

    def test_first_person_not_moving_forward(self):
        for text in ("I am not moving forward with the interview", "I'm not moving forward", "we are not moving forward"):
            self.assertIsNone(protect.own_block(r(url=self.U, my_notes=text)), text)
        self.assertTrue(protect.own_block(r(url=self.U, my_notes="they are not moving forward")))


class NoteWriteNeverRaisesTests(unittest.TestCase):
    def test_failing_save_is_swallowed(self):
        import apply as ap
        job = r(url=li(9), notes="")
        rows = [dict(job)]

        def boom(_rows):
            raise OSError("disk full")
        ap.note_block_safely(lambda: rows, boom, job, "already sent")
        self.assertEqual(job["status"], "new")
        self.assertEqual(rows[0]["status"], "new")


class RejectedTwinRefusalTests(unittest.TestCase):
    A = li(4400000001)
    B = li(4400000999)

    def rows(self, **kw):
        old = r(url=self.A, status="skipped", outcome="rejected")
        new = r(url=self.B, status="new", approved_at="2026-11-26T10:00:00-05:00", **kw)
        return [old, new], new

    def test_refusal_in_every_mode(self):
        rows, new = self.rows()
        for mode in approval.ALLOWED:
            why = approval.refusal(rows, new["url"], mode)
            self.assertTrue(why and why.startswith(approval.OVERRIDE_PREFIX), (mode, why))
            self.assertEqual(new["status"], "new")

    def test_override_clears_it(self):
        rows, new = self.rows(approved_despite=self.A)
        self.assertIsNone(approval.refusal(rows, new["url"], "batch"))

    def test_ordinary_twin_is_untouched(self):
        rows, new = self.rows()
        rows[0].update(outcome="", status="reviewed")
        self.assertIsNone(approval.refusal(rows, new["url"], "batch"))

    def test_helper_for_ungated_path(self):
        rows, new = self.rows()
        self.assertIn("re-approve with override", protect.twin_refusal(new, rows))
        rows[0].update(outcome="", status="reviewed")
        self.assertIsNone(protect.twin_refusal(new, rows))


class LandingOrderTests(unittest.TestCase):
    def test_history_checked_before_programs(self):
        import inspect
        import apply
        src = inspect.getsource(apply)
        self.assertEqual(src.count("if landing_stop(job, url)"), 2)
        self.assertIn("return landing_block(job, url) or program_landing(job, url)", src)


class UngatedRunGuardTests(unittest.TestCase):
    """apply.py itself (throwaway copy, headless mock site, no real apply): a row with rejection / sent history
    is skipped in batch and --queue runs, its status is untouched, only a note is added."""

    def _case(self, *args):
        import test_review_queue as q
        site = q.Site()
        self.addCleanup(site.close)
        box = q.Box(site, ["OK", "REJ", "SENT"])
        self.addCleanup(box.close)
        rows = csvstore.load_rows(box.tracker)
        for row in rows:
            if row["firm"] == "REJ":
                row["notes"] = "applied 2026-10-24, rejected Oct 29"
        csvstore.save_rows(rows, box.tracker)
        (box.person / "status_history.json").write_text(json.dumps(
            {"version": 1, "first_sent": None, "jobs": {site.url("SENT"): {"sent": "2026-10-25"}}}))
        run = q.Run(box, *args)
        self.addCleanup(run.kill)
        run.wait_prompts(1)
        run.reply("")
        self.assertEqual(run.finish(), 0, run.buf)
        got = box.rows()
        self.assertEqual(got["REJ"]["status"], "new", run.buf)
        self.assertEqual(got["SENT"]["status"], "new", run.buf)
        self.assertIn("no offer", got["REJ"]["notes"])
        self.assertIn("already sent", got["SENT"]["notes"])
        self.assertEqual(got["OK"]["status"], "reviewed", run.buf)
        self.assertEqual(run.buf.count("Not applying ("), 2, run.buf)
        self.assertNotIn("== REJ", run.buf)
        self.assertNotIn("== SENT", run.buf)

    def test_ungated_batch_skips_blocked_rows_without_status_change(self):
        self._case()

    def test_queue_run_skips_blocked_rows_without_status_change(self):
        self._case("--queue", "3")



class NoteShapeTests(unittest.TestCase):
    """Closing pass: every note shape tracker_review.py writes, negations, spacing."""
    CASES = {
        "applied 2026-10-24, closed (role filled) (confirmed by Gmail)": (True, True),
        "confirmed by Gmail 2026-10-24": (True, False),
        "applied 2026-10-24, not rejected (confirmed by Gmail)": (True, False),
        "applied 2026-10-24, I am not moving forward (confirmed by Gmail)": (True, False),
        "not  rejected on 2026-10-29": (False, False),
        "applied 2026-10-24, rejected (confirmed by Gmail)": (True, True),
        "applied unknown date, declined (confirmed by Gmail)": (True, True),
        "applied 2026-10-24 (confirmed by Gmail)": (True, False),
        "rejected Oct 29": (False, True),
        "error: Permission denied": (False, False),
        "not applied: history check (earlier outcome: no offer)": (False, False),
        "not applied: history check (already sent)": (False, False),
    }

    def test_shapes(self):
        for text, want in self.CASES.items():
            self.assertEqual((protect.machine_note_sent(text), protect.machine_note_rejects(text)), want, text)

    def test_sent_note_blocks_a_skipped_row(self):
        row = r(url="https://acme.example/jobs/1", status="skipped",
                notes="applied 2026-10-24, closed (role filled) (confirmed by Gmail)")
        self.assertTrue(protect.own_block(row))
        row = r(url="https://acme.example/jobs/1", status="new", notes="confirmed by Gmail 2026-10-24")
        self.assertTrue(protect.own_block(row))

if __name__ == "__main__":
    unittest.main()
