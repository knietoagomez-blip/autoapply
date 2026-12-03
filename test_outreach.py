"""T3: the outreach skeleton holds data only and can't search, draft or send."""
import tempfile
import unittest
from pathlib import Path

import outreach


class Skeleton(unittest.TestCase):
    def test_nothing_can_reach_anyone(self):
        for call in (lambda: outreach.find_people("Acme"), lambda: outreach.write_draft({}, {}),
                     lambda: outreach.send({}, approved=True)):
            with self.assertRaises(outreach.NotBuilt):
                call()

    def test_prospects_from_firm_contacts_and_private_file(self):
        notes = {"acme": {"name": "Acme", "contacts": [{"name": "Pat", "role": "Analyst", "how": "Info session",
                                                        "follow_up": "2027-01-05"}, {"name": ""}]}}
        people = outreach.from_firm_contacts(notes)
        self.assertEqual([(p["firm"], p["name"], p["status"], p["follow_up"]) for p in people],
                         [("Acme", "Pat", "idea", "2027-01-05")])
        with tempfile.TemporaryDirectory() as d:
            outreach.save(d, people)
            self.assertEqual(outreach.load(d), people)
            self.assertEqual((Path(d) / outreach.NAME).stat().st_mode & 0o777, 0o600)

    def test_the_apply_pipeline_never_imports_it(self):
        here = Path(__file__).parent
        for f in ("apply.py", "find_jobs.py", "generic.py", "web.py", "webext.py"):
            self.assertNotIn("outreach", (here / f).read_text(encoding="utf-8"), f)


if __name__ == "__main__":
    unittest.main()
