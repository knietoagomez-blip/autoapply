"""The profile secret editor keeps values out of the page after saving."""
import os
import unittest
from unittest import mock

from playwright.sync_api import sync_playwright

import secret_store

from test_approval import Base, row


class SecretDialogTests(Base):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def setUp(self):
        # R12: these tests check the secrets.env path; never the machine's keychain.
        secret_store.use(None)
        patch = mock.patch.dict(os.environ, {"HANDSOFF_NO_KEYCHAIN": "1"})
        patch.start()
        self.addCleanup(patch.stop)

    def open(self):
        sandbox = self.box([row("A", "new")])
        web = self.web(sandbox)
        web.m.DATA_ROOT = sandbox.root
        web.m.PROFILES = sandbox.root / "profiles"
        web.m.ROOT = sandbox.root
        web.m.PAGE = sandbox.root / "webapp" / "index.html"
        page = self.browser.new_page()
        self.addCleanup(page.close)
        self.errors = []
        page.on("pageerror", lambda e: self.errors.append(str(e)))
        page.goto(web.base)
        page.locator('#nav [data-s="profile"]').click()
        button = page.locator('[data-secret="WORKDAY_PASSWORD"]')
        button.wait_for()
        return page, sandbox, button

    def assert_value_not_in_page(self, page, value):
        self.assertTrue(page.evaluate("""value => {
          if (document.body.innerText.includes(value)) return false;
          if ([...document.querySelectorAll('input,textarea')].some(el => el.value.includes(value))) return false;
          if ([...document.querySelectorAll('*')].some(el => [...el.attributes].some(a => a.value.includes(value)))) return false;
          return ![...Array(localStorage.length)].some((_, i) => localStorage.getItem(localStorage.key(i))?.includes(value));
        }""", value))

    def test_set_show_enter_remove_and_clear_value(self):
        page, sandbox, button = self.open()
        value = "test-workday-secret-123"
        button.click()
        dialog = page.locator("#secretDlg")
        field = page.locator("#secretValue")
        self.assertTrue(dialog.evaluate("d => d.open"))
        self.assertEqual(field.get_attribute("type"), "password")
        field.fill(value)
        page.locator("#secretShow").click()
        self.assertEqual(field.get_attribute("type"), "text")
        page.locator("#secretShow").click()
        self.assertEqual(field.get_attribute("type"), "password")
        field.press("Enter")

        dialog.wait_for(state="hidden")
        self.assertFalse(dialog.evaluate("d => d.open"))
        self.assertEqual(field.input_value(), "")
        self.assertTrue(page.locator('[data-secret="WORKDAY_PASSWORD"]').evaluate("b => b === document.activeElement"))
        self.assertTrue(value in (sandbox.person / "secrets.env").read_text(encoding="utf-8"))
        self.assert_value_not_in_page(page, value)

        page.locator('[data-secret="WORKDAY_PASSWORD"]').click()
        self.assertFalse(page.locator("#secretRemove").is_disabled())
        page.locator("#secretRemove").click()
        dialog.wait_for(state="hidden")
        self.assertFalse(dialog.evaluate("d => d.open"))
        self.assertEqual(field.input_value(), "")
        self.assertTrue(page.locator('[data-secret="WORKDAY_PASSWORD"]').evaluate("b => b === document.activeElement"))
        self.assertNotIn("WORKDAY_PASSWORD=", (sandbox.person / "secrets.env").read_text(encoding="utf-8"))
        self.assert_value_not_in_page(page, value)
        self.assertEqual(self.errors, [])

    def test_escape_cancels_and_restores_focus(self):
        page, sandbox, button = self.open()
        value = "not-saved-test-value"
        button.click()
        page.locator("#secretValue").fill(value)
        page.keyboard.press("Escape")
        self.assertFalse(page.locator("#secretDlg").evaluate("d => d.open"))
        self.assertTrue(page.locator('[data-secret="WORKDAY_PASSWORD"]').evaluate("b => b === document.activeElement"))
        self.assert_value_not_in_page(page, value)
        self.assertFalse((sandbox.person / "secrets.env").exists())
        self.assertEqual(self.errors, [])


    def test_keychain_save_and_move_card(self):
        """R12: with a keychain the dialog saves there, and Settings moves plain-text passwords."""
        from test_secret_store import FakeKeyring
        kr = FakeKeyring()
        secret_store.use(kr)
        self.addCleanup(secret_store.use, None)
        page, sandbox, button = self.open()
        env = sandbox.person / "secrets.env"
        button.click()
        page.locator("#secretValue").fill("kc-dialog-test-1")
        page.locator("#secretValue").press("Enter")
        page.locator("#secretDlg").wait_for(state="hidden")
        page.wait_for_function("() => document.querySelector('[data-secret=\"WORKDAY_PASSWORD\"]')?.textContent === 'Change'")
        self.assertEqual(secret_store.get("tester", "WORKDAY_PASSWORD"), "kc-dialog-test-1")
        self.assertNotIn("kc-dialog-test-1", env.read_text(encoding="utf-8") if env.exists() else "")
        self.assert_value_not_in_page(page, "kc-dialog-test-1")

        env.write_text("EMAIL_APP_PASSWORD=plain-move-test-2\n", encoding="utf-8")
        page.evaluate("openSettings('Passwords')")
        text = page.locator("#secMoveText")
        text.filter(has_text="EMAIL_APP_PASSWORD").wait_for()
        self.assert_value_not_in_page(page, "plain-move-test-2")
        page.locator("[data-secmove]").click()
        text.filter(has_text="Moved 1 to the keychain").wait_for()
        self.assertTrue(page.locator("[data-secmove]").is_hidden())
        self.assertEqual(env.read_text(encoding="utf-8"), "")
        self.assertEqual(secret_store.get("tester", "EMAIL_APP_PASSWORD"), "plain-move-test-2")
        self.assertEqual(self.errors, [])


if __name__ == "__main__":
    unittest.main()
