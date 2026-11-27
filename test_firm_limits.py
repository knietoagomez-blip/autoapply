"""T21: per-firm application limits (firm_limits.py), with made-up firms. Run: python test_firm_limits.py"""
import re
import unittest
from pathlib import Path

import yaml

import firm_limits as fl

HERE = Path(__file__).parent
EXAMPLE = yaml.safe_load((HERE / "profile.example.yaml").read_text())
PROFILE = {"firm_limits": {"Example Bank": 2, "Example Bank Asset Management": 1}}


def row(firm, status, url, **kw):
    return {"firm": firm, "status": status, "url": url, **kw}


class FirmLimits(unittest.TestCase):
    def test_example_has_no_limits(self):
        self.assertEqual(EXAMPLE["firm_limits"], {})
        self.assertIsNone(fl.refusal(row("Example Bank", "new", "u9"), [row("Example Bank", "submitted", "u1")] * 9, EXAMPLE))

    def test_names_normalized(self):
        self.assertEqual(fl.norm("Example Bank & Co. LLC"), fl.norm("example bank"))
        self.assertEqual(fl.norm("The Example Bank, Inc."), "example bank")

    def test_prefix_match_not_substring(self):
        table = fl.limits(PROFILE)
        self.assertEqual(fl.limit_for("Example Bank & Co. LLC", table)[0], "Example Bank")
        self.assertIsNone(fl.limit_for("Example Banking Partners", table))  # "bank" != "banking"
        self.assertIsNone(fl.limit_for("Other Example Bank", table))

    def test_longest_name_wins(self):
        table = fl.limits(PROFILE)
        self.assertEqual(fl.limit_for("Example Bank Asset Management LLC", table)[0], "Example Bank Asset Management")

    def test_counts_sent_and_interviewing_only(self):
        rows = [row("Example Bank", "submitted", "u1"), row("Example Bank Inc.", "reviewed", "u2"),
                row("Example Bank", "skipped", "u3", interviewing="yes"), row("Example Bank", "new", "u4")]
        self.assertEqual(fl.count("Example Bank", rows, fl.limits(PROFILE)), 2)

    def test_refusal_at_limit(self):
        rows = [row("Example Bank", "submitted", "u1"), row("Example Bank LLC", "check", "u2")]
        job = row("Example Bank", "new", "u3")
        self.assertEqual(fl.refusal(job, rows + [job], PROFILE), "firm limit: 2 of 2 already sent to Example Bank")

    def test_under_limit_and_own_row_not_counted(self):
        job = row("Example Bank", "submitted?", "u1")  # a retry of a row that already counts as sent
        self.assertIsNone(fl.refusal(job, [job, row("Example Bank", "submitted", "u2")], PROFILE))

    def test_separate_groups(self):
        rows = [row("Example Bank Asset Management", "submitted", "u1")]
        self.assertIsNotNone(fl.refusal(row("Example Bank Asset Management", "new", "u2"), rows, PROFILE))
        self.assertIsNone(fl.refusal(row("Example Bank", "new", "u3"), rows, PROFILE))

    def test_bad_values_raise(self):
        for bad in ({"firm_limits": ["Example Bank"]}, {"firm_limits": {"Example Bank": "four"}},
                    {"firm_limits": {"Example Bank": -1}}, {"firm_limits": {"Example Bank": True}}):
            with self.assertRaises(ValueError):
                fl.limits(bad)

    def test_apply_checks_before_asking(self):
        src = (HERE / "apply.py").read_text()
        self.assertIn("firm_limits.limits(profile)", src)  # bad settings stop the run at the start
        check, ask = src.index("firm_limits.refusal("), src.index('input("Apply? [y]es')
        self.assertLess(check, ask)
        self.assertRegex(src, re.compile(r"if over and not a\.url:"))


if __name__ == "__main__":
    unittest.main()
