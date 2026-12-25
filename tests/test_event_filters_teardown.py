"""Event filters look at the kind of event before they ask a widget anything.

While Qt takes down a window it still sends Destroy and ChildRemoved to event filters. For Python the widget is
still valid at that moment, but a call such as ``view.horizontalHeader()`` reaches a half-destroyed object and crashes.
"""
import ast
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
# ``settle`` only closes the own time records and asks no widget.
HARMLESS = {"self.settle"}


def early_calls(source):
    """Lines in ``eventFilter`` that call a widget before the first look at ``event.type()``."""
    found = []
    for node in ast.walk(ast.parse(source)):
        if not (isinstance(node, ast.FunctionDef) and node.name == "eventFilter" and len(node.args.args) == 3):
            continue
        event = node.args.args[2].arg
        widgets = ("self.", f"{node.args.args[1].arg}.", "view.")
        calls = [call for call in ast.walk(node) if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)]
        for call in sorted(calls, key=lambda item: (item.end_lineno, item.end_col_offset)):
            text = ast.unparse(call.func)
            if text == f"{event}.type":
                break
            if text.startswith(widgets) and "__dict__" not in text and text not in HARMLESS:
                found.append(call.lineno)
                break
    return found


class EventFilterTests(unittest.TestCase):
    def test_every_filter_checks_the_event_first(self):
        found = {}
        for path in sorted((ROOT / "document_search").rglob("*.py")):
            lines = early_calls(path.read_text(encoding="utf-8-sig"))
            if lines:
                found[path.relative_to(ROOT).as_posix()] = lines
        self.assertEqual(found, {}, "Check event.type() before the first call into a widget.")

    def test_the_check_finds_an_early_call(self):
        head = "def eventFilter(self, watched, event):\n"
        self.assertEqual(early_calls(head + "    if watched is self.view.viewport() and event.type() == 1: pass\n"), [2])
        self.assertEqual(early_calls(head + "    if event.type() == 1 and watched is self.view.viewport(): pass\n"), [])


if __name__ == "__main__":
    unittest.main()
