"""web.py must not import paths.py: paths picks one person at import, and the test sandboxes load a
copy of web.py whose data folder must be the copy's own folder, not the repo's."""
import ast
import unittest
from pathlib import Path


class WebImports(unittest.TestCase):
    def test_web_does_not_import_paths_or_tracker(self):
        tree = ast.parse(Path(__file__).with_name("web.py").read_text())
        names = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names.update(a.name.split(".")[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                names.add(node.module.split(".")[0])
        self.assertNotIn("paths", names)
        self.assertNotIn("tracker", names)


if __name__ == "__main__":
    unittest.main()
