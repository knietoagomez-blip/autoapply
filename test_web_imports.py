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

    def test_server_backlog_fits_a_page_load(self):
        """The page loads about 40 /app files at once; a backlog of 5 reset some on a busy Mac."""
        tree = ast.parse(Path(__file__).with_name("web.py").read_text())
        server = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "Server")
        sizes = [n.value.value for n in server.body if isinstance(n, ast.Assign)
                 and any(getattr(t, "id", "") == "request_queue_size" for t in n.targets)]
        self.assertTrue(sizes and sizes[0] >= 64, sizes)
        self.assertIn("Server((", Path(__file__).with_name("web.py").read_text().replace(" ", ""))


if __name__ == "__main__":
    unittest.main()
