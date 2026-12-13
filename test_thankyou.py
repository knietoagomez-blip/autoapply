"""M4: thank-you drafts. Due window, template text, status changes, AI request fields. Nothing is sent."""
import os
import types
import unittest
from datetime import date, timedelta
from unittest import mock

import ai_client
import firm_notes
import thankyou
from test_prep import FakeWeb

TODAY = date(2026, 12, 11)


def day(n):
    return (TODAY + timedelta(days=n)).isoformat()


class Thanks(unittest.TestCase):
    def setUp(self):
        self.w = FakeWeb(profile="first_name: Ada\nphone: 555-0142-ZZ\n")
        firm_notes.save(self.w.dir, "Acme Capital", {"interviews": [
            {"date": day(-15), "note": "too old"}, {"date": day(-14), "note": "Round 1"}, {"date": day(-1), "note": "Superday"},
            {"date": day(0), "note": "today"}, {"date": day(3), "note": "later"}]})

    def test_due_window(self):
        d = thankyou.due(self.w, "p", TODAY)
        self.assertEqual([x["date"] for x in d], [day(-14), day(-1)])

    def test_template_has_no_em_dash_and_names_things(self):
        item = thankyou.draft(self.w, "p", "Acme Capital", day(-1), "Sam", today=TODAY)
        text = item["draft"]["subject"] + item["draft"]["body"]
        self.assertNotIn("—", text)
        self.assertIn("Hello Sam", text)
        self.assertIn("Acme Capital", text)
        self.assertTrue(item["draft"]["body"].rstrip().endswith("Ada"))
        self.assertEqual(set(item["draft"]), {"subject", "body"})  # same shape as outreach.prospect()["draft"]
        self.assertNotIn("555-0142-ZZ", text)

    def test_status_changes_and_due_list_shrinks(self):
        thankyou.draft(self.w, "p", "Acme Capital", day(-1), today=TODAY)
        self.assertEqual([x["date"] for x in thankyou.due(self.w, "p", TODAY)], [day(-14)])
        self.assertEqual(thankyou.listing(self.w, "p", TODAY)["drafts"][0]["status"], "drafted")
        thankyou.set_status(self.w, "p", "Acme Capital", day(-1), "copied")
        self.assertEqual(thankyou.listing(self.w, "p", TODAY)["drafts"][0]["status"], "copied")
        thankyou.set_status(self.w, "p", "Acme Capital", day(-1), "dismissed")
        self.assertEqual(thankyou.listing(self.w, "p", TODAY)["drafts"], [])
        thankyou.set_status(self.w, "p", "Acme Capital", day(-14), "dismissed")  # dismiss with no draft
        self.assertEqual(thankyou.due(self.w, "p", TODAY), [])
        with self.assertRaises(ValueError):
            thankyou.set_status(self.w, "p", "Acme Capital", day(-1), "sent")
        self.assertEqual(oct((self.w.dir / "thankyou.json").stat().st_mode & 0o777), "0o600")

    def test_copied_needs_a_draft(self):
        with self.assertRaises(ValueError):
            thankyou.set_status(self.w, "p", "Acme Capital", day(-1), "copied")

    def test_ai_draft_sends_only_named_fields(self):
        seen = []

        def fake(**req):
            seen.append(req)
            return types.SimpleNamespace(stop_reason="end_turn", content=[types.SimpleNamespace(type="text", text="Subject: Thanks\nHello Sam, thank you.")])
        ai_client.use_transport(fake)
        self.addCleanup(ai_client.use_transport, None)
        (self.w.DATA_ROOT / "secrets.env").write_text("ANTHROPIC_API_KEY=sk-ant-SECRET-zz9\n", encoding="utf-8")
        with mock.patch.dict("os.environ", {"HANDSOFF_NO_AI": "0"}):
            os.environ.pop("ANTHROPIC_API_KEY", None)
            item = thankyou.draft(self.w, "p", "Acme Capital", day(-14), "Sam", ai=True, today=TODAY)
        self.assertEqual(item["draft"], {"subject": "Thanks", "body": "Hello Sam, thank you."})
        body = str(seen[0])
        self.assertNotIn("sk-ant-SECRET-zz9", body)
        self.assertNotIn("555-0142-ZZ", body)
        self.assertIn("Round 1", body)

    def test_ai_needs_a_key(self):
        with mock.patch.dict("os.environ", {"HANDSOFF_NO_AI": "0"}):
            os.environ.pop("ANTHROPIC_API_KEY", None)
            with self.assertRaises(ValueError):
                thankyou.draft(self.w, "p", "Acme Capital", day(-1), ai=True, today=TODAY)

    def test_bad_date(self):
        with self.assertRaises(ValueError):
            thankyou.draft(self.w, "p", "Acme Capital", "2026-13-40")

    def test_dismiss_checks_the_request_too(self):  # W2M review: route input is validated before anything is stored
        for firm, d in (("Acme Capital", "soon"), ("Acme Capital", None), ("", day(-1)), ("A" * 201, day(-1))):
            with self.subTest(firm=firm[:10], d=d), self.assertRaises(ValueError):
                thankyou.handle_post(self.w, "p", {"action": "dismiss", "firm": firm, "date": d})
        self.assertEqual(thankyou.load(self.w.dir), [])


if __name__ == "__main__":
    unittest.main()
