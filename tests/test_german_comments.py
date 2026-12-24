"""No new German comments, docstrings or developer documentation (``scripts/german_text_index.py``)."""

import json
from pathlib import Path
import subprocess
import tempfile
import unittest

from scripts.german_text_index import BASELINE, german_lines, index
from scripts.same_code import differences, shape


class GermanCommentTests(unittest.TestCase):
    def test_no_file_gets_more_german_lines(self):
        allowed = json.loads(BASELINE.read_text(encoding="utf-8"))
        more = {name: [f"{number}: {text}" for number, text in lines] for name, lines in index().items()
                if len(lines) > allowed.get(name, 0)}
        self.assertEqual({name: lines[:20] for name, lines in more.items()}, {},
                         "Write comments, docstrings and developer documentation in English.")

    def test_comments_and_docstrings_count_but_code_does_not(self):
        source = '"""Der Kopf.\n\nPlain."""\nx = "der Text"  # und mehr\n# english\n'
        self.assertEqual(german_lines("a.py", source), [(1, "Der Kopf."), (4, "# und mehr")])


class SameCodeTests(unittest.TestCase):
    def test_docstrings_and_comments_do_not_count(self):
        self.assertEqual(shape('"""a"""\nx = 1  # b\n'), shape('"""c\nd"""\nx = 1\n'))
        self.assertNotEqual(shape("x = 1\n"), shape("x = 2\n"))
        self.assertNotEqual(shape('x = "a"\n'), shape('x = "b"\n'))
        self.assertEqual(shape('x = "a"\n', strings=True), shape('x = "b"\n', strings=True))

    def test_changed_added_and_removed_files_are_found(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)

            def git(*arguments):
                subprocess.run(["git", "-c", "user.name=x", "-c", "user.email=x@example.com", *arguments], cwd=root,
                               check=True, capture_output=True)
            git("init", "-b", "main")
            for name in ("same.py", "code.py", "gone.py"):
                (root / name).write_text("# one\nx = 1\n", encoding="utf-8")
            git("add", "-A")
            git("commit", "-m", "base")
            (root / "same.py").write_text("# two\nx = 1\n", encoding="utf-8")
            (root / "code.py").write_text("# one\nx = 2\n", encoding="utf-8")
            (root / "gone.py").unlink()
            (root / "new.py").write_text("", encoding="utf-8")
            self.assertEqual(differences("main", root=root), [
                "code.py: code differs", "gone.py: file removed", "new.py: file added"])


if __name__ == "__main__":
    unittest.main()
