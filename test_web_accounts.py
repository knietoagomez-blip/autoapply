"""Accounts tab uses per-person records and never displays password values."""
import unittest

from playwright.sync_api import sync_playwright

from test_approval import Base, row


class AccountsPage(Base):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def test_add_and_remove_account_with_password_override(self):
        sandbox = self.box([row("Sample", "new")])
        web = self.web(sandbox)
        page = self.browser.new_page()
        self.addCleanup(page.close)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(web.base)
        page.locator('#nav [data-s="profile"]').click()
        page.get_by_role("button", name="Accounts", exact=True).click()
        page.locator("#accountForm").wait_for()
        page.locator('#accountForm [name="company"]').fill("Sample")
        page.locator('#accountForm [name="email"]').fill("person@example.test")
        page.locator('#accountForm [name="password"]').fill("made-up-password")
        page.get_by_role("button", name="Save account").click()
        page.get_by_text("Company password set").wait_for()
        self.assertNotIn("made-up-password", page.content())
        self.assertNotIn("made-up-password", page.locator('#accountForm [name="password"]').input_value())
        self.assertIn("icims:sample", (sandbox.person / "accounts.json").read_text())
        self.assertIn("ICIMS_PASSWORD__SAMPLE=", (sandbox.person / "secrets.env").read_text())
        page.locator('[data-account-remove="sample"]').click()
        page.get_by_text("No iCIMS accounts recorded yet.").wait_for()
        self.assertNotIn("icims:sample", (sandbox.person / "accounts.json").read_text())
        self.assertNotIn("ICIMS_PASSWORD__SAMPLE=", (sandbox.person / "secrets.env").read_text())
        self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()
