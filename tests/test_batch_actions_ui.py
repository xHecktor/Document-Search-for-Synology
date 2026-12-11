"""Real Qt multi-selection and confirmed batch work; provider state is synthetic."""

from pathlib import Path
from types import SimpleNamespace
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from PySide6.QtCore import Qt, QEvent, QItemSelectionModel, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox
from document_search.ui.message_dialog import MessageBox as QMessageBox

from document_search.config.settings import Config, SettingsStore
from document_search.drive.paths import Availability, ResolvedPath
from document_search.errors import ConfigurationError
from document_search.preview.reader import Preview
from document_search.search.models import SearchHit, SearchPage
from document_search.search.service import SearchResults
from document_search.ui.demo import DemoService
from document_search.ui.main_window import MainWindow


class BatchActionsUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.config = Config()
        self.service = DemoService(self.config)
        self.calls = []
        self.local = set()
        self.release = threading.Event()
        def resolved(path):
            return ResolvedPath("C:\\Drive\\" + path.rsplit("/", 1)[1], True,
                                Availability.LOCAL if path in self.local else Availability.ONLINE)
        self.service.resolver = SimpleNamespace(resolve=resolved, validated=lambda path: (resolved(path), None))
        def prepare(hit, event):
            self.calls.append(("prepare", hit.name, threading.get_ident()))
            return SimpleNamespace(size=100, canonical_path=hit.share_path, fingerprint=(100, 1, 1, hit.name))
        def full(hit, request, event):
            self.calls.append(("full", hit.name, threading.get_ident()))
            self.local.add(hit.share_path)
            return Preview("text", "Vorschau " + hit.name)
        self.service.prepare_full_preview = prepare
        self.service.preview_full = full
        self.service.preview = lambda hit, event: Preview("text", "Automatisch " + hit.name,
                                                        online=hit.share_path not in self.local)
        self.service.open = lambda hit, containing_folder=False: (
            self.calls.append(("folder" if containing_folder else "open", hit.name, threading.get_ident())),
            resolved(hit.share_path))[1]
        self.service.reveal = lambda hits: self.calls.append(("folder", tuple(hit.name for hit in hits), threading.get_ident()))
        self.window = MainWindow(self.config, SettingsStore(Path(self.directory.name) / "settings.json"),
                                 service=self.service, demo=True)
        self.window.show()
        self.window.preview_button.setChecked(True)
        self.hits = tuple(SearchHit(name, "/test/" + name, "", False, size=100) for name in ("A.txt", "B.txt", "C.txt"))
        self.window.model.append(SearchResults(SearchPage(self.hits, 3, 0, 3),
                                               tuple(resolved(hit.share_path) for hit in self.hits), "synthetic", "all"))
        self.window.table.setCurrentIndex(self.window.proxy.index(0, 0))
        self.window.end_state = "observed"

    def wait(self, predicate):
        end = time.monotonic() + 6
        while not predicate() and time.monotonic() < end:
            self.app.processEvents()
            QTest.qWait(5)
        self.assertTrue(predicate(), "Qt action did not finish")

    def tearDown(self):
        self.release.set()
        self.window.batch.cancel()
        self.window.clear_preview()
        for task in self.window.jobs.values():
            task.cancelled.set()
        self.wait(lambda: not self.window.jobs)
        self.window.close()
        self.window.deleteLater()
        self.app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.app.processEvents()
        self.directory.cleanup()

    def select(self, rows):
        self.window.table.clearSelection()
        for row in rows:
            self.window.table.selectionModel().select(self.window.proxy.index(row, 0),
                QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows)

    def test_ctrl_and_shift_selection_copy_and_context_menu_preserve_rows(self):
        table = self.window.table
        table.setFocus()
        def click(row, modifier=Qt.KeyboardModifier.NoModifier):
            QTest.mouseClick(table.viewport(), Qt.MouseButton.LeftButton, modifier,
                             table.visualRect(self.window.proxy.index(row, 0)).center())
        click(0)
        click(2, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(len(self.window.selected_rows()), 2)
        self.window.copy_selection("nas")
        self.assertEqual(QApplication.clipboard().text(), "/test/A.txt\n/test/C.txt")
        menu = self.window.result_context_menu(*self.window.selected())
        self.assertIn("Vorschauen für Auswahl laden", [action.text() for action in menu.actions()])
        QTimer.singleShot(10, lambda: QApplication.activePopupWidget().close())
        self.window.context_menu(table.visualRect(self.window.proxy.index(0, 0)).center())
        self.assertEqual(len(self.window.selected_rows()), 2)
        click(0)
        click(2, Qt.KeyboardModifier.ShiftModifier)
        self.assertEqual(len(self.window.selected_rows()), 3)
        QTest.keyClick(table, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(len(self.window.selected_rows()), 3)

    def test_explicit_manifest_starts_without_another_confirmation(self):
        # Selected hits remain preparable while the NAS search is incomplete.
        self.window.end_state = "not_observed"
        self.select((0, 1))
        with patch("document_search.ui.batch_actions.MessageBox.question", return_value=QMessageBox.StandardButton.No) as question:
            self.window.batch.start("preview")
            self.wait(lambda: not self.window.batch.active)
        question.assert_not_called()
        self.assertEqual([name for kind,name,_ in self.calls if kind=="full"],["A.txt","B.txt"])

    def test_connection_reset_during_read_discards_late_result_and_remaining_files(self):
        self.select((0, 1))
        started = threading.Event()
        original = self.service.preview_full
        def full(hit, request, event):
            started.set()
            self.release.wait(3)
            return original(hit, request, event)
        self.service.preview_full = full
        with patch("document_search.ui.batch_actions.MessageBox.question", return_value=QMessageBox.StandardButton.Yes):
            self.window.batch.start("preview")
            self.wait(started.is_set)
            self.window.clear_preview()
            # Connection reset clears the model (invalidating the batch) and
            # replaces its service. The old worker is allowed to finish late.
            self.window.model.clear()
            self.window.query_generation += 1
            self.window.service = DemoService(self.config)
            with patch.object(self.window.preview, "show_preview") as display:
                self.release.set()
                self.wait(lambda: not self.window.jobs)
                display.assert_not_called()
        self.assertEqual(self.window.model.rowCount(), 0)
        self.assertFalse(self.window.batch.active)
        self.assertEqual([name for kind, name, _ in self.calls if kind == "full"], ["A.txt"])

    def test_confirmed_selection_is_fixed_when_cursor_moves_and_previews_remain_available(self):
        self.select((0, 1))
        original = self.service.preview_full
        def full(hit, request, event):
            if hit.name == "A.txt":
                self.release.wait(3)
            return original(hit, request, event)
        self.service.preview_full = full
        with patch("document_search.ui.batch_actions.MessageBox.question", return_value=QMessageBox.StandardButton.Yes):
            self.window.batch.start("preview")
            self.wait(lambda: self.window.batch.plan is not None and self.window.batch.identifier is not None)
            self.window.table.setCurrentIndex(self.window.proxy.index(2, 0))
            self.release.set()
            self.wait(lambda: not self.window.batch.active)
        self.assertEqual([name for kind, name, _ in self.calls if kind == "full"], ["A.txt", "B.txt"])
        self.assertTrue(all(thread != threading.get_ident() for _, _, thread in self.calls))
        self.assertEqual(self.window.selected()[0].name, "C.txt")
        self.assertEqual(self.window.batch.progress.value(), 2)

    def test_incomplete_search_offers_visible_rows_and_runs_directly_with_active_filters(self):
        from document_search.search.result_filters import ResultFilters
        from document_search.ui.message_dialog import StandardButton

        self.window.end_state = "not_observed"
        with patch("document_search.ui.message_dialog.MessageDialog") as dialog:
            dialog.return_value.chosen = StandardButton.Cancel
            self.window.batch.start("preview", all_results=True)
            dialog.assert_called_once()
            self.assertIn("Nachladen", dialog.call_args.args[2])
            self.assertEqual(dialog.call_args.kwargs['captions'][StandardButton.Yes],
                             "Für die 3 sichtbaren Treffer laden")
        self.assertEqual(self.calls, [])

        self.window.apply_filters(ResultFilters(name_all="B"))
        with (patch("document_search.ui.message_dialog.MessageDialog") as dialog,
              patch("document_search.ui.batch_actions.MessageBox.question", return_value=StandardButton.Yes)):
            self.window.batch.start("preview", all_results=True)
            self.wait(lambda: not self.window.batch.active)
            dialog.assert_not_called()
        self.assertEqual([name for kind, name, _ in self.calls if kind == "full"], ["B.txt"])

    def test_search_reset_before_manifest_delivery_discards_remaining_files(self):
        self.select((0,1,2))
        original=self.window.batch.completed
        def reset(*args):
            self.window.batch.cancel();self.window.model.clear();return original(*args)
        with patch.object(self.window.batch,'completed',side_effect=reset):
            self.window.batch.start('preview');self.wait(lambda:not self.window.batch.active)
        self.assertFalse(any(kind=='full' for kind,_,_ in self.calls))

    def test_multifile_open_confirmed_once_and_folder_open_is_deduplicated(self):
        self.window.preview_button.setChecked(False)
        self.select((0, 1, 2))
        with patch("document_search.ui.batch_actions.MessageBox.question", return_value=QMessageBox.StandardButton.Yes) as question:
            self.window.open_selected()
            self.wait(lambda: not self.window.batch.active)
            question.assert_not_called()
        self.assertEqual([name for kind, name, _ in self.calls if kind == "open"], ["A.txt", "B.txt", "C.txt"])
        self.calls.clear()
        with patch("document_search.ui.batch_actions.MessageBox.question", return_value=QMessageBox.StandardButton.Yes):
            self.window.open_selected(True)
            self.wait(lambda: not self.window.batch.active)
        self.assertEqual([names for kind, names, _ in self.calls if kind == "folder"], [("A.txt", "B.txt", "C.txt")])

    def test_single_selected_row_opens_even_when_current_row_is_unselected(self):
        self.window.preview_button.setChecked(False)
        self.select((0,))
        self.window.table.selectionModel().setCurrentIndex(self.window.proxy.index(2, 0),
            QItemSelectionModel.SelectionFlag.NoUpdate)
        self.window.open_selected()
        self.wait(lambda: not self.window.jobs)
        self.assertEqual([name for kind, name, _ in self.calls if kind == "open"], ["A.txt"])

    def test_pending_result_filter_applies_before_freezing_entire_search(self):
        from document_search.search.result_filters import ResultFilters
        self.window.apply_filters(ResultFilters(name_all="C"))
        with patch("document_search.ui.batch_actions.MessageBox.question", return_value=QMessageBox.StandardButton.Yes):
            self.window.batch.start("preview", all_results=True)
            self.wait(lambda: not self.window.batch.active)
        self.assertEqual([name for kind, name, _ in self.calls if kind == "full"], ["C.txt"])

    def test_one_failed_file_does_not_stop_remaining_selected_files(self):
        self.select((0, 1, 2))
        original = self.service.preview_full
        def full(hit, request, event):
            if hit.name == "B.txt":
                raise ConfigurationError("Synthetisch: Datei nicht verfügbar.")
            return original(hit, request, event)
        self.service.preview_full = full
        with patch("document_search.ui.batch_actions.MessageBox.question", return_value=QMessageBox.StandardButton.Yes):
            self.window.batch.start("preview")
            self.wait(lambda: not self.window.batch.active)
        self.assertEqual((self.window.batch.succeeded, self.window.batch.errors), (2, 1))
        self.assertIn("Datei nicht verfügbar", self.window.batch.message.text())

    def test_cancel_during_first_read_never_starts_later_files(self):
        self.select((0, 1, 2))
        entered = threading.Event()
        def full(hit, request, event):
            self.calls.append(("full", hit.name, threading.get_ident()))
            entered.set()
            self.release.wait(3)
            return Preview("text", "Late")
        self.service.preview_full = full
        with patch("document_search.ui.batch_actions.MessageBox.question", return_value=QMessageBox.StandardButton.Yes):
            self.window.batch.start("preview")
            self.wait(entered.is_set)
            self.window.batch.cancel_button.click()
            self.release.set()
            self.wait(lambda: not self.window.jobs)
        self.assertEqual([name for kind, name, _ in self.calls if kind == "full"], ["A.txt"])
        self.assertIn("abgebrochen", self.window.batch.message.text())
