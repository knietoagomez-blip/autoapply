"""Health check (doctor.py): each check against temp folders, no secret value anywhere in the output,
the online check only when asked (and mocked here), the /api/doctor route and the screen."""
import json
import os
import tempfile
import unittest
import urllib.error
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from playwright.sync_api import sync_playwright

import csvstore
import doctor
from test_approval import Base, row


def trow(url, firm="A"):
    r = row(firm, "new")
    r["url"] = url
    return r

SECRETS = {"APIFY_TOKEN": "apify_api_SECRETTOKEN123", "WORKDAY_PASSWORD": "hunter2-SECRET",
           "EMAIL_APP_PASSWORD": "abcd efgh SECRETAPP", "FIRECRAWL_API_KEY": "fc-SECRETFIRE"}
GOOD_PROFILE = {"first_name": "Ann", "last_name": "Lee", "email": "ann@example.com", "phone": "5551234567",
                "school": "Rutgers New Brunswick", "grad_year": 2028, "resume_path": "resume.pdf"}


def pdf(path, size=2000):
    Path(path).write_bytes(b"%PDF-1.4\n" + b"x" * size)


class Fake:
    """Just enough of web.py for doctor.py."""

    def __init__(self, root, profile=GOOD_PROFILE, secrets=None, rows=()):
        self.ROOT = self.DATA_ROOT = Path(root)
        self.person = self.DATA_ROOT / "profiles" / "ann"
        self.person.mkdir(parents=True)
        (self.person / "profile.yaml").write_text(json.dumps(profile))  # JSON is YAML
        self._secrets = secrets or {}
        if rows:
            csvstore.save_rows(list(rows), self.person / "tracker.csv")

    def folder(self, name):
        return self.person

    def tracker_file(self, name):
        return self.person / "tracker.csv"

    def resolve_file(self, name, p):
        p = Path(p)
        return p if p.is_absolute() else self.person / p

    def read_secret_names(self, name):
        keys = ["EMAIL_APP_PASSWORD", "EMAIL_ADDRESS", "EMAIL_IMAP_HOST", "WORKDAY_PASSWORD", "APIFY_TOKEN", "FIRECRAWL_API_KEY"]
        return {k: bool(self._secrets.get(k)) for k in keys}


class Checks(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)
        env = mock.patch.dict(os.environ, {}, clear=False)
        env.start()
        self.addCleanup(env.stop)
        for k in ("HANDSOFF_RELEASE_MODE", "HANDSOFF_LOG_DIR", "HANDSOFF_VERSION"):
            os.environ.pop(k, None)
        doctor._online_cache.clear()

    def run_(self, fake, **kw):
        return {c["id"]: c for c in doctor.run_checks(fake, "ann", **kw)}

    def test_shape_and_fresh_profile_lists_what_is_missing(self):
        f = Fake(self.dir, profile={})
        res = self.run_(f)
        for c in res.values():
            self.assertEqual(set(c), {"id", "group", "status", "title", "detail", "fix", "link"})
            self.assertIn(c["status"], ("ok", "warn", "fail", "unknown"))
            if c["status"] in ("warn", "fail"):
                self.assertTrue(c["fix"], c["id"])
        self.assertEqual(res["profile.basics"]["status"], "fail")
        self.assertIn("first name", res["profile.basics"]["detail"])
        self.assertEqual(res["profile.resume_path"]["status"], "fail")
        self.assertEqual(res["keys.apify"]["status"], "warn")
        self.assertEqual(res["profile.codes"]["status"], "warn")
        self.assertEqual(res["profile.transcript_path"]["status"], "ok")
        self.assertNotIn("profile.workday", res)

    def test_filled_profile_is_green(self):
        f = Fake(self.dir, secrets=SECRETS)
        pdf(f.person / "resume.pdf")
        res = self.run_(f)
        for k in ("profile.yaml", "profile.basics", "profile.resume_path", "keys.apify", "profile.codes"):
            self.assertEqual(res[k]["status"], "ok", k)

    def test_unreadable_profile(self):
        f = Fake(self.dir)
        (f.person / "profile.yaml").write_text("a: [unclosed")
        res = self.run_(f)
        self.assertEqual(res["profile.yaml"]["status"], "fail")
        self.assertNotIn("profile.basics", res)

    def test_resume_missing_nonpdf_and_sizes(self):
        f = Fake(self.dir)
        self.assertEqual(self.run_(f)["profile.resume_path"]["status"], "fail")
        (f.person / "resume.pdf").write_text("Just words, not a PDF")
        r = self.run_(f)["profile.resume_path"]
        self.assertEqual(r["status"], "warn")
        self.assertIn("isn't a PDF", r["detail"])
        pdf(f.person / "resume.pdf", 6 * 1024 * 1024)
        self.assertEqual(self.run_(f)["profile.resume_path"]["status"], "warn")
        pdf(f.person / "resume.pdf", 12 * 1024 * 1024)
        r = self.run_(f)["profile.resume_path"]
        self.assertEqual(r["status"], "fail")
        self.assertIn("12.0 MB", r["detail"])
        self.assertEqual(r["link"], "profile")

    def test_optional_files_checked_only_when_set(self):
        f = Fake(self.dir, profile={**GOOD_PROFILE, "transcript_path": "t.pdf", "cover_letter_path": "c.pdf"})
        pdf(f.person / "t.pdf")
        res = self.run_(f)
        self.assertEqual(res["profile.transcript_path"]["status"], "ok")
        self.assertEqual(res["profile.cover_letter_path"]["status"], "fail")

    def test_workday_password_needed_only_with_a_workday_row(self):
        wd = trow("https://x.wd5.myworkdayjobs.com/job/1")
        gh = trow("https://boards.greenhouse.io/b/jobs/2", "B")
        f = Fake(self.dir / "a", rows=[gh])
        self.assertNotIn("profile.workday", self.run_(f))
        (self.dir / "b").mkdir()
        f = Fake(self.dir / "b", rows=[gh, wd])
        r = self.run_(f)["profile.workday"]
        self.assertEqual((r["status"], r["link"]), ("fail", "settings"))
        (self.dir / "c").mkdir()
        f = Fake(self.dir / "c", rows=[wd], secrets=SECRETS)
        self.assertEqual(self.run_(f)["profile.workday"]["status"], "ok")

    def test_firecrawl_only_when_firms_use_careers_pages(self):
        f = Fake(self.dir)
        self.assertNotIn("keys.firecrawl", self.run_(f))
        (f.person / "firms.yaml").write_text("firms:\n  - {name: X, careers_page: 'https://example.com/jobs'}\n")
        self.assertEqual(self.run_(f)["keys.firecrawl"]["status"], "warn")
        f._secrets = SECRETS
        self.assertEqual(self.run_(f)["keys.firecrawl"]["status"], "ok")

    def test_disk_thresholds(self):
        f = Fake(self.dir)
        for free, want in ((10 * doctor.GB, "ok"), (2 * doctor.GB, "warn"), (doctor.GB // 2, "fail")):
            with mock.patch("shutil.disk_usage", return_value=SimpleNamespace(total=1, used=1, free=free)):
                self.assertEqual(self.run_(f)["machine.disk"]["status"], want, free)

    def test_unknown_until_other_parts_exist(self):
        # No Gmail token saved. Patched so the check doesn't depend on this machine's keyring
        # (Linux runners have no credential store, so a real read fails and the check says "unknown").
        import email_integration
        with mock.patch.object(email_integration, "_load_token", return_value=None):
            res = self.run_(Fake(self.dir))
        for k in ("app.version", "app.update", "app.log"):
            self.assertEqual(res[k]["status"], "unknown", k)
        self.assertEqual(res["profile.gmail"]["status"], "ok")
        self.assertEqual(res["profile.gmail"]["detail"], "Gmail isn't connected.")

    def test_reads_version_update_logs_and_token_age_when_present(self):
        sup = self.dir / "Support"
        f = Fake(sup / "data")
        (sup / "last-update.json").write_text(json.dumps({"at": "2026-11-28T01:00:00Z", "version": "abc", "previous": None,
                                                          "state": "rolled_back", "message": "new one failed"}))
        (sup / "logs").mkdir()
        (sup / "logs" / "launcher.log").write_text("hello")
        (sup / "browsers").mkdir()
        (sup / "envs").mkdir()
        f.ping_info = lambda: {"app": "HandsOff", "version": "abc1234", "release": True, "busy": 0}
        env = {"HANDSOFF_RELEASE_MODE": "1", "HANDSOFF_LOG_DIR": str(sup / "logs"), "HOME": str(self.dir)}
        with mock.patch.dict(os.environ, env), mock.patch("pathlib.Path.home", return_value=self.dir), \
                mock.patch("doctor._token_age", return_value={"connected": True, "age_days": 20, "expires_in_days": 2}):
            res = self.run_(f)
        self.assertIn("abc1234", res["app.version"]["detail"])
        self.assertEqual(res["app.update"]["status"], "warn")
        self.assertEqual(res["app.log"]["status"], "ok")
        self.assertEqual(res["machine.browsers"]["status"], "ok")
        self.assertEqual(res["profile.gmail"]["status"], "warn")
        self.assertEqual(res["profile.codes"]["status"], "ok")  # Gmail connected counts as a way to read codes

    def test_old_data_folder_warns_in_release_mode_only(self):
        sup = self.dir / "Support"
        f = Fake(sup / "data")
        home = self.dir / "home"
        (home / "Desktop" / "autoapply" / "profiles" / "kenny").mkdir(parents=True)
        with mock.patch("pathlib.Path.home", return_value=home):
            self.assertNotIn("machine.olddata", self.run_(f))
            with mock.patch.dict(os.environ, {"HANDSOFF_RELEASE_MODE": "1"}):
                self.assertEqual(self.run_(f)["machine.olddata"]["status"], "warn")

    def test_online_check_skipped_unless_asked_and_cached(self):
        f = Fake(self.dir, secrets=SECRETS)
        (f.person / "secrets.env").write_text(f"APIFY_TOKEN={SECRETS['APIFY_TOKEN']}\n")
        with mock.patch("urllib.request.urlopen", side_effect=AssertionError("network")) as m:
            self.assertEqual(self.run_(f)["keys.apify"]["status"], "ok")
            m.assert_not_called()
        resp = mock.MagicMock()
        resp.__enter__.return_value.status = 200
        with mock.patch("urllib.request.urlopen", return_value=resp) as m:
            self.assertEqual(self.run_(f, online=True)["keys.apify"]["status"], "ok")
            self.run_(f, online=True)
            self.assertEqual(m.call_count, 1)  # cached for an hour
            req = m.call_args[0][0]
            self.assertEqual(req.get_header("Authorization"), "Bearer " + SECRETS["APIFY_TOKEN"])
            self.assertEqual(m.call_args[1]["timeout"], 5)

    def test_online_check_failures(self):
        f = Fake(self.dir, secrets=SECRETS)
        err = urllib.error.HTTPError(doctor.APIFY_URL, 401, "no", {}, None)
        with mock.patch("urllib.request.urlopen", side_effect=err):
            self.assertEqual(self.run_(f, online=True)["keys.apify"]["status"], "fail")
        doctor._online_cache.clear()
        with mock.patch("urllib.request.urlopen", side_effect=OSError("offline")):
            self.assertEqual(self.run_(f, online=True)["keys.apify"]["status"], "warn")

    def test_no_secret_value_in_any_output(self):
        f = Fake(self.dir, secrets=SECRETS, rows=[trow("https://x.wd5.myworkdayjobs.com/job/1")])
        pdf(f.person / "resume.pdf")
        (f.person / "secrets.env").write_text("".join(f"{k}={v}\n" for k, v in SECRETS.items()))
        for online in (False, True):
            with mock.patch("urllib.request.urlopen", side_effect=OSError(SECRETS["APIFY_TOKEN"])):
                text = json.dumps(doctor.handle(f, "ann", {"online": ["1" if online else "0"]}))
            for v in SECRETS.values():
                self.assertNotIn(v, text)

    def test_handle_reads_the_online_flag(self):
        f = Fake(self.dir)
        with mock.patch("doctor.run_checks", return_value=[]) as m:
            doctor.handle(f, "ann", {"online": ["1"]})
            self.assertTrue(m.call_args[1]["online"])
            doctor.handle(f, "ann", {})
            self.assertFalse(m.call_args[1]["online"])


class Sand(Base):
    def web(self, box):
        """Point the sandbox's web.py at the sandbox folder (a `paths` already imported from the repo would not)."""
        w = super().web(box)
        w.m.DATA_ROOT, w.m.PROFILES = box.root, box.root / "profiles"
        return w


class Route(Sand):
    def get(self, w, query):
        import urllib.request
        req = urllib.request.Request(f"{w.base}/api/doctor?{query}person=tester", headers={"X-Token": w.m.TOKEN})
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read())

    def test_route_returns_checks_and_needs_the_token(self):
        import urllib.error
        import urllib.request
        b = self.box([row("A", "new")], setting="")
        w = self.web(b)
        j = self.get(w, "online=0&")
        self.assertIn("profile.basics", {c["id"] for c in j["checks"]})
        self.assertEqual(j["summary"]["fix"], sum(1 for c in j["checks"] if c["status"] in ("warn", "fail")))
        with self.assertRaises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(f"{w.base}/api/doctor?person=tester", timeout=10)
        self.assertIn(e.exception.code, (401, 403))

    def test_route_is_read_only(self):
        b = self.box([row("A", "new")], setting="")
        before = (b.tracker.read_bytes(), (b.person / "profile.yaml").read_bytes())
        self.get(self.web(b), "online=0&")
        self.assertEqual((b.tracker.read_bytes(), (b.person / "profile.yaml").read_bytes()), before)


class Page(Sand):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def open(self):
        b = self.box([row("A", "new")], setting="")
        w = self.web(b)
        page = self.browser.new_page(viewport={"width": 1280, "height": 900})
        self.addCleanup(page.close)
        self.errors = []
        page.on("pageerror", lambda e: self.errors.append(str(e)))
        page.goto(w.base)
        return page

    def tearDown(self):
        self.assertEqual(getattr(self, "errors", []), [])

    def test_screen_after_profile_runs_once_and_shows_fixes_and_dot(self):
        page = self.open()
        names = [n.split("\n")[0] for n in page.locator("#nav button").all_inner_texts()]
        self.assertEqual(names[names.index("Profile & answers") + 1], "Health check")
        calls = []
        page.on("request", lambda r: calls.append(r.url) if "/api/doctor" in r.url else None)
        page.locator('#nav [data-s="doctor"]').click()
        page.locator(".dr-row").first.wait_for()
        self.assertIn("thing", page.locator("#drSum").inner_text())
        fail = page.locator('[data-check="profile.basics"]')
        self.assertIn("Fix:", fail.inner_text())
        self.assertEqual(page.locator(".dr-fail").count() > 0, True)
        self.assertEqual(page.locator('#nav [data-s="doctor"] .dr-dot').count(), 1)
        page.locator('#nav [data-s="overview"]').click()
        page.locator('#nav [data-s="doctor"]').click()
        page.locator(".dr-row").first.wait_for()
        self.assertEqual(len([c for c in calls if "online=0" in c]), 1)  # not asked again when reopened
        page.locator("#drOnline").click()
        page.wait_for_function("document.querySelector('#drSum') && document.querySelector('#drSum').innerText.includes('online')")
        self.assertTrue(any("online=1" in c for c in calls))

    def test_fix_button_opens_profile(self):
        page = self.open()
        page.locator('#nav [data-s="doctor"]').click()
        page.locator('[data-check="profile.basics"] [data-drgo]').click()
        page.get_by_role("heading", name="Profile").first.wait_for()
        self.assertEqual(page.locator('#nav [data-s="profile"].on').count(), 1)


if __name__ == "__main__":
    unittest.main()
