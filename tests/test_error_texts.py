"""User-visible error texts in German and in the pseudo language.

``tests/fixtures/texts_de/error_texts.json`` was recorded before the conversion: key
``module:Class.function`` (``#n`` for further texts of the same function), value the German text
with invented values for the placeholders. After the conversion every text is an English source
text in ``XTexts.tr`` inside the ``raise`` (or anywhere in ``errors.py``), wrapped in a lambda or in
``errors.deferred`` with its placeholder values. The test finds the n-th message of the function,
translates it like the GUI does when it shows the error and fills in the same invented values.
``error_text_moves.py`` names the current function of a message that has moved since.
"""

import ast
import json
import os
from pathlib import Path
import re
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QApplication

from document_search import i18n
from document_search.errors import ConfigurationError, deferred
from tests.error_text_moves import MOVED


ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests/fixtures/texts_de/error_texts.json"
# Invented values of the recording, by placeholder position; numbers for counts and codes.
VALUES = ["Muster Rechnung.pdf", "nas.example.invalid", "Beispielordner", "synthetic-user"]
NUMERIC = re.compile(r"code|status|count|size|limit|second|number|len|max|min|mb|kb|byte|percent|port|timeout|"
                     r"attempt|page|total|\bn\b", re.I)


def value(expression, index):
    return "7" if NUMERIC.search(expression) else VALUES[(index - 1) % len(VALUES)]


def qualnames(tree):
    names = {}

    def walk(node, prefix):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                name = prefix + child.name
                for sub in ast.walk(child):
                    names[id(sub)] = name
                walk(child, name + ".")
            else:
                walk(child, prefix)

    walk(tree, "")
    return names


def translation_call(node):
    """``(context, source)`` of ``lambda: X.tr("source")``, otherwise None."""
    if isinstance(node, ast.Lambda) and isinstance(node.body, ast.Call):
        call = node.body
        if isinstance(call.func, ast.Attribute) and call.func.attr == "tr" and isinstance(call.func.value, ast.Name):
            return call.func.value.id, call.args[0].value
    return None


def messages(relative, everywhere=False):
    """Messages per function in source order: (context, source, placeholder expressions).

    Only messages inside ``raise``, except in ``errors.py`` or with ``everywhere``: there every
    message of the function counts (helpers that build the message before the ``raise``).
    """
    source = (ROOT / relative).read_text(encoding="utf-8-sig")
    tree = ast.parse(source)
    names = qualnames(tree)
    roots = [tree] if everywhere or relative == "document_search/errors.py" else [
        node.exc for node in ast.walk(tree) if isinstance(node, ast.Raise) and node.exc is not None]
    found, inner = [], set()
    for root in roots:
        for node in ast.walk(root):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "deferred":
                call = translation_call(node.args[0])
                if call:
                    inner.add(id(node.args[0]))
                    found.append((node, *call, [ast.get_source_segment(source, arg) for arg in node.args[1:]]))
            elif translation_call(node) and id(node) not in inner:
                found.append((node, *translation_call(node), []))
    result = {}
    for node, context, text, values in sorted(found, key=lambda item: (item[0].lineno, item[0].col_offset)):
        if id(node) in inner:
            continue
        result.setdefault(names.get(id(node), "<module>"), []).append((context, text, values))
    return result


def shown(context, source, expressions):
    """The text as the GUI shows it, with the invented values of the recording."""
    values = [value(expression, index) for index, expression in enumerate(expressions, 1)]
    return str(ConfigurationError(deferred(lambda: QCoreApplication.translate(context, source), *values)))


def recorded():
    texts = {MOVED.get(key, key): german for key, german in json.loads(FIXTURE.read_text(encoding="utf-8")).items()}
    recorded_counts = {}
    for key in texts:
        location, _, number = key.partition(" #")
        recorded_counts[location] = max(recorded_counts.get(location, 0), int(number or 1))
    cache, entries = {}, []
    for key, german in texts.items():
        location, _, number = key.partition(" #")
        module, function = location.split(":")
        relative = module + ".py"
        if relative not in cache:
            cache[relative] = messages(relative), messages(relative, everywhere=True)
        in_raise, everywhere = (found.get(function, []) for found in cache[relative])
        found = in_raise if len(in_raise) >= recorded_counts[location] else everywhere
        entries.append((key, german, found, int(number or 1)))
    return entries


class ErrorTextsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.entries = recorded()

    def tearDown(self):
        i18n.install_translations(self.app, None)

    def test_every_recorded_function_has_a_message_for_each_text(self):
        # A function may hold more messages: those translated before the conversion are not recorded.
        counts = {}
        for key, _, found, number in self.entries:
            location = key.partition(" #")[0]
            counts[location] = (max(number, counts.get(location, (0,))[0]), len(found))
        self.assertEqual({key: pair for key, pair in counts.items() if pair[0] > pair[1]}, {})

    def test_german_shows_the_recorded_texts(self):
        i18n.install_translations(self.app, "de")
        for key, german, found, number in self.entries:
            with self.subTest(key=key):
                self.assertEqual(shown(*found[number - 1]), german)

    def test_pseudo_language_brackets_every_text(self):
        i18n.install_translations(self.app, "de")
        with i18n.using_language(self.app, "pseudo"):
            for key, _, found, number in self.entries:
                with self.subTest(key=key):
                    text = shown(*found[number - 1])
                    self.assertTrue(text.startswith("[") and text.endswith("]"), text)
                    self.assertNotEqual(text[1:-1], found[number - 1][1])

    def test_source_texts_are_english(self):
        for key, _, found, number in self.entries:
            with self.subTest(key=key):
                self.assertNotRegex(found[number - 1][1], r"[äöüÄÖÜß]")

    def test_placeholder_values_are_kept_as_objects_until_shown(self):
        nested = ConfigurationError(lambda: "inner")
        message = deferred(lambda: "outer %1 %2 %3", nested, "%2", 7)
        self.assertEqual(message(), "outer inner %2 7")


if __name__ == "__main__":
    unittest.main()
