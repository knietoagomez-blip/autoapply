"""R6: LinkedIn pacing. Unit tests with a fake clock, sleep and rng; no browser, no network."""
import json
import os
import random
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

import pacing

HERE = Path(__file__).resolve().parent


def at(y, mo, d, h, mi):
    return time.mktime((y, mo, d, h, mi, 0, 0, 0, -1))


class Clock:
    def __init__(self, t):
        self.t = t
        self.slept = []

    def now(self):
        return self.t

    def sleep(self, s):
        self.slept.append(s)
        self.t += s


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "pacing.json"
        self.clock = Clock(at(2026, 11, 29, 12, 0))
        self._env = os.environ.pop("HANDSOFF_TEST_NO_PACING", None)

    def tearDown(self):
        self.tmp.cleanup()
        if self._env is not None:
            os.environ["HANDSOFF_TEST_NO_PACING"] = self._env

    def pacer(self, **profile):
        return pacing.Pacer(pacing.settings(profile), self.path, now=self.clock.now,
                            sleep=self.clock.sleep, rng=random.Random(7))

    def count(self):
        return json.loads(self.path.read_text())["linkedin_opens"]


class GapTests(Base):
    def test_first_open_no_gap_then_gap_in_bounds(self):
        p = self.pacer()
        self.assertIsNone(p.before_linkedin("batch"))
        self.assertEqual(self.clock.slept, [])
        for _ in range(5):
            self.assertIsNone(p.before_linkedin("batch"))
        self.assertEqual(len(self.clock.slept), 5)
        self.assertTrue(all(20 <= s <= 60 for s in self.clock.slept))
        self.assertEqual(self.count(), 6)

    def test_custom_gap(self):
        p = self.pacer(linkedin_gap_seconds=[5, 6])
        p.before_linkedin("batch"); p.before_linkedin("batch")
        self.assertTrue(5 <= self.clock.slept[0] <= 6)

    def test_no_pacing_env_zero_gap_but_counts(self):
        os.environ["HANDSOFF_TEST_NO_PACING"] = "1"
        p = self.pacer()
        p.before_linkedin("batch"); p.before_linkedin("batch")
        self.assertEqual(self.clock.slept, [])
        self.assertEqual(self.count(), 2)

    def test_url_mode_has_gap(self):
        p = self.pacer()
        p.before_linkedin("url"); p.before_linkedin("url")
        self.assertEqual(len(self.clock.slept), 1)


class CapTests(Base):
    def test_cap_40th_ok_41st_refused(self):
        p = self.pacer(linkedin_gap_seconds=[0, 0])
        for i in range(40):
            self.assertIsNone(p.before_linkedin("batch"), i)
        why = p.before_linkedin("batch")
        self.assertEqual(why, "LinkedIn daily cap reached (40) 2026-11-29")
        self.assertEqual(self.count(), 40)
        self.assertEqual(p.before_linkedin("retry"), why)  # refusals sleep for nothing
        self.assertEqual(self.clock.slept, [])

    def test_url_mode_warns_and_allows(self):
        p = self.pacer(linkedin_daily_cap=1, linkedin_gap_seconds=[0, 0])
        p.before_linkedin("batch")
        self.assertIsNone(p.before_linkedin("url"))
        self.assertEqual(self.count(), 2)

    def test_new_day_resets(self):
        p = self.pacer(linkedin_daily_cap=2, linkedin_gap_seconds=[0, 0])
        p.before_linkedin("batch"); p.before_linkedin("batch")
        self.assertIsNotNone(p.before_linkedin("batch"))
        self.clock.t = at(2026, 11, 30, 9, 0)
        self.assertIsNone(p.before_linkedin("batch"))
        self.assertEqual(self.count(), 1)

    def test_cap_zero_means_none(self):
        p = self.pacer(linkedin_daily_cap=0, linkedin_gap_seconds=[0, 0])
        for _ in range(60):
            self.assertIsNone(p.before_linkedin("batch"))

    def test_count_survives_a_new_pacer(self):
        self.pacer(linkedin_daily_cap=2).before_linkedin("batch")
        p2 = self.pacer(linkedin_daily_cap=2)
        p2.before_linkedin("batch")
        self.assertIsNotNone(p2.before_linkedin("batch"))

    def test_corrupt_file_recovers(self):
        self.path.write_text("{not json")
        p = self.pacer()
        self.assertIsNone(p.before_linkedin("batch"))
        self.assertEqual(self.count(), 1)
        self.path.write_text(json.dumps({"day": "2026-11-29", "linkedin_opens": "x"}))
        self.assertIsNone(self.pacer().before_linkedin("batch"))
        self.assertEqual(self.count(), 1)

    def test_unwritable_never_raises(self):
        p = pacing.Pacer(pacing.settings({}), Path(self.tmp.name) / "nope" / "pacing.json",
                         now=self.clock.now, sleep=self.clock.sleep)
        self.assertIsNone(p.before_linkedin("batch"))


class NightTests(Base):
    def go(self, h, mi, mode="batch", **profile):
        self.clock.t = at(2026, 11, 29, h, mi)
        return self.pacer(linkedin_gap_seconds=[0, 0], **profile).before_linkedin(mode)

    def test_default_window(self):
        for mode in ("batch", "retry"):
            self.assertIn("not opened between 23:00 and 07:00", self.go(23, 30, mode))
            self.assertIsNotNone(self.go(6, 59, mode))
            self.assertIsNone(self.go(7, 0, mode))
            self.assertIsNone(self.go(22, 59, mode))
            self.path.unlink(missing_ok=True)

    def test_url_mode_allowed_at_night(self):
        self.assertIsNone(self.go(3, 0, "url"))

    def test_window_inside_one_day(self):
        self.assertIsNotNone(self.go(2, 0, linkedin_night="01:00-05:00"))
        self.assertIsNone(self.go(23, 30, linkedin_night="01:00-05:00"))
        self.assertIsNone(self.go(5, 0, linkedin_night="01:00-05:00"))

    def test_empty_disables(self):
        self.assertIsNone(self.go(3, 0, linkedin_night=""))


class OffAndValidation(Base):
    def test_pacing_false_does_nothing(self):
        p = self.pacer(linkedin_pacing=False, linkedin_daily_cap=1)
        self.clock.t = at(2026, 11, 29, 3, 0)
        for _ in range(5):
            self.assertIsNone(p.before_linkedin("batch"))
        self.assertEqual(self.clock.slept, [])
        self.assertFalse(self.path.exists())

    def test_defaults(self):
        s = pacing.settings({})
        self.assertEqual((s.on, s.cap, s.gap, s.night[:2]), (True, 40, (20.0, 60.0), (1380, 420)))

    def test_bad_values(self):
        for bad in ({"linkedin_pacing": "yes"}, {"linkedin_daily_cap": -1}, {"linkedin_daily_cap": 1.5},
                    {"linkedin_daily_cap": True}, {"linkedin_gap_seconds": [60, 20]},
                    {"linkedin_gap_seconds": [1, 601]}, {"linkedin_gap_seconds": [-1, 5]},
                    {"linkedin_gap_seconds": 30}, {"linkedin_gap_seconds": [1, 2, 3]},
                    {"linkedin_night": "late"}, {"linkedin_night": "25:00-07:00"},
                    {"linkedin_night": 5}):
            with self.assertRaises(ValueError, msg=bad):
                pacing.settings(bad)


class ApplyWiring(unittest.TestCase):
    def test_refuse_note_added_once_and_status_kept(self):
        code = ("import apply\n"
                "j={'status':'new','notes':'x'}\n"
                "apply.refuse_linkedin(j,'LinkedIn daily cap reached (40) 2026-11-29')\n"
                "apply.refuse_linkedin(j,'LinkedIn daily cap reached (40) 2026-11-29')\n"
                "print(j['status'], '|', j['notes'])\n")
        with tempfile.TemporaryDirectory() as d:
            env = dict(os.environ, HANDSOFF_DATA_DIR=d, HANDSOFF_NO_UPDATE="1", CI="1")
            r = subprocess.run([sys.executable, "-c", code], cwd=HERE, env=env, capture_output=True, text=True)
        self.assertEqual(r.stdout.strip().splitlines()[-1], "new | x | LinkedIn daily cap reached (40) 2026-11-29", r.stderr)

    def test_apply_calls_pacer_before_resolving(self):
        src = (HERE / "apply.py").read_text()
        self.assertIn("pacing.settings(profile)", src)
        self.assertLess(src.index("pacer.before_linkedin(mode)"), src.index("manual_submit.start_job(ctx)"))
        self.assertLess(src.index("pacer.before_linkedin(mode)"), src.index("work, url = resolve_linkedin(ctx, page, url"))


if __name__ == "__main__":
    unittest.main()
