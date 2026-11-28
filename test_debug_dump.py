"""debug_fields.json (generic.dump_fields) must never hold what is in a password, passcode or PIN box.
Mock page only, made-up values. Run: python test_debug_dump.py"""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import sync_playwright

import generic

SECRET = "made-up-Secret-123!"
# (how the box is described, whether its value must be hidden)
BOXES = [
    ('<label for="a">Create a password</label><input id="a" type="password">', True),
    ('<input id="b" type="password" name="x1">', True),
    ('<label for="c">Password</label><input id="c" type="text">', True),            # after "show password"
    ('<label for="d">Confirm Pass word</label><input id="d" type="text">', True),
    ('<label for="e">Enter your passcode</label><input id="e" type="text">', True),
    ('<label for="f">One-time pass code</label><input id="f" type="tel">', True),
    ('<label for="g">PIN</label><input id="g" type="number" data-v="4821937">', True),
    ('<label for="h">4-digit PIN code</label><input id="h" type="text">', True),
    ('<input id="user_pin" type="text">', True),
    ('<input id="i" name="accountPin" type="text">', True),
    ('<input id="j" name="user[passwd]" type="text">', True),
    ('<input id="k" type="text" autocomplete="current-password">', True),
    ('<input id="l" type="text" placeholder="Passphrase">', True),
    ('<input id="m" type="text" aria-label="New password">', True),
    # words that only contain the letters are ordinary questions
    ('<label for="n">Shipping address</label><input id="n" type="text">', False),
    ('<label for="o">Pinterest profile</label><input id="o" type="text">', False),
    ('<label for="p">Your opinion</label><input id="p" type="text">', False),
    ('<label for="q">Passport country</label><input id="q" type="text">', False),
    ('<label for="r">First name</label><input id="r" name="firstName" type="text">', False),
]


class DebugDump(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def dump(self, html):
        page = self.browser.new_page()
        self.addCleanup(page.close)
        page.set_content(html)
        page.evaluate("""secret => document.querySelectorAll('input').forEach(
            e => { e.value = e.dataset.v || (e.type === 'tel' || e.type === 'number' ? '4821937' : secret); })""", SECRET)
        out = Path(tempfile.mkdtemp()) / "debug_fields.json"
        with patch.object(generic.paths.ACTIVE, "debug", out):
            generic.dump_fields(page)
        text = out.read_text()
        return text, json.loads(text)["fields"]

    def test_secret_boxes_keep_no_value(self):
        for html, secret in BOXES:
            text, fields = self.dump(f"<form>{html}</form>")
            self.assertEqual(len(fields), 1, html)
            if secret:
                self.assertEqual(fields[0]["value"], "(hidden)", html)
                self.assertNotIn(SECRET, text, html)
                self.assertNotIn("4821937", text, html)
            else:
                self.assertNotEqual(fields[0]["value"], "(hidden)", html)
                self.assertTrue(fields[0]["value"], html)

    def test_an_empty_password_box_still_shows_as_empty(self):
        page = self.browser.new_page()
        self.addCleanup(page.close)
        page.set_content('<label for="a">Password</label><input id="a" type="password">')
        out = Path(tempfile.mkdtemp()) / "debug_fields.json"
        with patch.object(generic.paths.ACTIVE, "debug", out):
            generic.dump_fields(page)
        self.assertEqual(json.loads(out.read_text())["fields"][0]["value"], "")


if __name__ == "__main__":
    unittest.main()
