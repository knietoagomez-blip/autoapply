"""R8: the Applications screen names blank profile fields the next jobs usually ask for (names only)."""
import json
import unittest

from playwright.sync_api import sync_playwright

from test_approval import Base, row


class GapsNoteTests(Base):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def open(self, history):
        sandbox = self.box([row("A", "new"), row("B", "new")], setting="phone: ''\nemail: test@example.com\n")
        if history:
            (sandbox.person / "filled_fields.json").write_text(json.dumps({"url": "https://example.test/apply", "fields": [
                {"label": "Phone number", "value": "", "kind": "text", "source": "default"},
                {"label": "Email", "value": "test@example.com", "kind": "text", "source": "profile:email"}]}))
        w = self.web(sandbox)
        page = self.browser.new_page()
        self.addCleanup(page.close)
        self.errors = []
        page.on("pageerror", lambda e: self.errors.append(str(e)))
        page.goto(w.base)
        page.locator('#nav [data-s="apps"]').click()
        return page

    def test_note_names_blank_keys_and_links_to_profile(self):
        page = self.open(True)
        note = page.locator(".gaps-note")
        note.wait_for()
        self.assertIn("1 field the next jobs usually ask for is blank: phone.", note.inner_text())
        self.assertNotIn("test@example.com", note.inner_text())
        page.locator("[data-gaps-fix]").click()
        page.locator("#basicsForm").wait_for()
        self.assertEqual(self.errors, [])

    def test_no_history_no_note(self):
        page = self.open(False)
        page.wait_for_function("() => document.querySelector('#next5') || document.querySelector('#go')")
        page.wait_for_timeout(500)
        self.assertEqual(page.locator(".gaps-note").count(), 0)
        self.assertEqual(self.errors, [])


if __name__ == "__main__":
    unittest.main()
