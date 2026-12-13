"""Record German preview text from the unchanged UI and compare future builds."""

import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings
from PySide6.QtGui import QFont, QImage
from PySide6.QtPdf import QPdfDocument
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from document_search import i18n
from document_search.preview.reader import Preview
from document_search.preview.tabular import parse_table
from document_search.search.models import SearchHit
from document_search.self_test import portable_pdf
from document_search.ui.document_preview import DocumentPreview
from document_search.ui.theme import apply_application_style
from tests.text_snapshot import widget_texts


FIXTURES = Path(__file__).with_name("fixtures")
BASELINE = FIXTURES / "texte_de" / "vorschau.json"


def _wait_for(check):
    for _ in range(100):
        if check():
            return
        QTest.qWait(20)
    raise AssertionError("Preview state did not settle")


def preview_texts():
    """Exercise preview states with synthetic documents and isolated Qt settings."""
    app = QApplication.instance() or QApplication([])
    apply_application_style(app)
    states = {}
    with TemporaryDirectory() as directory:
        settings = QSettings(str(Path(directory) / "layout.ini"), QSettings.Format.IniFormat)
        settings.setValue("preview/technical", True)
        pane = DocumentPreview(settings=settings, deferred=True)
        pane.setFont(QFont("Sans Serif", 10))
        for _ in pane.build_steps():
            pass

        def capture(name, root=pane):
            app.processEvents()
            states[name] = widget_texts(root, replacements=((directory, "[path]"),))

        def select(name, extension):
            hit = SearchHit(name, f"/synthetic/{name}", "", False,
                            extension=extension, size=48, snippets=("Synthetic document",),
                            match_source="both")
            pane.show_details(hit, None, "synthetic")

        try:
            pane.resize(1180, 850)
            pane.show()
            capture("empty")

            select("synthetic.pdf", "pdf")
            pane.set_online(True, preparing=True, mapping_required=True)
            capture("online_check")
            pane.set_online(True, busy=True)
            capture("online_loading")
            pane.set_online(False)

            pane.show_preview(Preview("pdf", portable_pdf()), "synthetic.pdf")
            _wait_for(lambda: pane.document.status() == QPdfDocument.Status.Ready)
            pane.restore_zoom("custom", 100)
            _wait_for(lambda: pane.preview_state == "geladen")
            capture("pdf")
            pane.resize(460, 850)
            for group in ("view", "zoom", "tool", "page", "search"):
                pane.tools.visibility_actions[group].setChecked(False)
            capture("pdf_compact")
            pane.tools.focus_document_search()
            capture("document_search", pane.tools.search_popup)
            pane.tools.escape_document_search()
            pane.tools.customize_action.setChecked(True)
            capture("toolbar_customization")
            pane.tools.customize_action.setChecked(False)
            pane.tools.reset_groups()
            pane.resize(1180, 850)

            pane.show_preview(Preview("pdf", b"synthetic"), "synthetic.pdf")
            _wait_for(lambda: pane.preview_state == "fehler")
            capture("pdf_error")

            image = QImage(str(FIXTURES / "ocr_scan.png"))
            assert not image.isNull()
            select("synthetic.png", "png")
            pane.show_preview(Preview("image", image), "synthetic.png")
            pane.tools.image_requested.emit("actual")
            capture("image")

            select("synthetic.txt", "txt")
            pane.show_preview(Preview("text", "Synthetic document"), "synthetic.txt")
            pane.document_query_changed("synthetic")
            capture("text_match")
            pane.local_search.setText("absent")
            pane.document_query_changed("absent")
            capture("text_no_match")

            select("synthetic.csv", "csv")
            table = parse_table(b"Name;Count\nSynthetic;1\n", delimiter=";")
            pane.show_preview(Preview("table", table), "synthetic.csv")
            capture("table")
            pane.tools.csv_display.setCurrentIndex(1)
            capture("table_as_text")
            pane.set_information_mode("tabs")
            pane.tabs.setCurrentWidget(pane.details)
            capture("information")

            pane.set_information_mode("beside")
            select("synthetic.txt", "txt")
            pane.show_preview(Preview("text", ""), "synthetic.txt")
            capture("empty_text")
        finally:
            pane.close()
            pane.deleteLater()
            app.processEvents()
    return states


class PreviewTextTests(unittest.TestCase):
    def test_german_preview_texts_are_unchanged(self):
        app = QApplication.instance() or QApplication([])
        with i18n.using_language(app, "de"):
            actual = preview_texts()
        expected = json.loads(BASELINE.read_text(encoding="utf-8"))
        self.assertEqual(actual.keys(), expected.keys())
        for state in expected:
            with self.subTest(state=state):
                self.assertEqual(actual[state], expected[state])


if __name__ == "__main__":
    unittest.main()
