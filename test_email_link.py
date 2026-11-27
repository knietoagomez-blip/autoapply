"""T13: verification by email LINK. Fake emails and a fake inbox; no real mailbox."""
import email.utils
import time
import unittest
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from unittest import mock

from playwright.sync_api import sync_playwright

import codes
import generic

HTML = """<p>Hi Test,</p><p><a href="https://ats.example.com/verify?token=abc&amp;u=1">Verify my email</a></p>
<p><a href="https://ats.example.com/unsubscribe">Unsubscribe</a> <a href="https://ats.example.com/privacy">Privacy</a></p>"""


def message(subject="Confirm your email", html=HTML, sent=None):
    m = MIMEMultipart("alternative")
    m["Subject"] = subject
    m["Date"] = email.utils.formatdate(sent or time.time())
    m.attach(MIMEText("Hi Test, confirm here: https://ats.example.com/verify?token=abc&u=1", "plain"))
    m.attach(MIMEText(html, "html"))
    return m


class FakeIMAP:
    msgs = []

    def __init__(self, host):
        pass

    def login(self, u, p): pass
    def select(self, box, readonly=False): pass
    def logout(self): pass

    def search(self, charset, crit):
        return "OK", [b" ".join(str(i + 1).encode() for i in range(len(self.msgs)))]

    def fetch(self, i, what):
        return "OK", [(None, self.msgs[int(i) - 1].as_bytes())]


class LinkRules(unittest.TestCase):
    def test_anchor_text_wins_and_junk_skipped(self):
        self.assertEqual(codes.extract_link(codes._links(message())), "https://ats.example.com/verify?token=abc&u=1")

    def test_url_words_when_anchor_is_plain(self):
        links = [("https://x.com/unsubscribe", "Unsubscribe"), ("https://x.com/a/confirm/123", "Click here")]
        self.assertEqual(codes.extract_link(links), "https://x.com/a/confirm/123")

    def test_no_clear_link(self):
        self.assertIsNone(codes.extract_link([("https://x.com/careers", "Our careers"), ("https://x.com/unsubscribe", "")]))

    def test_fetch_link_newest_and_not_old(self):
        FakeIMAP.msgs = [message(sent=time.time() - 3600)]
        with mock.patch.object(codes.imaplib, "IMAP4_SSL", FakeIMAP), \
                mock.patch.dict("os.environ", {"EMAIL_APP_PASSWORD": "x", "EMAIL_ADDRESS": "test@example.com"}), \
                mock.patch.object(codes.time, "sleep"):
            self.assertIsNone(codes.fetch_link(time.time() - 60, timeout=0.01))  # only an old email
            FakeIMAP.msgs = [message(sent=time.time() - 3600), message()]
            self.assertEqual(codes.fetch_link(time.time() - 60), "https://ats.example.com/verify?token=abc&u=1")

    def test_fetch_code_still_works(self):
        FakeIMAP.msgs = [message("Your verification code", "<p>Your code is 482913</p>")]
        with mock.patch.object(codes.imaplib, "IMAP4_SSL", FakeIMAP), \
                mock.patch.dict("os.environ", {"EMAIL_APP_PASSWORD": "x", "EMAIL_ADDRESS": "test@example.com"}):
            self.assertEqual(codes.fetch_code(time.time() - 60), "482913")


CHECK_PAGE = "<h1>Check your email</h1><p>We've sent you a verification link. Click the link in the email to continue.</p>"
DONE_PAGE = "<h1>Thank you for applying!</h1>"


class LinkPage(unittest.TestCase):
    def test_detect_and_open(self):
        with sync_playwright() as pw:
            b = pw.chromium.launch()
            page = b.new_page()
            page.set_content(CHECK_PAGE)
            self.assertTrue(generic.is_link_page(page))
            opened = []
            with mock.patch("codes.fetch_link", return_value="https://ats.example.com/verify?token=abc"), \
                    mock.patch.object(page, "goto", side_effect=lambda u, **k: (opened.append(u), page.set_content(DONE_PAGE))), \
                    mock.patch.object(generic, "wait_until_stable"), mock.patch.object(generic, "pause"), \
                    mock.patch.object(page, "wait_for_timeout"):
                result = generic.apply_generic(page, {"first_name": "Test", "last_name": "User", "email": "t@example.com"})
            b.close()
        self.assertEqual(opened, ["https://ats.example.com/verify?token=abc"])
        self.assertEqual(result, "submitted")

    def test_code_page_is_not_a_link_page(self):
        with sync_playwright() as pw:
            b = pw.chromium.launch()
            page = b.new_page()
            page.set_content('<p>Enter the code we sent to your email to verify your account.</p><input autocomplete="one-time-code">')
            self.assertFalse(generic.is_link_page(page))
            b.close()


if __name__ == "__main__":
    unittest.main()
