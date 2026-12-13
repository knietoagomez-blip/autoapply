"""The approval safeguard through every way of starting an application.

The real apply.py and web.py run in throwaway copies with a made-up profile. Only the browser and
the two form fillers are replaced by recorders, so nothing here can open or submit an application.
The "unchanged when off" tests run the same cases against the code at BASE.
"""
import csv
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

os.environ.setdefault("HANDSOFF_NO_WIKIPEDIA", "1")  # firm_info.py: page tests never look firms up online

import csvstore

REPO = Path(__file__).resolve().parent
BASE = "eca0917"  # the code before the safeguard
COLS = csvstore.COLS

FAKE_FILLERS = '''
import json, os
from pathlib import Path
ROOT = Path(__file__).resolve().parent

def record(url, auto):
    with (ROOT / "calls.log").open("a") as f:
        f.write(json.dumps([url, auto]) + "\\n")
    hook = ROOT / "during_run.py"   # lets a test edit the tracker while a run is going
    if hook.exists():
        exec(hook.read_text(), {"ROOT": ROOT, "url": url})
    return "reviewed"
'''
FAKE_GENERIC = "from fillers import record\ndef handle_cookie_banner(*a, **k): pass\n" \
               "def apply_generic(page, profile, auto_submit=False): return record('generic', auto_submit)\n"
FAKE_WORKDAY = "from fillers import record\ndef ask_human(m): pass\n" \
               "def apply_workday(page, url, profile, auto_submit=False): return record(url, auto_submit)\n"
FAKE_PLAYWRIGHT = '''
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
class Page:
    url = "about:blank"
    def on(self, *a): pass
    def close(self): pass
class Context:
    def __init__(self): self.pages = [Page()]
    def on(self, *a): pass
    def new_page(self): return Page()
    def close(self): pass
class Chromium:
    def launch_persistent_context(self, *a, **k):
        (ROOT / "browser_opened").touch()
        return Context()
class sync_playwright:
    def __enter__(self):
        self.chromium = Chromium()
        return self
    def __exit__(self, *a): pass
'''


def url(name):
    return f"https://t.wd1.myworkdayjobs.com/job/{name}"


def row(name, status, approved="", **extra):
    r = {c: "" for c in COLS}
    r.update(firm=name, title=f"Role {name}", url=url(name), status=status, **extra)
    if approved is not None:
        r["approved_at"] = approved
    return r


YES = "2026-11-26T10:00:00-05:00"
BLOCKED = ("review", "skipped", "ineligible", "submitted")


def matrix():
    """The four statuses that must never run, with and without approved_at, plus other unsafe cases."""
    rows = [row(f"{s}-{tag}", s, a) for s in BLOCKED for tag, a in (("approved", YES), ("plain", ""))]
    rows += [row(f"{s}-approved", s, YES) for s in ("submitted?", "check", "reviewed", "manual", "error", "stuck")]
    rows += [row("new-unapproved", "new"), row("new-blank", "new", "   "), row("retry-unapproved", "retry_later"),
             row("fulltime", "new", YES, job_kind="full_time"),
             row("rotation", "retry_later", YES, job_kind="rotational"),
             row("dup", "new", YES), row("dup", "submitted"),  # same URL already sent on another row
             row("ok-new", "new", YES), row("ok-retry", "retry_later", YES)]
    return rows


class Sandbox:
    def __init__(self, rows, setting="require_approval: true\n", ref=None):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name).resolve()
        if ref:
            data = subprocess.run(["git", "archive", ref], cwd=REPO, capture_output=True, check=True).stdout
            subprocess.run(["tar", "-x", "-C", str(self.root)], input=data, check=True)
        else:
            for f in list(REPO.glob("*.py")) + [REPO / "firms.yaml"]:
                shutil.copy(f, self.root / f.name)
            shutil.copytree(REPO / "webapp", self.root / "webapp")
        (self.root / "fillers.py").write_text(FAKE_FILLERS)
        (self.root / "generic.py").write_text(FAKE_GENERIC)
        (self.root / "workday.py").write_text(FAKE_WORKDAY)
        (self.root / "playwright").mkdir()
        (self.root / "playwright" / "__init__.py").write_text("")
        (self.root / "playwright" / "sync_api.py").write_text(FAKE_PLAYWRIGHT)
        self.person = self.root / "profiles" / "tester"
        self.person.mkdir(parents=True)
        (self.person / "profile.yaml").write_text("first_name: Test\n" + setting)
        self.tracker = self.person / "tracker.csv"
        if rows is not None:
            fields = list(dict.fromkeys(COLS + [k for r in rows for k in r])) if not ref else COLS
            with self.tracker.open("w", newline="", encoding="utf-8") as fh:
                w = csv.DictWriter(fh, fieldnames=fields, restval="", extrasaction="ignore")
                w.writeheader()
                w.writerows(rows)

    def close(self):
        self._tmp.cleanup()

    def env(self):
        return {k: v for k, v in os.environ.items() if k != "AUTOAPPLY_PROFILE"}

    def apply(self, *args, stdin=""):
        return subprocess.run([sys.executable, "-B", "apply.py", *args], cwd=self.root, env=self.env(),
                              input=stdin, capture_output=True, text=True, timeout=60)

    def calls(self):
        f = self.root / "calls.log"
        return [json.loads(x) for x in f.read_text().splitlines()] if f.exists() else []

    def applied(self):
        return [c[0] for c in self.calls()]

    def browser_opened(self):
        return (self.root / "browser_opened").exists()

    def rows(self):
        return csvstore.load_rows(self.tracker)


class Web:
    """The real web server over a sandbox, spoken to over HTTP like the page does."""

    def __init__(self, box):
        sys.path.insert(0, str(REPO))
        try:
            spec = importlib.util.spec_from_file_location(f"web_{id(self)}", box.root / "web.py")
            self.m = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(self.m)
        finally:
            sys.path.remove(str(REPO))
        # web.py takes DATA_ROOT / PROFILES from paths.py, which here is the repo's (cached) copy, so
        # without this the server reads the checkout's real profiles/ (empty on CI: every page test
        # waited out a 30 s timeout). Point it at the sandbox; doctor/support/programs read web.DATA_ROOT.
        self.m.DATA_ROOT = box.root
        self.m.PROFILES = box.root / "profiles"
        # Fail at once (not after a 30 s page timeout per test) if the server can't see the sandbox person.
        want = sorted(p.parent.name for p in (box.root / "profiles").glob("*/profile.yaml"))
        assert set(want) <= set(self.m.people()), \
            f"web.py doesn't see the sandbox profiles {want}: {self.m.people()}"
        self.box = box
        self.srv = getattr(self.m, "Server", self.m.ThreadingHTTPServer)(("127.0.0.1", 0), self.m.Handler)  # older refs: no Server
        self.srv.daemon_threads = True
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()

    def call(self, path, body=None):
        data = None if body is None else json.dumps({"person": "tester", **body}).encode()
        full = self.base + path + ("" if body is not None else "?person=tester")
        req = urllib.request.Request(full, data=data, headers={"X-Token": self.m.TOKEN})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def run(self, body):
        code, state = self.call("/api/apply", body)
        assert code == 200, state
        run = self.m.RUNS["tester"]
        for _ in range(600):
            if run.done:
                return run
            time.sleep(0.05)
        raise AssertionError("run did not finish")


def echo_page_problems(page, test):
    """Print the page's console errors and failed loads to stderr, so a CI log shows why a page test failed."""
    tag = f"[page {test.id().split('.', 1)[-1]}]"
    page.on("console", lambda m: m.type in ("error", "warning") and print(tag, "console", m.type, m.text[:500], file=sys.stderr))
    page.on("requestfailed", lambda r: print(tag, "request failed", r.url, r.failure, file=sys.stderr))
    page.on("response", lambda r: r.status >= 400 and "/api/logo" not in r.url and print(tag, "HTTP", r.status, r.url, file=sys.stderr))


class Base(unittest.TestCase):
    def box(self, rows, **kw):
        b = Sandbox(rows, **kw)
        self.addCleanup(b.close)
        return b

    def web(self, box):
        w = Web(box)
        self.addCleanup(w.close)
        return w


class TerminalGateTests(Base):
    def test_batch_runs_only_approved_new(self):
        for args in (["--yes"], ["--yes", "--limit", "100"]):
            b = self.box(matrix())
            r = b.apply(*args)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(b.applied(), [url("ok-new")], r.stdout)

    def test_batch_without_yes_cannot_be_talked_into_it(self):
        b = self.box(matrix())
        b.apply(stdin="y\n" * 50)
        self.assertEqual(b.applied(), [url("ok-new")])

    def test_retry_runs_only_approved_retry_later(self):
        b = self.box(matrix())
        b.apply("--yes", "--retry")
        self.assertEqual(b.applied(), [url("ok-retry")])

    def test_every_blocked_row_by_explicit_url(self):
        names = sorted({r["firm"] for r in matrix()} - {"ok-new", "ok-retry"})
        for extra in ([], ["--yes"], ["--retry"], ["--yes", "--retry"]):
            with self.subTest(flags=extra):
                b = self.box(matrix())
                before = b.tracker.read_bytes()
                r = b.apply(*extra, *[url(n) for n in names], stdin="y\n" * 50)
                self.assertEqual(b.applied(), [])
                self.assertFalse(b.browser_opened())
                self.assertEqual(r.stdout.count("Not applying ("), len(names), r.stdout)
                self.assertEqual(b.tracker.read_bytes(), before)

    def test_each_blocked_status_alone_never_opens_a_browser(self):
        for status in BLOCKED:
            for approved in ("", YES):
                for args in (["--yes"], ["--yes", "--retry"], ["--yes", url("x")]):
                    with self.subTest(status=status, approved=bool(approved), args=args):
                        b = self.box([row("x", status, approved)])
                        b.apply(*args)
                        self.assertEqual(b.applied(), [])
                        self.assertFalse(b.browser_opened())

    def test_unknown_and_look_alike_urls_are_refused_and_not_added(self):
        b = self.box([row("ok-new", "new", YES)])
        before = b.tracker.read_bytes()
        b.apply("--yes", url("nobody"), url("ok-new") + "?utm_source=x", url("ok-new") + "/", "")
        self.assertEqual(b.applied(), [])
        self.assertEqual(b.tracker.read_bytes(), before)

    def test_approved_urls_do_run_and_only_once(self):
        b = self.box(matrix())
        b.apply("--yes", url("ok-new"), url("ok-retry"), url("ok-new"), url("review-approved"))
        self.assertEqual(b.applied(), [url("ok-new"), url("ok-retry")])

    def test_limit_counts_only_approved_jobs(self):
        b = self.box([row(f"u{i}", "new") for i in range(10)] + [row("a", "new", YES), row("b", "new", YES)])
        b.apply("--yes", "--limit", "1")
        self.assertEqual(b.applied(), [url("a")])

    def test_old_tracker_without_approved_at_runs_nothing(self):
        b = self.box([row("a", "new", None), row("b", "retry_later", None)])
        for args in ([], ["--retry"], [url("a")], [url("b")]):
            b.apply("--yes", *args)
        self.assertEqual(b.applied(), [])

    def test_auto_submit_is_refused_even_for_approved_jobs(self):
        for flag in ("--auto-submit", "--auto-s"):  # argparse also accepts abbreviations
            b = self.box([row("ok-new", "new", YES)])
            r = b.apply("--yes", flag)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("--auto-submit is not allowed", r.stderr)
            self.assertEqual(b.applied(), [])

    def test_unclear_setting_stops_the_run(self):
        for value in ('"false"', '"true"', "maybe", "0"):
            with self.subTest(value=value):
                b = self.box([row("a", "new")], setting=f"require_approval: {value}\n")
                self.assertNotEqual(b.apply("--yes").returncode, 0)
                self.assertEqual(b.applied(), [])

    def test_row_changed_during_a_run_is_not_applied_and_edit_survives(self):
        b = self.box([row("a", "new", YES), row("b", "new", YES)])
        (b.root / "during_run.py").write_text(
            "import csvstore\n"
            "f = ROOT / 'profiles' / 'tester' / 'tracker.csv'\n"
            "rs = csvstore.load_rows(f)\n"
            f"next(r for r in rs if r['url'] == '{url('b')}').update(status='skipped', approved_at='')\n"
            "csvstore.save_rows(rs, f)\n")
        b.apply("--yes")
        self.assertEqual(b.applied(), [url("a")])
        self.assertEqual([r["status"] for r in b.rows()], ["reviewed", "skipped"])

    def test_status_transitions_retry_keeps_approval_but_reviewed_cannot_rerun(self):
        b = self.box([row("a", "new", YES)])
        b.apply("--yes")
        self.assertEqual((b.rows()[0]["status"], b.rows()[0]["approved_at"]), ("reviewed", YES))
        b.apply("--yes", url("a"))
        self.assertEqual(b.applied(), [url("a")])  # still just the first run


class WebGateTests(Base):
    NAMES = sorted({r["firm"] for r in matrix()} - {"ok-new", "ok-retry"})

    def test_single_apply_button(self):
        b = self.box(matrix())
        w = self.web(b)
        for name in self.NAMES:
            with self.subTest(name=name):
                run = w.run({"urls": [url(name)]})
                self.assertEqual(run.results, [])
        self.assertEqual(b.applied(), [])
        self.assertFalse(b.browser_opened())
        w.run({"urls": [url("ok-new")]})
        self.assertEqual(b.applied(), [url("ok-new")])

    def test_apply_next_5(self):
        b = self.box(matrix())
        self.web(b).run({"limit": 5})
        self.assertEqual(b.applied(), [url("ok-new")])

    def test_retry_button(self):
        b = self.box(matrix())
        self.web(b).run({"retry": True, "limit": 25})
        self.assertEqual(b.applied(), [url("ok-retry")])

    def test_bulk_apply(self):
        b = self.box(matrix())
        self.web(b).run({"urls": [url(n) for n in self.NAMES + ["ok-new", "ok-retry", "nobody"]]})
        self.assertEqual(b.applied(), [url("ok-new"), url("ok-retry")])

    def test_extra_request_fields_cannot_switch_on_auto_submit_or_approve(self):
        b = self.box(matrix())
        self.web(b).run({"urls": [url("review-plain"), "--auto-submit"], "auto_submit": True,
                         "approve": True, "yes": True})
        self.assertEqual(b.applied(), [])

    def test_tracker_tells_the_page_what_can_run(self):
        b = self.box(matrix())
        _, t = self.web(b).call("/api/tracker")
        self.assertTrue(t["approval"])
        self.assertEqual(sorted(r["url"] for r in t["rows"] if r["can_apply"]), [url("ok-new"), url("ok-retry")])
        self.assertNotIn("can_apply", b.tracker.read_text())


class WebApproveTests(Base):
    def start_rows(self):
        return [row(s, s, "", my_extra="keep") for s in
                ("review", "new", "skipped", "ineligible", "submitted", "submitted?", "check", "stuck")]

    def test_single_approve_then_apply(self):
        b = self.box(self.start_rows())
        w = self.web(b)
        w.run({"urls": [url("review")]})
        self.assertEqual(b.applied(), [])
        code, t = w.call("/api/approve", {"urls": [url("review")]})
        self.assertEqual((code, t["done"]), (200, 1))
        got = b.rows()[0]
        self.assertEqual(got["status"], "new")
        self.assertRegex(got["approved_at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d")
        self.assertEqual(got["my_extra"], "keep")
        w.run({"urls": [url("review")]})
        self.assertEqual(b.applied(), [url("review")])

    def test_bulk_approve_leaves_sent_and_ineligible_alone(self):
        b = self.box(self.start_rows())
        _, t = self.web(b).call("/api/approve", {"urls": [r["url"] for r in b.rows()]})
        got = {r["firm"]: (r["status"], bool(r["approved_at"])) for r in b.rows()}
        for s in ("review", "new", "stuck"):
            self.assertEqual(got[s], ("new", True), s)
        for s in ("skipped", "ineligible", "submitted", "submitted?", "check"):  # skipped needs an override (Fix A)
            self.assertEqual(got[s], (s, False), s)
        self.assertEqual((t["done"], len(t["refused"])), (3, 5))
        self.assertTrue(any(x["why"].startswith("needs override: ") for x in t["refused"]))

    def test_bulk_mark_removes_approval_and_protects_sent_rows(self):
        for status in ("skipped", "ineligible", "review"):
            with self.subTest(status=status):
                b = self.box([row("a", "new", YES), row("b", "retry_later", YES), row("c", "submitted", YES)])
                w = self.web(b)
                _, t = w.call("/api/mark", {"urls": [r["url"] for r in b.rows()], "status": status})
                self.assertEqual([(r["status"], r["approved_at"]) for r in b.rows()],
                                 [(status, ""), (status, ""), ("submitted", YES)])
                self.assertEqual(t["done"], 2)
                for body in ({"limit": 5}, {"retry": True}, {"urls": [url("a"), url("b"), url("c")]}):
                    w.run(body)
                self.assertEqual(b.applied(), [])

    def test_mark_cannot_set_other_statuses(self):
        b = self.box([row("a", "review")])
        w = self.web(b)
        for status in ("new", "submitted", "retry_later", ""):
            self.assertEqual(w.call("/api/mark", {"urls": [url("a")], "status": status})[0], 400)
        self.assertEqual(b.rows()[0]["status"], "review")

    def test_status_menu_cannot_approve_and_any_change_removes_approval(self):
        b = self.box([row("a", "new", YES)])
        w = self.web(b)
        self.assertEqual(w.call("/api/status", {"url": url("a"), "status": "new"})[0], 400)
        for status in ("retry_later", "skipped", "ineligible", "review", "retry_later"):
            self.assertEqual(w.call("/api/status", {"url": url("a"), "status": status})[0], 200)
            self.assertEqual(b.rows()[0]["approved_at"], "")
        w.run({"retry": True})
        self.assertEqual(b.applied(), [])

    def test_no_approving_during_a_run(self):
        b = self.box([row("a", "review")])
        w = self.web(b)

        class Busy:
            done = False
            def stop(self): pass
        w.m.RUNS["tester"] = Busy()
        for path, extra in (("/api/approve", {}), ("/api/mark", {"status": "skipped"})):
            self.assertEqual(w.call(path, {"urls": [url("a")], **extra})[0], 400)
        w.m.RUNS.clear()
        self.assertEqual(b.rows()[0]["status"], "review")

    def test_approve_needs_the_token_and_the_setting(self):
        b = self.box([row("a", "review")])
        w = self.web(b)
        token, w.m.TOKEN = w.m.TOKEN, "right"
        req = urllib.request.Request(w.base + "/api/approve", data=b"{}", headers={"X-Token": "wrong"})
        with self.assertRaises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(req)
        self.assertEqual(e.exception.code, 403)
        off = self.box([row("a", "review")], setting="")
        self.assertEqual(self.web(off).call("/api/approve", {"urls": [url("a")]})[0], 400)


class DiscoveryStatusTests(Base):
    def found_status(self, setting):
        b = self.box([], setting=setting)
        code = ("import json,sys,find_jobs,paths\n"
                "jobs=[{'title':'2027 Investment Banking Summer Analyst','location':'NY','posted':'',"
                "'url':'https://x/1'}]\n"
                "find_jobs.add_to_tracker(paths.ACTIVE,[('t',jobs,'Firm')],"
                "{'year':'2027','title_any_of':'summer|intern'})")
        r = subprocess.run([sys.executable, "-B", "-c", code], cwd=b.root, env=b.env(),
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return b.rows()[0]["status"]

    def test_new_finds_wait_for_review_only_when_on(self):
        self.assertEqual(self.found_status("require_approval: true\n"), "review")
        self.assertEqual(self.found_status("require_approval: false\n"), "new")
        self.assertEqual(self.found_status(""), "new")


class UnreadableProfileDiscoveryTests(Base):
    """(a) discovery carries on, and nothing it adds can be applied to by accident."""

    BROKEN = {"bad yaml": b"require_approval: true\n  : [oops\n", "not a mapping": b"- a\n- b\n",
              "unclear value": b"require_approval: maybe\n", "not utf-8": b"first_name: Jos\xe9\n"}

    def discover(self, box, person="tester"):
        code = ("import sys\n"
                "sys.argv=['find_jobs.py','--profile',sys.argv[2]]\n"  # paths.py allows 'all' for this script only
                "import find_jobs,paths\n"
                "jobs=[{'title':'2027 Investment Banking Summer Analyst','location':'NY','posted':'',"
                "'url':'https://x/1'}]\n"
                "for p in paths.EVERYONE:\n"
                " find_jobs.add_to_tracker(p,[('t',jobs,'Firm')],{'year':'2027','title_any_of':'summer|intern'})")
        return subprocess.run([sys.executable, "-B", "-c", code, "--profile", person], cwd=box.root,
                              env=box.env(), capture_output=True, text=True, timeout=60)

    def test_warns_continues_and_marks_review(self):
        for name, content in self.BROKEN.items():
            with self.subTest(name=name):
                b = self.box([], setting="")
                (b.person / "profile.yaml").write_bytes(content)
                r = self.discover(b)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertIn("WARNING: couldn't read", r.stdout)
                self.assertIn("marked 'review'", r.stdout)
                self.assertEqual([x["status"] for x in b.rows()], ["review"])

    def test_profile_that_cannot_be_opened(self):
        b = self.box([], setting="")
        (b.person / "profile.yaml").unlink()
        (b.person / "profile.yaml").mkdir()  # exists, but reading it raises OSError
        r = self.discover(b)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual([x["status"] for x in b.rows()], ["review"])

    def test_only_the_broken_profile_is_affected(self):
        b = self.box([], setting="")
        other = b.root / "profiles" / "second"
        other.mkdir()
        (other / "profile.yaml").write_text("first_name: Ok\n")
        (b.person / "profile.yaml").write_text("a: [\n")
        r = self.discover(b, "all")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual([x["status"] for x in csvstore.load_rows(other / "tracker.csv")], ["new"])
        self.assertEqual([x["status"] for x in b.rows()], ["review"])


class DamagedTrackerTests(Base):
    """(b) apply.py and web.py say which line is wrong and leave the file alone."""

    GOOD = ",".join(COLS + ["approved_at"]) + "\n"
    LINE = f",,T,,,{url('a')},new,,,{YES}\n"
    DAMAGE = {"extra cells": (GOOD + LINE + LINE.strip() + ",EXTRA\n", "line 3:"),
              "duplicate column": (GOOD.strip() + ",status\n" + LINE, "line 1:")}

    def damaged(self, text, setting="require_approval: true\n"):
        b = self.box([], setting=setting)
        b.tracker.write_text(text)
        return b

    def test_apply_shows_the_line_and_changes_nothing(self):
        for name, (text, line) in self.DAMAGE.items():
            for setting in ("require_approval: true\n", ""):
                for args in (["--yes"], ["--yes", "--retry"], ["--yes", url("a")]):
                    with self.subTest(name=name, gated=bool(setting), args=args):
                        b = self.damaged(text, setting)
                        r = b.apply(*args)
                        self.assertEqual(r.returncode, 1)
                        self.assertIn("Tracker problem:", r.stdout)
                        self.assertIn(line, r.stdout)
                        self.assertNotIn("Traceback", r.stdout + r.stderr)
                        self.assertIn(line, (b.person / "run.log").read_text())
                        self.assertEqual((b.applied(), b.tracker.read_text()), ([], text))

    def test_file_damaged_during_a_run_is_not_saved_over(self):
        for setting in ("require_approval: true\n", ""):
            with self.subTest(gated=bool(setting)):
                b = self.box([row("a", "new", YES), row("b", "new", YES)], setting=setting)
                (b.root / "during_run.py").write_text(
                    "f = ROOT / 'profiles' / 'tester' / 'tracker.csv'\n"
                    "f.write_text(f.read_text() + ','.join('x' * 20) + '\\n')\n")
                r = b.apply("--yes")
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertIn("line 4:", r.stdout)
                self.assertEqual(b.applied(), [url("a")])  # stopped before the second job
                self.assertTrue(b.tracker.read_text().endswith("x,x,x\n"))
                self.assertNotIn("reviewed", b.tracker.read_text())

    def test_web_reports_the_line_refuses_changes_and_keeps_running(self):
        for name, (text, line) in self.DAMAGE.items():
            with self.subTest(name=name):
                b = self.damaged(text)
                other = b.root / "profiles" / "second"
                other.mkdir()
                (other / "profile.yaml").write_text("first_name: Ok\n")
                w = self.web(b)
                for path, body in (("/api/tracker", None), ("/api/approve", {"urls": [url("a")]}),
                                   ("/api/mark", {"urls": [url("a")], "status": "skipped"}),
                                   ("/api/status", {"url": url("a"), "status": "skipped"})):
                    code, reply = w.call(path, body)
                    self.assertEqual(code, 400, path)
                    self.assertIn(line, reply["error"], path)
                    self.assertEqual(b.tracker.read_text(), text, path)
                run = w.run({"urls": [url("a")]})
                self.assertTrue(any(line in e.get("text", "") for e in run.events))
                self.assertEqual((b.applied(), b.tracker.read_text()), ([], text))
                code, reply = w.call("/api/people")  # still serving, and the healthy person still shows
                got = {p["name"]: p for p in reply["people"]}
                self.assertEqual(code, 200)
                self.assertIn(line, got["tester"]["tracker_error"])
                self.assertNotIn("tracker_error", got["second"])
                b.tracker.write_text(self.GOOD + self.LINE)  # fixed: works again without a restart
                self.assertEqual(w.call("/api/tracker")[0], 200)


class UnchangedWhenOffTests(Base):
    """Same tracker, same command, old code vs new code."""

    def rows(self):
        statuses = ["new", "new", "reviewed", "submitted", "submitted?", "check", "manual", "skipped",
                    "error", "retry_later", "stuck", "new", "retry_later"]
        return [row(f"{s}-{i}", s, None) for i, s in enumerate(statuses)]

    def compare(self, args, setting="", stdin=""):
        out = []
        for ref in (BASE, None):
            b = self.box(self.rows(), setting=setting, ref=ref)
            r = b.apply(*args, stdin=stdin)
            out.append((r.returncode, r.stdout, b.calls(), b.tracker.read_bytes(), b.browser_opened()))
        self.assertEqual(out[0], out[1])
        return out[1]

    def test_queue_statuses_output_and_tracker_bytes_match(self):
        # sent rows are left out: since Fix A a sent job is never applied to again, off or on
        urls = [r["url"] for r in self.rows() if r["status"] not in ("submitted", "submitted?", "check")] + [url("not-in-tracker")]
        cases = [(["--yes"], ""), (["--yes", "--limit", "2"], ""), (["--yes", "--retry"], ""),
                 (["--yes", *urls], ""), (["--yes", "--auto-submit"], ""),
                 (["--auto-submit", url("manual-6")], "y\n"), ([], "y\ns\nq\n")]
        for setting in ("", "require_approval: false\n"):
            for args, stdin in cases:
                with self.subTest(setting=setting, args=args[:3]):
                    self.assertTrue(self.compare(args, setting, stdin)[4] or args == [])

    def test_the_comparison_really_applies_jobs(self):
        calls = self.compare(["--yes", "--auto-submit"])[2]
        self.assertEqual([c[0] for c in calls], [url("new-0"), url("new-1"), url("new-11")])
        self.assertTrue(all(c[1] for c in calls))

    def test_web_commands_tracker_reply_and_status_edits_match(self):
        for setting in ("", "require_approval: false\n"):
            with self.subTest(setting=setting):
                self.compare_web(setting)

    def compare_web(self, setting):
        bodies = [{"limit": 5}, {"retry": True, "limit": 25}, {"urls": [url("manual-6"), url("unknown")]}, {}]
        out = []
        for ref in (BASE, None):
            b = self.box(self.rows(), setting=setting, ref=ref)
            w = self.web(b)
            cmds, ran = [], []
            for body in bodies:
                w.m.OVERRIDE_CMD = lambda c: cmds.append(c[1:]) or [sys.executable, "-c", "pass"]
                w.run(body)
            w.m.OVERRIDE_CMD = None
            for body in bodies:
                w.run(body)
                ran.append(b.applied())
            tracker = w.call("/api/tracker")[1]
            replies = [w.call("/api/status", {"url": url("new-0"), "status": s})
                       for s in ("submitted", "new", "review", "ineligible")]
            out.append((cmds, ran, tracker, replies, b.tracker.read_bytes()))
        self.assertEqual(out[0], out[1])
        self.assertTrue(out[1][1][-1])  # jobs did run


if __name__ == "__main__":
    unittest.main()
