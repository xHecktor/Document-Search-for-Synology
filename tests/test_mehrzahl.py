"""Singular and plural in both catalogs: every count shows the right form (task 43)."""

import ast
from collections import Counter
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QApplication

from document_search import i18n, i18n_language


ROOT = Path(__file__).resolve().parents[1]
PLACEHOLDER = re.compile(r"%L?(?:[1-9]\d*|n)")
COUNT = re.compile(r"%L?n")


def catalog(language):
    """(context, source, comment) → singular and plural form of every entry with a count."""
    return {
        (context.findtext("name"), message.findtext("source"), message.findtext("comment", "")):
            [form.text or "" for form in message.iter("numerusform")]
        for context in ET.parse(ROOT / f"translations/{language}.ts").findall("context")
        for message in context.findall("message") if message.get("numerus") == "yes"
    }


def source_texts():
    """(context, source, comment) of every ``tr`` call in the application."""
    found = set()
    for path in [ROOT / "main.py", *sorted((ROOT / "document_search").rglob("*.py"))]:
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8-sig"))):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "tr"
                    and isinstance(node.func.value, ast.Name) and node.args
                    and all(isinstance(argument, ast.Constant) for argument in node.args[:2])):
                comment = node.args[1].value if len(node.args) > 1 else ""
                found.add((node.func.value.id, node.args[0].value, comment))
    return found


class EnglishCatalogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.addCleanup(i18n.install_translations, self.app, None)

    def test_english_catalog_holds_exactly_the_texts_with_a_count(self):
        counted = {key for key in source_texts() if COUNT.search(key[1])}
        self.assertEqual(set(catalog("en")), counted)
        messages = ET.parse(ROOT / "translations/en.ts").findall("context/message")
        self.assertEqual(len(messages), len(counted), "one entry per text, and only texts with a count")

    def test_english_forms_have_no_bracketed_plural_and_keep_the_placeholders(self):
        for key, forms in catalog("en").items():
            with self.subTest(text=key):
                self.assertEqual(len(forms), 2)
                for form in forms:
                    self.assertTrue(form.strip())
                    self.assertNotRegex(form, r"\((?:e?s)\)")
                    self.assertEqual(Counter(PLACEHOLDER.findall(form)), Counter(PLACEHOLDER.findall(key[1])))

    def test_english_interface_shows_singular_and_plural(self):
        i18n.install_translations(self.app, "en")
        for count, expected in ((0, "0 results"), (1, "1 result"), (2, "2 results")):
            self.assertEqual(QCoreApplication.translate("SearchPresentationTexts", "%Ln result(s)", "", count), expected)

    def test_source_text_appears_without_the_english_catalog(self):
        with TemporaryDirectory() as folder, patch.object(i18n, "TRANSLATIONS", Path(folder)), \
                patch.object(i18n_language, "TRANSLATIONS", Path(folder)):
            i18n.install_translations(self.app, "en")
            self.assertFalse(i18n_language.install_compiled_catalog(self.app, "en"))
            self.assertEqual(QCoreApplication.translate("SearchPresentationTexts", "%Ln result(s)", "", 1), "1 result(s)")

    def test_start_screen_loads_the_compiled_english_catalog(self):
        with TemporaryDirectory() as folder:
            target = Path(folder) / "en.qm"
            i18n.compile_catalog(ROOT / "translations/en.ts", target)
            with patch.object(i18n_language, "TRANSLATIONS", Path(folder)):
                self.assertTrue(i18n_language.install_compiled_catalog(self.app, "en"))
            self.addCleanup(self.app.removeTranslator, self.app._sds_start_translator)
            self.assertEqual(QCoreApplication.translate("SearchPresentationTexts", "%Ln result(s)", "", 1), "1 result")


if __name__ == "__main__":
    unittest.main()
