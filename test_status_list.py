"""T8: tracker statuses live in one list (csvstore.STATUSES); code and docs must not drift from it.
Run: python test_status_list.py"""
import re
import unittest
from pathlib import Path

import csvstore

HERE = Path(__file__).resolve().parent
COPY = re.compile(r'\(\s*"new",\s*"reviewed"|\[\s*"new",\s*"reviewed"')  # a hand-typed copy of the list


class StatusList(unittest.TestCase):
    def test_one_list(self):
        self.assertEqual(csvstore.STATUSES, csvstore.BASE_STATUSES + csvstore.GATED_STATUSES)
        self.assertEqual(len(set(csvstore.STATUSES)), len(csvstore.STATUSES))

    def test_no_copies_in_code(self):
        for name in ("apply.py", "web.py", "tracker_review.py"):
            self.assertIsNone(COPY.search((HERE / name).read_text()), f"{name} has its own status list")

    def test_web_app_labels_every_status(self):
        page = (HERE / "webapp" / "index.html").read_text()
        labels = re.search(r"const ST=\{(.*?)\};", page).group(1)
        for s in csvstore.BASE_STATUSES:
            self.assertRegex(labels, r'(^|,)\s*"?%s"?\s*:' % re.escape(s), f"no label for {s} in index.html")

    def test_docs_name_every_status(self):
        for doc in ("README.md", "CLAUDE.md"):
            text = (HERE / doc).read_text()
            for s in csvstore.STATUSES:
                self.assertTrue(s in text, f"{doc} doesn't mention status {s}")


if __name__ == "__main__":
    unittest.main()
