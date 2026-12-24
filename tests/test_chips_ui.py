"""NAS chips, presented operators, fast local narrowing and the sidebar (phase 3)."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialogButtonBox

import tests.test_ui as ui_tests
from document_search.config.saved_searches import SavedSearches
from document_search.ui.criteria_dialog import CriteriaDialog, LAST_DAYS
from tests.test_client import hit, page
from tests.test_saved_requests_0112 import EXPECTED, FIXTURES


def files(*specs):
    """Hits with extension, size and modification time."""
    rows = []
    for name, extension, size in specs:
        payload = hit(name, "/home/Drive/" + name)
        payload.update(
            SYNOMDExtension=extension,
            SYNOMDFSSize=size,
            SYNOMDContentModificationDate=1700000000,
        )
        rows.append(payload)
    return rows


def pages(rows):
    """First page holds two hits (page_size of the fixture), then up to 100."""
    total = len(rows)
    return [page(rows[:2], total)] + ([page(rows[2:], total)] if rows[2:] else [])


class ChipTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    # Reuse the window fixture without collecting UiTests a second time.
    setUp = ui_tests.UiTests.setUp
    tearDown = ui_tests.UiTests.tearDown
    wait = ui_tests.UiTests.wait

    def search(self, text="Rechnung", responses=None):
        self.transport.responses = responses or [page([hit()])]
        self.window.search_input.setText(text)
        QTest.mouseClick(self.window.search_button, Qt.MouseButton.LeftButton)
        self.wait(lambda: not self.window.jobs and not self.window.prefetch_pending, 30)

    def chips(self):
        return [chip for chip in self.window.chip_bar.chips]

    def accept_next_dialog(self, change=None):
        failures = []

        def run():
            dialog = self.app.activeModalWidget()
            try:
                self.assertIsInstance(dialog, CriteriaDialog)
                if change:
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

    def test_add_edit_remove_chip_and_draft_state(self):
        self.search()
        self.window.stalled_offset = 1  # incomplete set: no local fast path
        def endings(dialog):
            # "Dateityp" starts with Synology's categories; endings are second.
            combo = dialog.rows()[0].operator
            combo.setCurrentIndex(combo.findData("exact"))
            dialog.rows()[0].value.editor.setText("pdf, docx")

        failures = self.accept_next_dialog(endings)
        self.window.add_filter("SYNOMDExtension")
        self.assertFalse(failures, failures)
        self.assertEqual([c.item.text for c in self.chips()], ["Extension: pdf, docx"])
        self.assertEqual(self.window.search_button.text(), 'Search again' if self.window.search_bar.compact else 'Update search')
        failures = self.accept_next_dialog(
            lambda d: d.rows()[0].value.editor.setText("odt")
        )
        QTest.mouseClick(self.chips()[0].label, Qt.MouseButton.LeftButton)
        self.assertFalse(failures, failures)
        self.assertEqual(self.chips()[0].item.text, "Extension: odt")
        QTest.mouseClick(self.chips()[0].remove, Qt.MouseButton.LeftButton)
        self.assertEqual(self.chips(), [])
        self.assertEqual(self.window.search_button.text(), 'Search')

    def test_keyboard_on_chip_edits_and_deletes(self):
        self.window.nas_filters.add(
            dict(field="SYNOMDAuthors", operator="contains", value="Müller", end="")
        )
        chip = self.chips()[0]
        self.assertEqual(chip.focusPolicy(), Qt.FocusPolicy.StrongFocus)
        failures = self.accept_next_dialog()
        QTest.keyClick(chip, Qt.Key.Key_Return)
        self.assertFalse(failures, failures)
        QTest.keyClick(self.chips()[0], Qt.Key.Key_Delete)
        self.assertEqual(self.window.nas_filters.extra_criteria, ())

    def test_hit_type_is_one_normal_chip(self):
        bar = self.window.chip_bar
        self.assertFalse(hasattr(bar, 'kind_button'))
        self.window.nas_filters.set_kind('files')
        self.assertEqual(self.window.prepared_query().kind, 'files')
        self.assertEqual([c.item.text for c in self.chips()], ['Result type: Files'])
        self.assertFalse(hasattr(self.window.filters, 'kind') and self.window.filters.kind.isVisible())

    def test_field_picker_groups_and_search(self):
        picker = self.window.chip_bar.field_menu
        from document_search.ui.filter_picker import group_headings
        headings = group_headings()
        names = [headings[key] for key, _ in picker.candidates()]
        self.assertEqual(names, ['General', 'Document', 'Photo', 'Audio/Video', 'Synology Drive', 'Synology Photos'])
        picker.search.setText('camera')
        visible = [button.caption for button in picker.options]
        self.assertEqual(visible, ['Camera', 'Camera model'])
        # Task 43 D1, 6b: German words find the same fields in every interface language.
        picker.search.setText('kamera')
        self.assertEqual([button.caption for button in picker.options], ['Camera', 'Camera model'])
        self.assertEqual(picker.all_button.text(),'Edit all …')

    def test_operator_menu_offers_meanings_and_marks_status(self):
        dialog = CriteriaDialog(
            [dict(field="SYNOMDFSSize", operator="atleast", value="1024", end="")],
            single=True,
        )
        combo = dialog.rows()[0].operator
        labels = [combo.itemText(i) for i in range(combo.count())]
        # Live confirmed on 17.10.2026: no marker.
        self.assertEqual(labels, ["about (±5 %)", "between", "not between", "at least", "at most"])
        self.assertNotIn("synology_greater", [combo.itemData(i) for i in range(combo.count())])
        aperture = CriteriaDialog(
            [dict(field="SYNOMDAperture", operator="atleast", value="2.8", end="")],
            single=True,
        )
        combo = aperture.rows()[0].operator
        marks = [combo.itemText(i) for i in range(combo.count())]
        self.assertEqual(marks[0], "is")
        self.assertIn("Stored: At least · refuted", marks)
        self.assertFalse(aperture.status_hint.isHidden())
        aperture.reject()
        dialog.reject()
        dialog = CriteriaDialog(
            [dict(field="SYNOMDFSSize", operator="atleast", value="1024", end="")],
            single=True,
            technical=True,
        )
        combo = dialog.rows()[0].operator
        self.assertIn("synology_greater", [combo.itemData(i) for i in range(combo.count())])
        self.assertEqual(dialog.values()[0]["value"], "1024")
        dialog.reject()
        text = CriteriaDialog(
            [dict(field="SYNOMDAperture", operator="synology_less", value="f/2.8", end="")]
        )
        combo = text.rows()[0].operator
        position = combo.findData("synology_less")
        self.assertIn("· refuted", combo.itemText(position))
        self.assertIn("as text", combo.itemData(position, Qt.ItemDataRole.ToolTipRole))
        text.reject()
        # Refuted variants are offered only to a condition that already uses them.
        fresh = CriteriaDialog(
            [dict(field="SYNOMDAperture", operator="synology", value="f/2.8", end="")],
            technical=True,
        )
        combo = fresh.rows()[0].operator
        offered = [combo.itemData(i) for i in range(combo.count())]
        self.assertIn("synology", offered)
        for refuted in ("atleast", "exact", "synology_less", "synology_greater"):
            self.assertNotIn(refuted, offered)
        fresh.reject()

    def test_last_days_round_trip(self):
        dialog = CriteriaDialog(
            [dict(field="SYNOMDContentModificationDate", operator="atleast", value="2024-01-01", end="")],
            single=True,
        )
        combo = dialog.rows()[0].operator
        combo.setCurrentIndex(combo.findData(LAST_DAYS))
        dialog.rows()[0].value.editor.setValue(14)
        self.assertEqual(
            dialog.values()[0],
            dict(field="SYNOMDContentModificationDate", operator="range", value="", end="", relative_days="14"),
        )
        dialog.reject()
        again = CriteriaDialog([dialog.values()[0]], single=True)
        self.assertEqual(again.rows()[0].operator.currentData(), LAST_DAYS)
        self.assertEqual(again.values()[0]["relative_days"], "14")
        again.reject()

    def test_narrower_filter_on_complete_set_remains_a_draft_until_search(self):
        rows = files(("A.pdf", "pdf", 1000), ("B.docx", "docx", 2000), ("C.pdf", "pdf", 3000))
        self.search(responses=pages(rows))
        before = len(self.transport.requests)
        active = self.window.search_state.active
        self.window.nas_filters.add(dict(field="SYNOMDExtension", operator="exact", value="pdf", end=""))
        QTest.qWait(100)
        self.assertEqual(self.window.proxy.rowCount(), 3)
        self.assertEqual(len(self.transport.requests), before)
        self.assertEqual(self.window.search_state.active, active)
        self.assertTrue(self.window.search_state.dirty)
        self.assertIsNone(self.window.proxy.nas_predicate)

    def test_only_explicit_search_replaces_results_after_filter_changes(self):
        rows = files(("A.pdf", "pdf", 1000), ("B.docx", "docx", 2000))
        self.search(responses=pages(rows))
        extra = files(("Z.pdf", "pdf", 5))[0]
        self.window.nas_filters.add(dict(field="SYNOMDExtension", operator="exact", value="pdf", end=""))
        self.assertEqual(self.window.proxy.rowCount(), 2)
        self.search(responses=pages([rows[0],extra]))
        self.assertEqual(sorted(h.name for h,p in self.window.model.rows), ["A.pdf","Z.pdf"])
        self.assertFalse(self.window.search_state.dirty)

    def test_loosened_filter_or_unknown_operator_triggers_normal_search_only(self):
        rows = files(("A.pdf", "pdf", 1000))
        self.window.nas_filters.add(
            dict(field="SYNOMDExtension", operator="exact", value="pdf", end="")
        )
        self.search(responses=pages(rows))
        before = len(self.transport.requests)
        self.window.nas_filters.remove_at(0)  # looser: needs the NAS
        self.assertIsNone(self.window.proxy.nas_predicate)
        self.assertTrue(self.window.search_state.dirty)
        self.assertEqual(len(self.transport.requests), before)
        self.window.nas_filters.add(
            dict(field="SYNOMDTitle", operator="not", value="x", end="")
        )  # open status and an exclusion: never local
        self.assertIsNone(self.window.proxy.nas_predicate)
        self.assertTrue(self.window.search_state.dirty)

    def test_grouping_on_complete_set_asks_the_nas_without_error(self):
        rows = files(("A.pdf", "pdf", 1000), ("B.docx", "docx", 2000))
        for value in ("pdf", "docx"):
            self.window.nas_filters.add(
                dict(field="SYNOMDExtension", operator="exact", value=value, end="")
            )
        self.search(responses=pages(rows[:1]))
        self.assertTrue(self.window.loaded_completely())
        self.assertTrue(self.window.nas_filters.group([0, 1]))  # raised KeyError before
        self.assertIsNone(self.window.proxy.nas_predicate)
        self.assertTrue(self.window.search_state.dirty)
        self.assertEqual(self.window.search_button.text(), 'Search again' if self.window.search_bar.compact else 'Update search')

    def test_incomplete_set_is_never_narrowed_locally(self):
        rows = files(("A.pdf", "pdf", 1000), ("B.doc", "doc", 1))
        self.search(responses=[page(rows, 10)])
        self.window.stalled_offset = 2
        self.window.nas_filters.add(
            dict(field="SYNOMDExtension", operator="exact", value="pdf", end="")
        )
        self.assertIsNone(self.window.proxy.nas_predicate)
        self.assertTrue(self.window.search_state.dirty)

    def test_sidebar_has_no_setting_that_exists_as_chip(self):
        panel = self.window.filters
        self.assertFalse(hasattr(panel, "legacy_widgets"))
        self.assertFalse(panel.extra.body.isVisible())
        self.assertEqual(panel.pane_header.title.text(), 'Result filters')
        self.assertIs(panel.reset_button.parentWidget(), panel.pane_header)

    def test_facet_can_become_a_nas_chip(self):
        panel = self.window.filters
        panel.adopt_facet("category", "categories", "tables")
        item = dict(self.window.nas_filters.extra_criteria[0])
        self.assertEqual(item["field"], "SYNOMDExtension")
        self.assertIn("xlsx", item["value"])
        panel.adopt_facet("category", "categories", "directories")
        self.assertEqual(self.window.nas_filters.kind, "directories")

    def test_advanced_local_filters_have_editors_and_do_not_become_nas_filters(self):
        from document_search.search.result_filters import ResultFilters
        self.window.filters.restore(ResultFilters(name_all="rechnung", min_kb=10))
        self.window.filters.extra.set_expanded(True)
        self.assertEqual(self.window.filters.name_all.text(), "rechnung")
        self.assertEqual(self.window.filters.values().min_bytes, 10240)
        self.assertEqual(self.window.nas_filters.extra_criteria, ())
        self.assertEqual(self.transport.requests, [])

    def test_saved_search_from_0112_gives_same_chips_and_request(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, True)
        store = SavedSearches(folder / "saved-searches.json")
        shutil.copy(FIXTURES / "saved-searches-0112.json", store.path)
        for name, entry in store.documents().items():
            with self.subTest(name=name):
                from document_search.search.nas_query import NasQuery

                query = NasQuery.from_dict(entry["nas_query"])
                self.transport.requests.clear()
                self.transport.responses = [page([hit()])] * 4
                self.window.load_saved_search(entry, execute=False)
                expected = [i.text for i in query.summary_items()]
                self.assertEqual([c.item.text for c in self.chips()], expected)
                self.window.start_search()
                self.wait(lambda: not self.window.jobs and not self.window.prefetch_pending, 10)
                sent = self.transport.requests[0]
                self.assertEqual({k: sent[k] for k in EXPECTED[name]}, EXPECTED[name])

    def test_controls_fit_their_size_hint_at_any_scale(self):
        self.window.resize(900, 600)
        for condition in (
            dict(field="SYNOMDExtension", operator="exact", value="pdf, docx, xlsx", end=""),
            dict(field="SYNOMDContentModificationDate", operator="atleast", value="2024-01-01", end=""),
            dict(field="SYNOMDAuthors", operator="contains", value="Müller-Lüdenscheidt", end=""),
            dict(field="SYNOMDTitle", operator="contains", value="Jahresabschluss", end=""),
            dict(field="SYNOMDFSSize", operator="range", value="1024", end="2048"),
        ):
            self.window.nas_filters.add(condition)
        self.window.search_input.setText("Urlaub AND (Beispielland OR Musterland) 2024")
        self.window.update_interpretation()
        self.app.processEvents()
        for chip in self.chips():
            if chip.isVisible():
                self.assertGreaterEqual(chip.width(), chip.sizeHint().width(), chip.item.text)
        bar = self.window.chip_bar
        self.assertTrue(bar.expand_button.isVisible() or all(c.isVisible() for c in self.chips()))
        for widget in (bar.add_button, self.window.saved_button,
                       self.window.mode, self.window.search_button):
            self.assertGreaterEqual(widget.width(), widget.sizeHint().width(), widget)
        sentence = self.window.search_bar.interpretation
        notice = self.window.slow_query_notice
        self.assertLessEqual(sentence.height(), sentence.maximumHeight())
        self.assertLessEqual(notice.height(), notice.maximumHeight())
        self.assertFalse(notice.toolTip())
        # Teil R7 (Entwurf 0452c, E): Wörter werden nie gekürzt; höchstens zwei Zeilen, der ganze
        # Satz steht dann im Tooltip.
        self.assertFalse(sentence.elided())  # die Formel passt; gekürzt wird nur der gedämpfte Rest
        # Auftrag 44 O2: Formel, Wörter bleiben anklickbar.
        self.assertEqual([link.text_value() for link in sentence.links()], ['Urlaub', 'Beispielland', 'Musterland', '2024'])
        self.assertEqual(sentence.full_text(), 'Urlaub · OR(Beispielland; Musterland) · 2024')
        self.assertTrue(sentence.scope.toolTip() or sentence.label.toolTip() or sentence.scope.isVisible())


def QtToolButton():
    from PySide6.QtWidgets import QToolButton

    return QToolButton


if __name__ == "__main__":
    unittest.main()
