"""A second apply run that the run lock refuses must not wipe the first run's run.log (T31).
Copies the scripts into a temp folder with one test person, so the real profiles/ is never touched.
Run: python test_run_log.py"""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent


class RunLog(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        for f in HERE.glob("*.py"):
            shutil.copy(f, self.tmp)
        shutil.copy(HERE / "profile.example.yaml", self.tmp)
        self.person = self.tmp / "profiles" / "tester"
        self.person.mkdir(parents=True)
        shutil.copy(HERE / "profile.example.yaml", self.person / "profile.yaml")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_apply(self):
        env = dict(os.environ, AUTOAPPLY_PROFILE="tester")
        return subprocess.run([sys.executable, "apply.py", "--yes", "--limit", "0"], cwd=self.tmp, env=env,
                              capture_output=True, text=True, timeout=120)

    def test_refused_run_keeps_the_log(self):
        (self.person / "run.log").write_text("first run's log\n")
        (self.person / ".run.lock").write_text(str(os.getpid()))  # this test process stands in for a live run
        r = self.run_apply()
        self.assertIn("Another apply run is going", r.stdout + r.stderr)
        self.assertEqual((self.person / "run.log").read_text(), "first run's log\n")

    def test_normal_run_writes_a_fresh_log(self):
        (self.person / "run.log").write_text("old log\n")
        r = self.run_apply()
        log = (self.person / "run.log").read_text()
        self.assertNotIn("old log", log, r.stdout + r.stderr)
        self.assertIn("Profile:", log)  # printed before the lock, copied in after it


if __name__ == "__main__":
    unittest.main()
