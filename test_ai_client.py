"""M0: ai_client with a fake transport. Never touches the network."""
import json
import os
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

import ai_client


class Web:
    def __init__(self, root):
        self.DATA_ROOT = Path(root)
        (self.DATA_ROOT / "p").mkdir()

    def folder(self, name):
        if name != "p":
            raise KeyError(name)
        return self.DATA_ROOT / "p"


def reply(text="Hello", stop="end_turn"):
    return types.SimpleNamespace(stop_reason=stop, content=[types.SimpleNamespace(type="thinking", thinking="x"),
                                                            types.SimpleNamespace(type="text", text=text)])


class Client(unittest.TestCase):
    def setUp(self):
        self.web = Web(tempfile.mkdtemp())
        self.seen = []
        env = mock.patch.dict("os.environ", {"HANDSOFF_NO_AI": "0"})
        env.start()
        self.addCleanup(env.stop)  # restores the whole environment, the key popped below included
        self.addCleanup(ai_client.use_transport, None)
        os.environ.pop("ANTHROPIC_API_KEY", None)  # a developer's own key must not change these tests

    def fake(self, text="Hello", stop="end_turn"):
        def t(**req):
            self.seen.append(req)
            return reply(text, stop)
        ai_client.use_transport(t)

    def test_no_key_is_a_plain_value_error(self):
        with self.assertRaises(ValueError) as e:
            ai_client.complete(self.web, "p", "sys", "user")
        self.assertEqual(str(e.exception), "AI drafts need an Anthropic API key. Add it in Settings > Keys.")
        self.assertFalse(ai_client.available(self.web, "p"))

    def test_key_lookup_order(self):
        (self.web.DATA_ROOT / "secrets.env").write_text("ANTHROPIC_API_KEY=root-key\n", encoding="utf-8")
        self.assertEqual(ai_client.api_key(self.web, "p"), "root-key")
        (self.web.DATA_ROOT / "p" / "secrets.env").write_text("export ANTHROPIC_API_KEY='own-key'\n", encoding="utf-8")
        self.assertEqual(ai_client.api_key(self.web, "p"), "own-key")
        with mock.patch.dict("os.environ", {"ANTHROPIC_API_KEY": "env-key"}):
            self.assertEqual(ai_client.api_key(self.web, "p"), "env-key")
        self.assertTrue(ai_client.available(self.web, "p"))

    def test_request_shape_has_model_effort_fallback_and_no_temperature(self):
        self.fake()
        self.assertEqual(ai_client.complete(self.web, "p", "Be brief.", "Write a note about Example Capital.", 300), "Hello")
        req = self.seen[0]
        self.assertEqual(req["model"], "claude-sonnet-5-5")
        self.assertEqual(req["output_config"], {"effort": "medium"})
        self.assertEqual((req["betas"], req["fallbacks"]), (["server-side-fallback-2026-07-01"], "default"))
        for k in ("temperature", "top_p", "top_k"):
            self.assertNotIn(k, req)
        self.assertEqual(req["max_tokens"], 300)

    def test_request_carries_only_the_text_passed_in(self):
        (self.web.DATA_ROOT / "secrets.env").write_text("ANTHROPIC_API_KEY=sk-secret-root\n", encoding="utf-8")
        (self.web.DATA_ROOT / "p" / "profile.yaml").write_text("first_name: Zed\nssn: 123-45-6789\n", encoding="utf-8")
        self.fake()
        ai_client.complete(self.web, "p", "SYSTEM TEXT", "USER TEXT")
        req = self.seen[0]
        self.assertEqual(req["system"], "SYSTEM TEXT")
        self.assertEqual(req["messages"], [{"role": "user", "content": "USER TEXT"}])
        blob = json.dumps(req)
        for private in ("sk-secret-root", "Zed", "123-45-6789"):
            self.assertNotIn(private, blob)
        self.assertEqual(set(req), {"model", "max_tokens", "system", "messages", "output_config", "betas", "fallbacks"})

    def test_refusal_is_an_error(self):
        self.fake("", stop="refusal")
        with self.assertRaises(RuntimeError) as e:
            ai_client.complete(self.web, "p", "s", "u")
        self.assertIn("declined", str(e.exception))

    def test_empty_text_is_an_error(self):
        self.fake("   ")
        with self.assertRaises(RuntimeError):
            ai_client.complete(self.web, "p", "s", "u")

    def test_em_dashes_become_commas(self):
        self.fake("Great firm — and team—culture.")
        self.assertEqual(ai_client.complete(self.web, "p", "s", "u"), "Great firm, and team, culture.")

    def test_no_ai_env_gives_fixed_text_without_a_key(self):
        with mock.patch.dict("os.environ", {"HANDSOFF_NO_AI": "1"}):
            self.assertEqual(ai_client.complete(self.web, "p", "s", "u"), ai_client.FAKE_TEXT)
            self.assertTrue(ai_client.available(self.web, "p"))

    def test_real_sdk_accepts_the_request_shape(self):
        """The pinned SDK takes betas / fallbacks / output_config on client.beta.messages.create (no network: a stub transport)."""
        import anthropic
        import httpx2 as httpx
        body = {}

        def handler(request):
            body.update(json.loads(request.content))
            return httpx.Response(200, json={"id": "m", "type": "message", "role": "assistant", "model": "claude-sonnet-5-5",
                                             "content": [{"type": "text", "text": "ok"}], "stop_reason": "end_turn",
                                             "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1}})
        real = anthropic.Anthropic

        def make(**kw):
            return real(http_client=httpx.Client(transport=httpx.MockTransport(handler)), **kw)
        (self.web.DATA_ROOT / "secrets.env").write_text("ANTHROPIC_API_KEY=k\n", encoding="utf-8")
        with mock.patch.object(anthropic, "Anthropic", make):
            self.assertEqual(ai_client.complete(self.web, "p", "s", "u"), "ok")
        self.assertEqual(body["model"], "claude-sonnet-5-5")
        self.assertEqual(body["fallbacks"], "default")
        self.assertEqual(body["output_config"], {"effort": "medium"})
        self.assertNotIn("temperature", body)


if __name__ == "__main__":
    unittest.main()
