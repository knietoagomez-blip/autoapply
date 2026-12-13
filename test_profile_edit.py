"""R2: profile_edit rewrites one list block of profile.yaml as text; comments and other lines survive."""
import unittest

import yaml

import profile_edit as pe

RAW = """# my profile
first_name: Test
answers:   # dropdowns
  # sponsorship
  - match: "(?i)sponsor"
    answer: No
  - match: relocate
    answer: Yes   # trailing note
  # veteran note
  - match: "(?i)veteran"
    answer: "I am not a protected veteran"
text_answers: []
essays:
  - keywords: [why, firm]
    answer: "Because."
    max_note: 3
gpa: 3.80   # keep as typed
"""


class RewriteTests(unittest.TestCase):
    def test_view_shows_values_as_rules_see_them(self):
        v = pe.view(RAW)
        self.assertEqual(v["answers"][0], {"match": "(?i)sponsor", "answer": "False"})
        self.assertEqual(v["essays"][0]["keywords"], ["why", "firm"])
        self.assertEqual(v["never_answer"], [])
        self.assertEqual(v["base"], pe.digest(RAW))

    def test_unchanged_rows_are_byte_for_byte(self):
        self.assertEqual(pe.rewrite(RAW, "answers", [{"orig": 0}, {"orig": 1}, {"orig": 2}]), RAW)

    def test_reorder_moves_comments_with_their_rule(self):
        new = pe.rewrite(RAW, "answers", [{"orig": 2}, {"orig": 0}, {"orig": 1}])
        self.assertIn('answers:   # dropdowns\n  # veteran note\n  - match: "(?i)veteran"', new)
        self.assertIn("  # sponsorship\n  - match: \"(?i)sponsor\"\n    answer: No\n  - match: relocate\n"
                      "    answer: Yes   # trailing note\n", new)
        self.assertEqual([r["match"] for r in yaml.safe_load(new)["answers"]], ["(?i)veteran", "(?i)sponsor", "relocate"])
        self.assertTrue(new.startswith("# my profile\nfirst_name: Test\n"))
        self.assertTrue(new.endswith("gpa: 3.80   # keep as typed\n"))

    def test_edit_add_and_delete(self):
        new = pe.rewrite(RAW, "answers", [{"orig": 1, "match": "relocat", "answer": "Yes"},
                                          {"orig": None, "match": "(?i)18 years", "answer": "Yes"}])
        data = yaml.safe_load(new)
        self.assertEqual(data["answers"], [{"match": "relocat", "answer": "Yes"}, {"match": "(?i)18 years", "answer": "Yes"}])
        self.assertNotIn("sponsor", new)
        self.assertNotIn("veteran", new)
        self.assertIn("# my profile", new)
        self.assertIn("essays:\n  - keywords: [why, firm]", new)  # other blocks untouched

    def test_delete_all_leaves_an_empty_list(self):
        new = pe.rewrite(RAW, "answers", [])
        self.assertIn("answers: []  # dropdowns\n", new)
        self.assertEqual(yaml.safe_load(new)["answers"], [])

    def test_new_block_and_never_answer(self):
        new = pe.rewrite(RAW, "never_answer", [{"orig": None, "match": "(?i)salary"}])
        self.assertTrue(new.startswith(RAW))
        self.assertEqual(yaml.safe_load(new)["never_answer"], ["(?i)salary"])
        new = pe.rewrite(new, "text_answers", [{"orig": None, "match": "hear", "answer": "LinkedIn"}])
        self.assertEqual(yaml.safe_load(new)["text_answers"], [{"match": "hear", "answer": "LinkedIn"}])

    def test_essay_edit_keeps_unknown_keys(self):
        new = pe.rewrite(RAW, "essays", [{"orig": 0, "keywords": "why, firm, bank", "answer": "Because.", "short": "B"}])
        self.assertEqual(yaml.safe_load(new)["essays"],
                         [{"keywords": ["why", "firm", "bank"], "answer": "Because.", "short": "B", "max_note": 3}])
        new = pe.rewrite(RAW, "essays", [{"orig": None, "match": "(?i)why us", "answer": "Text: with colons # and hash"}])
        self.assertEqual(yaml.safe_load(new)["essays"], [{"match": "(?i)why us", "answer": "Text: with colons # and hash"}])

    def test_broken_pattern_names_the_row_and_line(self):
        with self.assertRaises(ValueError) as e:
            pe.rewrite(RAW, "answers", [{"orig": 0}, {"orig": None, "match": "(bad", "answer": "x"}])
        self.assertIn("answers row 2 (line 7)", str(e.exception))
        self.assertIn("broken pattern", str(e.exception))

    def test_bad_input_is_refused(self):
        for items, word in (([{"orig": None, "match": "", "answer": "x"}], "empty"),
                            ([{"orig": None, "match": "x", "answer": " "}], "empty"),
                            ([{"orig": 0}, {"orig": 0}], "changed"),
                            ([{"orig": 9}], "changed"),
                            ([{"orig": None, "match": {"x": 1}, "answer": "y"}], "understood")):
            with self.subTest(items=items), self.assertRaises(ValueError) as e:
                pe.rewrite(RAW, "answers", items)
            self.assertIn(word, str(e.exception))
        with self.assertRaises(ValueError):
            pe.rewrite(RAW, "essays", [{"orig": None, "answer": "x"}])  # no keywords or pattern

    def test_one_line_block_is_refused(self):
        raw = 'answers: [{match: a, answer: b}]\n'
        with self.assertRaises(ValueError) as e:
            pe.rewrite(raw, "answers", [{"orig": 0}])
        self.assertIn("Edit file", str(e.exception))


MAP_RAW = """# my profile
first_name: Test
resumes_by_desk:   # one resume per desk
  # banking first
  "IB|investment banking": resume-ib.pdf
  "S&T|trading": resume-st.pdf   # trailing
gpa: 3.80
"""


class RewriteMappingTests(unittest.TestCase):
    def test_unchanged_is_byte_for_byte(self):
        m = {"IB|investment banking": "resume-ib.pdf", "S&T|trading": "resume-st.pdf"}
        self.assertEqual(pe.rewrite_mapping(MAP_RAW, "resumes_by_desk", m), MAP_RAW)

    def test_edit_one_keeps_comments_and_the_rest(self):
        m = {"IB|investment banking": "resume-ib2.pdf", "S&T|trading": "resume-st.pdf"}
        new = pe.rewrite_mapping(MAP_RAW, "resumes_by_desk", m)
        self.assertIn("  # banking first\n", new)
        self.assertIn("# one resume per desk", new)
        self.assertIn('  "S&T|trading": resume-st.pdf   # trailing\n', new)
        self.assertIn("gpa: 3.80\n", new)
        self.assertEqual(yaml.safe_load(new)["resumes_by_desk"], m)

    def test_reorder_add_and_remove(self):
        m = {"S&T|trading": "resume-st.pdf", "PE": "resume-pe.pdf"}
        new = pe.rewrite_mapping(MAP_RAW, "resumes_by_desk", m)
        self.assertEqual(list(yaml.safe_load(new)["resumes_by_desk"].items()), list(m.items()))
        self.assertNotIn("banking first", new)
        self.assertTrue(new.startswith("# my profile\nfirst_name: Test\n"))
        self.assertTrue(new.endswith("gpa: 3.80\n"))

    def test_remove_all_and_start_from_nothing(self):
        gone = pe.rewrite_mapping(MAP_RAW, "resumes_by_desk", {})
        self.assertEqual(yaml.safe_load(gone)["resumes_by_desk"] or {}, {})
        self.assertEqual(yaml.safe_load(gone)["gpa"], 3.8)
        plain = "first_name: Test\n"
        self.assertEqual(pe.rewrite_mapping(plain, "resumes_by_desk", {}), plain)
        new = pe.rewrite_mapping(plain, "resumes_by_desk", {"IB": "a.pdf"})
        self.assertEqual(yaml.safe_load(new), {"first_name": "Test", "resumes_by_desk": {"IB": "a.pdf"}})

    def test_bad_input_is_refused(self):
        for bad in ({"(IB": "a.pdf"}, {"IB": ""}, {"": "a.pdf"}, {"IB": 3}, ["IB"]):
            with self.assertRaises(ValueError):
                pe.rewrite_mapping(MAP_RAW, "resumes_by_desk", bad)

    def test_hand_written_one_line_form_is_not_touched(self):
        with self.assertRaises(ValueError):
            pe.rewrite_mapping("resumes_by_desk: {IB: a.pdf}\n", "resumes_by_desk", {"IB": "b.pdf"})


if __name__ == "__main__":
    unittest.main()
