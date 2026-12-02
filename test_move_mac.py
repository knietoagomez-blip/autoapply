"""R19: move one profile to a new Mac in one encrypted file. Round trip equals the original; a wrong
passphrase leaves nothing behind; keychain passwords travel only when asked."""
import base64
import hashlib
import io
import json
import os
import shutil
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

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


def custom_blob(entries, person="tester"):
    """Make an encrypted archive with caller-controlled tar member names for safety tests."""
    manifest = {"format": mm.FORMAT, "app": "HandsOff", "person": person, "created": "2026-11-30",
                "files": {name: mm._sha(data) for name, data in entries}}
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        for name, data in entries:
            info = tarfile.TarInfo("data/" + name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
        raw = json.dumps(manifest).encode()
        info = tarfile.TarInfo(mm.MANIFEST)
        info.size = len(raw)
        tar.addfile(info, io.BytesIO(raw))
    return mm._crypt(buf.getvalue(), PASS, decrypt=False)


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

    def test_malformed_keychain_payload_is_rejected_before_creating_profiles(self):
        blob = mm.export(self.src, "tester", PASS, ["not", "a", "mapping"])
        with self.assertRaises(mm.MoveError):
            mm.install(self.dest, blob, PASS)
        self.assertFalse(self.dest.exists())
        self.assertFalse(self.dest.parent.exists())

    def test_keychain_failure_falls_back_to_secrets_file(self):
        class BrokenStore:
            def available(self):
                return True
            def get(self, *_):
                return None
            def set(self, *_):
                raise RuntimeError("locked keychain")
            def delete(self, *_):
                return True

        blob = mm.export(self.src, "tester", PASS, {"WORKDAY_PASSWORD": "wd-move-secret-3"})
        out = mm.install(self.dest, blob, PASS, store=BrokenStore())
        self.assertEqual(out["passwords"], ["WORKDAY_PASSWORD"])
        self.assertIn("WORKDAY_PASSWORD=wd-move-secret-3", (self.dest / "tester" / "secrets.env").read_text())

    def test_secret_restore_write_failure_removes_the_uncommitted_profile(self):
        class NoKeychain:
            def available(self):
                return False

        blob = mm.export(self.src, "tester", PASS, {"WORKDAY_PASSWORD": "wd-move-secret-4"})
        original = Path.write_text

        def fail_secrets_env(path, *args, **kwargs):
            if path.name == "secrets.env" and path.parent.name.startswith(".import-tester-"):
                raise OSError("read only")
            return original(path, *args, **kwargs)

        with patch.object(Path, "write_text", fail_secrets_env):
            with self.assertRaises(mm.MoveError):
                mm.install(self.dest, blob, PASS, store=NoKeychain())
        self.assertFalse((self.dest / "tester").exists())
        self.assertEqual([p for p in self.dest.parent.iterdir() if p.name.startswith(".import-")], [])

    def test_rollback_restores_preexisting_keychain_values(self):
        class MixedStore:
            values = {}
            def available(self):
                return True
            def get(self, person, key):
                return self.values.get(key)
            def set(self, person, key, value):
                if key == "EMAIL_APP_PASSWORD":
                    return False
                self.values[key] = value
                return True
            def delete(self, person, key):
                self.values.pop(key, None)

        store = MixedStore()
        blob = mm.export(self.src, "tester", PASS,
                         {"WORKDAY_PASSWORD": "new-workday", "EMAIL_APP_PASSWORD": "new-email"})
        original = Path.write_text

        def fail_secrets_env(path, *args, **kwargs):
            if path.name == "secrets.env" and path.parent.name.startswith(".import-tester-"):
                raise OSError("read only")
            return original(path, *args, **kwargs)

        with patch.object(Path, "write_text", fail_secrets_env):
            with self.assertRaises(mm.MoveError):
                mm.install(self.dest, blob, PASS, store=store)
        self.assertEqual(store.values, {})
        self.assertFalse((self.dest / "tester").exists())

    def test_existing_keychain_value_is_never_overwritten(self):
        class ExistingStore:
            values = {"WORKDAY_PASSWORD": "old-workday"}
            def available(self):
                return True
            def get(self, person, key):
                return self.values.get(key)
            def set(self, *_):
                raise AssertionError("must not overwrite the old entry")

        store = ExistingStore()
        blob = mm.export(self.src, "tester", PASS, {"WORKDAY_PASSWORD": "new-workday"})
        with self.assertRaisesRegex(mm.MoveError, "Import under a new name"):
            mm.install(self.dest, blob, PASS, store=store)
        self.assertEqual(store.values, {"WORKDAY_PASSWORD": "old-workday"})
        self.assertFalse(self.dest.exists())

    def test_unreadable_keychain_is_not_modified(self):
        class UnreadableStore:
            values = {"WORKDAY_PASSWORD": "old-workday"}
            writes = 0
            def available(self):
                return True
            def get(self, *_):
                raise RuntimeError("locked")
            def set(self, *args):
                self.writes += 1
            def delete(self, *args):
                self.writes += 1

        store = UnreadableStore()
        blob = mm.export(self.src, "tester", PASS, {"WORKDAY_PASSWORD": "new-workday"})
        with self.assertRaisesRegex(mm.MoveError, "Couldn't check existing keychain"):
            mm.install(self.dest, blob, PASS, store=store)
        self.assertEqual(store.values, {"WORKDAY_PASSWORD": "old-workday"})
        self.assertEqual(store.writes, 0)
        self.assertFalse(self.dest.exists())

    def test_real_secret_store_read_error_is_not_mistaken_for_missing_entry(self):
        class UnreadableKeyring(FakeKeyring):
            writes = 0
            def get_password(self, *_):
                raise RuntimeError("keychain locked")
            def set_password(self, *args):
                self.writes += 1
                super().set_password(*args)
            def delete_password(self, *args):
                self.writes += 1
                super().delete_password(*args)

        kr = UnreadableKeyring()
        kr.data[("HandsOff", "tester:WORKDAY_PASSWORD")] = "old-workday"
        secret_store.use(kr)
        blob = mm.export(self.src, "tester", PASS, {"WORKDAY_PASSWORD": "new-workday"})
        with self.assertRaisesRegex(mm.MoveError, "Couldn't check existing keychain"):
            mm.install(self.dest, blob, PASS)
        self.assertEqual(kr.data[("HandsOff", "tester:WORKDAY_PASSWORD")], "old-workday")
        self.assertEqual(kr.writes, 0)
        self.assertFalse(self.dest.exists())

    def test_newline_password_is_refused_when_keychain_is_unavailable(self):
        class NoKeychain:
            def available(self):
                return False

        for value in ("ok\nAPIFY_TOKEN=injected", "ok\u2028APIFY_TOKEN=injected"):
            with self.subTest(value=value):
                blob = mm.export(self.src, "tester", PASS, {"WORKDAY_PASSWORD": value})
                with self.assertRaisesRegex(mm.MoveError, "can't be saved safely"):
                    mm.install(self.dest, blob, PASS, store=NoKeychain())
                self.assertFalse(self.dest.exists())

    def test_cli_export_rejects_profile_path_traversal(self):
        output = self.root / "should-not-exist.handsoff"
        with self.assertRaisesRegex(SystemExit, "profile name"):
            mm.main(["export", "../outside", str(output)])
        self.assertFalse(output.exists())

    def test_existing_empty_destination_is_not_replaced_in_a_race(self):
        blob = mm.export(self.src, "tester", PASS)
        original = os.mkdir

        def win_race(path, *args, **kwargs):
            if Path(path) == self.dest / "tester":
                original(path, *args, **kwargs)  # another importer wins with an empty directory
                raise FileExistsError(path)
            return original(path, *args, **kwargs)

        with patch.object(mm.os, "mkdir", side_effect=win_race):
            with self.assertRaises(mm.MoveError):
                mm.install(self.dest, blob, PASS)
        self.assertTrue((self.dest / "tester").is_dir())
        self.assertEqual(list((self.dest / "tester").iterdir()), [])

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

    def test_archive_alias_duplicate_symlink_and_oversize_are_rejected(self):
        for entries in (
            [("profile.yaml", b"x"), ("other//file", b"y")],
            [("profile.yaml", b"x"), ("profile.yaml", b"x")],
            [("profile.yaml", b"x"), ("PROFILE.YAML", b"y")],
            [("node", b"file"), ("node/child", b"child")],
            [("cafe\u0301", b"nfd"), ("caf\u00e9", b"nfc")],
        ):
            with self.subTest(entries=entries), self.assertRaises(mm.MoveError):
                mm.read(custom_blob(entries), PASS)

        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w") as tar:
            info = tarfile.TarInfo("data/profile.yaml")
            info.type = tarfile.SYMTYPE
            info.linkname = "../../outside"
            tar.addfile(info)
            raw = json.dumps({"format": mm.FORMAT, "files": {}}).encode()
            meta = tarfile.TarInfo(mm.MANIFEST)
            meta.size = len(raw)
            tar.addfile(meta, io.BytesIO(raw))
        with self.assertRaises(mm.MoveError):
            mm.read(mm._crypt(buf.getvalue(), PASS, decrypt=False), PASS)

        with self.assertRaises(mm.MoveError):
            mm.read(b"x" * (mm.MAX_BLOB_BYTES + 1), PASS)

    def test_near_limit_tar_round_trips_with_encryption_overhead(self):
        with patch.object(mm, "MAX_TAR_BYTES", 500 * 1024), patch.object(mm, "MAX_BLOB_BYTES", 500 * 1024 + 32):
            encrypted = custom_blob([("profile.yaml", b"x" * (mm.MAX_TAR_BYTES - 7_712))])
            self.assertGreater(len(encrypted), mm.MAX_TAR_BYTES)
            self.assertLessEqual(len(encrypted), mm.MAX_BLOB_BYTES)
            files, _ = mm.read(encrypted, PASS)
            self.assertIn("profile.yaml", files)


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
            page.evaluate("openSettings('Move to a new Mac')")
            page.locator("#moveExpPass").fill(PASS)
            page.locator("#moveExpPass2").fill(PASS + "x")
            page.locator("#moveExport button").click()
            page.locator("#moveExpOut", has_text="don't match").wait_for()
            page.locator("#moveExpPass").fill(PASS)
            page.locator("#moveExpPass2").fill(PASS)
            page.locator("#moveExport button").click()
            page.locator("#moveDownload").wait_for()
            self.assertEqual(page.locator("#moveExpPass").input_value(), "")  # not kept in the page
            self.assertFalse(page.locator("#moveExpPw").is_checked())  # opt-in resets after each export
            with page.expect_download() as d:
                page.locator("#moveDownload").click()
            # The UI rejects oversized files before reading them into memory or base64 encoding them.
            page.locator("#moveImpFile").set_input_files({"name": "too-big.handsoff", "mimeType": "application/octet-stream",
                                                           "buffer": b"small test file"})
            page.evaluate("""() => {
              const proto=File.prototype, descriptor=Object.getOwnPropertyDescriptor(proto,'size');
              Object.defineProperty(proto,'size',{configurable:true,get(){return 85*1024*1024+1}});
              window._restoreFileSize=()=>descriptor?Object.defineProperty(proto,'size',descriptor):delete proto.size;
            }""")
            page.locator("#moveImpPass").fill(PASS)
            page.locator("#moveImport button").click()
            page.locator("#moveImpOut", has_text="up to 85 MB").wait_for()
            page.evaluate("() => window._restoreFileSize()")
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
