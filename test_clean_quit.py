"""Clean quit and /api/ping (chunk Q).

Real web.py in a throwaway copy, with a stand-in find_jobs.py that holds the person's run lock and
starts a grandchild (`sleep`), like apply.py does with Chromium. Nothing here opens a browser or
submits an application.
"""
import json
import os
import signal
import socket
import subprocess
import sys
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

import test_approval as ta

POSIX = os.name == "posix"

FAKE_FIND = '''
import os, signal, subprocess, sys, time
from pathlib import Path
import paths
paths.ACTIVE.lock()
def q(*a):
    raise SystemExit(143)
signal.signal(signal.SIGTERM, q)
g = subprocess.Popen(["sleep", "300"])
Path("grandchild.pid").write_text(str(g.pid))
Path("ready").write_text("1")
time.sleep(300)
'''


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    try:  # a zombie still answers kill 0
        return Path(f"/proc/{pid}/stat").read_text().split(")")[-1].split()[0] != "Z"
    except OSError:
        return True


def wait_for(cond, secs=15):
    end = time.time() + secs
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.05)
    return False


class Live:
    """web.py started as its own process in a sandbox."""

    def __init__(self, test):
        self.box = ta.Sandbox([ta.row("a", "new", ta.YES)])
        test.addCleanup(self.box.close)
        (self.box.root / "find_jobs.py").write_text(FAKE_FIND)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        env = dict(self.box.env(), HANDSOFF_NO_UPDATE="1", HANDSOFF_VERSION="v-test")
        self.p = subprocess.Popen([sys.executable, "-B", "web.py", "--port", str(self.port), "--no-open"],
                                  cwd=self.box.root, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                  text=True)
        test.addCleanup(self.kill)
        if not wait_for(self.up):
            self.p.kill()
            out = self.p.communicate(timeout=10)[0] or ""
            raise AssertionError("web.py did not start in 15 s. Its output:\n" + out[-4000:])
        page = self.get("/", token=False)
        self.token = page.split('const TOKEN="')[1].split('"')[0]
        test.live = self

    def base(self):
        return f"http://127.0.0.1:{self.port}"

    def up(self):
        try:
            self.get("/api/ping", token=False)
            return True
        except Exception:
            return False

    def get(self, path, token=True, host=None):
        h = {"Host": host} if host else {}
        req = urllib.request.Request(self.base() + path, headers=h)
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.read().decode()

    def post(self, path, body):
        req = urllib.request.Request(self.base() + path, data=json.dumps({"person": "tester", **body}).encode(),
                                     headers={"X-Token": self.token})
        with urllib.request.urlopen(req, timeout=10) as r:
            return json.loads(r.read())

    def kill(self):
        if self.p.poll() is None:
            self.p.kill()
            self.p.wait()
        if self.p.stdout:
            self.p.stdout.close()
        pid = self.box.root / "grandchild.pid"
        if pid.exists():
            try:
                os.kill(int(pid.read_text()), signal.SIGKILL)
            except (OSError, ValueError):
                pass


@unittest.skipUnless(POSIX, "process groups and signals are POSIX here")
class QuitTests(unittest.TestCase):
    def start_run(self):
        live = Live(self)
        live.post("/api/find", {})
        root = live.box.root
        self.assertTrue(wait_for(lambda: (root / "ready").exists()), "fake run did not start")
        self.gc = int((root / "grandchild.pid").read_text())
        self.lock = live.box.person / ".run.lock"
        self.assertTrue(alive(self.gc))
        self.assertTrue(self.lock.exists())
        return live

    def test_sigterm_stops_everything(self):
        for sig in (signal.SIGTERM, signal.SIGHUP):
            with self.subTest(sig=sig.name):
                live = self.start_run()
                t = time.time()
                live.p.send_signal(sig)
                self.assertEqual(live.p.wait(15), 0)
                self.assertLess(time.time() - t, 15)
                self.assertTrue(wait_for(lambda: not alive(self.gc), 5), "grandchild still running")
                self.assertFalse(self.lock.exists(), "run lock left behind")

    def test_page_stop_button_kills_the_group(self):
        live = self.start_run()
        live.post("/api/stop", {})
        self.assertTrue(wait_for(lambda: not alive(self.gc), 15), "grandchild still running")
        self.assertTrue(wait_for(lambda: not self.lock.exists(), 5))
        self.assertIsNone(live.p.poll(), "stopping a run must not stop the app")

    def test_stop_twice_is_safe(self):
        live = self.start_run()
        live.post("/api/stop", {})
        try:
            live.post("/api/stop", {})
        except urllib.error.HTTPError:
            pass
        self.assertTrue(wait_for(lambda: not alive(self.gc), 15))
        self.assertIsNone(live.p.poll())


class PingTests(unittest.TestCase):
    def test_ping_shape_without_token(self):
        live = Live(self)
        d = json.loads(live.get("/api/ping", token=False))
        self.assertEqual(set(d), {"app", "version", "release", "data", "busy", "pid"})
        self.assertEqual(d["app"], "HandsOff")
        self.assertEqual(d["version"], "v-test")
        self.assertIs(d["release"], False)
        self.assertEqual(d["busy"], 0)
        self.assertEqual(d["pid"], live.p.pid)
        self.assertIsInstance(d["data"], str)

    def test_wrong_host_refused(self):
        live = Live(self)
        with self.assertRaises(urllib.error.HTTPError) as e:
            live.get("/api/ping", host="evil.example")
        self.assertEqual(e.exception.code, 403)

    @unittest.skipUnless(POSIX, "needs a live run")
    def test_busy_counts_live_runs(self):
        live = Live(self)
        live.post("/api/find", {})
        self.assertTrue(wait_for(lambda: (live.box.root / "ready").exists()))
        self.assertEqual(json.loads(live.get("/api/ping"))["busy"], 1)


@unittest.skipUnless(POSIX, "signals")
class ApplyTermTests(ta.Base):
    def test_apply_sigterm_unwinds(self):
        b = self.box([ta.row("a", "new", ta.YES)])
        (b.root / "during_run.py").write_text(
            "from pathlib import Path\nimport time\n(ROOT / 'ready').write_text('1')\ntime.sleep(300)\n")
        p = subprocess.Popen([sys.executable, "-B", "apply.py", "--yes"], cwd=b.root, env=b.env(),
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        self.addCleanup(lambda: p.poll() is None and p.kill())
        self.assertTrue(wait_for(lambda: (b.root / "ready").exists()))
        self.assertTrue((b.person / ".run.lock").exists())
        p.send_signal(signal.SIGTERM)
        self.assertEqual(p.wait(15), 143)
        self.assertFalse((b.person / ".run.lock").exists())
        r = b.rows()[0]
        self.assertEqual(r["status"], "new")
        self.assertIn("stopped when HandsOff closed", r["notes"])


if __name__ == "__main__":
    unittest.main()
