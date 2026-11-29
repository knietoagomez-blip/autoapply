"""Made-up iCIMS pages and per-person account files. No network or applications."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from playwright.sync_api import sync_playwright

import icims_auth
import logins
import paths


class Records(unittest.TestCase):
    def test_icims_records_preserve_workday_and_keep_password_separate(self):
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            accounts = folder / "accounts.json"
            secrets = folder / "secrets.env"
            accounts.write_text('{"tenant": "person@example.test"}', encoding="utf-8")
            logins.remember_icims(accounts, "Sample", "person@example.test")
            logins.save_override(secrets, "Sample", "made-up-password")
            self.assertEqual(logins.read(accounts)["tenant"], "person@example.test")
            self.assertEqual(logins.icims_accounts(accounts), {"sample": "person@example.test"})
            self.assertNotIn("made-up-password", accounts.read_text())
            self.assertTrue(logins.override_set(secrets, "sample"))
            self.assertEqual(secrets.stat().st_mode & 0o777, 0o600)
            logins.forget_icims(accounts, "Sample")
            self.assertEqual(logins.read(accounts), {"tenant": "person@example.test"})

    def test_company_override_wins_and_empty_override_uses_shared_password(self):
        with tempfile.TemporaryDirectory() as d:
            person = SimpleNamespace(dir=Path(d), secrets=Path(d) / "secrets.env")
            with patch.object(paths, "ACTIVE", person), patch.dict(os.environ, {"ICIMS_PASSWORD": "shared"}):
                self.assertEqual(icims_auth._password_for("Sample"), "shared")
                logins.save_override(person.secrets, "Sample", "company")
                self.assertEqual(icims_auth._password_for("Sample"), "company")
                logins.save_override(person.secrets, "Sample", "")
                self.assertEqual(icims_auth._password_for("Sample"), "shared")


class MockPage(unittest.TestCase):
    def test_open_registration_form_submits_once_after_fields_are_filled(self):
        html = """<html><body><h1>Create Account</h1>
          <input type='email'><input type='password' name='password'>
          <input type='password' name='confirmPassword'>
          <button onclick='window.attempts=(window.attempts||0)+1;
            if(document.querySelector("[name=password]").value && document.querySelector("[name=confirmPassword]").value)
              document.querySelector("h1").textContent="Account created"'>Create Account</button></body></html>"""
        with tempfile.TemporaryDirectory() as d, sync_playwright() as p:
            person = SimpleNamespace(dir=Path(d), accounts=Path(d) / "accounts.json", secrets=Path(d) / "secrets.env")
            browser = p.chromium.launch()
            page = browser.new_page()
            page.route("**/*", lambda route: route.fulfill(body=html, content_type="text/html"))
            page.goto("https://careers-sample.icims.com/jobs/1/create")
            icims_auth.TRIED.clear()
            with patch.object(paths, "ACTIVE", person), patch.dict(os.environ, {"ICIMS_PASSWORD": "made-up-password"}):
                self.assertTrue(icims_auth.handle(page, {"email": "person@example.test", "_firm": "Sample"},
                                                  lambda *_: None))
            self.assertEqual(page.evaluate("window.attempts"), 1)
            browser.close()

    def test_failed_signin_pauses_and_is_not_retried(self):
        html = """<html><body><h1>Sign in</h1><input type='email'><input type='password'>
          <button onclick='window.attempts=(window.attempts||0)+1'>Sign in</button></body></html>"""
        with tempfile.TemporaryDirectory() as d, sync_playwright() as p:
            person = SimpleNamespace(dir=Path(d), accounts=Path(d) / "accounts.json", secrets=Path(d) / "secrets.env")
            logins.remember_icims(person.accounts, "Sample", "existing@example.test")
            browser = p.chromium.launch()
            page = browser.new_page()
            page.route("**/*", lambda route: route.fulfill(body=html, content_type="text/html"))
            page.goto("https://careers-sample.icims.com/jobs/1/login")
            icims_auth.TRIED.clear()
            pauses = []
            with patch.object(paths, "ACTIVE", person), patch.dict(os.environ, {"ICIMS_PASSWORD": "made-up-password"}):
                for _ in range(2):
                    self.assertTrue(icims_auth.handle(page, {"email": "person@example.test", "_firm": "Sample"},
                                                      lambda _, message: pauses.append(message)))
            self.assertEqual(page.evaluate("window.attempts"), 1)
            self.assertEqual(page.locator('input[type="email"]').input_value(), "existing@example.test")
            self.assertEqual(len(pauses), 2)
            self.assertEqual(logins.icims_accounts(person.accounts), {"sample": "existing@example.test"})
            browser.close()

    def test_creates_account_once_and_records_only_email(self):
        login = """<html><body><h1>Sign in</h1><div id='login'>
          <input type='email'><input type='password'><button type='button' onclick='show()'>Create Account</button>
          </div><div id='create' hidden><h2>Create Account</h2><input type='email'>
          <input type='password'><input type='password' name='confirmPassword'>
          <button type='button' onclick='location.href="/jobs/1/apply"'>Register</button></div>
          <script>function show(){document.getElementById('login').hidden=true;document.getElementById('create').hidden=false}</script>
          </body></html>"""
        application = "<html><body><h1>Application</h1><input name='firstName'></body></html>"
        with tempfile.TemporaryDirectory() as d, sync_playwright() as p:
            person = SimpleNamespace(dir=Path(d), accounts=Path(d) / "accounts.json", secrets=Path(d) / "secrets.env")
            browser = p.chromium.launch(**({"executable_path": os.environ["CHROME_BIN"]}
                                          if os.environ.get("CHROME_BIN") else {}))
            page = browser.new_page()
            page.route("**/*", lambda route: route.fulfill(body=application if route.request.url.endswith("/apply") else login,
                                                            content_type="text/html"))
            page.goto("https://careers-sample.icims.com/jobs/1/login")
            icims_auth.TRIED.clear()
            with patch.object(paths, "ACTIVE", person), patch.dict(os.environ, {"ICIMS_PASSWORD": "made-up-password"}):
                self.assertTrue(icims_auth.handle(page, {"email": "person@example.test", "_firm": "Sample"},
                                                  lambda *_: self.fail("unexpected pause")))
                self.assertTrue(page.url.endswith("/apply"))
                self.assertEqual(logins.icims_accounts(person.accounts), {"sample": "person@example.test"})
                self.assertNotIn("made-up-password", person.accounts.read_text())
            browser.close()


if __name__ == "__main__":
    unittest.main()
