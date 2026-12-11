"""M2 page: the "From your inbox" card, the From email badge, Apply and Undo. Made-up rows and emails."""
import json
import unittest

import inbox_outcomes as io_
from test_approval import row
from test_inbox_outcomes import msg, sent_row
from test_web_alerts import Page as WebPage


class InboxPage(WebPage):
    def open_with(self, *msgs, rows=None):
        w, page = self.open(rows or [sent_row("Acme Capital", "submitted")])
        io_.process(w.m, "tester", list(msgs))
        page.evaluate("HO.inbox.load()")
        return w, page

    def test_card_shows_auto_and_suggestion_with_undo(self):
        w, page = self.open_with(msg("rejected"), msg("offer"))
        page.wait_for_selector(".inbox [data-ib-auto]")
        text = page.inner_text(".inbox")
        self.assertIn("Rejected", text)
        self.assertIn("needs your click", text.lower())
        self.assertNotIn("—", text)
        page.click('.inbox [data-ib="undo"]')
        page.wait_for_selector(".inbox [data-ib-auto]", state="detached")
        self.assertEqual(w.box.rows()[0].get("outcome", ""), "")
        self.assertEqual(self.errors, [])

    def test_apply_suggestion_sets_outcome(self):
        w, page = self.open_with(msg("offer"))
        page.wait_for_selector('.inbox [data-ib="apply"]')
        page.click('.inbox [data-ib="apply"]')
        page.wait_for_selector(".inbox", state="detached")
        self.assertEqual(w.box.rows()[0]["outcome"], "offer")
        self.assertEqual(self.errors, [])

    def test_badge_on_auto_rows_and_settings_switch(self):
        w, page = self.open_with(msg("rejected"))
        page.click('#nav [data-s="apps"]')
        page.wait_for_selector("#view table .inbox-b")
        self.assertEqual(page.inner_text("#view table .inbox-b"), "From email")
        self.assertEqual(self.errors, [])


if __name__ == "__main__":
    unittest.main()
