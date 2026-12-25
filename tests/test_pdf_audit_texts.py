"""PDF check text and layout contracts."""

import os
import re
from types import SimpleNamespace
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from document_search import diagnostics, i18n
from document_search.testlauf_pdf_audit_texts import german_reference, measured_pdf_audit, pdf_audit_texts


class PdfAuditTextTests(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_german_pdf_audit_texts_are_unchanged(self):
        with i18n.using_language(self.app, "de"):
            actual = pdf_audit_texts()
        expected = german_reference()
        self.assertEqual(actual.keys(), expected.keys())
        for state, reference in expected.items():
            with self.subTest(state=state):
                observed = actual[state]
                differences = {key: (reference.get(key), observed.get(key))
                               for key in sorted(reference.keys() | observed.keys())
                               if reference.get(key) != observed.get(key)}
                self.assertEqual(differences, {})

    def test_snapshot_writes_no_failure_events(self):
        """Synthetic worker errors must not count as surface errors in a test run step."""
        real = diagnostics.failure
        events = []
        recent = len(diagnostics.RECENT_ERRORS)
        diagnostics.add_listener(events.append)
        try:
            with i18n.using_language(self.app, "de"):
                actual = pdf_audit_texts()
        finally:
            diagnostics.remove_listener(events.append)
        self.assertEqual([event for event in events if event["event"] in ("failure", "ui_exception")], [])
        self.assertEqual(len(diagnostics.RECENT_ERRORS), recent)
        self.assertIs(diagnostics.failure, real)
        self.assertEqual(actual["messages_scan"]["scan.failed"], german_reference()["messages_scan"]["scan.failed"])

    def test_pseudo_pdf_audit_texts_come_from_catalog_and_fit(self):
        with i18n.using_language(self.app, "pseudo"):
            result = measured_pdf_audit()
        self.assertEqual(result["texte_ohne_klammern"], {})
        self.assertEqual(result["ausserhalb"], [])
        clipped = result["abgeschnitten_ohne_tooltip"]
        self.assertEqual(clipped, [], {key: result["text_geometrie"].get(key) for key in clipped[:4]})

    def test_window_step_for_pdf_audit_raises_no_dialog_error(self):
        from document_search.testlauf_44_43_a import window_step
        from document_search.testlauf_steps import ExtendedSteps

        runner = SimpleNamespace(surface_dialogs=set(), extra={}, active=None, dialog_inspector=False,
                                 dialog_error=None)
        watcher = QTimer()
        watcher.setInterval(5)
        watcher.timeout.connect(lambda: ExtendedSteps.handle_dialog(runner))
        watcher.start()
        try:
            for action in ("sprachpruefung", "textvergleich"):
                with self.subTest(action=action):
                    try:
                        window_step(runner, {"aktion": action, "fenster": "pdfpruefung"})
                    except AssertionError:
                        if action == "textvergleich":
                            raise
                    self.assertIsNone(runner.dialog_error)
                    self.assertEqual(runner.surface_dialogs, set())
        finally:
            watcher.stop()
        self.assertTrue(runner.extra["unveraendert"])
        self.assertEqual(runner.extra["texte_ohne_klammern"], {})

    def test_pdf_audit_source_texts_are_english(self):
        with i18n.using_language(self.app, None):
            states = pdf_audit_texts()
        values = {text for state in states.values() for text in state.values()}
        self.assertIn("Select and check PDF files", values)
        self.assertIn("No saved check available. Choose folders and check PDFs.", values)
        self.assertEqual({text for text in values if re.search("[äöüÄÖÜß„‚]", text)}, set())

    def export(self, language):
        """CSV report of invented results, translated as the window writes it."""
        import tempfile
        from pathlib import Path
        from document_search.pdf_audit.analyzer import PdfResult
        from document_search.pdf_audit.engine import export_csv
        from document_search.pdf_audit.labels import csv_report

        with i18n.using_language(self.app, language):
            header, rows = csv_report([PdfResult(**values) for values in CSV_RESULTS])
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "report.csv"
            export_csv(path, header, rows)
            return path.read_bytes()

    def test_german_csv_report_equals_the_report_before_the_conversion(self):
        from pathlib import Path

        # Written from the same results with the unchanged export of 8642425f (German texts stored).
        reference = Path(__file__).resolve().parent / "fixtures" / "texte_de" / "pdfpruefung.csv"
        self.assertEqual(self.export("de").decode("utf-8-sig"), reference.read_bytes().decode("utf-8-sig"))
        self.assertEqual(self.export("de"), reference.read_bytes())

    def test_english_csv_report_has_no_german_words(self):
        text = self.export(None).decode("utf-8-sig")
        self.assertTrue(text.startswith("File path;Result;Pages;"), text[:80])
        self.assertIn("Online placeholder; it is not downloaded.", text)
        german = {word for word in re.findall(r"[^\W\d_]+", text)
                  if re.search("[äöüÄÖÜß]", word) or word in {"Ja", "Nein", "Hinweis", "Seiten", "Ergebnis", "Dateipfad"}}
        self.assertEqual(german, {"Müller"})  # the invented file name

    def test_pseudo_csv_report_brackets_every_translated_cell(self):
        import csv
        import io

        rows = list(csv.reader(io.StringIO(self.export("pseudo").decode("utf-8-sig")), delimiter=";"))
        self.assertTrue(all(cell.startswith("[") and cell.endswith("]") for cell in rows[0]), rows[0])
        for row in rows[1:]:
            self.assertRegex(row[6], r"^\[.*\]$")
            for cell in filter(None, (row[7], *row[8].split(" · "))):
                self.assertRegex(cell, r"^\[.*\]$")


# Invented results for the CSV report; reasons and notes are keys as the check stores them.
CSV_RESULTS = (
    dict(path="/synthetic/Beispiel/Rechnung-2024.pdf", status="text", pages=2),
    dict(path="/synthetic/Beispiel/Scan-Brief.pdf", status="none", pages=3, no_text=(1, 2, 3), image_pages=(1, 2, 3)),
    dict(path="/synthetic/Beispiel/Formular.pdf", status="partial", pages=4, no_text=(2,), sparse=(3,), image_pages=(2,),
         attachments=True, form_pages=(1,), large_pages=(4,)),
    dict(path="/synthetic/Beispiel/Online.pdf", status="uncheckable", reason="placeholder"),
    dict(path="=Formel; Müller.pdf", status="uncheckable", reason="password"),
    dict(path="/synthetic/Beispiel/Abgleich.pdf", status="none", pages=1, no_text=(1,), scant_scan=(1,), graphics=(1,),
         image_text=(1,), comparison_note="tesseract_missing"),
    dict(path="/synthetic/Beispiel/Abweichung.pdf", status="mismatch", pages=2, mismatch=(1,), comparison_note="incomplete"),
    dict(path="/synthetic/Beispiel/Prozess.pdf", status="uncheckable", reason="worker_failed"),
)


if __name__ == "__main__":
    unittest.main()
