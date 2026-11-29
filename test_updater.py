"""updater.py: HandsOff moves to the newest main only when nothing on this computer can be lost.

Each test makes a throwaway "GitHub" (a bare repo) and a copy of it, like a user's folder.
"""
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

import updater

GIT_ENV = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t",
               GIT_COMMITTER_EMAIL="t@t", GIT_CONFIG_NOSYSTEM="1", HOME=tempfile.gettempdir())


def run(cwd, *args):
    r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, env=GIT_ENV)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


class Updater(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = Path(self.tmp.name).resolve()
        self.origin, self.dev, self.user = t / "origin.git", t / "dev", t / "user"
        run(t, "init", "-q", "--bare", "-b", "main", str(self.origin))
        run(t, "clone", "-q", str(self.origin), str(self.dev))
        run(self.dev, "checkout", "-q", "-b", "main")
        self.commit("web.py", "v1\n", extra={"requirements.txt": "pyyaml\n", ".gitignore": "profiles/\n"})
        run(self.dev, "push", "-q", "origin", "main")
        run(t, "clone", "-q", str(self.origin), str(self.user))
        p = mock.patch.object(updater, "ROOT", self.user)
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(self.tmp.cleanup)
        os.environ.pop("HANDSOFF_NO_UPDATE", None)

    def commit(self, name, text, where=None, extra=None):
        where = where or self.dev
        for n, t in {name: text, **(extra or {})}.items():
            (where / n).write_text(t)
            run(where, "add", n)
        run(where, "commit", "-q", "-m", f"change {name}")

    def publish(self, name="web.py", text="v2\n", **kw):
        """A new version lands on GitHub's main."""
        self.commit(name, text, **kw)
        run(self.dev, "push", "-q", "origin", "main")

    def head(self):
        return run(self.user, "rev-parse", "HEAD")

    def test_up_to_date(self):
        self.assertEqual(updater.update()["state"], "current")

    def test_updates_when_clean_and_keeps_personal_files(self):
        (self.user / "profiles" / "me").mkdir(parents=True)
        (self.user / "profiles" / "me" / "tracker.csv").write_text("mine\n")
        (self.user / "notes.txt").write_text("untracked, mine\n")
        self.publish()
        self.assertEqual(updater.check()["state"], "available")
        r = updater.update()
        self.assertEqual(r["state"], "updated", r)
        self.assertEqual((self.user / "web.py").read_text(), "v2\n")
        self.assertEqual(self.head(), run(self.dev, "rev-parse", "HEAD"))
        self.assertEqual((self.user / "profiles" / "me" / "tracker.csv").read_text(), "mine\n")
        self.assertEqual((self.user / "notes.txt").read_text(), "untracked, mine\n")
        self.assertIn("updated itself", r["message"])

    def test_changed_file_blocks_and_nothing_moves(self):
        self.publish()
        (self.user / "web.py").write_text("my own edit\n")
        before = self.head()
        r = updater.update()
        self.assertEqual(r["state"], "dirty")
        self.assertIn("web.py", r["message"])
        self.assertEqual(self.head(), before)
        self.assertEqual((self.user / "web.py").read_text(), "my own edit\n")

    def branch(self):
        return run(self.user, "symbolic-ref", "--short", "-q", "HEAD")

    def test_clean_test_branch_moves_back_to_main(self):
        run(self.user, "checkout", "-q", "-b", "codex/dashboard-charcoal")
        self.publish()
        self.assertEqual(updater.check()["state"], "available")
        r = updater.update()
        self.assertEqual(r["state"], "updated", r)
        self.assertIn('test version ("codex/dashboard-charcoal") back to the main one', r["message"])
        self.assertEqual(self.branch(), "main")
        self.assertEqual(self.head(), run(self.dev, "rev-parse", "HEAD"))
        self.assertEqual((self.user / "web.py").read_text(), "v2\n")
        self.assertEqual(run(self.user, "rev-parse", "--abbrev-ref", "main@{upstream}"), "origin/main")
        self.assertIn("codex/dashboard-charcoal", run(self.user, "branch"))  # the test branch is kept
        self.assertEqual(updater.update()["state"], "current")

    def test_merged_test_branch_moves_back_even_with_nothing_new(self):
        """A branch whose work is already in main (merged PR) just goes back to main."""
        run(self.user, "checkout", "-q", "-b", "feature")
        self.commit("web.py", "feature\n", where=self.user)
        run(self.user, "push", "-q", "origin", "feature")
        run(self.dev, "fetch", "-q", "origin", "feature")
        run(self.dev, "merge", "-q", "--no-ff", "-m", "merge feature", "FETCH_HEAD")
        run(self.dev, "push", "-q", "origin", "main")
        r = updater.update()
        self.assertEqual(r["state"], "updated", r)
        self.assertEqual(self.branch(), "main")
        self.assertEqual((self.user / "web.py").read_text(), "feature\n")

    def test_old_local_main_is_moved_forward_on_switch(self):
        run(self.user, "checkout", "-q", "-b", "old-test")
        self.publish()
        self.publish(text="v3\n")
        self.assertEqual(updater.update()["state"], "updated")
        self.assertEqual(self.branch(), "main")
        self.assertEqual((self.user / "web.py").read_text(), "v3\n")

    def test_detached_copy_moves_back_to_main(self):
        run(self.user, "checkout", "-q", "--detach")
        self.publish()
        r = updater.update()
        self.assertEqual(r["state"], "updated", r)
        self.assertIn("a fixed version", r["message"])
        self.assertEqual(self.branch(), "main")

    def test_test_branch_with_its_own_commits_stays(self):
        self.publish()
        run(self.user, "checkout", "-q", "-b", "jeremy-test")
        self.commit("web.py", "jeremy's work\n", where=self.user)
        before = self.head()
        r = updater.update()
        self.assertEqual(r["state"], "branch_ahead")
        self.assertIn('"jeremy-test"', r["message"])
        self.assertEqual(self.branch(), "jeremy-test")
        self.assertEqual(self.head(), before)
        self.assertEqual((self.user / "web.py").read_text(), "jeremy's work\n")

    def test_test_branch_with_changed_files_stays(self):
        run(self.user, "checkout", "-q", "-b", "jeremy-test")
        self.publish()
        (self.user / "web.py").write_text("unsaved edit\n")
        r = updater.update()
        self.assertEqual(r["state"], "dirty")
        self.assertEqual(self.branch(), "jeremy-test")
        self.assertEqual((self.user / "web.py").read_text(), "unsaved edit\n")

    def test_local_main_with_own_commits_blocks_switch(self):
        self.commit("web.py", "local main commit\n", where=self.user)
        run(self.user, "checkout", "-q", "-b", "side", "origin/main")
        self.publish()
        self.assertEqual(updater.update()["state"], "ahead")
        self.assertEqual(self.branch(), "side")

    def test_untracked_file_in_the_way_blocks_switch(self):
        run(self.user, "checkout", "-q", "-b", "side")
        self.publish("new.py", "from github\n")
        (self.user / "new.py").write_text("mine\n")
        self.assertEqual(updater.update()["state"], "failed")
        self.assertEqual(self.branch(), "side")
        self.assertEqual((self.user / "new.py").read_text(), "mine\n")

    def test_stay_on_branch_file_keeps_test_branch(self):
        self.publish()
        run(self.user, "checkout", "-q", "-b", "jeremy-test")
        (self.user / ".stay-on-branch").write_text("")
        r = updater.update()
        self.assertEqual(r["state"], "branch")
        self.assertIn('"jeremy-test"', r["message"])
        self.assertIn(".stay-on-branch", r["message"])
        self.assertEqual(self.branch(), "jeremy-test")
        self.assertEqual((self.user / "web.py").read_text(), "v1\n")

    def test_stay_on_branch_env_keeps_test_branch(self):
        self.publish()
        run(self.user, "checkout", "-q", "-b", "jeremy-test")
        with mock.patch.dict(os.environ, {"HANDSOFF_STAY_ON_BRANCH": "1"}):
            self.assertEqual(updater.update()["state"], "branch")
        self.assertEqual(self.branch(), "jeremy-test")

    def test_stay_on_branch_still_updates_main(self):
        (self.user / ".stay-on-branch").write_text("")
        self.publish()
        self.assertEqual(updater.update()["state"], "updated")

    @unittest.skipIf(os.name == "nt", "shell script stands in for python")
    def test_failed_install_after_switch_goes_back_to_the_test_branch(self):
        py, _ = self.fake_python(1)
        run(self.user, "checkout", "-q", "-b", "side")
        before = self.head()
        self.publish(extra={"requirements.txt": "pyyaml\nrequests\n"})
        with mock.patch.object(updater, "in_venv", return_value=True):
            self.assertEqual(updater.update(python=py)["state"], "pkgs_failed")
        self.assertEqual(self.branch(), "side")
        self.assertEqual(self.head(), before)
        self.assertEqual(run(self.user, "rev-parse", "main"), before)  # local main put back too

    def test_local_commits_block(self):
        self.publish()
        self.commit("web.py", "local commit\n", where=self.user)
        before = self.head()
        self.assertEqual(updater.update()["state"], "ahead")
        self.assertEqual(self.head(), before)

    def test_no_internet_just_starts(self):
        self.publish()
        run(self.user, "remote", "set-url", "origin", str(self.origin) + "-missing")
        r = updater.update()
        self.assertEqual(r["state"], "offline")
        self.assertIn("starting the version you have", r["message"])
        self.assertEqual((self.user / "web.py").read_text(), "v1\n")

    def test_sign_in_needed_is_not_called_no_internet(self):
        with mock.patch.object(updater, "_fetch", return_value=(False, "fatal: could not read Username for 'https://github.com': terminal prompts disabled")):
            r = updater.update()
        self.assertEqual(r["state"], "no_access")
        self.assertIn("sign-in", r["message"])

    def test_untracked_file_in_the_way_is_kept(self):
        self.publish("new.py", "from github\n")
        (self.user / "new.py").write_text("mine\n")
        before = self.head()
        self.assertEqual(updater.update()["state"], "failed")
        self.assertEqual((self.user / "new.py").read_text(), "mine\n")
        self.assertEqual(self.head(), before)

    def test_turned_off(self):
        self.publish()
        with mock.patch.dict(os.environ, {"HANDSOFF_NO_UPDATE": "1"}):
            r = updater.update()
        self.assertEqual(r["state"], "off")
        self.assertIsNone(r["message"])

    def test_folder_inside_another_repo_is_left_alone(self):
        inner = self.user / "sub"
        inner.mkdir()
        with mock.patch.object(updater, "ROOT", inner):
            self.assertEqual(updater.update()["state"], "off")

    def fake_python(self, code):
        log = Path(self.tmp.name) / "py.log"
        py = Path(self.tmp.name) / "fakepy"
        py.write_text(f'#!/bin/sh\necho "$@" >> "{log}"\nexit {code}\n')
        py.chmod(0o755)
        return str(py), log

    @unittest.skipIf(os.name == "nt", "shell script stands in for python")
    def test_new_requirements_get_installed(self):
        py, log = self.fake_python(0)
        self.publish(extra={"requirements.txt": "pyyaml\nplaywright>=1.50\n"})
        with mock.patch.object(updater, "in_venv", return_value=True):
            r = updater.update(python=py)
        self.assertEqual(r["state"], "updated_pkgs", r)
        calls = log.read_text().splitlines()
        self.assertIn("-m pip install", calls[0])
        self.assertIn("-m playwright install chromium", calls[1])

    @unittest.skipIf(os.name == "nt", "shell script stands in for python")
    def test_same_requirements_install_nothing(self):
        py, log = self.fake_python(0)
        self.publish()
        with mock.patch.object(updater, "in_venv", return_value=True):
            self.assertEqual(updater.update(python=py)["state"], "updated")
        self.assertFalse(log.exists())

    @unittest.skipIf(os.name == "nt", "shell script stands in for python")
    def test_failed_install_goes_back_to_the_old_version(self):
        py, _ = self.fake_python(1)
        before = self.head()
        self.publish(extra={"requirements.txt": "pyyaml\nrequests\n"})
        with mock.patch.object(updater, "in_venv", return_value=True):
            r = updater.update(python=py)
        self.assertEqual(r["state"], "pkgs_failed")
        self.assertEqual(self.head(), before)
        self.assertEqual((self.user / "web.py").read_text(), "v1\n")
        self.assertEqual(run(self.user, "status", "--porcelain", "--untracked-files=no"), "")

    def test_outside_venv_new_requirements_wait(self):
        before = self.head()
        self.publish(extra={"requirements.txt": "pyyaml\nrequests\n"})
        with mock.patch.object(updater, "in_venv", return_value=False):
            self.assertEqual(updater.update()["state"], "no_venv")
        self.assertEqual(self.head(), before)

    def test_command_line(self):
        self.publish()
        env = dict(os.environ, PYTHONPATH="")
        r = subprocess.run([sys.executable, str(Path(updater.__file__)), "--check"], capture_output=True,
                           text=True, env=env, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)  # this repo itself: any state, never a crash


class WebBanner(unittest.TestCase):
    """The web app's /api/update, and its refusal while a run is going."""

    def setUp(self):
        p = mock.patch.dict(os.environ, {"HANDSOFF_NO_UPDATE": "1"})
        p.start()
        self.addCleanup(p.stop)

    def test_api_and_busy_refusal(self):
        from test_approval import Base, Web, row
        b = Base()
        try:
            box = b.box([row("a", "new")])
            web = Web(box)
            try:
                code, body = web.call("/api/update")
                self.assertEqual((code, body), (200, {"note": None, "available": False, "release": False}))
                web.m.UPDATE.update(note="HandsOff updated itself to the newest version.", available=True)
                self.assertEqual(web.call("/api/update")[1]["available"], True)
                self.assertEqual(web.call("/api/update/dismiss", {})[0], 200)
                self.assertIsNone(web.m.UPDATE["note"])
                busy = mock.Mock(done=False)
                web.m.RUNS["tester"] = busy
                code, body = web.call("/api/update", {})
                self.assertEqual(code, 400)
                self.assertIn("run finishes", body["error"])
                del web.m.RUNS["tester"]
                off = {"state": "off", "message": "HandsOff can't update itself because this folder wasn't set up with git."}
                with mock.patch.object(web.m.updater, "update", return_value=off) as up:
                    code, body = web.call("/api/update", {})
                self.assertEqual(code, 400)
                self.assertIn("set up with git", body["error"])
                up.assert_called_once()
            finally:
                web.close()
        finally:
            b.doCleanups()

    def test_banner_in_the_page(self):
        from playwright.sync_api import sync_playwright
        from test_approval import Base, Web, row
        b = Base()
        try:
            web = Web(b.box([row("a", "new")]))
            b.addCleanup(web.close)
            web.m.UPDATE.update(note="HandsOff updated itself to the newest version.", available=False)
            with sync_playwright() as pw:
                browser = pw.chromium.launch()
                try:
                    page = browser.new_page()
                    page.goto(web.base)
                    banner = page.locator("#update")
                    banner.get_by_text("updated itself").wait_for()
                    banner.get_by_role("button", name="OK").click()
                    banner.wait_for(state="hidden")
                    self.assertIsNone(web.m.UPDATE["note"])
                    web.m.UPDATE["available"] = True
                    page.reload()
                    banner.get_by_role("button", name="Update and restart").wait_for()
                    self.assertIn("keeps your profiles and tracker", banner.inner_text())
                finally:
                    browser.close()
        finally:
            b.doCleanups()


SHA_OLD = "a" * 64
SHA_NEW = "b" * 64


class _Sha(BaseHTTPRequestHandler):
    body = (SHA_NEW + "  handsoff-source.zip\n").encode()

    def do_GET(self):
        if not self.path.startswith("/handsoff-source.sha256?fresh="):
            self.send_response(404)
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Length", str(len(self.body)))
        self.end_headers()
        self.wfile.write(self.body)

    def log_message(self, *a):
        pass


class ReleaseCheck(unittest.TestCase):
    """R3: release mode asks the published checksum, never git."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        _Sha.body = (SHA_NEW + "  handsoff-source.zip\n").encode()
        self.srv = HTTPServer(("127.0.0.1", 0), _Sha)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)
        p = mock.patch.dict(os.environ, {
            "HANDSOFF_RELEASE_MODE": "1", "HANDSOFF_VERSION": SHA_OLD, "HANDSOFF_SUPPORT_DIR": self.tmp,
            "HANDSOFF_RELEASE_URL": f"http://127.0.0.1:{self.srv.server_address[1]}"})
        p.start()
        self.addCleanup(p.stop)
        g = mock.patch.object(updater, "git", side_effect=AssertionError("no git in release mode"))
        g.start()
        self.addCleanup(g.stop)

    def test_newer_is_available(self):
        r = updater.check()
        self.assertEqual(r["state"], "available")
        self.assertEqual(r["version"], SHA_NEW)

    def test_same_is_current(self):
        with mock.patch.dict(os.environ, {"HANDSOFF_VERSION": SHA_NEW}):
            self.assertEqual(updater.check()["state"], "current")

    def test_skip_version_is_not_offered(self):
        Path(self.tmp, "skip-version").write_text(SHA_NEW.upper() + "\n")
        self.assertEqual(updater.check()["state"], "current")

    def test_bad_content_fails(self):
        for bad in (b"not a sha\n", b"", b"abc\n"):
            _Sha.body = bad
            self.assertEqual(updater.check()["state"], "failed", bad)

    def test_server_down_is_offline(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.assertEqual(updater.check()["state"], "offline")

    def test_missing_env_is_off(self):
        for key in ("HANDSOFF_VERSION", "HANDSOFF_RELEASE_URL"):
            with mock.patch.dict(os.environ):
                os.environ.pop(key)
                self.assertEqual(updater.check()["state"], "off")

    def test_update_stays_off(self):
        self.assertEqual(updater.update()["state"], "off")

    def test_git_path_untouched_without_release_mode(self):
        with mock.patch.dict(os.environ):
            os.environ.pop("HANDSOFF_RELEASE_MODE")
            os.environ["HANDSOFF_NO_UPDATE"] = "1"
            self.assertEqual(updater.check()["state"], "off")  # git path's own "off", no http call


class ReleaseBannerPage(unittest.TestCase):
    def test_release_banner_text(self):
        from playwright.sync_api import sync_playwright
        from test_approval import Base, Web, row
        b = Base()
        try:
            with mock.patch.dict(os.environ, {"HANDSOFF_NO_UPDATE": "1", "HANDSOFF_RELEASE_MODE": "1"}):
                web = Web(b.box([row("a", "new")]))
                b.addCleanup(web.close)
                web.m.UPDATE.update(note=None, available=True)
                with sync_playwright() as pw:
                    browser = pw.chromium.launch()
                    try:
                        page = browser.new_page()
                        page.goto(web.base)
                        banner = page.locator("#update")
                        banner.get_by_role("button", name="Restart to update").wait_for()
                        self.assertIn("a minute or two", banner.inner_text())
                    finally:
                        browser.close()
        finally:
            b.doCleanups()


class WebRelease(unittest.TestCase):
    """R3: the page's button in release mode asks the launcher for a restart."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        p = mock.patch.dict(os.environ, {"HANDSOFF_RELEASE_MODE": "1", "HANDSOFF_VERSION": SHA_OLD,
                                         "HANDSOFF_SUPPORT_DIR": self.tmp, "HANDSOFF_NO_UPDATE": "1"})
        p.start()
        self.addCleanup(p.stop)

    def test_api_busy_and_restart_request(self):
        from test_approval import Base, Web, row
        b = Base()
        try:
            web = Web(b.box([row("a", "new")]))
            try:
                web.m.UPDATE.update(note=None, available=True)
                code, body = web.call("/api/update")
                self.assertEqual((code, body["available"], body["release"]), (200, True, True))
                web.m.RUNS["tester"] = mock.Mock(done=False)
                code, body = web.call("/api/update", {})
                self.assertEqual(code, 400)
                self.assertIn("run finishes", body["error"])
                self.assertFalse(Path(self.tmp, "restart-request").exists())
                del web.m.RUNS["tester"]
                web.m.SERVER["srv"] = fake_srv = mock.Mock()
                with mock.patch.object(web.m.updater, "update", side_effect=AssertionError("no update()")):
                    code, body = web.call("/api/update", {})
                self.assertEqual(code, 200)
                self.assertEqual((body["restarting"], body["release"]), (True, True))
                self.assertTrue(Path(self.tmp, "restart-request").exists())
                self.assertEqual(web.m.SERVER.get("exit_code"), 75)
                self.assertFalse(web.m.UPDATE["available"])
            finally:
                web.m.SERVER.pop("exit_code", None)
                web.m.SERVER.pop("srv", None)
                web.close()
        finally:
            b.doCleanups()

    def test_web_py_exits_75_after_the_restart_button(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        data = tempfile.mkdtemp()
        env = dict(os.environ, HANDSOFF_DATA_DIR=data, PYTHONPATH="")
        p = subprocess.Popen([sys.executable, str(Path(updater.__file__).parent / "web.py"), "--port", str(port),
                              "--no-open"], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        try:
            base = f"http://127.0.0.1:{port}"
            token = None
            for _ in range(100):
                try:
                    html = urllib.request.urlopen(base + "/", timeout=2).read().decode()
                    token = re.search(r"[\"']([A-Za-z0-9_-]{30,})[\"']", html).group(1)
                    break
                except Exception:
                    time.sleep(0.2)
            self.assertTrue(token, "web.py didn't start")
            req = urllib.request.Request(base + "/api/update", data=b"{}", method="POST",
                                         headers={"X-Token": token, "Content-Type": "application/json"})
            body = json.loads(urllib.request.urlopen(req, timeout=5).read())
            self.assertTrue(body["restarting"])
            self.assertEqual(p.wait(timeout=30), 75)
            self.assertTrue(Path(self.tmp, "restart-request").exists())
        finally:
            if p.poll() is None:
                p.kill()
            p.stdout.close()


if __name__ == "__main__":
    unittest.main()
