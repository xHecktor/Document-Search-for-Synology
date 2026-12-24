"""Every painter ends before its paint event returns.

A ``QPainter`` that only goes out of scope lives on while another thread looks at the frame of the paint event, as
the watchdog for stalls does (``ui/latency.py``). Painting on a widget outside its paint event crashes Qt.
"""
import ast
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
PAINTERS = {"QPainter", "QStylePainter"}


def unfinished(source):
    """Lines that create a painter without ``with`` in a block that does not call ``end()`` on it."""
    found = []
    for node in ast.walk(ast.parse(source)):
        for field in ("body", "orelse", "finalbody"):
            block = getattr(node, field, None)
            if not isinstance(block, list):
                continue
            for index, statement in enumerate(block):
                if not (isinstance(statement, ast.Assign) and isinstance(statement.value, ast.Call)):
                    continue
                function = statement.value.func
                if getattr(function, "id", getattr(function, "attr", "")) not in PAINTERS:
                    continue
                name = ast.unparse(statement.targets[0])
                if f"{name}.end()" not in "\n".join(ast.unparse(later) for later in block[index + 1:]):
                    found.append(statement.lineno)
    return found


class PaintersEndTests(unittest.TestCase):
    def test_every_painter_in_the_app_ends(self):
        found = {}
        for path in sorted((ROOT / "document_search").rglob("*.py")):
            lines = unfinished(path.read_text(encoding="utf-8-sig"))
            if lines:
                found[path.relative_to(ROOT).as_posix()] = lines
        self.assertEqual(found, {}, "Use: with QPainter(self) as painter:")

    def test_the_check_finds_a_forgotten_end(self):
        self.assertEqual(unfinished("def f(self):\n    p = QPainter(self)\n    p.save()\n"), [2])
        self.assertEqual(unfinished("def f(self):\n    p = QPainter(self)\n    p.end()\n"), [])
        self.assertEqual(unfinished("def f(self):\n    with QPainter(self) as p:\n        p.save()\n"), [])


if __name__ == "__main__":
    unittest.main()
