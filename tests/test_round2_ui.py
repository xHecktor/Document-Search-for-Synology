"""Round 2 acceptance with real clicks: chips, editor, OR groups (section 5)."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import json
import subprocess
import sys
import unittest
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialogButtonBox

import tests.test_ui as ui_tests
from document_search.ui.criteria_dialog import CriteriaDialog
from document_search.ui.condition_row import ConditionRow, OrGroup
from tests.test_chips_ui import files, pages
from tests.test_client import hit, page

ROOT = Path(__file__).resolve().parents[1]
AUTHOR = dict(field="SYNOMDAuthors", operator="contains", value="Müller", end="")
TITLE = dict(field="SYNOMDTitle", operator="contains", value="Müller", end="")
PDF = dict(field="SYNOMDExtension", operator="exact", value="pdf", end="")


class Round2UiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    setUp = ui_tests.UiTests.setUp
    tearDown = ui_tests.UiTests.tearDown
    wait = ui_tests.UiTests.wait

    def chips(self):
        return self.window.chip_bar.chips

    def run_dialog(self, change):
        failures = []

        def run():
            dialog = self.app.activeModalWidget()
            try:
                self.assertIsInstance(dialog, CriteriaDialog)
                change(dialog)
                QTest.mouseClick(
                    dialog.buttons.button(QDialogButtonBox.StandardButton.Apply),
                    Qt.MouseButton.LeftButton,
                )
            except Exception as error:  # pragma: no cover - reported below
                failures.append(error)
                dialog.reject()

        QTimer.singleShot(0, run)
        return failures

    def test_chip_edit_and_remove_by_mouse_without_context_menu(self):
        self.window.nas_filters.add(AUTHOR)
        chip = self.chips()[0]
        self.assertTrue(chip.edit.isVisible())
        self.assertTrue(chip.remove.isVisible())
        failures = self.run_dialog(
            lambda d: d.rows()[0].value.editor.setText("Schmidt")
        )
        QTest.mouseClick(chip.edit, Qt.MouseButton.LeftButton)
        self.assertFalse(failures, failures)
        self.assertIn("Schmidt", self.chips()[0].item.text)
        QTest.mouseClick(self.chips()[0].remove, Qt.MouseButton.LeftButton)
        self.assertEqual(self.window.nas_filters.extra_criteria, ())

    def test_single_filter_editor_has_no_table_and_sits_at_the_chip(self):
        self.window.nas_filters.add(AUTHOR)
        chip = self.chips()[0]
        seen = []

        def look(dialog):
            from PySide6.QtWidgets import QTableWidget, QScrollArea

            seen.append(dialog.findChildren(QTableWidget))
            # Conditions remain unscrolled; only the new bounded hint region may scroll.
            seen.append([area for area in dialog.findChildren(QScrollArea) if area is not dialog.status_scroll])
            self.assertIsNone(dialog.scroll)
            below = chip.mapToGlobal(chip.rect().bottomLeft()).y()
            seen.append(abs(dialog.geometry().top() - below) < 80)

        failures = self.run_dialog(look)
        QTest.mouseClick(chip.label, Qt.MouseButton.LeftButton)
        self.assertFalse(failures, failures)
        self.assertEqual(seen[:2], [[], []])

    def test_marking_shows_a_bar_that_builds_the_or_group(self):
        self.window.nas_filters.set_conditions([AUTHOR, TITLE, PDF])
        bar = self.window.chip_bar
        self.assertFalse(bar.selection_bar.isVisible())
        QTest.mouseClick(self.chips()[0].label, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ControlModifier)
        self.assertTrue(bar.selection_bar.isVisible())
        self.assertFalse(bar.group_button.isEnabled())
        self.assertTrue(self.chips()[0].property("selected"))
        self.assertTrue(self.chips()[0].selected)
        self.assertEqual(self.chips()[0].property("kit"),"chip")
        QTest.mouseClick(self.chips()[1].label, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(bar.selection_label.text(), "2 markiert:")
        QTest.mouseClick(bar.group_button, Qt.MouseButton.LeftButton)
        self.assertEqual(
            self.window.nas_filters.extra_criteria, ({"group": [AUTHOR, TITLE]}, PDF)
        )
        self.assertFalse(bar.selection_bar.isVisible())
        self.assertIn("oder", self.window.search_bar.sentence)

    def test_editor_or_group_builds_a_group_chip_sentence_and_compound(self):
        self.window.nas_filters.set_conditions([AUTHOR])

        def join(dialog):
            row = dialog.rows()[0]
            label, convert = row.menu_actions()[0]
            self.assertEqual(label, "In ODER-Gruppe umwandeln")
            convert()
            group = dialog.entries()[0]
            self.assertIsInstance(group, OrGroup)
            self.assertEqual(group.title.text(), "Mindestens eine davon (ODER)")
            second = group.rows()[1]
            self.assertEqual(second.field.currentData(), "SYNOMDAuthors")
            second.field.setCurrentIndex(second.field.findData("SYNOMDTitle"))
            second.value.editor.setText("Müller")

        failures = self.run_dialog(join)
        QTest.mouseClick(self.window.all_filters_button, Qt.MouseButton.LeftButton)
        self.assertFalse(failures, failures)
        self.assertEqual(len(self.chips()), 1)
        self.assertTrue(self.chips()[0].item.text.startswith("eines von:"))
        self.assertIn("(Autor enthält Müller oder Titel enthält Müller)",
                      self.window.search_bar.sentence)
        self.transport.responses = [page([hit()])]
        self.window.search_input.setText("Urlaub")
        QTest.mouseClick(self.window.search_button, Qt.MouseButton.LeftButton)
        self.wait(lambda: not self.window.jobs and not self.window.prefetch_pending, 30)
        sent = json.loads(self.transport.requests[0]["criteria_list"])
        self.assertTrue(any("compound" in clause for clause in sent))

    def test_ninth_alternative_is_refused_with_a_hint(self):
        dialog = CriteriaDialog([{"group": [AUTHOR] * 8}, TITLE])
        group = dialog.entries()[0]
        self.assertTrue(group.add_button.isEnabled())
        QTest.mouseClick(group.add_button, Qt.MouseButton.LeftButton)
        self.assertEqual(len(group.rows()), 8)
        self.assertIn("höchstens 8 Bedingungen", dialog.status_hint.text())
        self.assertEqual(len(dialog.conditions()[0]["group"]), 8)
        dialog.reject()

    def test_fast_path_with_group_raises_nothing_and_asks_the_nas(self):
        rows = files(("A.pdf", "pdf", 1000))
        self.window.nas_filters.set_conditions([AUTHOR, TITLE])
        self.transport.responses = pages(rows)
        self.window.search_input.setText("Rechnung")
        QTest.mouseClick(self.window.search_button, Qt.MouseButton.LeftButton)
        self.wait(lambda: not self.window.jobs and not self.window.prefetch_pending, 30)
        self.assertTrue(self.window.loaded_completely())
        QTest.mouseClick(self.chips()[0].label, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ControlModifier)
        QTest.mouseClick(self.chips()[1].label, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ControlModifier)
        QTest.mouseClick(self.window.chip_bar.group_button, Qt.MouseButton.LeftButton)
        self.assertIsNone(self.window.proxy.nas_predicate)
        self.assertEqual(self.window.search_button.text(), "Neu suchen" if self.window.search_bar.compact else "Suche aktualisieren")

    def test_results_heading_and_status_do_not_repeat_sentence_as_tooltip(self):
        self.window.nas_filters.add(PDF)
        self.transport.responses = [page([hit()])]
        self.window.search_input.setText("Urlaub")
        QTest.mouseClick(self.window.search_button, Qt.MouseButton.LeftButton)
        self.wait(lambda: not self.window.jobs and not self.window.prefetch_pending, 30)
        heading = self.window.results_heading.text()
        self.assertEqual(heading, "Suchergebnisse")
        self.assertIn("Geladen: 1", self.window.result_status.summary.text())
        self.assertIn("Angezeigt: 1", self.window.result_status.summary.text())
        self.assertFalse(self.window.results_heading.toolTip())
        self.assertIn("Endung pdf",self.window.search_bar.sentence)
        self.assertFalse(self.window.total.toolTip())
        self.assertEqual(self.window.filter_button.text(), "Trefferfilter")

    def test_dateityp_with_synology_category_via_add_filter(self):
        bar = self.window.chip_bar
        picker = bar.field_menu
        picker.search.setText("format")
        item = next(button for button in picker.options if button.field == "SYNOMDExtension")
        self.assertEqual(item.text(), "Dateiendung · Format")

        def choose(dialog):
            combo = dialog.rows()[0].operator
            self.assertEqual(combo.currentData(), "synology")
            value = dialog.rows()[0].value.editor
            value.setCurrentIndex(value.findData("document"))
            self.assertIn("Dokument (Synology, 670 Endungen)", value.currentText())

        failures = self.run_dialog(choose)
        picker.choose("SYNOMDExtension")
        self.assertFalse(failures, failures)
        chip = self.chips()[0]
        self.assertEqual(chip.item.text, "Dateityp: Dokument (Synology, 670 Endungen)")
        self.assertIn("… weitere", chip.toolTip())
        self.assertIn("Dateityp Dokument", self.window.search_bar.sentence)
        self.transport.responses = [page([hit()])]
        self.window.search_input.setText("Urlaub")
        QTest.mouseClick(self.window.search_button, Qt.MouseButton.LeftButton)
        self.wait(lambda: not self.window.jobs and not self.window.prefetch_pending, 30)
        sent = json.loads(self.transport.requests[0]["criteria_list"])
        from document_search.search.synology_data import CATEGORIES

        clause = next(c for c in sent if c.get("field") == "SYNOMDExtension")
        self.assertEqual(clause["value"], " OR ".join(CATEGORIES["document"]))

    def test_image_category_can_be_supplemented_with_missing_endings(self):
        def supplement(dialog):
            value = dialog.rows()[0].value.editor
            value.setCurrentIndex(value.findData("image"))
            self.assertIn("heic, svg und webp", dialog.gap_hint.text())
            QTest.mouseClick(dialog.gap_button, Qt.MouseButton.LeftButton)

        failures = []

        def run():
            dialog = self.app.activeModalWidget()
            try:
                supplement(dialog)
            except Exception as error:  # pragma: no cover
                failures.append(error)
                dialog.reject()

        QTimer.singleShot(0, run)
        self.window.add_filter("SYNOMDExtension")
        self.assertFalse(failures, failures)
        self.assertEqual(
            self.window.nas_filters.extra_criteria,
            (
                {
                    "group": [
                        dict(field="SYNOMDExtension", operator="synology", value="image", end=""),
                        dict(field="SYNOMDExtension", operator="exact", value="heic, svg, webp", end=""),
                    ]
                },
            ),
        )

    def test_examples_fill_but_never_search(self):
        panel = self.window.start_panel
        self.assertTrue(panel.isVisible())
        before = len(self.transport.requests)
        QTest.mouseClick(self.window.example_buttons["pdf2024"], Qt.MouseButton.LeftButton)
        self.assertEqual(len(self.window.nas_filters.extra_criteria), 2)
        QTest.mouseClick(self.window.example_buttons["word"], Qt.MouseButton.LeftButton)
        self.assertEqual(self.window.search_input.text(), "Rechnung")
        self.assertEqual(len(self.transport.requests), before)
        self.transport.responses = [page([hit()])]
        QTest.mouseClick(self.window.search_button, Qt.MouseButton.LeftButton)
        self.wait(lambda: not self.window.jobs and not self.window.prefetch_pending, 30)
        self.assertFalse(panel.isVisible())

    def test_facet_adoption_gives_an_ending_list_not_a_category_name(self):
        from document_search.ui.result_filter_panel import facet_equivalent

        self.window.adopt_nas_filter(facet_equivalent("category", "documents"))
        self.assertEqual(
            self.chips()[0].item.text, "Endung: doc, docx, epub, md, odt, pdf, rtf, txt"
        )

    def test_date_range_with_time_switches_to_minutes(self):
        dialog = CriteriaDialog(
            [dict(field="SYNOMDContentModificationDate", operator="range",
                  value="2024-01-01", end="2024-02-01")],
            single=True,
        )
        dialog.show()
        check = dialog.rows()[0].end.time_check
        QTest.mouseClick(check, Qt.MouseButton.LeftButton)
        self.assertEqual(dialog.values()[0]["operator"], "synology_range")
        labels = [dialog.rows()[0].operator.itemText(i)
                  for i in range(dialog.rows()[0].operator.count())]
        self.assertNotIn("Erweitert: Synology: Zeitraum (Zeitpunkte)", labels)
        dialog.reject()

    def test_add_filter_is_first_and_has_a_shortcut(self):
        bar = self.window.chip_bar
        row = bar.trailing
        widgets = [row.itemAt(i).widget() for i in range(row.count())]
        self.assertIs(next(widget for widget in widgets if widget is not None and widget.isVisibleTo(bar)),bar.add_button)
        self.assertEqual(bar.add_button.text(), "+ Suchfilter")
        self.assertIn("Strg+Umschalt+N", bar.add_button.toolTip())
        self.assertIn(self.window.search_bar.interpretation, widgets)


SCALE_CHECK = r"""
import sys
from unittest.mock import patch
from PySide6.QtCore import QRect
from PySide6.QtWidgets import QApplication, QDialogButtonBox, QPushButton, QCheckBox
app = QApplication([])
factor = float(sys.argv[1])
screen = QRect(0, 0, int(1280 / factor), int(720 / factor))
from document_search.ui.nas_query_dialog import NasQueryDialog
from document_search.search.nas_query import NasQuery
conditions = tuple(
    dict(field="SYNOMDTitle", operator="contains", value="Wert %d" % i, end="")
    for i in range(12)
)
with patch("document_search.ui.criteria_dialog.available_geometry", return_value=screen):
    dialog = NasQueryDialog(NasQuery(extra_criteria=conditions))
dialog.show()
app.processEvents()
assert dialog.width() <= screen.width() and dialog.height() <= screen.height(), (dialog.size(), screen)
buttons = [dialog.add_button, dialog.add_group_button]
buttons += [b for b in dialog.buttons.buttons() if b.isVisible()]
for widget in buttons:
    corner = widget.mapTo(dialog, widget.rect().bottomRight())
    assert widget.isVisible(), widget.text()
    assert not widget.visibleRegion().isEmpty(), widget.text()
    assert corner.y() <= dialog.height() and corner.x() <= dialog.width(), widget.text()
print("ok")
"""


class EditorScaleTests(unittest.TestCase):
    def test_all_buttons_visible_without_scrolling_at_1280x720_and_scales(self):
        for factor in ("1", "1.25", "1.5"):
            with self.subTest(scale=factor):
                env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_SCALE_FACTOR=factor)
                result = subprocess.run(
                    [sys.executable, "-c", SCALE_CHECK, factor],
                    cwd=ROOT, env=env, capture_output=True, text=True, timeout=60,
                )
                self.assertIn("ok", result.stdout, result.stderr[-2000:])


if __name__ == "__main__":
    unittest.main()
