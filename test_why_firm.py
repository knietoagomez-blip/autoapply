"""M4: "why this firm" drafts. The AI request holds only the named fields; save-essay writes one essay block."""
import json
import os
import types
import unittest
from unittest import mock

os.environ["HANDSOFF_NO_NEWS"] = "1"
os.environ["HANDSOFF_NO_WIKIPEDIA"] = "1"

import ai_client
import draft_store
import firm_info
import firm_news
import profile_edit
import why_firm
from test_prep import FakeWeb
from webext import Conflict

SECRET = "sk-ant-SECRET-zz9"
PHONE = "555-0142-ZZ"
PROFILE = (f"first_name: Ada\nphone: {PHONE}\nschool: Acme University\nmajor: Finance\nclass_year: junior\n"
           f"address1: 1 Example Street\nessays: []\nanswers:\n  - match: salary\n    answer: SECRET-ANSWER-zz\n")


class Why(unittest.TestCase):
    def setUp(self):
        self.w = FakeWeb(profile=PROFILE)
        (self.w.dir / "secrets.env").write_text(f"APIFY_TOKEN=apify-SECRET-zz\nGMAIL_APP_PASSWORD=gm-SECRET-zz\n", encoding="utf-8")
        (self.w.DATA_ROOT / "secrets.env").write_text(f"ANTHROPIC_API_KEY={SECRET}\n", encoding="utf-8")
        env = mock.patch.dict("os.environ", {"HANDSOFF_NO_AI": "0"})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("ANTHROPIC_API_KEY", None)
        self.seen = []

        def fake(**req):
            self.seen.append(req)
            return types.SimpleNamespace(stop_reason="end_turn", content=[types.SimpleNamespace(type="text", text="I like Acme [check].")])
        ai_client.use_transport(fake)
        self.addCleanup(ai_client.use_transport, None)

    def test_request_has_only_the_named_fields(self):
        firm_info._write(self.w.DATA_ROOT / firm_info.CACHE_NAME, {firm_info.key("Acme Capital"): {
            "found": True, "at": __import__("time").time(), "extract": "Acme Capital is an investment firm."}}, 0o644)
        import time
        firm_news._store(self.w.DATA_ROOT, {"acme capital": {"at": time.time(), "items": [
            {"title": "Acme opens office", "source": "X", "date": "2026-12-01", "url": "https://example.com/n"}]}})
        why_firm.draft(self.w, "p", "Acme Capital", "IB")
        self.assertEqual(len(self.seen), 1)
        body = json.dumps(self.seen[0])
        for secret in (SECRET, "apify-SECRET-zz", "gm-SECRET-zz", PHONE, "SECRET-ANSWER-zz", "1 Example Street", "Ada", "Example Street"):
            self.assertNotIn(secret, body)
        user = self.seen[0]["messages"][0]["content"]
        for expect in ("Acme Capital", "Desk: IB", "investment firm", "Acme opens office", "Acme University", "Finance", "junior"):
            self.assertIn(expect, user)
        self.assertEqual(self.seen[0]["messages"][0]["role"], "user")
        self.assertIn("[check]", self.seen[0]["system"])
        self.assertNotIn("—", self.seen[0]["system"])

    def test_about_is_cut_and_headlines_limited(self):
        long = "x" * 5000
        heads = [{"title": f"h{i}", "date": "2026-12-01"} for i in range(20)]
        text = why_firm.build_prompt("Acme", "IB", long, heads, {})
        self.assertLessEqual(text.count("x"), why_firm.MAX_ABOUT)
        self.assertEqual(text.count("- h"), 8)

    def test_draft_is_stored_and_never_touches_the_profile(self):
        before = (self.w.dir / "profile.yaml").read_bytes()
        item = why_firm.draft(self.w, "p", "Acme Capital", "IB")
        self.assertEqual(item["text"], "I like Acme [check].")
        self.assertEqual(draft_store.read(self.w.dir, "drafts.json", "why")[0]["id"], item["id"])
        self.assertEqual(oct((self.w.dir / "drafts.json").stat().st_mode & 0o777), "0o600")
        self.assertEqual((self.w.dir / "profile.yaml").read_bytes(), before)

    def test_no_key_no_call(self):
        ai_client.use_transport(None)
        (self.w.DATA_ROOT / "secrets.env").unlink()
        with self.assertRaises(ValueError) as e:
            why_firm.draft(self.w, "p", "Acme Capital", "IB")
        self.assertIn("Anthropic API key", str(e.exception))

    def test_save_essay_adds_one_block_and_refuses_check_marks(self):
        item = why_firm.draft(self.w, "p", "Acme Capital LLC", "IB")
        with self.assertRaises(ValueError):
            why_firm.handle_save_essay(self.w, "p", {"id": item["id"]})  # still has [check]
        r = why_firm.handle_save_essay(self.w, "p", {"id": item["id"], "text": "I like Acme because of its deals."})
        self.assertEqual(r["essays"], 1)
        view = profile_edit.view((self.w.dir / "profile.yaml").read_text(encoding="utf-8"))
        self.assertEqual(view["essays"][0]["keywords"], ["why", "Acme Capital"])
        self.assertEqual(view["essays"][0]["answer"], "I like Acme because of its deals.")
        self.assertIn("SECRET-ANSWER-zz", (self.w.dir / "profile.yaml").read_text(encoding="utf-8"))  # rest unchanged

    def test_save_essay_is_refused_during_a_run(self):
        item = why_firm.draft(self.w, "p", "Acme Capital", "IB")
        self.w.running = object()
        with self.assertRaises(Conflict):
            why_firm.handle_save_essay(self.w, "p", {"id": item["id"], "text": "Fine text."})
        self.assertIn("essays: []", (self.w.dir / "profile.yaml").read_text(encoding="utf-8"))

    def test_drafts_allowed_during_a_run(self):
        self.w.running = object()
        self.assertTrue(why_firm.draft(self.w, "p", "Acme Capital", "IB")["id"])

    def test_store_keeps_newest_200(self):
        draft_store.write(self.w.dir, "drafts.json", "why", [{"id": str(i)} for i in range(205)])
        why_firm.draft(self.w, "p", "Acme Capital", "IB")
        items = draft_store.read(self.w.dir, "drafts.json", "why")
        self.assertEqual(len(items), 200)
        self.assertEqual(items[0]["id"], "6")


if __name__ == "__main__":
    unittest.main()
