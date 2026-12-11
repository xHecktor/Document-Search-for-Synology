"""Completion acceptance with counted synthetic transport; never connects to a NAS."""
from dataclasses import replace
import unittest
from unittest.mock import patch

from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox
from document_search.ui.message_dialog import MessageBox as QMessageBox

from document_search.config.saved_searches import SavedSearches
from document_search.errors import ConfigurationError
from document_search.search.nas_query import NasQuery
from document_search.search.result_filters import ResultFilters
from document_search.ui.main_window import MainWindow
from tests import test_ui
from tests.test_client import hit, page


def definition():
    condition = dict(field="SYNOMDExtension", operator="exact", value="pdf", end="")
    query = NasQuery(text="synthetic invoice", mode="content", expand=True, where="folder",
                     exact_terms=("Alice",), extra_criteria=({"group": [
                         condition, dict(condition, value="docx")]},))
    local = ResultFilters(kind="files", extensions="docx, pdf", share_prefix="/home",
                          name_all="invoice", name_any="Alice", name_none="draft",
                          min_kb=1, max_kb=2048, date_from="2024-01-01", date_to="2026-12-31",
                          created_from="2023-01-01", created_to="2026-10-20",
                          match_source="content", categories=(), availability="online",
                          shares=("home",), folders=("/home/Drive",), text="2026", original_only=True)
    return query, local


class CompletionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    setUp = test_ui.UiTests.setUp
    tearDown = test_ui.UiTests.tearDown
    wait = test_ui.UiTests.wait

    def test_editing_loaded_search_counts_no_transport_calls_until_explicit_start(self):
        w = self.window
        self.transport.responses = [page([hit()])]
        w.search_input.setText("original")
        w.start_search()
        self.wait(lambda: not w.jobs and not w.prefetch_pending, 10)
        self.assertEqual(w.end_state, "observed")
        requests = (len(self.transport.requests), len(self.transport.count_requests), len(self.transport.end_probes))
        active = w.search_state.active
        conditions = [dict(field="SYNOMDTitle", operator="contains", value=v, end="") for v in ("A", "B", "C")]
        w.search_input.setText("changed")
        w.nas_filters.set_conditions(conditions)
        w.nas_filters.replace_at(0, dict(conditions[0], value="edited"))
        self.assertTrue(w.nas_filters.group((0, 1)))
        w.nas_filters.ungroup(0)
        w.nas_filters.set_conditions(tuple(reversed(w.nas_filters.extra_criteria)))
        w.nas_filters.remove_at(0)
        w.chip_bar.toggle_expanded()
        w.filters.text.setText("local narrowing")
        QTest.qWait(600)
        self.wait(lambda: not w.jobs)
        self.assertEqual(requests, (len(self.transport.requests), len(self.transport.count_requests), len(self.transport.end_probes)))
        self.assertEqual(w.search_state.active, active)
        self.assertTrue(w.search_state.dirty)
        self.transport.responses = [page([hit("New.pdf")])]
        w.start_search()
        self.wait(lambda: not w.jobs and not w.prefetch_pending, 10)
        self.assertGreater(len(self.transport.requests), requests[0])
        self.assertEqual(w.search_state.active.query, w.prepared_query())

    def test_saved_complete_state_survives_window_restart_without_requests(self):
        w = self.window
        query, local = definition()
        w.saved_store.save_query("Complete", query, local)
        path = w.saved_store.path
        before = path.read_bytes()
        # A fresh store and window exercise persistence, not an in-memory cache.
        w.close()
        self.window = MainWindow(self.config, w.settings_store, service=self.service)
        w = self.window
        w.show()
        entry = SavedSearches(path).documents()["Complete"]
        w.load_saved_search(entry, execute=True, name="Complete")
        self.assertEqual(w.prepared_query(), query)
        self.assertEqual(w.filters.values(), local)
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(self.transport.requests, [])
        self.assertNotIn("*", w.saved_button.text())
        w.search_input.setText("changed")
        self.assertIn("*", w.saved_button.text())
        w.search_input.setText(query.text)
        self.assertNotIn("*", w.saved_button.text())

    def test_loading_saved_draft_does_not_relabel_existing_results_as_new_search(self):
        w = self.window
        self.transport.responses = [page([hit()])]
        w.search_input.setText("executed")
        w.start_search()
        self.wait(lambda: not w.jobs and not w.prefetch_pending, 10)
        active = w.search_state.active
        rows = tuple(w.model.rows)
        count = len(self.transport.requests)
        query, local = definition()
        w.saved_store.save_query("Different", query, local)
        w.load_saved_search(w.saved_store.documents()["Different"], name="Different")
        self.assertEqual(w.search_state.active, active)
        self.assertEqual(tuple(w.model.rows), rows)
        self.assertTrue(w.search_state.dirty)
        self.assertEqual(len(self.transport.requests), count)

    def test_explicit_saved_update_runs_directly_and_restores_clean_state(self):
        w = self.window
        query, local = definition()
        w.saved_store.save_query("Complete", query, local)
        w.load_saved_search(w.saved_store.documents()["Complete"], name="Complete")
        before = w.saved_store.path.read_bytes()
        with self.assertRaises(ConfigurationError):
            w.saved_store.save_query("Complete", replace(query, text="accidental"), local)
        self.assertEqual(w.saved_store.path.read_bytes(), before)
        w.search_input.setText("explicit update")
        with patch("document_search.ui.main.query_bar.MessageBox.question", side_effect=AssertionError('The update action is explicit')):
            w.update_saved_search()
        self.assertIn("Suche aktualisiert",w.status.text())
        updated = SavedSearches(w.saved_store.path).documents()["Complete"]
        self.assertEqual(updated["nas_query"]["text"], "explicit update")
        self.assertEqual(ResultFilters.from_dict(updated["result_filters"]), local)
        self.assertNotIn("*", w.saved_button.text())
        self.assertEqual(self.transport.requests, [])

    def test_update_notification_opens_the_shared_dialog_without_installing(self):
        w = self.window
        w.update_checker = lambda: ("available", "99.0.0")
        w.show_update_state("available", "99.0.0")
        with patch.object(w, "check_updates"), patch("document_search.updates.restart_for_update") as install:
            from PySide6.QtGui import QAction
            actions = w.findChildren(QAction)
            next(action for action in actions if "Nach Updates suchen" in action.text()).trigger()
            dialog = w.update_dialog
            self.assertTrue(dialog.isVisible())
            w.open_update_dialog()
            self.assertIs(w.update_dialog, dialog)
            self.assertTrue(dialog.install.isEnabled())
            install.assert_not_called()
            dialog.close()

    def test_window_state_changes_preserve_draft_and_keyboard_search_focus(self):
        from PySide6.QtCore import Qt

        w = self.window
        query, local = definition()
        w.saved_store.save_query("Complete", query, local)
        w.load_saved_search(w.saved_store.documents()["Complete"], name="Complete")
        for state in (w.showMinimized, w.showMaximized, w.showNormal):
            state()
            self.app.processEvents()
            self.assertEqual(w.prepared_query(), query)
            self.assertEqual(w.filters.values(), local)
        w.activateWindow()
        QTest.qWait(50)
        w.table.setFocus()
        QTest.keyClick(w, Qt.Key.Key_F, Qt.KeyboardModifier.ControlModifier)
        self.app.processEvents()
        self.assertTrue(w.search_input.hasFocus())
        self.assertEqual(self.transport.requests, [])
