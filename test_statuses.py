"""Flow results, possibly-sent statuses and the run-time duplicate rule, through the real apply.py and web.py.

Same throwaway sandboxes as test_approval.py: only the browser and the two form fillers are fakes, and the
fake fillers return whatever result.txt says, so nothing here can open or submit an application.
"""
import unittest

import dedupe
from test_approval import YES, Base, row, url

FILLERS = '''
import json
from pathlib import Path
ROOT = Path(__file__).resolve().parent

def record(url, auto):
    with (ROOT / "calls.log").open("a") as f:
        f.write(json.dumps([url, auto]) + "\\n")
    res = ROOT / "result.txt"
    return res.read_text().strip() if res.exists() else "reviewed"
'''

OFF = "require_approval: false\n"
ON = "require_approval: true\n"


class StatusBase(Base):
    def box(self, rows, result="reviewed", dedupe_on=None, **kw):
        b = super().box(rows, **kw)
        (b.root / "fillers.py").write_text(FILLERS)
        (b.root / "result.txt").write_text(result)
        if dedupe_on is not None:
            (b.person / "firms.yaml").write_text(f"search:\n  dedupe: {str(dedupe_on).lower()}\n")
        return b

    def status_of(self, b, name):
        return next(r for r in b.rows() if r["url"] == url(name))


class FlowResultTests(StatusBase):
    CASES = [  # flow result -> (tracker status, text the notes must contain)
        ("reviewed", "reviewed", ""),
        ("submitted", "submitted", ""),
        ("submitted?", "submitted?", ""),
        ("check", "check", ""),
        ("stuck", "error", "stuck after 15 steps"),
        ("retry_later", "retry_later", ""),
        ("error:stuck after 15 rounds", "error", "stuck after 15 rounds"),
        ("skipped:already applied", "skipped", "already applied"),
        ("bogus", "error", "flow ended as 'bogus'"),
    ]

    def test_each_result_with_approval_off_and_on(self):
        for setting, approved in ((OFF, ""), (ON, YES)):
            for result, status, note in self.CASES:
                with self.subTest(approval=setting.strip(), result=result):
                    b = self.box([row("a", "new", approved)], result=result, setting=setting)
                    r = b.apply("--yes")
                    self.assertEqual(r.returncode, 0, r.stderr)
                    self.assertEqual(b.applied(), [url("a")])
                    got = self.status_of(b, "a")
                    self.assertEqual(got["status"], status, r.stdout)
                    self.assertIn(note, got["notes"])
                    self.assertIn(f"-> {status}", r.stdout)

    def test_possibly_sent_rows_are_never_picked_up_again(self):
        for setting, approved in ((OFF, ""), (ON, YES)):
            for status in ("submitted?", "check"):
                for args in (["--yes"], ["--yes", "--retry"]):
                    with self.subTest(approval=setting.strip(), status=status, args=args):
                        b = self.box([row("a", status, approved)], setting=setting)
                        b.apply(*args)
                        self.assertEqual(b.applied(), [])
                        self.assertEqual(self.status_of(b, "a")["status"], status)


class WebStatusTests(StatusBase):
    def test_live_view_reads_possibly_sent_results(self):
        for result in ("submitted?", "check"):
            with self.subTest(result=result):
                b = self.box([row("a", "new")], result=result, setting=OFF)
                run = self.web(b).run({"urls": [url("a")]})
                self.assertEqual([x["status"] for x in run.results], [result])

    def test_possibly_sent_statuses_are_known_and_settable(self):
        for setting in (OFF, ON):
            b = self.box([row("a", "reviewed")], setting=setting)
            w = self.web(b)
            code, t = w.call("/api/tracker")
            self.assertEqual(code, 200, t)
            self.assertIn("submitted?", t["counts"])
            self.assertIn("check", t["counts"])
            for status in ("submitted?", "check"):
                code, t = w.call("/api/status", {"url": url("a"), "status": status})
                self.assertEqual(code, 200, t)
                self.assertEqual(self.status_of(b, "a")["status"], status)


def hl(name, loc, req, status, approved="", **extra):
    r = row(name, status, approved, **extra)
    r.update(firm="Houlihan Lokey", title="Summer Analyst", location=loc,
             url=f"https://hl.wd5.myworkdayjobs.com/en-US/Campus/job/{loc}/Summer-Analyst_{req}")
    return r


class DuplicateRuleTests(StatusBase):
    def test_without_dedupe_the_old_firm_and_title_skip_is_kept(self):
        b = self.box([hl("ny", "NY", "R10001", "reviewed"), hl("la", "LA", "R20002", "new")], setting=OFF)
        r = b.apply("--yes")
        self.assertEqual(b.applied(), [], r.stdout)
        la = next(x for x in b.rows() if "/LA/" in x["url"])
        self.assertEqual(la["status"], "skipped")
        self.assertIn("duplicate of NY", la["notes"])

    def test_same_requisition_is_skipped_also_for_explicit_urls(self):
        for setting, approved in ((OFF, ""), (ON, YES)):
            with self.subTest(approval=setting.strip()):
                done = hl("ny", "NY", "R10001", "reviewed")
                twin = hl("ny2", "NY", "R10001", "new", approved)
                twin["url"] = done["url"].replace("/en-US", "") + "?source=LinkedIn"
                b = self.box([done, twin], setting=setting, dedupe_on=True)
                r = b.apply("--yes", twin["url"])
                self.assertEqual(b.applied(), [], r.stdout)
                got = next(x for x in b.rows() if x["url"] == twin["url"])
                self.assertEqual(got["status"], "skipped")
                self.assertIn("same job as", got["notes"])

    def test_same_firm_and_title_goes_back_to_review_with_approval_on(self):
        ny = hl("ny", "NY", "R10001", "reviewed")
        li = row("li", "new", YES)
        li.update(firm="Houlihan Lokey Inc.", title="Summer  Analyst", location="LA",
                  url="https://hlcareers.wd1.myworkdayjobs.com/job/LA/Summer-Analyst_JR77")
        b = self.box([ny, li], setting=ON, dedupe_on=True)
        r = b.apply("--yes")
        self.assertEqual(b.applied(), [], r.stdout)
        got = next(x for x in b.rows() if x["url"] == li["url"])
        self.assertEqual(got["status"], "review")
        self.assertEqual(got["approved_at"], "")
        self.assertEqual(got["possible_duplicate_of"], ny["url"])
        # a person looked and approved it again: the same other row doesn't stop it twice
        rows = b.rows()
        for x in rows:
            if x["url"] == li["url"]:
                x["status"], x["approved_at"] = "new", YES
        import csvstore
        csvstore.save_rows(rows, b.tracker)
        r = b.apply("--yes")
        self.assertEqual(b.applied(), [li["url"]], r.stdout)

    def test_two_requisitions_of_one_system_both_run(self):
        b = self.box([hl("ny", "NY", "R10001", "reviewed"), hl("la", "LA", "R20002", "new", YES)], setting=ON,
                     dedupe_on=True)
        b.apply("--yes")
        self.assertEqual(len(b.applied()), 1)

    def test_unreadable_firms_yaml_counts_as_on_only_with_approval(self):
        for setting, approved in ((OFF, ""), (ON, YES)):
            with self.subTest(approval=setting.strip()):
                done = hl("ny", "NY", "R10001", "reviewed")
                twin = hl("ny2", "NY", "R10001", "new", approved)
                twin["url"] += "?utm_source=x"
                b = self.box([done, twin], setting=setting)
                (b.person / "firms.yaml").write_text("search: [unclosed\n")
                r = b.apply("--yes", twin["url"])
                got = next(x for x in b.rows() if x["url"] == twin["url"])
                if setting == ON:  # counted as dedupe on: same requisition, skipped
                    self.assertEqual(b.applied(), [], r.stdout)
                    self.assertEqual(got["status"], "skipped")
                else:  # counted as off: the old rule, which never stops an explicit URL
                    self.assertEqual(b.applied(), [twin["url"]], r.stdout)
                    self.assertEqual(got["status"], "reviewed")


class AlreadyHandledTests(unittest.TestCase):
    def test_only_handled_rows_count(self):
        ny = hl("ny", "NY", "R10001", "new")
        la = hl("la", "LA", "R10001", "new")
        for status in ("new", "review", "skipped", "error", "manual", "retry_later", "ineligible"):
            ny["status"] = status
            self.assertEqual(dedupe.already_handled(la, [ny, la]), (None, None), status)
        for status in dedupe.HANDLED:
            ny["status"] = status
            self.assertEqual(dedupe.already_handled(la, [ny, la])[0], "same", status)

    def test_a_row_never_matches_itself(self):
        ny = hl("ny", "NY", "R10001", "reviewed")
        self.assertEqual(dedupe.already_handled(ny, [ny]), (None, None))


if __name__ == "__main__":
    unittest.main()
