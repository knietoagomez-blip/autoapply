import datetime as dt
import io
import json
import os
import base64
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from contextlib import redirect_stdout

import email_integration as email


class EmailParserTests(unittest.TestCase):
    def test_interview_suggestion_has_confidence_and_timezone(self):
        suggestion = email._suggest(
            "Interview invitation - Northstar Labs",
            "Your application for the Product Designer role is moving forward. Please join an interview on Dec 3, 2026 at 2:30 PM ET.",
            "recruiting@northstarlabs.com", "2026-11-25T09:00:00Z", "gmail")
        self.assertEqual(suggestion["type"], "interview")
        self.assertEqual(suggestion["company"], "Northstar Labs")
        self.assertIn("Product Designer", suggestion["role"])
        self.assertEqual(suggestion["timezone"], "ET")
        self.assertGreaterEqual(suggestion["confidence"], .9)

    def test_non_job_message_is_ignored(self):
        self.assertIsNone(email._suggest("Dinner plans", "Let's meet Friday", "friend@example.com", "now", "gmail"))

    def test_calendar_invitation_is_an_interview_with_event_time_and_timezone(self):
        invite = """BEGIN:VCALENDAR
METHOD:REQUEST
BEGIN:VEVENT
SUMMARY:Interview - Summer Analyst at Northstar Labs
DTSTART;TZID=America/New_York:20261203T143000
DESCRIPTION:First round interview for the Investment Banking Summer Analyst role.
END:VEVENT
END:VCALENDAR"""
        suggestion = email._suggest("Invitation: Summer Analyst", invite,
                                    "recruiter@northstarlabs.com", "2026-11-25T09:00:00Z", "gmail")
        self.assertEqual(suggestion["type"], "interview")
        self.assertEqual(suggestion["when"], "December 3, 2026 at 2:30 PM")
        self.assertEqual(suggestion["timezone"], "ET")
        self.assertIn("Investment Banking Summer Analyst", suggestion["role"])
        self.assertIn("Calendar invitation", suggestion["source"])

    def test_generic_newsletter_wording_does_not_become_an_interview(self):
        self.assertIsNone(email._suggest(
            "Our interview event is coming soon", "Join our free business livestream.",
            "newsletter@mail.salesforce.com", "2026-11-25T09:00:00Z", "gmail"))

    def test_gmail_body_preserves_ics_lines_for_invite_parsing(self):
        ics = "BEGIN:VCALENDAR\nMETHOD:REQUEST\nBEGIN:VEVENT\nSUMMARY:Interview\nEND:VEVENT\nEND:VCALENDAR"
        part = {"mimeType": "text/calendar; method=REQUEST", "body": {
            "data": base64.urlsafe_b64encode(ics.encode()).decode().rstrip("=")}}
        self.assertEqual(email._gmail_body(part), ics)

    def test_career_appointment_ics_invite_is_suggested_as_interview(self):
        invite = """BEGIN:VCALENDAR
METHOD:REQUEST
BEGIN:VEVENT
UID:appointment-123
SUMMARY:AIIB Success CDA Check-In (via Zoom)
DTSTART:20261109T170000Z
END:VEVENT
END:VCALENDAR"""
        suggestion = email._suggest("SEO Career Appointment Confirmation", invite,
                                    "reminders@ttmail.timetrade.com", "2026-11-01", "gmail")
        self.assertEqual(suggestion["type"], "interview")
        self.assertEqual(suggestion["company"], "AIIB")
        self.assertEqual(suggestion["when"], "November 9, 2026 at 5:00 PM")
        self.assertEqual(suggestion["timezone"], "UTC")

    def test_calendar_invite_uid_deduplicates_confirmation_and_reminder(self):
        invite = """BEGIN:VCALENDAR
METHOD:REQUEST
BEGIN:VEVENT
UID:appointment-123
SUMMARY:AIIB Career Check-In
DTSTART:20261109T170000Z
END:VEVENT
END:VCALENDAR"""
        confirmation = email._suggest("SEO Career Appointment Confirmation", invite,
                                      "reminders@ttmail.timetrade.com", "2026-11-01", "gmail")
        reminder = email._suggest("SEO Career Appointment Reminder", invite,
                                  "reminders@ttmail.timetrade.com", "2026-11-08", "gmail")
        self.assertEqual(confirmation["id"], reminder["id"])

    def test_gmail_fetches_ics_attachment_transiently(self):
        ics = "BEGIN:VCALENDAR\\nMETHOD:REQUEST\\nBEGIN:VEVENT\\nSUMMARY:Interview\\nEND:VEVENT\\nEND:VCALENDAR"
        payload = {"mimeType": "multipart/mixed", "parts": [{"filename": "invite.ics",
                   "mimeType": "application/octet-stream", "body": {"attachmentId": "att-1"}}]}
        response = type("Response", (), {"json": lambda self: {
            "data": base64.urlsafe_b64encode(ics.encode()).decode().rstrip("=")}, "raise_for_status": lambda self: None})()
        with patch.object(email.requests, "get", return_value=response) as get:
            result = email._gmail_calendar_attachments("access-token", "msg-1", payload)
        self.assertEqual(result, [ics])
        self.assertIn("/messages/msg-1/attachments/att-1", get.call_args.args[0])

    def test_suggestion_id_is_stable_for_scan_deduplication(self):
        args = ("Application deadline", "Please submit by Dec 2, 2026. Job application.",
                "careers@company.com", "2026-11-20", "outlook")
        self.assertEqual(email._suggest(*args)["id"], email._suggest(*args)["id"])

    def test_review_accept_records_event_and_marks_matching_job(self):
        class Web:
            def __init__(self, folder):
                self._folder = folder
                self.rows = [{"firm": "Northstar Labs", "title": "Product Designer", "url": "https://example.test/job", "my_notes": ""}]
            def folder(self, name): return self._folder
            def tracker_file(self, name): return self._folder / "tracker.csv"
            def load_rows(self, path): return self.rows
            def save_rows(self, rows, path, user_cols=False): self.rows = rows

        with tempfile.TemporaryDirectory() as d:
            web = Web(Path(d))
            row = {"id": "one", "company": "Northstar Labs", "role": "Product Designer", "type": "interview",
                   "when": "Dec 3, 2026 at 2:30 PM ET", "source": "Invite excerpt", "confidence": .95, "provider": "gmail"}
            (Path(d) / "email_suggestions.json").write_text(json.dumps([row]))
            email.review(web, "person", {"id": "one", "action": "accept"})
            self.assertEqual(web.rows[0]["interviewing"], "yes")
            self.assertIn("Email interview", web.rows[0]["my_notes"])
            self.assertTrue((Path(d) / "email_events.json").exists())


class OAuthSetupTests(unittest.TestCase):
    def test_token_age_fresh_day_six_expired_and_legacy_tokens(self):
        now = 2_000_000_000
        self.assertEqual(email._token_age({"connected_at": now}, "gmail", now),
                         {"connected": True, "age_days": 0, "expires_in_days": 7})
        self.assertEqual(email._token_age({"connected_at": now - 5 * 86400}, "gmail", now),
                         {"connected": True, "age_days": 5, "expires_in_days": 2})
        self.assertEqual(email._token_age({"connected_at": now - 6 * 86400}, "gmail", now),
                         {"connected": True, "age_days": 6, "expires_in_days": 1})
        self.assertEqual(email._token_age({"connected_at": now - 8 * 86400}, "gmail", now),
                         {"connected": True, "age_days": 8, "expires_in_days": 0})
        self.assertEqual(email._token_age({"access_token": "mock"}, "gmail", now),
                         {"connected": True, "age_days": None, "expires_in_days": None})
        self.assertEqual(email._token_age(None, "gmail", now),
                         {"connected": False, "age_days": None, "expires_in_days": None})

    def test_outlook_has_no_testing_mode_expiry(self):
        self.assertEqual(email._token_age({"connected_at": 1}, "outlook", 2_000_000_000),
                         {"connected": True, "age_days": None, "expires_in_days": None})

    def test_public_token_age_returns_exact_shape_and_reads_only_gmail(self):
        class Web:
            def folder(self, name): return Path(".")
        with patch.object(email, "_load_token", return_value={"connected_at": 2_000_000_000}) as load:
            result = email.token_age(Web(), "tester")
        self.assertEqual(set(result), {"connected", "age_days", "expires_in_days"})
        load.assert_called_once_with("tester", "gmail")

    def test_status_exposes_age_fields_per_provider_without_token_data(self):
        class Web:
            def folder(self, name): return Path(".")
        tokens = {"gmail": {"connected_at": 2_000_000_000, "access_token": "mock-secret"},
                  "outlook": {"access_token": "mock-outlook"}}
        with patch.object(email, "_load_token", side_effect=lambda _name, provider: tokens[provider]), \
                patch.object(email, "_client", return_value="client"):
            result = email.status(Web(), "tester", {})
        self.assertEqual(result["providers"]["gmail"]["expires_in_days"], 7)
        self.assertIsNone(result["providers"]["outlook"]["age_days"])
        self.assertIsNone(result["providers"]["outlook"]["expires_in_days"])
        self.assertNotIn("access_token", json.dumps(result))

    def test_refresh_failure_is_persisted_as_expired_and_keeps_connected_at(self):
        token = {"access_token": "mock-access", "refresh_token": "mock-refresh", "client_id": "mock-client",
                 "expires_at": 0, "connected_at": 1_900_000_000}
        saved = {}
        with patch.object(email, "_load_token", return_value=token), \
                patch.object(email, "_save_token", side_effect=lambda _name, _provider, value: saved.update(value)), \
                patch.object(email.requests, "post", side_effect=RuntimeError("offline")):
            with self.assertRaisesRegex(ValueError, "Reconnect"):
                email._access("tester", "gmail")
        self.assertEqual(saved["connected_at"], 1_900_000_000)
        self.assertEqual(email._token_age(saved, "gmail")["expires_in_days"], 0)

    def test_refresh_success_keeps_connected_at_and_clears_failure_marker(self):
        token = {"access_token": "mock-old", "refresh_token": "mock-refresh", "client_id": "mock-client",
                 "expires_at": 0, "connected_at": 1_900_000_000, "refresh_failed_at": 1}
        saved = {}
        response = type("Response", (), {"json": lambda self: {"access_token": "mock-new", "expires_in": 3600},
                                          "raise_for_status": lambda self: None})()
        with patch.object(email, "_load_token", return_value=token), \
                patch.object(email, "_save_token", side_effect=lambda _name, _provider, value: saved.update(value)), \
                patch.object(email.requests, "post", return_value=response):
            self.assertEqual(email._access("tester", "gmail"), "mock-new")
        self.assertEqual(saved["connected_at"], 1_900_000_000)
        self.assertNotIn("refresh_failed_at", saved)

    def test_connect_uses_shared_google_client_and_pkce_readonly_scope(self):
        class Web:
            def __init__(self, folder): self._folder = folder
            def folder(self, name): return self._folder

        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ, {}, clear=False), \
                patch.object(email, "_load_token", return_value=None):
            folder = Path(d)
            (folder / "email_oauth.json").write_text(json.dumps({"gmail": "sample.apps.googleusercontent.com"}))
            os.environ.pop("HANDSOFF_GOOGLE_CLIENT_ID", None)
            result = email.connect(Web(folder), "tester", {"provider": "gmail"})
            from urllib.parse import parse_qs, urlparse
            query = parse_qs(urlparse(result["url"]).query)
            self.assertEqual(query["scope"], ["https://www.googleapis.com/auth/gmail.readonly"])
            self.assertEqual(query["client_id"], [email._DEFAULT_GOOGLE_CLIENT_ID])
            self.assertEqual(query["code_challenge_method"], ["S256"])
            self.assertEqual(query["prompt"], ["select_account"])
            self.assertEqual(query["redirect_uri"], ["http://127.0.0.1:8765"])

    def test_google_client_id_can_be_overridden_for_development(self):
        with patch.dict(os.environ, {"HANDSOFF_GOOGLE_CLIENT_ID": "dev.apps.googleusercontent.com"}):
            self.assertEqual(email._client("gmail"), "dev.apps.googleusercontent.com")

    def test_google_desktop_pkce_exchange_does_not_require_a_client_secret(self):
        class Web:
            def __init__(self, folder): self._folder = folder
            def folder(self, name): return self._folder

        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ, {}, clear=False), \
                patch.object(email, "_load_token", return_value=None), \
                patch.object(email, "_save_token") as save_token:
            os.environ.pop("HANDSOFF_GOOGLE_CLIENT_ID", None)
            result = email.connect(Web(Path(d)), "tester", {"provider": "gmail"})
            from urllib.parse import parse_qs, urlparse
            state = parse_qs(urlparse(result["url"]).query)["state"][0]
            posted = {}
            response = type("Response", (), {"ok": True, "json": lambda self: {"access_token": "access", "expires_in": 3600}})()
            def post(_endpoint, data, timeout):
                posted.update(data)
                return response
            with patch.object(email.requests, "post", side_effect=post):
                message, status = email.callback({"state": [state], "code": ["one-time-code"]})
        self.assertEqual(status, 200)
        self.assertIn("connected", message)
        self.assertNotIn("client_secret", posted)
        self.assertIn("code_verifier", posted)
        self.assertIsInstance(save_token.call_args.args[2]["connected_at"], (float, int))

    def test_google_desktop_exchange_uses_secret_bundled_by_the_mac_app(self):
        state = "packaged-client-secret-test-state"
        email._PENDING[state] = {"name": "tester", "provider": "gmail", "client_id": email._DEFAULT_GOOGLE_CLIENT_ID,
                                 "verifier": "verifier", "redirect": "http://127.0.0.1:8765",
                                 "expires": dt.datetime.now().timestamp() + 600}
        response = type("Response", (), {"ok": True, "json": lambda self: {"access_token": "access", "expires_in": 3600}})()
        posted = {}
        def post(_endpoint, data, timeout):
            posted.update(data)
            return response
        with patch.dict(os.environ, {"HANDSOFF_GOOGLE_CLIENT_SECRET": "packaged-public-client-credential"}), \
                patch.object(email.requests, "post", side_effect=post), patch.object(email, "_save_token"):
            message, status = email.callback({"state": [state], "code": ["one-time-code"]})
        self.assertEqual(status, 200)
        self.assertIn("connected", message)
        self.assertEqual(posted["client_secret"], "packaged-public-client-credential")

    def test_google_secret_error_explains_desktop_client_setup(self):
        state = "client-secret-test-state"
        email._PENDING[state] = {"name": "tester", "provider": "gmail", "client_id": email._DEFAULT_GOOGLE_CLIENT_ID,
                                 "verifier": "verifier", "redirect": "http://127.0.0.1:8765",
                                 "expires": dt.datetime.now().timestamp() + 600}
        response = type("Response", (), {"ok": False, "status_code": 400, "json": lambda self: {
            "error": "invalid_request", "error_description": "client_secret is missing"}})()
        with patch.object(email.requests, "post", return_value=response):
            message, status = email.callback({"state": [state], "code": ["one-time-code"]})
        self.assertEqual(status, 400)
        self.assertIn("Desktop OAuth client", message)
        self.assertNotIn("one-time-code", message)

    def test_callback_reports_safe_provider_error_without_leaking_auth_code(self):
        state = "callback-test-state"
        email._PENDING[state] = {"name": "tester", "provider": "gmail", "client_id": "test.apps.googleusercontent.com",
                                 "verifier": "verifier", "redirect": "http://127.0.0.1:8765",
                                 "expires": dt.datetime.now().timestamp() + 600}
        response = type("Response", (), {"ok": False, "status_code": 400, "json": lambda self: {
            "error": "invalid_request", "error_description": "Missing required parameter: code_verifier"}})()
        logs = io.StringIO()
        with patch.object(email.requests, "post", return_value=response), redirect_stdout(logs):
            message, status = email.callback({"state": [state], "code": ["private-auth-code"]})
        self.assertEqual(status, 400)
        self.assertIn("invalid_request", message)
        self.assertIn("Missing required parameter: code_verifier", message)
        self.assertNotIn("private-auth-code", message)
        self.assertIn("missing required parameter: code_verifier", logs.getvalue().lower())
        self.assertNotIn("private-auth-code", logs.getvalue())

    def test_wrong_google_secret_is_rejected_as_client_id(self):
        class Web:
            def folder(self, name): return Path(".")
        with self.assertRaisesRegex(ValueError, "ending in .apps.googleusercontent.com"):
            email.configure(Web(), "tester", {"provider": "gmail", "client_id": "not-a-client-secret"})


if __name__ == "__main__":
    unittest.main()
