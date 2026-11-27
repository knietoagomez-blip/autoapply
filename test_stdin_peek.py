"""T4: the LinkedIn wait loop's skip check works without select.select on Windows."""
import io, os, subprocess, sys, types, unittest
from pathlib import Path
from unittest import mock

import stdin_peek

HERE = Path(__file__).parent


class StdinPeekTest(unittest.TestCase):
    def test_pipe_with_and_without_a_line(self):
        code = ("import sys, time, stdin_peek\n"
                "print(stdin_peek.line_ready(), flush=True)\n"
                "sys.stdin.readline()\n"  # wait for the parent to write
                "time.sleep(0)\n")
        p = subprocess.Popen([sys.executable, "-c", code], cwd=HERE, stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, text=True)
        self.assertEqual(p.stdout.readline().strip(), "False")
        p.communicate("\n", timeout=20)
        code2 = "import time, stdin_peek; time.sleep(0.5); print(stdin_peek.skip_typed())"
        out = subprocess.run([sys.executable, "-c", code2], cwd=HERE, input="s\n", capture_output=True,
                             text=True, timeout=20).stdout.strip()
        self.assertEqual(out, "True")

    def test_other_text_is_not_a_skip(self):
        code = "import stdin_peek; print(stdin_peek.skip_typed())"
        out = subprocess.run([sys.executable, "-c", code], cwd=HERE, input="go\n", capture_output=True,
                             text=True, timeout=20).stdout.strip()
        self.assertEqual(out, "False")

    def test_windows_console_uses_kbhit(self):
        fake = types.SimpleNamespace(kbhit=lambda: True)
        stream = mock.Mock(isatty=lambda: True)
        with mock.patch.object(os, "name", "nt"), mock.patch.dict(sys.modules, {"msvcrt": fake}):
            self.assertTrue(stdin_peek.line_ready(stream))
        fake.kbhit = lambda: False
        with mock.patch.object(os, "name", "nt"), mock.patch.dict(sys.modules, {"msvcrt": fake}):
            self.assertFalse(stdin_peek.line_ready(stream))

    def test_errors_mean_no_line_instead_of_a_crash(self):
        broken = types.SimpleNamespace(kbhit=mock.Mock(side_effect=OSError("no console")))
        stream = mock.Mock(isatty=lambda: True)
        with mock.patch.object(os, "name", "nt"), mock.patch.dict(sys.modules, {"msvcrt": broken}):
            self.assertFalse(stdin_peek.line_ready(stream))
        # select on something that isn't a file (what Windows did) answers False, not an exception
        self.assertFalse(stdin_peek.line_ready(io.StringIO("s\n")))

    def test_apply_no_longer_calls_select(self):
        src = (HERE / "apply.py").read_text()
        self.assertNotIn("select.select", src)
        self.assertIn("stdin_peek.skip_typed()", src)


if __name__ == "__main__":
    unittest.main()
