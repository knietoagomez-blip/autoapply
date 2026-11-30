"""R12: personal passwords in the keychain. Every test uses a fake keyring, never the machine's."""
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import secret_store
from test_approval import Base, row


class FakeKeyring:
    priority = 1

    def __init__(self, corrupt=()):
        self.data = {}
        self.corrupt = set(corrupt)  # keys whose read-back comes out wrong

    def get_password(self, service, account):
        v = self.data.get((service, account))
        if v is not None and account.split(":", 1)[1] in self.corrupt:
            return v + "x"
        return v

    def set_password(self, service, account, value):
        self.data[(service, account)] = value

    def delete_password(self, service, account):
        self.data.pop((service, account), None)


class Fake(unittest.TestCase):
    def setUp(self):
        self.kr = FakeKeyring()
        secret_store.use(self.kr)
        self.addCleanup(secret_store.use, None)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)


class StoreTests(Fake):
    def test_set_get_names_delete(self):
        self.assertTrue(secret_store.available())
        self.assertTrue(secret_store.set("tester", "WORKDAY_PASSWORD", "wd-test-1"))
        self.assertTrue(secret_store.set("tester", "ICIMS_PASSWORD__EXAMPLE_BANK", "ic-test-2"))
        self.assertEqual(secret_store.get("tester", "WORKDAY_PASSWORD"), "wd-test-1")
        self.assertEqual(secret_store.names("tester"), ["ICIMS_PASSWORD__EXAMPLE_BANK", "WORKDAY_PASSWORD"])
        self.assertIn(("HandsOff", "tester:WORKDAY_PASSWORD"), self.kr.data)
        self.assertEqual(secret_store.names("other"), [])
        secret_store.delete("tester", "WORKDAY_PASSWORD")
        self.assertIsNone(secret_store.get("tester", "WORKDAY_PASSWORD"))
        self.assertEqual(secret_store.names("tester"), ["ICIMS_PASSWORD__EXAMPLE_BANK"])
        secret_store.delete("tester", "ICIMS_PASSWORD__EXAMPLE_BANK")
        self.assertEqual(self.kr.data, {})  # the index goes too

    def test_only_personal_keys_and_real_people(self):
        self.assertFalse(secret_store.set("tester", "APIFY_TOKEN", "apify-test"))
        self.assertFalse(secret_store.set("tester", "ICIMS_PASSWORD__", "x-test"))
        self.assertFalse(secret_store.set("_root", "WORKDAY_PASSWORD", "x-test"))
        self.assertFalse(secret_store.set(None, "WORKDAY_PASSWORD", "x-test"))
        self.assertFalse(secret_store.set("tester", "WORKDAY_PASSWORD", ""))
        self.assertEqual(self.kr.data, {})

    def test_unreadable_back_is_refused(self):
        self.kr.corrupt.add("WORKDAY_PASSWORD")
        self.assertFalse(secret_store.set("tester", "WORKDAY_PASSWORD", "wd-test-1"))
        self.assertEqual(secret_store.names("tester"), [])


class NoKeychainTests(unittest.TestCase):
    def test_fail_backend_and_ci_mean_off(self):
        secret_store.use(None)
        with mock.patch.dict(os.environ, {"CI": "1"}):
            os.environ.pop("PYTHON_KEYRING_BACKEND", None)
            self.assertFalse(secret_store.available())
        with mock.patch.dict(os.environ, {"HANDSOFF_NO_KEYCHAIN": "1"}):
            self.assertFalse(secret_store.available())
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("CI", None)
            os.environ.pop("HANDSOFF_NO_KEYCHAIN", None)
            import keyring
            from keyring.backends import fail
            with mock.patch.object(keyring, "get_keyring", return_value=fail.Keyring()):
                self.assertFalse(secret_store.available())
                self.assertEqual(secret_store.names("tester"), [])
                self.assertFalse(secret_store.set("tester", "WORKDAY_PASSWORD", "x-test"))
                self.assertEqual(secret_store.move_plan("tester", "/nonexistent"), {"available": False, "keys": []})
                with self.assertRaises(ValueError):
                    secret_store.move("tester", "/nonexistent")


class MoveTests(Fake):
    def write(self, text):
        f = self.tmp / "secrets.env"
        f.write_text(text, encoding="utf-8")
        return f

    def test_move_keeps_comments_and_shared_lines(self):
        f = self.write("# my keys\nWORKDAY_PASSWORD=wd-test-1\nAPIFY_TOKEN=apify-test-9\n"
                       "export ICIMS_PASSWORD__EXAMPLE_BANK='ic-test-2'\nEMAIL_ADDRESS=\n")
        self.assertEqual(secret_store.move_plan("tester", f),
                         {"available": True, "keys": ["WORKDAY_PASSWORD", "ICIMS_PASSWORD__EXAMPLE_BANK"]})
        self.assertIn("wd-test-1", f.read_text())  # the plan changes nothing
        out = secret_store.move("tester", f)
        self.assertEqual(out, {"moved": ["WORKDAY_PASSWORD", "ICIMS_PASSWORD__EXAMPLE_BANK"], "kept": []})
        self.assertEqual(f.read_text(), "# my keys\nAPIFY_TOKEN=apify-test-9\nEMAIL_ADDRESS=\n")
        self.assertEqual(stat.S_IMODE(f.stat().st_mode), 0o600)
        self.assertEqual(secret_store.get("tester", "ICIMS_PASSWORD__EXAMPLE_BANK"), "ic-test-2")
        self.assertEqual(secret_store.move_plan("tester", f)["keys"], [])

    def test_a_key_that_fails_stays_in_the_file(self):
        self.kr.corrupt.add("EMAIL_APP_PASSWORD")
        f = self.write("EMAIL_APP_PASSWORD=em-test-3\nWORKDAY_PASSWORD=wd-test-1\n")
        out = secret_store.move("tester", f)
        self.assertEqual(out, {"moved": ["WORKDAY_PASSWORD"], "kept": ["EMAIL_APP_PASSWORD"]})
        self.assertEqual(f.read_text(), "EMAIL_APP_PASSWORD=em-test-3\n")


class LoadSecretsTests(Fake):
    def test_keychain_wins_for_personal_keys_file_wins_for_shared(self):
        import paths
        root = self.tmp
        person = root / "profiles" / "tester"
        person.mkdir(parents=True)
        (person / "profile.yaml").write_text("first_name: Test\n")
        (root / "secrets.env").write_text("APIFY_TOKEN=from-shared-file\nWORKDAY_PASSWORD=shared-must-not-leak\n"
                                          "ICIMS_PASSWORD__EXAMPLE_BANK=shared-override-no\n")
        (person / "secrets.env").write_text("WORKDAY_PASSWORD=from-person-file\nEMAIL_ADDRESS=test@example.com\n")
        secret_store.set("tester", "WORKDAY_PASSWORD", "from-keychain")
        secret_store.set("tester", "ICIMS_PASSWORD__EXAMPLE_BANK", "override-from-keychain")
        keys = ("APIFY_TOKEN", "WORKDAY_PASSWORD", "EMAIL_ADDRESS", "ICIMS_PASSWORD__EXAMPLE_BANK", "ICIMS_PASSWORD__OTHER")
        with mock.patch.dict(os.environ, {"APIFY_TOKEN": "from-shell", "ICIMS_PASSWORD__OTHER": "shell-no"}), \
                mock.patch.object(paths, "DATA_ROOT", root), mock.patch.object(paths, "PROFILES", root / "profiles"):
            paths.Person("tester").load_secrets()
            got = {k: os.environ.get(k) for k in keys}
        self.assertEqual(got, {"APIFY_TOKEN": "from-shared-file", "WORKDAY_PASSWORD": "from-keychain",
                               "EMAIL_ADDRESS": "test@example.com",
                               "ICIMS_PASSWORD__EXAMPLE_BANK": "override-from-keychain", "ICIMS_PASSWORD__OTHER": None})

    def test_icims_reads_a_moved_override(self):
        import icims_auth
        import logins
        with mock.patch.dict(os.environ, {"ICIMS_PASSWORD": "shared-icims", logins.override_key("Example Bank"): "ovr-test"}), \
                mock.patch.object(icims_auth.paths.ACTIVE, "secrets", self.tmp / "none.env"):
            self.assertEqual(icims_auth._password_for("Example Bank"), "ovr-test")
            self.assertEqual(icims_auth._password_for("Other Co"), "shared-icims")


class WebTests(Fake, Base):
    def setUp(self):
        Fake.setUp(self)
        self.sandbox = self.box([row("A", "new")])
        self.w = self.web(self.sandbox)
        self.env = self.sandbox.person / "secrets.env"

    def test_secret_dialog_saves_to_keychain(self):
        self.env.write_text("# keep me\nWORKDAY_PASSWORD=old-plain-1\n")
        status, out = self.w.call("/api/secrets", {"key": "WORKDAY_PASSWORD", "value": "new-kc-value-1"})
        self.assertEqual((status, out), (200, {"WORKDAY_PASSWORD": True}))
        self.assertEqual(self.env.read_text(), "# keep me\n")
        self.assertEqual(secret_store.get("tester", "WORKDAY_PASSWORD"), "new-kc-value-1")
        self.assertTrue(self.w.m.read_secret_names("tester")["WORKDAY_PASSWORD"])
        self.w.call("/api/secrets", {"key": "WORKDAY_PASSWORD", "value": ""})
        self.assertIsNone(secret_store.get("tester", "WORKDAY_PASSWORD"))
        self.assertFalse(self.w.m.read_secret_names("tester")["WORKDAY_PASSWORD"])

    def test_shared_keys_stay_in_the_shared_file(self):
        self.w.call("/api/secrets", {"key": "APIFY_TOKEN", "value": "apify-test-value"})
        self.assertIn("APIFY_TOKEN=apify-test-value", (self.sandbox.root / "secrets.env").read_text())
        self.assertEqual(self.kr.data, {})

    def test_move_route_and_doctor(self):
        import doctor
        self.env.write_text("WORKDAY_PASSWORD=plain-test-1\nICIMS_PASSWORD__EXAMPLE_BANK=plain-test-2\n")
        check = [c for c in doctor.run_checks(self.w.m, "tester") if c["id"] == "profile.plain_passwords"]
        self.assertEqual(check[0]["status"], "warn")
        self.assertNotIn("plain-test", repr(check))
        status, plan = self.w.call("/api/secrets/move")
        self.assertEqual((status, plan), (200, {"available": True, "keys": ["WORKDAY_PASSWORD", "ICIMS_PASSWORD__EXAMPLE_BANK"]}))
        status, out = self.w.call("/api/secrets/move", {})
        self.assertEqual(status, 200)
        self.assertEqual(out["moved"], ["WORKDAY_PASSWORD", "ICIMS_PASSWORD__EXAMPLE_BANK"])
        self.assertEqual(self.env.read_text(), "")
        check = [c for c in doctor.run_checks(self.w.m, "tester") if c["id"] == "profile.plain_passwords"]
        self.assertEqual(check[0]["status"], "ok")

    def test_override_saved_by_accounts_screen_goes_to_keychain(self):
        import logins
        logins.save_override(self.env, "Example Bank", "ovr-kc-test")
        key = logins.override_key("Example Bank")
        self.assertEqual(secret_store.get("tester", key), "ovr-kc-test")
        self.assertFalse(self.env.exists() and "ovr-kc-test" in self.env.read_text())
        self.assertTrue(logins.override_set(self.env, "Example Bank"))
        logins.save_override(self.env, "Example Bank", "")
        self.assertFalse(logins.override_set(self.env, "Example Bank"))

    def test_support_report_redacts_keychain_values(self):
        import support
        secret_store.set("tester", "WORKDAY_PASSWORD", "kc-distinct-secret-77")
        values = [v for _label, v, _mode in support.personal_values(self.w.m, "tester")]
        self.assertIn("kc-distinct-secret-77", values)
        self.assertNotIn("kc-distinct-secret-77", support.redact("log line kc-distinct-secret-77 end",
                                                                    support.personal_values(self.w.m, "tester")))


if __name__ == "__main__":
    unittest.main()
