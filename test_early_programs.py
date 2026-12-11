"""M3: Suggested early programs. Listing (class year filter, "already in Programs"), adding (idempotent, keeps the person's own
fields) and that program_guard then refuses the added link."""
import tempfile
import unittest
from pathlib import Path

import early_programs as ep
import opens_soon
import prefs
import program_guard
import programs
from test_opens_soon import Fake


class Early(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.addCleanup(self._t.cleanup)
        self.dir = Path(self._t.name)
        self.web = Fake(self.dir)
        self.items = {e["id"]: e for e in opens_soon.load_entries() if e["kind"] in ep.KINDS}
        self.eid = next(iter(self.items))

    def listing(self):
        return ep.handle_list(self.web, "p", {})

    def test_list_has_only_early_kinds_and_none_added_yet(self):
        out = self.listing()
        self.assertEqual(len(out["items"]), len(self.items))
        self.assertTrue(all(i["kind"] in ep.KINDS and not i["in_programs"] for i in out["items"]))
        self.assertTrue(all(i["url"].startswith("https://") for i in out["items"]))

    def test_class_year_filter(self):
        prefs.save(self.dir, {"class_year": "sophomore"})
        got = {i["id"] for i in self.listing()["items"]}
        self.assertEqual(got, {k for k, e in self.items.items() if "sophomore" in e["class_years"]})

    def test_add_writes_a_programs_row(self):
        e = self.items[self.eid]
        out = ep.handle_add(self.web, "p", {"id": self.eid})
        self.assertTrue(out["created"])
        r = out["row"]
        self.assertEqual((r["kind"], r["status"], r["deadline"], r["my_status"]), ("program", "opening_soon", "Needs Verification", "not_started"))
        self.assertEqual((r["organization"], r["name"], r["url"], r["source_url"]), (e["firm"], e["program"], e["url"], e["source_url"]))
        self.assertIn(r["type"], ("insight", "diversity", "fellowship"))
        mine = next(i for i in self.listing()["items"] if i["id"] == self.eid)
        self.assertTrue(mine["in_programs"])

    def test_add_is_idempotent_and_keeps_my_fields(self):
        first = ep.handle_add(self.web, "p", {"id": self.eid})["row"]
        programs.annotate(programs.db_path(self.dir), "p", first["id"], my_status="in_progress", my_notes="asked a friend")
        again = ep.handle_add(self.web, "p", {"id": self.eid})
        self.assertFalse(again["created"])
        self.assertEqual((again["row"]["id"], again["row"]["my_status"], again["row"]["my_notes"]), (first["id"], "in_progress", "asked a friend"))
        self.assertEqual(len(programs.list_rows(programs.db_path(self.dir), "p")), 1)

    def test_early_id_maps_to_insight(self):
        eid = next((k for k, e in self.items.items() if e["kind"] == "early_id"), None)
        if eid is None:
            self.skipTest("no early_id entry in the data")
        self.assertEqual(ep.handle_add(self.web, "p", {"id": eid})["row"]["type"], "insight")

    def test_unknown_id_is_refused(self):
        with self.assertRaises(ValueError):
            ep.handle_add(self.web, "p", {"id": "no-such-program"})
        with self.assertRaises(ValueError):
            ep.handle_add(self.web, "p", {})

    def test_program_guard_blocks_the_added_url(self):
        e = self.items[self.eid]
        self.assertFalse(program_guard.is_program(e["url"], program_guard.links(programs.db_path(self.dir))))
        ep.handle_add(self.web, "p", {"id": self.eid})
        known = program_guard.links(programs.db_path(self.dir))
        self.assertTrue(program_guard.is_program(e["url"], known))
        self.assertTrue(program_guard.is_program(e["source_url"], known))

    def test_a_program_already_there_by_hand_shows_as_added(self):
        e = self.items[self.eid]
        programs.add_one(self.dir, "p", {"name": e["program"].upper(), "organization": e["firm"], "type": "insight",
                                         "url": "https://example.com/mine", "deadline": "rolling", "status": "open",
                                         "source_url": "https://example.com/src", "priority": "apply_now"})
        self.assertTrue(next(i for i in self.listing()["items"] if i["id"] == self.eid)["in_programs"])
        self.assertFalse(ep.handle_add(self.web, "p", {"id": self.eid})["created"])

    def test_add_one_runs_the_same_checks_as_an_import(self):
        with self.assertRaises(ValueError):
            programs.add_one(self.dir, "p", {"name": "X", "organization": "Y", "type": "insight", "url": "http://example.com",
                                             "deadline": "rolling", "status": "open", "source_url": "", "priority": "monitor"})
        self.assertEqual(programs.list_rows(programs.db_path(self.dir), "p"), [])

    def test_apply_pipeline_still_never_imports_programs(self):
        import ast
        for f in ("apply.py", "find_jobs.py", "generic.py"):
            tree = ast.parse(Path(f).read_text(encoding="utf-8"))
            names = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
            names |= {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
            self.assertFalse(names & {"programs", "early_programs", "opens_soon"}, f)


if __name__ == "__main__":
    unittest.main()
