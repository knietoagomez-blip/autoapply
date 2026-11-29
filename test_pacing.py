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


class ApplicationLimitTests(Base):
    """R7: quiet_hours and daily_application_cap, separate from the LinkedIn settings."""

    def apps(self):
        return json.loads(self.path.read_text())["applications"]

    def test_keys_absent_means_no_refusals_and_no_file(self):
        p = self.pacer()
        self.clock.t = at(2026, 11, 29, 3, 0)
        for _ in range(60):
            self.assertIsNone(p.before_application("batch"))
        self.assertFalse(self.path.exists())

    def test_quiet_hours_crossing_midnight(self):
        p = self.pacer(quiet_hours="23:00-07:00")
        for h, m, refused in ((22, 59, False), (23, 0, True), (2, 30, True), (6, 59, True), (7, 0, False), (12, 0, False)):
            self.clock.t = at(2026, 11, 29, h, m)
            why = p.before_application("batch")
            self.assertEqual(bool(why), refused, (h, m))
        self.clock.t = at(2026, 11, 29, 1, 0)
        self.assertEqual(p.before_application("retry"),
                         "Not starting new applications between 23:00 and 07:00 (quiet_hours in profile.yaml)")

    def test_quiet_hours_inside_one_day(self):
        p = self.pacer(quiet_hours="12:00-13:30")
        self.clock.t = at(2026, 11, 29, 12, 45)
        self.assertIn("12:00 and 13:30", p.before_application("batch"))
        self.clock.t = at(2026, 11, 29, 13, 30)
        self.assertIsNone(p.before_application("batch"))

    def test_quiet_hours_independent_of_linkedin_pacing_false(self):
        p = self.pacer(linkedin_pacing=False, quiet_hours="23:00-07:00")
        self.clock.t = at(2026, 11, 29, 23, 30)
        self.assertTrue(p.before_application("batch"))

    def test_cap_counted_across_two_pacers_same_day(self):
        a = self.pacer(daily_application_cap=3)
        self.assertIsNone(a.before_application("batch"))
        self.assertIsNone(a.before_application("batch"))
        b = self.pacer(daily_application_cap=3)
        self.assertIsNone(b.before_application("retry"))
        self.assertEqual(self.apps(), 3)
        self.assertEqual(b.before_application("batch"), "Daily application cap reached (3) 2026-11-29")
        self.assertEqual(self.apps(), 3)  # a refusal is not counted

    def test_next_day_resets(self):
        p = self.pacer(daily_application_cap=1)
        self.assertIsNone(p.before_application("batch"))
        self.assertTrue(p.before_application("batch"))
        self.clock.t = at(2026, 11, 30, 9, 0)
        self.assertIsNone(p.before_application("batch"))
        self.assertEqual(self.apps(), 1)

    def test_url_mode_warns_only_and_counts(self):
        p = self.pacer(daily_application_cap=1, quiet_hours="00:00-23:59")
        self.assertIsNone(p.before_application("url"))
        self.assertIsNone(p.before_application("url"))
        self.assertEqual(self.apps(), 2)

    def test_old_file_without_applications_key(self):
        self.path.write_text(json.dumps({"day": "2026-11-29", "linkedin_opens": 5}))
        p = self.pacer(daily_application_cap=2)
        self.assertIsNone(p.before_application("batch"))
        self.assertEqual(json.loads(self.path.read_text()), {"day": "2026-11-29", "linkedin_opens": 5, "applications": 1})

    def test_linkedin_and_application_counts_do_not_mix(self):
        p = self.pacer(daily_application_cap=5)
        os.environ["HANDSOFF_TEST_NO_PACING"] = "1"
        self.assertIsNone(p.before_application("batch"))
        self.assertIsNone(p.before_linkedin("batch"))
        self.assertEqual(json.loads(self.path.read_text()), {"day": "2026-11-29", "linkedin_opens": 1, "applications": 1})

    def test_validation(self):
        for bad in ({"quiet_hours": "late"}, {"quiet_hours": "25:00-07:00"}, {"quiet_hours": 5},
                    {"daily_application_cap": -1}, {"daily_application_cap": 1.5}, {"daily_application_cap": True},
                    {"daily_application_cap": "3"}):
            with self.assertRaises(ValueError, msg=bad):
                pacing.settings(bad)
        s = pacing.settings({})
        self.assertEqual((s.quiet, s.app_cap), (None, 0))
        s = pacing.settings({"quiet_hours": "22:30-06:15", "daily_application_cap": 12})
        self.assertEqual((s.quiet, s.app_cap), ((1350, 375, "22:30 and 06:15"), 12))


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
        self.assertLess(src.index("pacer.before_linkedin(mode)"), src.index("manual_submit.start_job(ctx, ignore="))
        self.assertLess(src.index("pacer.before_linkedin(mode)"), src.index("work, url = resolve_linkedin(ctx, page, url"))

    def test_apply_stops_the_batch_on_a_refusal_after_the_skip_checks(self):
        src = (HERE / "apply.py").read_text()
        i = src.index("pacer.before_application(mode)")
        self.assertGreater(i, src.index("Apply? [y]es / [s]kip / [q]uit"))
        self.assertLess(i, src.index("pacer.before_linkedin(mode)"))
        self.assertIn('print(f"Stopped: {why}")\n                    break', src)


if __name__ == "__main__":
    unittest.main()
