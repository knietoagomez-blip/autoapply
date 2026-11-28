"""Mac launcher (HandsOff.app): install script builds the bundle, launcher starts or reopens the web app."""
import os
import plistlib
import socket
import subprocess
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent


def fake_bin(d):
    """An `open` that logs its arguments instead of opening anything."""
    log = Path(d) / "open.log"
    stub = Path(d) / "open"
    stub.write_text(f'#!/bin/bash\necho "$@" >> "{log}"\n')
    stub.chmod(0o755)
    # On a Mac the launcher shows messages in an osascript dialog; print them instead so tests never block.
    osa = Path(d) / "osascript"
    dialogs = Path(d) / "dialogs.log"
    osa.write_text(f'#!/bin/bash\n# args: -e "display dialog \\"MESSAGE\\" with title ..."\nprintf \'%s\\n\' "$2" >> "{dialogs}"\n')
    osa.chmod(0o755)
    return log


class MacApp(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dest = Path(self.tmp.name) / "Apps"
        self.bin = Path(self.tmp.name) / "bin"
        self.bin.mkdir()
        self.log = fake_bin(self.bin)
        self.env = dict(os.environ, PATH=f"{self.bin}:{os.environ['PATH']}", HOME=self.tmp.name)
        r = self.install()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.app = self.dest / "HandsOff.app"

    def install(self):
        return subprocess.run(["bash", str(HERE / "install_mac_app.command"), "--dest", str(self.dest), "--no-reveal"],
                              capture_output=True, text=True, env=self.env)

    def tearDown(self):
        self.tmp.cleanup()

    def launch(self, port):
        exe = self.app / "Contents" / "MacOS" / "HandsOff"
        return subprocess.run([str(exe)], capture_output=True, text=True, timeout=20,
                              env=dict(self.env, AUTOAPPLY_PORT=str(port)))

    def test_bundle_layout(self):
        info = plistlib.loads((self.app / "Contents" / "Info.plist").read_bytes())
        self.assertEqual(info["CFBundleExecutable"], "HandsOff")
        self.assertEqual(info["CFBundlePackageType"], "APPL")
        self.assertEqual(info["CFBundleIconFile"], "HandsOff")
        self.assertTrue((self.app / "Contents" / "Resources" / "HandsOff.icns").read_bytes().startswith(b"icns"))
        self.assertTrue(os.access(self.app / "Contents" / "MacOS" / "HandsOff", os.X_OK))
        self.assertEqual((self.app / "Contents" / "Resources" / "repo_path").read_text().strip(), str(HERE))

    def test_replaces_old_autoapply_app(self):
        old = self.dest / "AutoApply.app"
        (old / "Contents" / "Resources").mkdir(parents=True)
        (old / "Contents" / "Resources" / "repo_path").write_text(str(HERE) + "\n")
        other = self.dest / "Other.app"  # someone else's app is left alone
        other.mkdir()
        r = self.install()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(old.exists())
        self.assertIn("AutoApply.app", r.stdout)
        self.assertTrue(other.exists())
        self.assertTrue((self.app / "Contents" / "MacOS" / "HandsOff").exists())

    def test_starts_web_app_in_terminal(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]  # closed again: nothing listens there
        r = self.launch(port)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.log.read_text().strip(), f"-a Terminal {HERE / 'start.command'}")

    def test_already_running_just_opens_page(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            s.listen(1)
            port = s.getsockname()[1]
            r = self.launch(port)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.log.read_text().strip(), f"http://127.0.0.1:{port}/")

    def test_moved_folder_is_reported(self):
        (self.app / "Contents" / "Resources" / "repo_path").write_text("/nowhere/autoapply\n")
        r = self.launch(1)
        self.assertEqual(r.returncode, 1)
        shown = (self.bin / "dialogs.log").read_text()  # the launcher shows it in a dialog on a Mac, else prints it
        self.assertIn("install_mac_app.command again", shown + r.stdout)
        self.assertFalse(self.log.exists())

    def test_reinstall_replaces_old_app(self):
        (self.app / "Contents" / "stale").write_text("x")
        subprocess.run(["bash", str(HERE / "install_mac_app.command"), "--dest", str(self.dest), "--no-reveal"],
                       check=True, capture_output=True, env=self.env)
        self.assertFalse((self.app / "Contents" / "stale").exists())


if __name__ == "__main__":
    unittest.main()
