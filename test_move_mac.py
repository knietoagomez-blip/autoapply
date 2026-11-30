"""R19: move one profile to a new Mac in one encrypted file. Round trip equals the original; a wrong
passphrase leaves nothing behind; keychain passwords travel only when asked."""
import base64
import hashlib
import os
import shutil
import tempfile
import unittest
from pathlib import Path

import move_mac as mm
import secret_store
from test_approval import Base, row
from test_secret_store import FakeKeyring

HAVE_OPENSSL = shutil.which("openssl") is not None
if not HAVE_OPENSSL:
    print("test_move_mac: openssl is missing on this runner, so the encryption tests are skipped")
PASS = "correct horse test"


def tree(folder):
    folder = Path(folder)
    return {p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(folder.rglob("*")) if p.is_file()}


@unittest.skipUnless(HAVE_OPENSSL, "openssl missing")
class RoundTripTests(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        self.src = self.root / "old" / "profiles" / "tester"
        (self.src / "resume").mkdir(parents=True)
        (self.src / "profile.yaml").write_text("first_name: Test\n# comment kept\n")
        (self.src / "tracker.csv").write_text("firm,url,status\nExample,https://example.test/1,new\n")
        (self.src / "secrets.env").write_text("EMAIL_ADDRESS=test@example.com\n")
        (self.src / "resume" / "resume.pdf").write_bytes(b"%PDF-1.4 test\x00\xff" * 50)
        (self.src / "firm_notes.json").write_text('{"firms": {}}')
        for junk in ("browser-profile/Default/Cookies", "live.jpg", "live.json", ".run.lock", "filled_fields/1.json"):
            p = self.src / junk
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("leave me")
        os.symlink(self.src / "profile.yaml", self.src / "link.yaml")
        self.dest = self.root / "new" / "profiles"
        self.kr = FakeKeyring()
        secret_store.use(self.kr)
        self.addCleanup(secret_store.use, None)

    def expected(self):
        want = tree(self.src)
        for k in list(want):
            if k.startswith(("browser-profile/", "filled_fields/")) or k in ("live.jpg", "live.json", ".run.lock", "link.yaml"):
                want.pop(k)
        return want

    def test_round_trip_equals_original(self):
        blob = mm.export(self.src, "tester", PASS)
        self.assertNotIn(b"first_name", blob)
        self.assertNotIn(b"test@example.com", blob)
        out = mm.install(self.dest, blob, PASS)
        self.assertEqual(out["person"], "tester")
        self.assertEqual(tree(self.dest / "tester"), self.expected())
        self.assertEqual(out["passwords"], [])

    def test_wrong_passphrase_leaves_nothing(self):
        blob = mm.export(self.src, "tester", PASS)
        with self.assertRaises(mm.MoveError) as e:
            mm.install(self.dest, blob, "wrong passphrase 1")
        self.assertIn("passphrase", str(e.exception))
        self.assertFalse(self.dest.exists() and any(self.dest.iterdir()))
        self.assertEqual([p for p in self.dest.parent.iterdir() if p.name.startswith(".import")] if self.dest.parent.exists() else [], [])

    def test_damaged_file_refused(self):
        blob = bytearray(mm.export(self.src, "tester", PASS))
        blob[len(blob) // 2] ^= 0xFF
        with self.assertRaises(mm.MoveError):
            mm.install(self.dest, bytes(blob), PASS)
        self.assertFalse((self.dest / "tester").exists())

    def test_existing_person_needs_a_new_name(self):
        blob = mm.export(self.src, "tester", PASS)
        mm.install(self.dest, blob, PASS)
        before = tree(self.dest / "tester")
        with self.assertRaises(mm.MoveError) as e:
            mm.install(self.dest, blob, PASS)
        self.assertIn("new name", str(e.exception))
        self.assertEqual(tree(self.dest / "tester"), before)
        out = mm.install(self.dest, blob, PASS, new_name="tester2")
        self.assertEqual(tree(self.dest / "tester2"), self.expected())
        with self.assertRaises(mm.MoveError):
            mm.install(self.dest, blob, PASS, new_name="../evil")

    def test_passwords_only_when_included(self):
        secret_store.set("tester", "WORKDAY_PASSWORD", "wd-move-secret-1")
        blob = mm.export(self.src, "tester", PASS)
        secret_store.use(FakeKeyring())  # the new Mac's empty keychain
        out = mm.install(self.dest, blob, PASS)
        self.assertEqual(out["passwords"], [])
        self.assertIsNone(secret_store.get("tester", "WORKDAY_PASSWORD"))
        secret_store.use(self.kr)
        blob = mm.export(self.src, "tester", PASS, secret_store.values("tester"))
        new_kr = FakeKeyring()
        secret_store.use(new_kr)
        out = mm.install(self.dest, blob, PASS, new_name="tester3")
        self.assertEqual(out["passwords"], ["WORKDAY_PASSWORD"])
        self.assertEqual(secret_store.get("tester3", "WORKDAY_PASSWORD"), "wd-move-secret-1")
        self.assertNotIn("keychain.json", tree(self.dest / "tester3"))
        self.assertNotIn("wd-move-secret-1", (self.dest / "tester3" / "secrets.env").read_text())

    def test_passwords_go_to_the_file_without_a_keychain(self):
        blob = mm.export(self.src, "tester", PASS, {"WORKDAY_PASSWORD": "wd-move-secret-2", "APIFY_TOKEN": "not-personal"})
        secret_store.use(None)
        os.environ["HANDSOFF_NO_KEYCHAIN"] = "1"
        self.addCleanup(os.environ.pop, "HANDSOFF_NO_KEYCHAIN", None)
        mm.install(self.dest, blob, PASS)
        env = (self.dest / "tester" / "secrets.env").read_text()
        self.assertIn("EMAIL_ADDRESS=test@example.com", env)
        self.assertIn("WORKDAY_PASSWORD=wd-move-secret-2", env)
        self.assertNotIn("APIFY_TOKEN", env)

    def test_short_passphrase_refused(self):
        with self.assertRaises(mm.MoveError):
            mm.export(self.src, "tester", "short")


@unittest.skipUnless(HAVE_OPENSSL, "openssl missing")
class RouteTests(Base):
    def test_export_download_import(self):
        b = self.box([row("A", "new")])
        w = self.web(b)
        secret_store.use(FakeKeyring())
        self.addCleanup(secret_store.use, None)
        status, j = w.call("/api/move/export", {"passphrase": PASS})
        self.assertEqual(status, 200, j)
        self.assertRegex(j["file"], r"^HandsOff-tester-\d{4}-\d{2}-\d{2}\.handsoff$")
        blob = (b.root / "exports" / j["file"]).read_bytes()
        status, bad = w.call("/api/move/download?file=../tester/secrets.env")
        self.assertEqual(status, 404)
        status, out = w.call("/api/move/import", {"data": base64.b64encode(blob).decode(), "passphrase": PASS})
        self.assertEqual(status, 400)
        self.assertIn("new name", out["error"])
        status, out = w.call("/api/move/import", {"data": base64.b64encode(blob).decode(), "passphrase": PASS, "new_name": "copy"})
        self.assertEqual(status, 200, out)
        self.assertEqual(tree(b.root / "profiles" / "copy"), tree(b.person))
        self.assertIn("copy", w.m.people())


    def test_settings_page_export_then_import(self):
        from playwright.sync_api import sync_playwright
        b = self.box([row("A", "new")])
        w = self.web(b)
        secret_store.use(FakeKeyring())
        self.addCleanup(secret_store.use, None)
        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page(accept_downloads=True)
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(w.base)
            page.evaluate("openSettings()")
            page.locator("#moveExpPass").fill(PASS)
            page.locator("#moveExpPass2").fill(PASS + "x")
            page.locator("#moveExport button").click()
            page.locator("#moveExpOut", has_text="don't match").wait_for()
            page.locator("#moveExpPass").fill(PASS)
            page.locator("#moveExpPass2").fill(PASS)
            page.locator("#moveExport button").click()
            page.locator("#moveDownload").wait_for()
            self.assertEqual(page.locator("#moveExpPass").input_value(), "")  # not kept in the page
            with page.expect_download() as d:
                page.locator("#moveDownload").click()
            page.locator("#moveImpFile").set_input_files(d.value.path())
            page.locator("#moveImpPass").fill("wrong passphrase 9")
            page.locator("#moveImport button").click()
            page.locator("#moveImpOut", has_text="Wrong passphrase").wait_for()
            page.locator("#moveImpPass").fill(PASS)
            page.locator("#moveImpName").fill("copy")
            page.locator("#moveImport button").click()
            page.locator("#moveImpOut", has_text="Imported copy").wait_for()
            browser.close()
        self.assertEqual(tree(b.root / "profiles" / "copy"), tree(b.person))
        self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()
