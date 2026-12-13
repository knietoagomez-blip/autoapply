"""M5: essay_log (duplicate essay warning). Fictional firms and text."""
import json
import os
import stat
import tempfile
import unittest
from pathlib import Path

import essay_log

ESSAY = "I admire Acme Capital's focus on long term partnerships and would love to learn from its analysts."


def sheet(text=ESSAY, job="https://jobs.example.com/a/1", source="essay:why, us"):
    return {"url": job, "job": job, "fields": [
        {"label": "Why Acme Capital?", "value": text, "kind": "textarea", "source": source, "confidence": "medium"},
        {"label": "First name", "value": "Pat", "kind": "text", "source": "profile:first_name", "confidence": "high"}]}


def job(url, desk="IB", title="Summer Analyst", firm="Acme Capital", status="reviewed"):
    return {"url": url, "desk": desk, "title": title, "firm": firm, "status": status}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def end(self, j, text=ESSAY):
        (self.dir / "filled_fields.json").write_text(json.dumps(sheet(text, j["url"])), encoding="utf-8")
        essay_log.on_job_end(self.dir, j)


class LogTests(Base):
    def test_other_desk_same_firm_is_a_duplicate(self):
        self.end(job("https://jobs.example.com/a/1"))
        self.end(job("https://jobs.example.com/a/2", desk="S&T", title="Markets Analyst"), ESSAY.upper() + "  ")
        g = essay_log.duplicates(self.dir)
        self.assertEqual(len(g), 1)
        self.assertEqual({e["desk"] for e in g[0]["entries"]}, {"IB", "S&T"})
        self.assertEqual(len(essay_log.duplicates(self.dir, "ACME capital, Inc.")), 1)
        self.assertEqual(essay_log.duplicates(self.dir, "Other Partners"), [])

    def test_same_desk_and_title_is_not_a_duplicate(self):
        self.end(job("https://jobs.example.com/a/1"))
        self.end(job("https://jobs.example.com/a/2"))
        self.assertEqual(essay_log.duplicates(self.dir), [])

    def test_same_url_again_replaces_and_is_not_a_duplicate(self):
        self.end(job("https://jobs.example.com/a/1"))
        self.end(job("https://jobs.example.com/a/1", status="submitted"))
        self.assertEqual(len(essay_log.load(self.dir)), 1)
        self.assertEqual(essay_log.duplicates(self.dir), [])

    def test_other_firm_or_text_is_not_a_duplicate(self):
        self.end(job("https://jobs.example.com/a/1"))
        self.end(job("https://jobs.example.com/b/1", desk="S&T", firm="Birch Partners"))
        self.end(job("https://jobs.example.com/a/3", desk="S&T"), "A different answer entirely.")
        self.assertEqual(essay_log.duplicates(self.dir), [])

    def test_only_finished_statuses_and_essay_sources_are_logged(self):
        self.end(job("https://jobs.example.com/a/1", status="error"))
        self.assertFalse((self.dir / essay_log.NAME).exists())
        (self.dir / "filled_fields.json").write_text(json.dumps(sheet(source="profile:first_name")), encoding="utf-8")
        essay_log.on_job_end(self.dir, job("https://jobs.example.com/a/1"))
        self.assertFalse((self.dir / essay_log.NAME).exists())

    def test_file_has_no_text_is_private_and_atomic(self):
        self.end(job("https://jobs.example.com/a/1"))
        f = self.dir / essay_log.NAME
        self.assertNotIn("Acme Capital's focus", f.read_text(encoding="utf-8"))
        self.assertEqual(stat.S_IMODE(os.stat(f).st_mode), 0o600)
        self.assertEqual([p.name for p in self.dir.iterdir() if p.name.startswith(".essay_log")], [])
        e = essay_log.load(self.dir)[0]
        self.assertEqual(set(e), {"firm", "firm_label", "desk", "title", "url", "label", "hash", "at"})
        self.assertEqual(e["firm"], "acme capital")

    def test_cap_keeps_the_newest_2000(self):
        for i in range(2003):
            self.end(job(f"https://jobs.example.com/a/{i}"), f"answer number {i}")
        log = essay_log.load(self.dir)
        self.assertEqual(len(log), essay_log.MAX)
        self.assertEqual(log[-1]["url"], "https://jobs.example.com/a/2002")
        self.assertEqual(log[0]["url"], "https://jobs.example.com/a/3")

    def test_queue_tab_sheet_is_used_by_url(self):
        d = self.dir / "filled_fields"
        d.mkdir()
        u = "https://jobs.example.com/q/7"
        (d / "index.json").write_text(json.dumps([{"n": 3, "url": u}]), encoding="utf-8")
        (d / "3.json").write_text(json.dumps(sheet(job=u)), encoding="utf-8")
        (self.dir / "filled_fields.json").write_text(json.dumps(sheet("Not this one.", "https://jobs.example.com/z")), encoding="utf-8")
        essay_log.on_job_end(self.dir, job(u, status="queued"))
        self.assertEqual(essay_log.load(self.dir)[0]["hash"], essay_log.text_hash(ESSAY))

    def test_damaged_file_reads_as_empty(self):
        (self.dir / essay_log.NAME).write_text("{nope", encoding="utf-8")
        self.assertEqual(essay_log.load(self.dir), [])
        self.assertEqual(essay_log.duplicates(self.dir), [])


class CheckSheetTests(Base):
    def test_warns_for_the_current_pause(self):
        self.end(job("https://jobs.example.com/a/1"))
        now = job("https://jobs.example.com/a/2", desk="S&T", title="Markets Analyst")
        w = essay_log.check_sheet(self.dir, sheet(job=now["url"]), now)
        self.assertEqual(len(w), 1)
        self.assertEqual((w[0]["desk"], w[0]["firm_label"], w[0]["label"]), ("IB", "Acme Capital", "Why Acme Capital?"))

    def test_no_warning_same_job_other_firm_or_other_text(self):
        self.end(job("https://jobs.example.com/a/1"))
        same = job("https://jobs.example.com/a/1")
        self.assertEqual(essay_log.check_sheet(self.dir, sheet(), same), [])
        other = job("https://jobs.example.com/b/1", desk="S&T", firm="Birch Partners")
        self.assertEqual(essay_log.check_sheet(self.dir, sheet(), other), [])
        now = job("https://jobs.example.com/a/2", desk="S&T")
        self.assertEqual(essay_log.check_sheet(self.dir, sheet("Something new."), now), [])


if __name__ == "__main__":
    unittest.main()
