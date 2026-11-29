"""Offline coverage for the GET-only ATS canary. Run: python3 -m unittest test_canary.py"""
import json
import re
import unittest
from pathlib import Path
from unittest.mock import Mock

import canary

FIXTURES = Path(__file__).parent / "tests" / "fixtures" / "canary"


class SignatureTests(unittest.TestCase):
    def test_configuration_has_two_public_targets_per_ats(self):
        targets = canary._load_targets()
        counts = {}
        for target in targets:
            counts[target["ats"]] = counts.get(target["ats"], 0) + 1
        self.assertEqual(counts, {"greenhouse": 2, "lever": 2, "phenom": 2, "oracle": 2, "icims": 2})

    def test_workflow_is_hosted_minimum_permissions_and_weekly(self):
        workflow = (Path(__file__).parent / ".github" / "workflows" / "ats-canary.yml").read_text()
        self.assertIn("runs-on: ubuntu-latest", workflow)
        self.assertIn("workflow_dispatch:", workflow)
        self.assertIn("cron: '30 17 * * 0'", workflow)
        self.assertRegex(workflow, r"permissions:\n  contents: read\n  issues: write")
        self.assertNotIn("self-hosted", workflow)
        self.assertEqual(set(re.findall(r"^  ([a-z_]+): (?:read|write)$", workflow, re.M)), {"contents", "issues"})

    def test_saved_html_captures_inputs_controls_and_selector_classes(self):
        html = (FIXTURES / "html" / "application_form.html").read_text()
        got = canary.signature(html)
        self.assertIn({"tag": "input", "type": "file", "required": True, "label": "Resume",
                       "classes": ["application--form", "application-field", "file-upload__input"]}, got["fields"])
        self.assertIn("application--form", got["shell_classes"])
        self.assertTrue(any(x["label"] == "Apply" and x["tag"] == "button" for x in got["controls"]))

    def test_saved_js_shell_tracks_apply_control_and_shell_class(self):
        html = (FIXTURES / "html" / "js_shell.html").read_text()
        got = canary.signature(html)
        self.assertIn("app-loading", got["shell_classes"])
        self.assertTrue(any(x["label"] == "Apply for this job" and "template-btn-submit" in x["classes"]
                            for x in got["controls"]))

    def test_compare_detects_added_required_field_and_renamed_class(self):
        baseline = canary.signature('<form><div class="application-field"><label for="email">Email</label><input id="email" type="email" required></div></form>')
        added = canary.signature('<form><div class="application-field"><label for="email">Email</label><input id="email" type="email" required></div><div class="application-field"><label for="phone">Phone</label><input id="phone" type="tel" required></div></form>')
        renamed = canary.signature('<form><div class="application-control"><label for="email">Email</label><input id="email" type="email" required></div></form>')
        self.assertTrue(canary.compare({"page": {"url": "https://example.test", "signature": added}},
                                       {"page": {"url": "https://example.test", "signature": baseline}}))
        self.assertTrue(canary.compare({"page": {"url": "https://example.test", "signature": renamed}},
                                       {"page": {"url": "https://example.test", "signature": baseline}}))


class FakeResponse:
    def __init__(self, status=200, text="", headers=None, data=None):
        self.status_code, self.text = status, text
        self.headers = headers or {"content-type": "text/html"}
        self._data = data
    def raise_for_status(self):
        if self.status_code >= 400:
            import requests
            error = requests.HTTPError(f"HTTP {self.status_code}")
            error.response = self
            raise error
    def json(self):
        return self._data


class FakeSession:
    def __init__(self, routes):
        self.routes = routes
        self.headers = {}
        self.calls = []
    def get(self, url, **kwargs):
        self.calls.append(("GET", url, kwargs))
        return self.routes[url]
    def post(self, url, **kwargs):
        self.calls.append(("POST", url, kwargs))
        return self.routes[url]
    def patch(self, url, **kwargs):
        self.calls.append(("PATCH", url, kwargs))
        return self.routes[url]


class CollectionTests(unittest.TestCase):
    def test_robots_disallow_prevents_page_request(self):
        host = "https://blocked.test"
        session = FakeSession({host + "/robots.txt": FakeResponse(text="User-agent: *\nDisallow: /\n")})
        result, errors = canary.collect([{"ats": "greenhouse", "id": "blocked", "url": host + "/apply"}], session=session)
        self.assertEqual(result, {})
        self.assertTrue(errors)
        self.assertEqual([x[1] for x in session.calls], [host + "/robots.txt"])

    def test_same_host_requests_are_spaced_by_three_seconds(self):
        host = "https://example.test"
        clock = [0.0]
        sleeps = []
        def sleep(seconds):
            sleeps.append(seconds)
            clock[0] += seconds
        session = FakeSession({host + "/robots.txt": FakeResponse(text="User-agent: *\nAllow: /\n"),
                               host + "/one": FakeResponse(), host + "/two": FakeResponse()})
        result, errors = canary.collect([{"ats": "greenhouse", "id": "one", "url": host + "/one"},
                                         {"ats": "greenhouse", "id": "two", "url": host + "/two"}],
                                        session=session, sleep=sleep, now=lambda: clock[0])
        self.assertEqual(len(result), 2)
        self.assertEqual(errors, [])
        self.assertEqual(sleeps, [3.0, 3.0])


class IssueTests(unittest.TestCase):
    def test_upsert_creates_label_then_one_issue(self):
        # The ordered fake distinguishes issue-list GET from issue creation POST at the shared URL.
        responses = [FakeResponse(404), FakeResponse(201), FakeResponse(data=[]),
                     FakeResponse(201, data={"html_url": "https://github.com/acme/handsoff/issues/1"})]
        class Ordered(FakeSession):
            def __init__(self): super().__init__({}); self.responses = iter(responses)
            def get(self, url, **kwargs): self.calls.append(("GET", url, kwargs)); return next(self.responses)
            def post(self, url, **kwargs): self.calls.append(("POST", url, kwargs)); return next(self.responses)
        fake = Ordered()
        url = canary.upsert_issue("drift", "token", "acme/handsoff", fake)
        self.assertEqual(url, "https://github.com/acme/handsoff/issues/1")
        self.assertEqual([method for method, *_ in fake.calls], ["GET", "POST", "GET", "POST"])
        self.assertEqual(fake.calls[-1][2]["json"]["labels"], ["ats-drift"])

    def test_existing_issue_is_patched(self):
        issue = {"title": "[ATS canary] Structural drift detected", "url": "https://api.github.com/issue/1"}
        responses = [FakeResponse(200), FakeResponse(data=[issue]), FakeResponse(data={"html_url": "https://github.com/acme/handsoff/issues/1"})]
        class Ordered(FakeSession):
            def __init__(self): super().__init__({}); self.responses = iter(responses)
            def get(self, url, **kwargs): self.calls.append(("GET", url, kwargs)); return next(self.responses)
            def patch(self, url, **kwargs): self.calls.append(("PATCH", url, kwargs)); return next(self.responses)
        fake = Ordered()
        result = canary.upsert_issue("updated", "token", "acme/handsoff", fake)
        self.assertTrue(result.endswith("/issues/1"))
        self.assertEqual(fake.calls[-1][0], "PATCH")


if __name__ == "__main__":
    unittest.main()
