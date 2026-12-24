"""Singular and plural in both catalogs: every count shows the right form (task 43)."""

import ast
from collections import Counter
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

from PySide6.QtCore import QCoreApplication, QSettings
from PySide6.QtWidgets import QApplication

from document_search import i18n, i18n_language
from tests import test_ui as fixture


ROOT = Path(__file__).resolve().parents[1]
PLACEHOLDER = re.compile(r"%L?(?:[1-9]\d*|n)")
COUNT = re.compile(r"%L?n")
BRACKETS = re.compile(r"\((?:e?s)\)")

# A plural noun behind a number that is not a count of ``tr`` keeps the plural for the value 1.
PLURAL = {
    "en": re.compile(r"(?:%L?\d+|%[mv]) (?:[a-z]+ ){0,2}?(?:(\w[\w-]*(?<!s)s)\b|\w+\((e?s)\))"),
    "de": re.compile(r"(?:%L?\d+|%[mv]) (?:[a-zäöüß]+(?:e|en|er) ){0,2}([A-ZÄÖÜ][\w-]*[enrs])\b"),
}
# Words behind a placeholder for a name, a path or a sentence: verbs, small words and sentence starts.
NOT_COUNTED = {
    "en": {"as", "belongs", "contains", "expects", "forces", "fulfills", "has", "is", "loses", "ms", "processes",
           "stays", "this", "Windows"},
    "de": {"Aktive", "Anmeldedaten", "Die", "Nächster"},
}

# Reason → texts whose plural behind %1 to %4 is right for every possible value.
ALWAYS_PLURAL = {
    "fixed limit of the app, above 1": {
        ("ChipBarTexts", "At most %1 conditions per group"),
        ("CriteriaDialogTexts", "At most %1 conditions."),
        ("CriteriaDialogTexts", "An OR group has at most %1 conditions."),
        ("CriteriaTexts", "An OR group needs 2 to %1 conditions and a valid exclusion flag."),
        ("StructureTexts", "An OR group needs 2 to %1 conditions."),
        ("StructureTexts", "At most %1 conditions."),
        ("StructureTexts", "An OR group has at most %1 conditions."),
        ("StructureTexts", "Mark 2 to %1 conditions to group them."),
        ("TransfersTexts", "At most %1 files per selection. Complete or cancel the current precheck first."),
        ("TransfersErrorTexts", "Order at most %1 files at the same time."),
        ("ExpressionTexts", "Search text may contain at most %1 characters"),
        ("TabularTexts", "First %1 of %2 rows"),
        ("KitTexts", "%1 of %2 stars"),
    },
    "a lower bound is always plural": {
        ("CountTexts", "At least %1 NAS files found"),
        ("CountTexts", "at least %1 files"),
    },
    "the value 1 has its own text": {
        ("FormattingTexts", "%1 bytes"),
        ("OcrDecisionTexts", "%1 PDFs (%2 pages) look correct, but their text cannot be read."),
        ("OcrDecisionTexts", "%1 PDFs (%2 pages) look correct, but their text does not match the page image "
                             "(wrongly mapped font or faulty earlier text recognition)."),
        ("SettingsStructureTexts", "Active · request every %1 minutes while the app was used in the last 30 minutes"),
        ("TransportTexts", "Timeout of the DSM request (timeout: %1 seconds)."),
    },
    "the smallest value is above 1": {
        ("AuditScanTexts", "Estimated additional time for %Ln PDF(s) with text: about %1 seconds."),
        ("OcrEngineTexts", "Low free memory: %1 instead of %2 pages at a time"),
        ("PhotoMapPageTexts", "%1 photos"),
        ("PhotoMapPageTexts", "%1 photos · %2 of them place guessed"),
        ("SettingsSearchTexts", "enough for about %1 results"),
    },
    "length of a path beyond the Windows limit": {
        ("OcrEngineTexts", "The OCR destination path has %1 characters and exceeds the Windows path limit."),
        ("OcrPlacementTexts", "The OCR output could not be saved. The destination path has %1 characters."),
    },
    "size of model files, millions of bytes": {
        ("OcrModelTexts", "Language model %1: %2 bytes"),
        ("PaddleModelTexts", "Models: %1 / %2 bytes"),
        ("OcrToolTexts", "Complete app model folder: "),
        ("PaddleRuntimeTexts", "PaddleOCR is set up as its own "),
        ("PaddleRuntimeTexts", "Set up the model families %1 with %2 model bytes in total. "),
    },
}

# German word → reason why one form serves for singular and plural, and the texts that use it.
SAME_FORM = {
    "Treffer": ("noun with the same plural", {
        ("CountTexts", "Photos: %Ln result(s), %1"),
        ("RelatedFlowTexts", "Only %n result(s) ·"),
        ("ResultFilterTexts", "%Ln result(s) from the recycle bin shown"),
        ("ResultFilterTexts", "%Ln result(s) from the recycle bin hidden"),
        ("SearchPresentationTexts", "%Ln result(s)"),
        ("SearchPresentationTexts", "%Ln result(s), including %1 hidden by Related terms"),
    }),
    "Fehler": ("noun with the same plural", {
        ("AuditMessageTexts", "%1 processed, %2 skipped, %Ln error(s)"),
        ("AuditMessageTexts", "%1 processed, %2 skipped, %Ln error(s) · cancellation requested"),
        ("DiagnosisShareTexts", "%n error(s)"),
        ("RunResultTexts", "%Ln error(s)"),
    }),
    "Ordner": ("noun with the same plural", {
        ("BatchActionsTexts", "%Ln folder(s)"),
        ("CountTexts", "%Ln folder(s)"),
        ("SetupAssistantTexts", "%n folder(s) assigned"),
    }),
    "markiert": ("participle without ending", {
        ("ChipBarTexts", "%n marked:"),
        ("ChipBarTexts", "Join as OR group (%n marked)"),
    }),
    "ausgeblendet": ("participle without ending", {("ChipBarTexts", "Show more filters (%n hidden)")}),
    "geladen": ("participle without ending", {
        ("DriveControllerTexts", "%Ln loaded · complete"),
        ("DriveControllerTexts", "%Ln loaded · incomplete: %1"),
    }),
    "gewählt": ("participle without ending", {("LabelSelectionTexts", "%n selected")}),
    "hinzugefügt": ("participle without ending", {("TermsDialogTexts", "%n added")}),
    "ausgeschlossen": ("participle without ending", {("TermsDialogTexts", "%n excluded")}),
    "doppelt": ("adverb", {
        ("BatchActionsTexts", "Job complete: %1 successful · %2 failed · %3 already local · %4 skipped · %Ln duplicate(s)."),
    }),
    "weitere": ("same ending in singular (eine weitere) and plural", {
        ("FacetChoiceTexts", "%n more"),
        ("OcrModelListTexts", "%1 and %n more"),
    }),
    "von": ("number without a noun", {("PdfViewTexts", "of %Ln")}),
}


def fixed_plural(text, language):
    """First plural behind a number that does not steer the form, or None."""
    for match in PLURAL[language].finditer(text):
        word = next(filter(None, match.groups()))
        if word not in NOT_COUNTED[language]:
            return match.group()
    return None


def german_texts():
    """(context, source, forms) of every entry in the German catalog."""
    for context in ET.parse(ROOT / "translations/de.ts").findall("context"):
        for message in context.findall("message"):
            forms = [form.text or "" for form in message.iter("numerusform")] or [message.findtext("translation") or ""]
            yield context.findtext("name"), message.findtext("source"), forms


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
                    self.assertNotRegex(form, BRACKETS)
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


class GermanCatalogTests(unittest.TestCase):
    def test_equal_singular_and_plural_have_a_reason(self):
        equal = {key[:2]: forms[0] for key, forms in catalog("de").items() if forms[0] == forms[1]}
        listed = {key: word for word, (reason, keys) in SAME_FORM.items() for key in keys}
        self.assertEqual(set(equal), set(listed))
        for key, word in listed.items():
            with self.subTest(text=key):
                self.assertIn(word, re.findall(r"\w+", equal[key]))

    def test_no_fixed_plural_behind_a_number(self):
        allowed = {key for keys in ALWAYS_PLURAL.values() for key in keys}
        used, found = set(), []

        def check(context, source, text, language):
            words = fixed_plural(text, language)
            if words is None:
                return
            # Long texts are listed with their beginning.
            key = next((key for key in allowed if key[0] == context
                        and (key[1] == source or key[1].endswith(" ") and source.startswith(key[1]))), None)
            if key is None:
                found.append((context, source, words))
            else:
                used.add(key)

        for context, source, comment in source_texts():
            check(context, source, source, "en")
        for context, source, forms in german_texts():
            check(context, source, source, "en")
            for form in forms:
                check(context, source, form, "de")
        self.assertEqual(found, [], "use %n or %Ln with the count, or list the text with a reason")
        self.assertEqual(allowed - used, set(), "exceptions without a text")

    def test_guard_recognizes_fixed_plurals_and_ignores_counts(self):
        for text in ("%1 files", "about %2 marked pages", "%v / %m files", "%1 file(s)"):
            self.assertIsNotNone(fixed_plural(text, "en"), text)
        for text in ("%1 Dateien", "%1 markierte PDFs", "%2 Konten"):
            self.assertIsNotNone(fixed_plural(text, "de"), text)
        for text in ("%n file(s)", "%Ln page(s) of %1", "%1 is missing"):
            self.assertIsNone(fixed_plural(text, "en"), text)


class CountedTextTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_every_counted_text_with_0_1_2_and_1234(self):
        for language in ("de", "en"):
            forms = catalog(language)
            with i18n.using_language(self.app, language):
                for region, grouped in (("de_DE", "1.234"), ("en_US", "1,234")):
                    with i18n.using_region(region):
                        for (context, source, comment), (one, many) in forms.items():
                            for count in (0, 1, 2, 1234):
                                with self.subTest(language=language, region=region, text=source, count=count):
                                    text = QCoreApplication.translate(context, source, comment, count)
                                    form = one if count == 1 else many
                                    expected = form.replace("%Ln", grouped if count == 1234 else str(count))
                                    self.assertEqual(text, expected.replace("%n", str(count)))
                                    self.assertNotRegex(text, BRACKETS)
                                    self.assertNotRegex(text, COUNT)

    def test_english_singular_differs_where_the_source_leaves_it_open(self):
        for key, (one, many) in catalog("en").items():
            if BRACKETS.search(key[1]):
                with self.subTest(text=key):
                    self.assertNotEqual(one, many)


class VisibleCountTests(unittest.TestCase):
    """Places where users see counts, each with 1 and 2 in both languages."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def check(self, observe, expected):
        """``observe(count)`` in the language and its region equals ``expected[language][count]``."""
        for language, region in (("de", "de_DE"), ("en", "en_US")):
            for count, text in expected[language].items():
                with self.subTest(language=language, count=count), i18n.using_language(self.app, language), \
                        i18n.using_region(region):
                    self.assertEqual(observe(count), text)

    def audit_dialog(self, count):
        from document_search.pdf_audit.analyzer import PdfResult
        from document_search.ui.pdf_audit_dialog import PdfAuditDialog

        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        dialog = PdfAuditDialog(root / "audit.sqlite", QSettings(str(root / "layout.ini"), QSettings.Format.IniFormat))
        self.addCleanup(dialog.close)
        rows = [PdfResult(str(root / f"{index}.pdf"), "scan", pages=1, no_text=(1,), image_pages=(1,)) for index in range(count)]
        for row in rows:
            dialog.model.add(row)
        dialog.model.change_marks([row.path for row in rows], True)
        dialog.show_details()
        dialog.exchange.refresh()
        return dialog

    def test_pdf_check_and_ocr_handoff(self):
        def observe(count):
            dialog = self.audit_dialog(count)
            return dialog.ocr_button.text(), dialog.exchange.export_button.text()

        self.check(observe, {
            "de": {1: ("OCR starten (1 PDF, 1 Seite)", "In Übergabeordner kopieren (1 PDF)"),
                   2: ("OCR starten (2 PDFs, 2 Seiten)", "In Übergabeordner kopieren (2 PDFs)")},
            "en": {1: ("Start OCR (1 PDF, 1 page)", "Copy to handoff folder (1 PDF)"),
                   2: ("Start OCR (2 PDFs, 2 pages)", "Copy to handoff folder (2 PDFs)")},
        })

    def test_search_conditions(self):
        from document_search.search.condition_text import describe
        from document_search.ui.condition_row import DaysValue

        date = dict(field="SYNOMDContentModificationDate", operator="range", value="", end="")

        def observe(count):
            editor = DaysValue(str(count))
            self.addCleanup(editor.deleteLater)
            return describe({**date, "relative_days": str(count)}).split(" ", 1)[1], editor.editor.text()

        self.check(observe, {
            "de": {1: ("innerhalb von 1 Tag", "1 Tag"), 2: ("in den letzten 2 Tagen", "2 Tage")},
            "en": {1: ("in the last 1 day", "1 day"), 2: ("in the last 2 days", "2 days")},
        })

    def test_footer_of_the_result_list(self):
        from document_search.search.count_presentation import CountPresentation

        def observe(count):
            view = CountPresentation(count, count, visible=2 * count, native_file=count)
            return view.summary().split(" · ")[-1], view.lines()[1]

        self.check(observe, {
            "de": {1: ("Universal Search: 1 Datei", "Universal Search geladen: 1 Datei, 1 Ordner"),
                   2: ("Universal Search: 2 Dateien", "Universal Search geladen: 2 Dateien, 2 Ordner")},
            "en": {1: ("Universal Search: 1 file", "Universal Search loaded: 1 file, 1 folder"),
                   2: ("Universal Search: 2 files", "Universal Search loaded: 2 files, 2 folders")},
        })

    def test_photo_map(self):
        from document_search.ui.photo_map import PhotoMap

        state = SimpleNamespace(follow=True, only_bounds=False, group=None, position=None, list_mode=False, detached=None,
                                loading_points=lambda: False, progress=0, points=[],
                                main_window=SimpleNamespace(model=SimpleNamespace(rows=[]),
                                                            config=SimpleNamespace(photos_tile_contact=False)))

        def observe(count):
            state.without_location = count
            return PhotoMap.web_state_values(state)["withoutLocationText"]

        self.check(observe, {
            "de": {1: "1 Foto ohne Ort ›", 2: "2 Fotos ohne Ort ›", 1234: "1.234 Fotos ohne Ort ›"},
            "en": {1: "1 photo without place ›", 2: "2 photos without place ›", 1234: "1,234 photos without place ›"},
        })


class TransferCountTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    setUp = fixture.UiTests.setUp
    tearDown = fixture.UiTests.tearDown
    wait = fixture.UiTests.wait

    def test_transfers(self):
        from document_search.transfers import Transfer

        downloads = self.window.transfers
        for language, count, status, failed in (
            ("de", 1, "1 läuft, 1 wartet", "1 Übertragung"), ("de", 2, "2 laufen, 2 warten", "2 Übertragungen"),
            ("en", 1, "1 running, 1 waiting", "1 transfer failed."), ("en", 2, "2 running, 2 waiting", "2 transfers failed."),
        ):
            rows = tuple(Transfer(100 * group + index, group, (group, index), f"{index}.pdf", "synthetic", state)
                         for group, state in enumerate(("downloading", "waiting", "failed")) for index in range(count))
            with self.subTest(language=language, count=count), i18n.using_language(self.app, language), \
                    patch.object(downloads.manager, "snapshots", return_value=rows):
                downloads.refresh()
                self.assertEqual(downloads.progress_status.text(), status)
                self.assertTrue(downloads.summary.text().startswith(failed + (" " if language == "de" else "")),
                                downloads.summary.text())


if __name__ == "__main__":
    unittest.main()
