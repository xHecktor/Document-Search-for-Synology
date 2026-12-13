"""Existing filter UI, storage and worker regressions; entirely synthetic NAS."""

import json
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

from PySide6.QtCore import Qt, QPoint
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialogButtonBox

from document_search.errors import ConfigurationError
from document_search.search.criteria import compile_criteria
from document_search.search.nas_query import NasQuery
from document_search.ui.criteria_dialog import CriteriaDialog
from document_search.ui.nas_query_dialog import NasQueryDialog
from document_search.ui.nas_filters import NasFilterState
from tests.test_negation import condition, PDF, DOCX, OWNER, GROUP


class NegationUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def dialog(self, conditions):
        dialog = NasQueryDialog(NasQuery(text="Urlaub", extra_criteria=conditions), directory={"users": [("Erika", 1034)], "groups": [("Familie", 100)]})
        dialog.show()
        self.app.processEvents()
        self.addCleanup(dialog.close)
        return dialog

    def test_operator_switch_multi_endings_identity_choice_and_rating(self):
        dialog = self.dialog([dict(PDF, value="pdf, docx"), OWNER, condition("SYNOMDStarRating", "5", "synology")])
        for row in dialog.rows():
            index = row.operator.findData("is_not")
            self.assertGreaterEqual(index, 0)
            self.assertIn("ist nicht", row.operator.itemText(index))
            row.operator.setCurrentIndex(index)
        self.assertEqual([c["operator"] for c in dialog.conditions()], ["is_not"]*3)
        self.assertEqual(dialog.rows()[0].value.text(), "pdf, docx")
        identity = dialog.rows()[1].value.editor
        self.assertFalse(identity.isEditable())
        self.assertEqual(identity.currentText(), "Erika")
        dialog.refresh_directory({"users": [("Erika neu", 1034), ("Ben", 1035)]})
        self.assertEqual(identity.currentText(), "Erika neu")
        identity.setCurrentIndex(identity.findData("1035"))
        self.assertEqual(dialog.rows()[1].condition()["value"], "1035")
        self.assertFalse(dialog.rows()[2].value.editor.isEditable())
        self.assertEqual(dialog.rows()[2].value.text(), "5")
        self.assertEqual(dialog.query().criteria()[0]["value"], "* && !(pdf OR docx)")

    def test_group_toggle_native_preview_and_undo_redo_keep_meaning(self):
        dialog = self.dialog([{"group": [PDF, OWNER]}, GROUP])
        group = dialog.entries()[0]
        self.assertTrue(group.exclude.isEnabled())
        QTest.mouseClick(group.exclude, Qt.MouseButton.LeftButton, pos=QPoint(8, group.exclude.height()//2))
        self.assertTrue(group.negated)
        self.assertIn("Keine davon", group.title.text())
        self.assertIn("NICHT", dialog.interaction.summary.full_text)
        dialog.switch_view(1)
        sent = json.loads(dialog.native_preview.toPlainText())
        self.assertEqual(sent, dialog.query().criteria())
        self.assertEqual(len(sent), 3)
        self.assertNotIn("compound", sent[0])
        dialog.interaction.undo()
        self.assertNotIn("negated", dialog.conditions()[0])
        dialog.interaction.redo()
        self.assertTrue(dialog.conditions()[0]["negated"])

    def test_unsupported_group_is_disabled_with_reason_and_edit_never_unchecks_exclusion(self):
        bad = condition("SYNOMDTitle", "Text", "contains")
        dialog = self.dialog([{"group": [PDF, bad]}])
        group = dialog.entries()[0]
        self.assertFalse(group.exclude.isEnabled())
        self.assertIn("belegt", group.exclude.toolTip())
        valid = self.dialog([{"group": [PDF, OWNER], "negated": True}])
        group = valid.entries()[0]
        row = group.rows()[1]
        row.field.setCurrentIndex(row.field.findData("SYNOMDTitle"))
        self.assertTrue(group.negated)
        self.assertTrue(group.exclude.isChecked())
        self.assertTrue(group.exclude.isEnabled())  # can explicitly turn it off
        with self.assertRaises(ConfigurationError):
            valid.query()
        with patch("document_search.ui.message_dialog.MessageBox.warning") as warning:
            valid.validate()
            warning.assert_called_once()
        self.assertEqual(valid.result(), 0)

    def test_toggled_off_exclusion_writes_no_flag(self):
        dialog = self.dialog([{"group": [PDF, OWNER]}])
        group = dialog.entries()[0]
        group.exclude.setChecked(True)
        self.assertIs(dialog.conditions()[0]["negated"], True)
        group.exclude.setChecked(False)
        self.assertNotIn("negated", dialog.conditions()[0])

    def test_loaded_excluded_group_roundtrip_removal_dissolve_and_structure_undo(self):
        conditions = [{"group": [PDF, OWNER], "negated": True}, {"group": [GROUP, DOCX], "negated": False}]
        dialog = self.dialog(conditions)
        # A false flag is normalized away so 0.18 and older can still load it.
        normalized = [conditions[0], {"group": [GROUP, DOCX]}]
        self.assertEqual(list(dialog.conditions()), normalized)
        before = dialog.query().criteria()
        group = dialog.entries()[0]
        dialog.interaction.remove(group.rows()[0])
        self.assertEqual(dialog.conditions()[0], condition("SYNOMDOwnerUserID", "1034"))
        dialog.interaction.undo()
        self.assertEqual(list(dialog.conditions()), normalized)
        dialog.interaction.dissolve(dialog.entries()[0])
        self.assertEqual(dialog.query().criteria(), before)
        self.assertEqual(dialog.conditions()[0]["operator"], "is_not")
        dialog.interaction.undo()
        self.assertEqual(list(dialog.conditions()), normalized)
        dialog.interaction.move(dialog.entries()[0].structure_key, None, 2)
        self.assertTrue(dialog.conditions()[1]["negated"])
        dialog.interaction.clear()
        self.assertEqual(dialog.conditions(), ())
        dialog.interaction.undo()
        self.assertTrue(dialog.conditions()[1]["negated"])
        reopened = self.dialog(dialog.conditions())
        self.assertEqual(reopened.query().criteria(), dialog.query().criteria())

    def test_new_group_support_and_chip_ungroup_preserve_exclusions(self):
        dialog = self.dialog([])
        group = dialog.interaction.add_group([PDF, OWNER])
        self.assertTrue(group.exclude.isEnabled())
        group.exclude.setChecked(True)
        state = NasFilterState()
        state.restore(dialog.query())
        before = state.values("Urlaub", "all").criteria()
        state.ungroup(0)
        self.assertEqual(state.values("Urlaub", "all").criteria(), before)
        self.assertEqual([c["operator"] for c in state.extra_criteria], ["is_not", "is_not"])

    def test_excluded_group_dissolves_at_the_editor_row_limit(self):
        dialog = self.dialog([{"group": [PDF, OWNER], "negated": True}] + [PDF]*62)
        before = dialog.query().criteria()
        dialog.interaction.dissolve(dialog.entries()[0])
        self.assertEqual(len(dialog.rows()), 64)
        self.assertEqual(dialog.query().criteria(), before)
        dialog.interaction.undo()
        self.assertTrue(dialog.conditions()[0]["negated"])

    def test_small_work_area_with_large_font_keeps_group_controls_and_apply_reachable(self):
        from PySide6.QtCore import QRect
        font = self.app.font()
        large = self.app.font()
        large.setPointSize(14)
        self.app.setFont(large)
        self.addCleanup(lambda: self.app.setFont(font))
        with patch("document_search.ui.criteria_dialog.available_geometry", return_value=QRect(0, 0, 640, 360)):
            dialog = self.dialog([{"group": [PDF, OWNER], "negated": True}, condition("SYNOMDStarRating", "5")])
        self.assertLessEqual(dialog.width(), 640)
        self.assertLessEqual(dialog.height(), 360)
        self.assertEqual(dialog.status_scroll.toolTip(), dialog.status_hint.text())
        self.assertLessEqual(dialog.status_scroll.height(), dialog.status_hint.fontMetrics().lineSpacing() + 8)
        self.assertLessEqual(dialog.interaction.summary.scroll.height(),dialog.interaction.summary.fontMetrics().lineSpacing()+2*dialog.interaction.summary.scroll.frameWidth())
        self.assertEqual(dialog.interaction.summary.full.text(),dialog.interaction.summary.full_text)
        button = dialog.buttons.button(QDialogButtonBox.StandardButton.Apply)
        self.assertLessEqual(button.mapTo(dialog, button.rect().bottomRight()).y(), dialog.height())
        group = dialog.entries()[0]
        dialog.scroll.ensureWidgetVisible(group.exclude)
        self.app.processEvents()
        self.assertTrue(group.exclude.isVisibleTo(dialog))
        self.assertGreaterEqual(dialog.scroll.viewport().height(), group.exclude.height())
        top = group.exclude.mapTo(dialog.scroll.viewport(), QPoint(0, 0))
        self.assertGreaterEqual(top.y(), 0)
        self.assertLessEqual(top.y() + group.exclude.height(), dialog.scroll.viewport().height())
        self.assertGreaterEqual(group.exclude.width(), group.exclude.sizeHint().width())

    def test_saved_search_overview_contains_complete_parameters_and_loads_without_search(self):
        from document_search.config.saved_searches import SavedSearches
        from document_search.search.result_filters import ResultFilters
        from document_search.ui.saved_search_dialog import SavedSearchDialog
        query = NasQuery(text="Urlaub Sommer", mode="name", expand=True, exact_terms=["Sommer"], extra_criteria=[{"group": [PDF, OWNER], "negated": True}, condition("SYNOMDExposureTimeString", "1/17 sec.")])
        with tempfile.TemporaryDirectory() as folder:
            store = SavedSearches(Path(folder)/"searches.json")
            store.save_query("Test", query, ResultFilters())
            dialog = SavedSearchDialog(store, query, ResultFilters())
            self.addCleanup(dialog.close)
            dialog.list.setCurrentRow(0)
            text = dialog.table.item(0,1).toolTip()
            for phrase in ("Urlaub", "Nur Name", "Ähnliche Begriffe: Ja", "Sommer", "ODER-Gruppe ausschließen", "ist nicht", "1/17 sec."):
                self.assertIn(phrase, text)
            loaded = []
            dialog.load_requested.connect(loaded.append)
            dialog.load()
            self.assertEqual(NasQuery.from_dict(loaded[0]["nas_query"]), query)


class NegationSearchUiTests(unittest.TestCase):
    # Existing full application fixture: worker threads and in-memory transport.
    from tests.test_ui import UiTests as _Ui
    setUpClass = classmethod(lambda cls: setattr(cls, "app", QApplication.instance() or QApplication([])))
    setUp = _Ui.setUp
    tearDown = _Ui.tearDown
    wait = _Ui.wait

    def test_empty_word_guard_and_expanded_limit_show_actionable_errors_without_requests(self):
        self.window.nas_filters.add(condition("SYNOMDStarRating", "5"))
        self.window.search_input.clear()
        self.window.start_search()
        self.assertIn("Suchbegriff", self.window.status.text())
        self.assertIn("Ausschlüsse", self.window.status.text())
        self.assertEqual(self.transport.requests, [])
        self.window.nas_filters.set_conditions([{"group": [PDF]*8, "negated": True}]*9)
        self.window.search_input.setText("Urlaub")
        self.window.start_search()
        self.assertIn("66 Suchfilter", self.window.status.text())
        self.assertEqual(self.transport.requests, [])

    def test_search_timeout_and_count_timeout_never_claim_zero_hits(self):
        from tests.test_client import page, hit
        self.window.nas_filters.add(condition())
        self.window.search_input.setText("Urlaub")
        self.transport.responses = [page([hit()], 5320)]
        self.window.start_search()
        self.wait(lambda: self.window.fetch_id is None)
        # Exercise the same terminal worker slots as transport timeout/session errors.
        self.window.count_id = 901
        self.window.count_state = "pending"
        self.window.failed(901, "native_counts", "Zählung: Zeitüberschreitung", False)
        self.assertEqual(self.window.count_state, "unavailable")
        self.assertIsNone(self.window.native_counts)
        self.assertIn("unbekannt", self.window.result_status.summary.text())
        self.window.fetch_id = 902
        self.window.fetch_offset = 1
        self.window.failed(902, "fetch", "Suche: Zeitüberschreitung", False)
        self.assertTrue(self.window.paused)
        self.assertEqual(self.window.stalled_offset, 1)
        self.assertIn("Zeitüberschreitung", self.window.status.text())
        self.assertEqual(self.window.model.rowCount(), 1)
        self.assertNotIn('0 results', self.window.result_status.summary.text())


class NegationBackend:
    """Visible end at 2, technical index total 5320; no live data or sockets."""
    def __init__(self, fault=""):
        import threading
        self.fault = fault
        self.requests, self.count_requests = [], []
        self.started, self.release = threading.Event(), threading.Event()

    def post(self, values):
        from document_search.errors import TransportError
        from tests.test_client import hit, page
        if values.get("api") == "SYNO.API.Info":
            return dict(success=True, data={})
        if values["api"].endswith(".Indicate"):
            self.count_requests.append(dict(values))
            if self.fault == "count_timeout":
                raise TransportError("Zählung: Zeitüberschreitung", kind="timeout")
            return dict(success=True, data=dict(file=2, document=2, image=0, audio=0, video=0))
        self.requests.append(dict(values))
        if self.fault == "search_timeout":
            raise TransportError("Suche: Zeitüberschreitung", kind="timeout")
        if self.fault == "slow":
            self.started.set()
            self.release.wait(5)
        offset = json.loads(values["from"])
        return page([hit("A.docx", "/home/Drive/A.docx"), hit("B.docx", "/home/Drive/B.docx")] if offset == 0 else [], 5320)


class NegationWorkerTests(unittest.TestCase):
    from tests.test_ui import UiTests as _Ui
    setUpClass = classmethod(lambda cls: setattr(cls, "app", QApplication.instance() or QApplication([])))
    setUp = _Ui.setUp
    tearDown = _Ui.tearDown
    wait = _Ui.wait

    def start(self, fault=""):
        self.transport = NegationBackend(fault)
        self.addCleanup(self.transport.release.set)
        self.window.nas_filters.set_conditions([{"group": [PDF, OWNER], "negated": True}])
        self.window.search_input.setText("Urlaub")
        self.window.start_search()

    def test_search_and_indicate_share_expanded_criteria_and_reach_visible_end(self):
        self.start()
        self.wait_for_search()
        expected = compile_criteria([{"group": [PDF, OWNER], "negated": True}])
        self.assertEqual(json.loads(self.transport.count_requests[0]["criteria_list"]), expected)
        for request in self.transport.requests:
            self.assertEqual(json.loads(request["criteria_list"]), expected)
        self.assertEqual([json.loads(r["from"]) for r in self.transport.requests], [0, 2, 2])
        self.assertEqual(self.window.native_counts.file, 2)
        self.assertEqual(self.window.last_results.page.total, 5320)
        self.assertEqual(self.window.end_state, "observed")
        self.assertEqual(self.window.model.rowCount(), 2)

    def test_actual_worker_search_timeout_is_error_not_zero_result(self):
        self.start("search_timeout")
        self.wait_for_search()
        self.assertTrue(self.window.paused)
        self.assertIn("Zeitüberschreitung", self.window.status.text())
        self.assertNotEqual(self.window.end_state, "observed")
        self.assertIsNone(self.window.native_counts)
        self.assertNotIn('0 results', self.window.result_status.summary.text())

    def test_actual_worker_count_timeout_retains_hits_and_marks_unknown(self):
        self.start("count_timeout")
        self.wait_for_search()
        self.assertEqual(self.window.count_state, "unavailable")
        self.assertIn("Zeitüberschreitung", self.window.count_error)
        self.assertIn("unbekannt", self.window.result_status.summary.text())
        self.assertEqual(self.window.model.rowCount(), 2)
        self.assertIsNone(self.window.native_counts)

    def test_slow_negative_search_stays_responsive_and_can_be_cancelled(self):
        from PySide6.QtCore import QTimer
        self.start("slow")
        self.wait(self.transport.started.is_set)
        heartbeat = []
        QTimer.singleShot(0, lambda: heartbeat.append(True))
        self.wait(lambda: bool(heartbeat))
        self.assertTrue(self.window.search_button.isEnabled())
        self.window.cancel()
        self.transport.release.set()
        self.wait_for_search()
        self.assertTrue(self.window.paused)
        self.assertIsNone(self.window.native_counts)
        self.assertNotEqual(self.window.end_state, "observed")

    def wait_for_search(self):
        window = self.window
        self.wait(lambda: not window.jobs and not window.prefetch_pending,
                  state=lambda: f'jobs={len(window.jobs)}, prefetch_pending={window.prefetch_pending}, '
                                f'count_state={window.count_state}')
