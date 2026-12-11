"""M0: prefs.py keeps roles as before and adds validated settings that later features read."""
import json
import tempfile
import unittest
from pathlib import Path

import prefs


class Prefs(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())

    def test_defaults(self):
        self.assertEqual(prefs.load(self.d), {"roles": [], "asked": False, "class_year": "", "needs_sponsorship": None,
                                              "fill_stats": False, "inbox_auto": True, "opens_all": False, "terms_ack": ""})

    def test_old_roles_only_body_behaves_as_before(self):
        out = prefs.save(self.d, {"roles": ["PE", "IB"]})
        self.assertEqual((out["roles"], out["asked"]), (["IB", "PE"], True))
        self.assertEqual(prefs.save(self.d, ["PE"])["roles"], ["PE"])  # old call style
        with self.assertRaises(ValueError):
            prefs.save(self.d, {"roles": ["Banker"]})
        self.assertEqual((self.d / "prefs.json").stat().st_mode & 0o777, 0o600)

    def test_merge_keeps_keys_not_in_the_request(self):
        prefs.save(self.d, {"roles": ["IB"]})
        prefs.save(self.d, {"class_year": "junior", "needs_sponsorship": True})
        out = prefs.save(self.d, {"fill_stats": True})
        self.assertEqual((out["roles"], out["asked"], out["class_year"], out["needs_sponsorship"], out["fill_stats"]),
                         (["IB"], True, "junior", True, True))
        self.assertEqual(prefs.save(self.d, {"roles": []})["class_year"], "junior")
        self.assertEqual(prefs.save(self.d, {"needs_sponsorship": None})["needs_sponsorship"], None)
        self.assertEqual(prefs.save(self.d, {"needs_sponsorship": False})["needs_sponsorship"], False)

    def test_validation(self):
        for bad in ({"class_year": "super senior"}, {"needs_sponsorship": "yes"}, {"fill_stats": "true"}, {"inbox_auto": 1},
                    {"opens_all": None}, {"terms_ack": "12/11/2026"}, {"terms_ack": "2026-13-40"}, {"nonsense": 1}):
            with self.assertRaises(ValueError, msg=bad):
                prefs.save(self.d, bad)
        self.assertFalse((self.d / "prefs.json").exists())  # a refused save writes nothing
        self.assertEqual(prefs.save(self.d, {"terms_ack": "2026-12-11"})["terms_ack"], "2026-12-11")
        self.assertEqual(prefs.save(self.d, {"terms_ack": ""})["terms_ack"], "")
        self.assertEqual(prefs.save(self.d, {"class_year": ""})["class_year"], "")

    def test_load_ignores_bad_values_in_the_file(self):
        (self.d / "prefs.json").write_text(json.dumps({"roles": ["IB", "Banker"], "class_year": "x", "fill_stats": "yes",
                                                       "needs_sponsorship": "maybe", "terms_ack": "soon"}), encoding="utf-8")
        out = prefs.load(self.d)
        self.assertEqual((out["roles"], out["class_year"], out["fill_stats"], out["needs_sponsorship"], out["terms_ack"]),
                         (["IB"], "", False, None, ""))
        (self.d / "prefs.json").write_text("[1,2]", encoding="utf-8")
        self.assertEqual(prefs.load(self.d)["roles"], [])

    def test_post_cannot_set_asked(self):
        self.assertEqual(prefs.save(self.d, {"asked": True, "fill_stats": True})["asked"], False)


if __name__ == "__main__":
    unittest.main()
