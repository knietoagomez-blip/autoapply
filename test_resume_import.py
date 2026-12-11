"""M6: resume import. A fictional resume PDF is built in the test; it is read in memory and never saved."""
import base64
import os
import tempfile
import unittest
from pathlib import Path

import yaml

import profile_edit
import resume_import as ri
from test_approval import Base

RESUME_LINES = [
    "Jordan Q. Sample",
    "jordan.sample@example.test | (212) 555-0142 | linkedin.com/in/jordan-sample",
    "EDUCATION",
    "Fictional State University, Springfield, ST",
    "Bachelor of Science in Finance, Expected May 2028",
    "GPA: 3.85/4.00",
    "EXPERIENCE",
    "Investment Banking Summer Analyst",
    "Example Capital Partners, Springfield, ST",
    "Jun 2025 - Aug 2025",
    "- Built three valuation models for a mid-cap client",
    "  and presented the output to the deal team",
    "Research Assistant",
    "Fictional State University, Springfield, ST",
    "Sep 2024 - Present",
    "- Cleaned survey data for a faculty study",
    "SKILLS",
    "Excel, Python",
]


def make_pdf(lines):
    """A tiny valid one-page PDF with the lines as text (no library needed)."""
    def esc(s):
        return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = "BT /F1 11 Tf 14 TL 40 760 Td " + " ".join(f"({esc(l)}) Tj T*" for l in lines) + " ET"
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
            f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream", "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offs = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offs.append(len(out))
        out += f"{i} 0 obj\n{o}\nendobj\n".encode("latin-1")
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += "".join(f"{o:010d} 00000 n \n" for o in offs).encode()
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return out


PDF = make_pdf(RESUME_LINES)
TEXT = "\n".join(RESUME_LINES)


class ParseTests(unittest.TestCase):
    def test_pdf_text_round_trip(self):
        text = ri.text_of(PDF)
        self.assertIn("Fictional State University", text)

    def test_refuses_big_and_non_pdf(self):
        with self.assertRaises(ValueError):
            ri.text_of(b"%PDF" + b"0" * (ri.MAX_BYTES + 1))
        with self.assertRaises(ValueError):
            ri.text_of(b"hello")

    def test_basics(self):
        r = ri.parse(TEXT)
        f = r["fields"]
        self.assertEqual((f["first_name"], f["last_name"]), ("Jordan", "Sample"))
        self.assertEqual(f["email"], "jordan.sample@example.test")
        self.assertEqual(f["phone"], "(212) 555-0142")
        self.assertEqual(f["linkedin"], "https://www.linkedin.com/in/jordan-sample")
        self.assertEqual(f["school"], "Fictional State University")
        self.assertEqual(f["major"], "Finance")
        self.assertEqual((f["grad_month"], f["grad_year"]), ("May", "2028"))
        self.assertEqual(f["gpa"], "3.85")
        self.assertEqual(r["confidence"]["email"], "high")

    def test_experience(self):
        e = ri.parse(TEXT)["experience"]
        self.assertEqual(len(e), 2)
        self.assertEqual((e[0]["title"], e[0]["company"], e[0]["location"]),
                         ("Investment Banking Summer Analyst", "Example Capital Partners", "Springfield, ST"))
        self.assertEqual((e[0]["start"], e[0]["end"]), ("06/2025", "08/2025"))
        self.assertIn("presented the output", e[0]["description"])
        self.assertEqual((e[1]["start"], e[1]["end"]), ("09/2024", ""))

    def test_missing_things_stay_blank(self):
        r = ri.parse("Just some words with nothing useful in them at all, really.")
        self.assertTrue(all(v == "" for v in r["fields"].values()))
        self.assertEqual(r["experience"], [])


class RouteTests(Base):
    def setup_web(self, profile=""):
        box = self.box([], setting=profile)
        w = self.web(box)
        w.m.DATA_ROOT = box.root
        w.m.PROFILES = box.root / "profiles"
        return box, w

    def test_preview_from_upload_never_touches_disk(self):
        box, w = self.setup_web()
        tmp = tempfile.mkdtemp()
        old = tempfile.tempdir
        tempfile.tempdir = tmp
        self.addCleanup(lambda: setattr(tempfile, "tempdir", old))
        before = {p for p in box.root.rglob("*")}
        code, out = w.call("/api/profile/import-resume", {"data": base64.b64encode(PDF).decode()})
        self.assertEqual(code, 200, out)
        self.assertEqual(out["fields"]["email"], "jordan.sample@example.test")
        self.assertEqual(os.listdir(tmp), [])  # temp dir empty
        self.assertEqual({p for p in box.root.rglob("*")} - before, set())  # nothing new anywhere in the sandbox
        self.assertFalse(any(p.suffix == ".pdf" for p in box.root.rglob("*")))

    def test_preview_from_profile_resume(self):
        box, w = self.setup_web('resume_path: "resume.pdf"\n')
        (box.root / "profiles" / "tester" / "resume.pdf").write_bytes(PDF)
        code, out = w.call("/api/profile/import-resume", {})
        self.assertEqual(code, 200, out)
        self.assertEqual(out["source"], "profile")
        self.assertTrue(out["experience_empty"])

    def test_preview_bad_file(self):
        _, w = self.setup_web()
        code, out = w.call("/api/profile/import-resume", {"data": base64.b64encode(b"nope").decode()})
        self.assertEqual(code, 400)
        code, out = w.call("/api/profile/import-resume", {})
        self.assertEqual(code, 400)

    def test_apply_saves_only_ticked_and_never_overwrites(self):
        box, w = self.setup_web('last_name: "Keep"\ngpa: "3.10"\n')
        code, out = w.call("/api/profile/import-resume/apply", {"fields": {
            "first_name": "Jordan", "last_name": "Sample", "email": "jordan.sample@example.test",
            "grad_month": "May", "grad_year": "2028", "gpa": "3.85"}})
        self.assertEqual(code, 200, out)
        self.assertEqual(sorted(out["saved"]), ["email", "grad_month", "grad_year"])
        self.assertEqual(sorted(out["skipped"]), ["first_name", "gpa", "last_name"])  # the sandbox profile already has first_name
        prof = yaml.safe_load((box.root / "profiles" / "tester" / "profile.yaml").read_text())
        self.assertEqual(prof["last_name"], "Keep")
        self.assertEqual(prof["gpa"], "3.10")
        self.assertEqual(prof["email"], "jordan.sample@example.test")
        self.assertEqual(prof["grad_month"], "May")
        self.assertEqual(str(prof["grad_year"]), "2028")
        self.assertFalse(prof.get("school"))  # unticked stays blank

    def test_apply_experience_only_when_empty(self):
        box, w = self.setup_web()
        jobs = ri.parse(TEXT)["experience"]
        code, out = w.call("/api/profile/import-resume/apply", {"fields": {}, "experience": jobs[:1]})
        self.assertEqual(code, 200, out)
        self.assertEqual(out["experience"], 1)
        prof = yaml.safe_load((box.root / "profiles" / "tester" / "profile.yaml").read_text())
        self.assertEqual(prof["experience"][0]["company"], "Example Capital Partners")
        self.assertEqual(prof["experience"][0]["from"], "06/2025")
        code, out = w.call("/api/profile/import-resume/apply", {"fields": {}, "experience": jobs})
        self.assertEqual(out["experience"], 0)
        self.assertIn("experience", out["skipped"])
        prof = yaml.safe_load((box.root / "profiles" / "tester" / "profile.yaml").read_text())
        self.assertEqual(len(prof["experience"]), 1)

    def test_apply_unknown_field_refused(self):
        _, w = self.setup_web()
        code, _ = w.call("/api/profile/import-resume/apply", {"fields": {"password": "x"}})
        self.assertEqual(code, 400)

    def test_apply_refused_during_a_run(self):
        box, w = self.setup_web()

        class Busy:
            done = False
        w.m.RUNS["tester"] = Busy()
        self.addCleanup(w.m.RUNS.pop, "tester", None)
        code, out = w.call("/api/profile/import-resume/apply", {"fields": {"first_name": "Jordan"}})
        self.assertEqual(code, 409, out)


class SetExperienceTests(unittest.TestCase):
    RAW = "# top\nfirst_name: A\nexperience:\n  # note\n  - title: \"\"\n    company: \"\"\nafter: 1  # keep\n"

    def test_replaces_only_the_block(self):
        new = profile_edit.set_experience(self.RAW, [{"title": "Analyst", "company": "X", "start": "06/2025", "end": "08/2025"}])
        d = yaml.safe_load(new)
        self.assertEqual(d["experience"][0]["to"], "08/2025")
        self.assertFalse(d["experience"][0]["current"])
        self.assertTrue(new.startswith("# top\nfirst_name: A\n"))
        self.assertTrue(new.endswith("after: 1  # keep\n"))

    def test_refuses_when_filled(self):
        with self.assertRaises(ValueError):
            profile_edit.set_experience("experience:\n  - title: A\n    company: B\n", [{"title": "X"}])


if __name__ == "__main__":
    unittest.main()
