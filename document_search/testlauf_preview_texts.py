"""Synthetic preview states shared by the test suite and Testlauf."""

import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from PySide6.QtCore import QSettings
from PySide6.QtGui import QFont, QImage
from PySide6.QtPdf import QPdfDocument
from PySide6.QtWidgets import QApplication

from .preview.reader import Preview
from .preview.tabular import parse_table
from .search.models import SearchHit
from .self_test import portable_pdf
from .testlauf_wait import wait_ms
from .text_snapshot import widget_texts
from .ui.document_preview import DocumentPreview
from .ui.theme import apply_application_style


FIXTURES = Path(__file__).resolve().parents[1] / "tests" / "fixtures"
BASELINE = FIXTURES / "texte_de" / "vorschau.json"


def _wait_for(check):
    for _ in range(100):
        if check():
            return
        wait_ms(20)
    raise AssertionError("Preview state did not settle")


def preview_texts(*, inspect=None):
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
            if inspect is not None:
                inspect(name, root)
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


def german_reference():
    return json.loads(BASELINE.read_text(encoding="utf-8"))


# File and cell contents are fixture data. The remaining exceptions are numbers,
# units and separators that the controls display directly.
_FIXTURE_TEXT = frozenset({
    "/synthetic/", "synthetic.pdf", "synthetic.png", "synthetic.txt", "synthetic.csv",
    "Synthetic document", "Synthetic", "synthetic", "absent",
    "Name;Count\nSynthetic;1\n", "PDF", "PNG", "TXT", "CSV",
})
_FORMATTED_VALUE = re.compile(r"[\d\s/%,.—]+|\d+ Bytes")
_BRACKETED = re.compile(r"\[[^\[\]]*\]")


def pseudo_defects(states):
    missing = {}
    for state, texts in states.items():
        for key, text in texts.items():
            if (text in _FIXTURE_TEXT or _FORMATTED_VALUE.fullmatch(text)
                    or ".column[" in key and text in {"Name", "Count"}):
                continue
            remaining = text
            while _BRACKETED.search(remaining):
                remaining = _BRACKETED.sub("", remaining)
            if remaining.strip(" :.;,·"):
                missing[f"{state}/{key}"] = text
    return missing


def measured_preview():
    from .testlauf_44_43_a import measure_dialog

    clipped = []
    geometry = {}
    outside = []
    scroll_content = 0

    def inspect(state, root):
        nonlocal scroll_content
        # Widget creation, font matching and the metadata reflow use queued layout events.
        wait_ms(25)
        result = measure_dialog(root, include_geometry=True)
        geometry.update((f"{state}/{key}", value) for key, value in result["text_geometrie"].items())
        clipped.extend(f"{state}/{key}" for key in result["abgeschnitten_ohne_tooltip"])
        outside.extend(f"{state}/{key}" for key in result["ausserhalb"])
        scroll_content += result["ausserhalb_in_bildlaufbereichen"]

    states = preview_texts(inspect=inspect)
    return {
        "texte": states,
        "texte_ohne_klammern": pseudo_defects(states),
        "abgeschnitten_ohne_tooltip": clipped,
        "text_geometrie": geometry,
        "ausserhalb": outside,
        "ausserhalb_in_bildlaufbereichen": scroll_content,
    }
