"""M0: job_end.after never raises and never changes the job; apply.set_result still sets the status when it fails."""
import io
import sys
import types
import unittest
from contextlib import redirect_stderr
from unittest import mock

import job_end


def fake_module(name, fn=None):
    m = types.ModuleType(name)
    if fn:
        m.on_job_end = fn
    return m


class AfterTests(unittest.TestCase):
    def test_missing_listener_is_skipped(self):
        with mock.patch.object(job_end, "LISTENERS", ("no_such_listener_zz",)):
            job_end.after("/tmp", {"status": "new"})  # no error

    def test_listener_is_called_with_folder_and_job(self):
        seen = []
        sys.modules["zz_listener_ok"] = fake_module("zz_listener_ok", lambda f, j: seen.append((f, dict(j))))
        self.addCleanup(sys.modules.pop, "zz_listener_ok", None)
        with mock.patch.object(job_end, "LISTENERS", ("zz_listener_ok",)):
            job_end.after("/x", {"status": "reviewed"})
        self.assertEqual(seen, [("/x", {"status": "reviewed"})])

    def test_raising_listener_is_swallowed_and_next_still_runs(self):
        seen = []

        def boom(f, j):
            raise RuntimeError("bad listener")
        sys.modules["zz_boom"] = fake_module("zz_boom", boom)
        sys.modules["zz_after"] = fake_module("zz_after", lambda f, j: seen.append(1))
        self.addCleanup(sys.modules.pop, "zz_boom", None)
        self.addCleanup(sys.modules.pop, "zz_after", None)
        err = io.StringIO()
        with mock.patch.object(job_end, "LISTENERS", ("zz_boom", "zz_after")), redirect_stderr(err):
            job_end.after("/x", {})
        self.assertEqual(seen, [1])
        self.assertEqual(err.getvalue().count("\n"), 1)
        self.assertIn("zz_boom", err.getvalue())

    def test_module_without_hook_is_ignored(self):
        sys.modules["zz_nohook"] = fake_module("zz_nohook")
        self.addCleanup(sys.modules.pop, "zz_nohook", None)
        with mock.patch.object(job_end, "LISTENERS", ("zz_nohook",)):
            job_end.after("/x", {})

    def test_default_listeners_are_the_planned_ones(self):
        self.assertEqual(job_end.LISTENERS, ("essay_log", "fill_stats"))


class SetResultTests(unittest.TestCase):
    def test_status_is_set_even_when_the_hook_raises(self):
        import apply
        job = {"status": "new", "notes": ""}
        with mock.patch.object(apply.job_end, "after", side_effect=RuntimeError("x")):
            apply.set_result(job, "reviewed:ok")
        self.assertEqual((job["status"], job["notes"]), ("reviewed", "ok"))

    def test_hook_gets_the_finished_job(self):
        import apply
        job = {"status": "new", "notes": ""}
        with mock.patch.object(apply.job_end, "after") as m:
            apply.set_result(job, "submitted")
        self.assertEqual(m.call_args[0][1]["status"], "submitted")


if __name__ == "__main__":
    unittest.main()
