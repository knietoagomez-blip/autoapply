"""M5: opt-in fill counts. Off by default; counts only; nothing sent without a cloud address. Fictional data."""
import json
import os
import stat
import tempfile
import threading
import unittest
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

import fill_stats
import prefs

SECRET_URL = "https://boards.greenhouse.io/acmecapital/jobs/123456?gh_src=planted-zz"
SECRET_VALUE = "Quillfeather-planted-value"
JOB = {"url": SECRET_URL, "firm": "Acme Capital", "desk": "Planted Desk ZZ", "title": "Planted Title ZZ", "status": "reviewed"}


class Server:
    def __init__(self, ok=True):
        self.bodies, self.headers, self.ok = [], [], ok
        outer = self

        class H(BaseHTTPRequestHandler):
            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                outer.bodies.append((self.path, json.loads(self.rfile.read(n))))
                outer.headers.append(dict(self.headers))
                self.send_response(200 if outer.ok else 500)
                self.end_headers()
                self.wfile.write(b'{"ok": true}' if outer.ok else b"{}")

            def log_message(self, *a):
                pass
        self.srv = HTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.srv.server_port}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.folder = self.root / "profiles" / "pat"
        self.folder.mkdir(parents=True)
        (self.folder / "filled_fields.json").write_text(json.dumps({"url": SECRET_URL, "job": SECRET_URL, "fields": [
            {"label": "Email", "value": SECRET_VALUE, "kind": "text", "source": "profile:email", "confidence": "high"},
            {"label": "Why Planted Label ZZ", "value": SECRET_VALUE, "kind": "textarea", "source": "essay:x", "confidence": "low"},
            {"label": "Pick", "value": "A", "kind": "select", "source": "default", "confidence": "low"}]}), encoding="utf-8")
        (self.folder / "debug_fields.json").write_text(json.dumps({"blank_required": [{"question": "Planted Q"}]}), encoding="utf-8")
        self.cfg = self.root / "cloud_public.json"
        self.cfg.write_text(json.dumps({"url": "", "anon_key": ""}), encoding="utf-8")
        env = {"HANDSOFF_DATA_DIR": str(self.root), "HANDSOFF_CLOUD_PUBLIC": str(self.cfg), "HANDSOFF_VERSION": "9.9.9"}
        p = mock.patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)

    def files(self):
        return sorted(p.name for p in self.root.iterdir())

    def turn_on(self):
        prefs.save(self.folder, {"fill_stats": True})

    def cloud(self, url, key="anon-test-key"):
        self.cfg.write_text(json.dumps({"url": url, "anon_key": key}), encoding="utf-8")


class OffTests(Base):
    def test_off_by_default_writes_nothing_and_makes_no_request(self):
        self.cloud("https://cloud.example.com")
        with mock.patch.object(urllib.request, "urlopen", side_effect=AssertionError("network used")) as m:
            fill_stats.on_job_end(self.folder, dict(JOB))
        m.assert_not_called()
        self.assertEqual(self.files(), ["cloud_public.json", "profiles"])

    def test_on_but_no_cloud_address_writes_nothing_and_makes_no_request(self):
        self.turn_on()
        for cfg in ({"url": "", "anon_key": ""}, {"url": "https://cloud.example.com", "anon_key": ""},
                    {"url": "", "anon_key": "k"}, {"url": "http://cloud.example.com", "anon_key": "k"}):
            self.cfg.write_text(json.dumps(cfg), encoding="utf-8")
            with mock.patch.object(urllib.request, "urlopen", side_effect=AssertionError("network used")) as m:
                fill_stats.on_job_end(self.folder, dict(JOB))
                self.assertEqual(fill_stats.flush(self.root), 0)
            m.assert_not_called()
            self.assertEqual(self.files(), ["cloud_public.json", "profiles"])
        self.cfg.unlink()
        fill_stats.on_job_end(self.folder, dict(JOB))
        self.assertEqual(self.files(), ["profiles"])

    def test_turning_it_off_again_stops_everything(self):
        self.turn_on()
        prefs.save(self.folder, {"fill_stats": False})
        self.cloud("https://cloud.example.com")
        with mock.patch.object(urllib.request, "urlopen", side_effect=AssertionError("network used")):
            fill_stats.on_job_end(self.folder, dict(JOB))
        self.assertNotIn("fill_stats_outbox.json", self.files())


class OnTests(Base):
    def setUp(self):
        super().setUp()
        self.s = Server()
        self.addCleanup(self.s.close)
        self.turn_on()
        self.cloud(self.s.url)

    def test_one_request_with_counts_only(self):
        fill_stats.on_job_end(self.folder, dict(JOB))
        self.assertEqual(len(self.s.bodies), 1)
        path, body = self.s.bodies[0]
        self.assertEqual(path, "/rest/v1/rpc/report_fill_stats")
        self.assertEqual(set(body), {"p_install", "p_client", "p_version", "p_rows"})
        self.assertEqual((body["p_client"], body["p_version"]), ("mac", "9.9.9"))
        self.assertEqual(body["p_rows"], [{"ats": "greenhouse", "step": "review", "filled": 3, "kept": 0, "blank": 1, "attention": 2}])
        self.assertEqual(set(body["p_rows"][0]), set(fill_stats.ROW_KEYS))
        raw = json.dumps(self.s.bodies)
        for planted in (SECRET_VALUE, "planted-zz", "Planted", "acmecapital", "Acme", "123456", "boards.greenhouse.io", "Why "):
            self.assertNotIn(planted, raw)
        h = {k.lower(): v for k, v in self.s.headers[0].items()}
        self.assertEqual((h["apikey"], h["authorization"]), ("anon-test-key", "Bearer anon-test-key"))

    def test_sent_rows_leave_the_outbox_and_files_are_private(self):
        fill_stats.on_job_end(self.folder, dict(JOB))
        self.assertEqual(json.loads((self.root / "fill_stats_outbox.json").read_text()), [])
        for n in ("install_id", "fill_stats_outbox.json"):
            self.assertEqual(stat.S_IMODE(os.stat(self.root / n).st_mode), 0o600, n)
        self.assertEqual([n for n in self.files() if n.startswith(".")], [])
        self.assertEqual(self.s.bodies[0][1]["p_install"], (self.root / "install_id").read_text().strip())

    def test_install_id_is_random_and_stable(self):
        a = fill_stats.install_id(self.root)
        self.assertEqual(a, fill_stats.install_id(self.root))
        self.assertEqual(len(a), 36)

    def test_failed_send_keeps_rows_and_retries_next_time(self):
        self.s.ok = False
        fill_stats.on_job_end(self.folder, dict(JOB))
        self.assertEqual(len(json.loads((self.root / "fill_stats_outbox.json").read_text())), 1)
        self.s.ok = True
        fill_stats.on_job_end(self.folder, {**JOB, "status": "error"})
        self.assertEqual(json.loads((self.root / "fill_stats_outbox.json").read_text()), [])
        self.assertEqual([len(b[1]["p_rows"]) for b in self.s.bodies], [1, 2])

    def test_unreachable_server_never_raises(self):
        self.s.close()
        fill_stats.on_job_end(self.folder, dict(JOB))
        self.assertEqual(len(json.loads((self.root / "fill_stats_outbox.json").read_text())), 1)
        self.s = Server()
        self.addCleanup(self.s.close)

    def test_batches_of_twenty_and_outbox_cap(self):
        self.s.ok = False
        for _ in range(45):
            fill_stats.on_job_end(self.folder, dict(JOB))
        self.s.ok = True
        self.s.bodies.clear()
        self.assertEqual(fill_stats.flush(self.root), 45)
        self.assertEqual([len(b[1]["p_rows"]) for b in self.s.bodies], [20, 20, 5])
        rows = [fill_stats.row_for(self.folder, JOB)] * 510
        (self.root / "fill_stats_outbox.json").write_text(json.dumps(rows))
        self.s.ok = False
        fill_stats.on_job_end(self.folder, dict(JOB))
        self.assertEqual(len(json.loads((self.root / "fill_stats_outbox.json").read_text())), 500)


class RowTests(Base):
    def test_steps_and_unknown_system(self):
        f = fill_stats.row_for
        for status, step in (("reviewed", "review"), ("queued", "review"), ("manual", "paused"), ("error", "error"),
                             ("retry_later", "error"), ("submitted", "review"), ("submitted?", "review"), ("check", "review")):
            self.assertEqual(f(self.folder, {**JOB, "status": status})["step"], step, status)
        self.assertIsNone(f(self.folder, {**JOB, "status": "new"}))
        self.assertIsNone(f(self.folder, {**JOB, "status": "skipped"}))
        r = f(self.folder, {"url": "https://careers.example.org/x", "firm": "Nobody", "status": "reviewed"})
        self.assertEqual(r["ats"], "unknown")

    def test_no_sheet_means_zero_counts(self):
        (self.folder / "filled_fields.json").unlink()
        (self.folder / "debug_fields.json").unlink()
        r = fill_stats.row_for(self.folder, dict(JOB))
        self.assertEqual((r["filled"], r["blank"], r["attention"]), (0, 0, 0))


if __name__ == "__main__":
    unittest.main()
