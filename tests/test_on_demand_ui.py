"""Real Qt clicks with synthetic provider responses, never a Windows claim."""

import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from PySide6.QtCore import Qt, QEvent
from PySide6.QtPdf import QPdfDocument
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox
from document_search.ui.message_dialog import MessageBox as QMessageBox

from document_search.config.settings import Config, SettingsStore
from document_search.drive.paths import Availability, ResolvedPath
from document_search.errors import ConfigurationError
from document_search.preview.reader import Preview, MAX_FILE
from document_search.search.models import SearchHit, SearchPage
from document_search.search.service import SearchResults
from document_search.self_test import portable_pdf
from document_search.ui.demo import DemoService
from document_search.ui.main_window import MainWindow


class OnDemandUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.config = Config()
        self.service = DemoService(self.config)
        self.calls = []
        self.release = threading.Event()

        def preview(hit, event):
            self.calls.append(("automatic", hit.name, threading.get_ident()))
            return Preview("message", "Online-Datei", online=True)

        def prepare(hit, event):
            self.calls.append(("prepare", hit.name, threading.get_ident()))
            return SimpleNamespace(size=1234)

        def full(hit, request, event):
            self.calls.append(("full", hit.name, threading.get_ident()))
            return Preview("pdf", portable_pdf())

        self.service.preview = preview
        self.service.prepare_full_preview = prepare
        self.service.preview_full = full
        self.window = MainWindow(self.config, SettingsStore(Path(self.directory.name) / "settings.json"),
                                 service=self.service, demo=True)
        self.window.show()
        self.window.preview_button.setChecked(True)
        self.hits = tuple(SearchHit(name, "/test/" + name, "", False, "pdf", 1234,
                                   snippets=("Synthetische Fundstelle",)) for name in ("A.pdf", "B.pdf"))
        paths = tuple(ResolvedPath("C:\\Drive\\" + item.name, True, Availability.ONLINE) for item in self.hits)
        self.window.model.append(SearchResults(SearchPage(self.hits, 2, 0, 2), paths, "synthetic", "all"))
        self.select(0)

    def wait(self, predicate, timeout=5):
        deadline = time.monotonic() + timeout
        while not predicate() and time.monotonic() < deadline:
            self.app.processEvents()
            QTest.qWait(5)
        self.assertTrue(predicate(), "Qt operation did not complete")

    def select(self, row):
        self.window.table.setCurrentIndex(self.window.proxy.index(row, 0))
        self.window.preview_timer.stop()
        self.window.start_preview()
        self.wait(lambda: self.window.preview_id is None)

    def tearDown(self):
        self.release.set()
        self.window.clear_preview()
        for task in self.window.jobs.values():
            task.cancelled.set()
        self.wait(lambda: not self.window.jobs)
        self.window.close()
        self.window.deleteLater()
        self.app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.app.processEvents()
        self.directory.cleanup()

    def test_selection_layout_and_scrolling_never_request_full_content(self):
        with patch("document_search.ui.main.preview_control.MessageBox.question") as question:
            self.window.table.scrollToBottom()
            self.window.set_preview_position("right")
            self.select(1)
            self.window.preview_button.setChecked(False)
            self.window.preview_button.setChecked(True)
            self.wait(lambda: not self.window.jobs and not self.window.preview_timer.isActive())
            question.assert_not_called()
        self.assertTrue(self.window.preview.full_preview_button.isVisible())
        self.assertIn("Fundstelle", self.window.preview.snippet.toPlainText())
        self.assertTrue(all(kind == "automatic" for kind, _, _ in self.calls))

    def test_open_refreshes_selected_preview_when_delayed_hydration_finishes(self):
        ready = threading.Event()
        probes = []
        def resolve(path):
            probes.append(threading.get_ident())
            return ResolvedPath(r"C:\Drive\A.pdf", True,
                                Availability.LOCAL if ready.is_set() else Availability.ONLINE)
        self.service.resolver = SimpleNamespace(resolve=resolve)
        self.service.open = lambda hit, containing_folder=False: resolve(hit.share_path)
        self.service.preview = lambda hit, event: Preview("pdf", portable_pdf()) if ready.is_set() else Preview("message", "Online", online=True)
        self.window.open_selected()
        self.wait(lambda: self.window.open_preview.timer.isActive())
        self.assertTrue(self.window.preview.online)
        ready.set()
        self.wait(lambda: self.window.preview.document.status() == QPdfDocument.Status.Ready)
        self.assertTrue(self.window.selected()[1].content_available)
        self.assertTrue(all(identifier != threading.get_ident() for identifier in probes))
        self.assertIsNone(self.window.open_preview.hit)

    def test_selection_change_discards_late_availability_without_previewing_old_file(self):
        entered = threading.Event()
        def resolve(path):
            entered.set()
            self.release.wait(3)
            return ResolvedPath(r"C:\Drive\A.pdf", True, Availability.LOCAL)
        self.service.resolver = SimpleNamespace(resolve=resolve)
        self.service.open = lambda hit, containing_folder=False: None
        self.window.open_selected()
        self.wait(entered.is_set)
        self.select(1)
        self.release.set()
        self.wait(lambda: not self.window.jobs)
        self.assertEqual(self.window.selected()[0].name, "B.pdf")
        self.assertTrue(self.window.preview.online)
        self.assertEqual(sum(name == "A.pdf" for _, name, _ in self.calls), 1)
        self.assertIsNone(self.window.open_preview.hit)

    def test_folder_open_does_not_watch_or_read_selected_file(self):
        self.service.open = lambda hit, containing_folder=False: None
        self.service.resolver = SimpleNamespace(resolve=lambda path: self.fail("folder open must not start a file watcher"))
        self.window.open_selected(containing_folder=True)
        self.wait(lambda: not self.window.jobs)
        self.assertIsNone(self.window.open_preview.hit)
        self.assertFalse(self.window.open_preview.timer.isActive())

    def test_availability_watch_stops_at_deadline_without_content_read(self):
        watch = self.window.open_preview
        watch.clock = lambda: 100
        watch.hit = self.window.selected()[0]
        watch.deadline = 99
        self.service.resolver = SimpleNamespace(resolve=lambda path: self.fail("expired watch must not access the file"))
        watch.poll()
        self.assertIsNone(watch.hit)
        self.assertFalse(watch.timer.isActive())

    def test_explicit_load_click_starts_full_preview_without_confirmation(self):
        with patch('document_search.ui.main.preview_control.MessageBox.question',side_effect=AssertionError('Explicit click authorizes this preview')) as question:
            QTest.mouseClick(self.window.preview.full_preview_button,Qt.MouseButton.LeftButton)
            self.wait(lambda:not self.window.jobs)
        question.assert_not_called();self.assertTrue(any(kind=='full' for kind,_,_ in self.calls))
        self.assertFalse(self.window.preview.online_progress.isVisible())

    def test_missing_mapping_explains_disabled_full_preview_and_opens_storage_settings(self):
        self.service.preview = lambda hit, event: Preview(
            "message", "Lokale Zuordnung fehlt.", mapping_notice="Unter Einstellungen → Speicherorte eine lokale Zuordnung eintragen.")
        item, _ = self.window.model.rows[0]
        self.window.model.rows[0] = (item, None)
        self.select(0)
        self.assertTrue(self.window.preview.online_controls.isVisible())
        self.assertFalse(self.window.preview.full_preview_button.isEnabled())
        self.assertIn("Speicherorte", self.window.preview.online_notice.text())
        with patch.object(self.window, "edit_settings") as settings:
            QTest.mouseClick(self.window.preview.preview_mapping_button, Qt.MouseButton.LeftButton)
            settings.assert_called_once_with(page="storage")
        menu = self.window.result_context_menu(item, None)
        full = next(action for action in menu.actions() if action.text().startswith("Vorschau laden ("))
        self.assertFalse(full.isEnabled())
        self.assertFalse(any(kind == "full" for kind, _, _ in self.calls))

    def test_context_menu_requests_confirmed_full_preview_without_a_prior_preview_click(self):
        item, path = self.window.selected()
        menu = self.window.result_context_menu(item, path)
        action = next(action for action in menu.actions() if action.text().startswith("Vorschau laden ("))
        self.assertTrue(action.isEnabled())
        self.window.preview_button.setChecked(False)
        with patch("document_search.ui.main.preview_control.MessageBox.question", return_value=QMessageBox.StandardButton.Yes):
            action.trigger()
            self.wait(lambda: not self.window.jobs)
        self.assertTrue(self.window.preview_button.isChecked())
        self.wait(lambda: self.window.preview.document.status() == QPdfDocument.Status.Ready)
        self.assertEqual(sum(kind == "full" for kind, _, _ in self.calls), 1)

    def test_confirmed_preview_uses_pdf_viewer_and_background_workers(self):
        with patch("document_search.ui.main.preview_control.MessageBox.question", return_value=QMessageBox.StandardButton.Yes):
            QTest.mouseClick(self.window.preview.full_preview_button, Qt.MouseButton.LeftButton)
            self.wait(lambda: not self.window.jobs)
        self.wait(lambda: self.window.preview.document.status() == QPdfDocument.Status.Ready)
        self.assertEqual(self.window.preview.document.pageCount(), 1)
        self.assertFalse(self.window.preview.online_controls.isVisible())
        self.assertEqual(sum(kind == "full" for kind, _, _ in self.calls), 1)
        self.assertTrue(all(identifier != threading.get_ident() for _, _, identifier in self.calls))

    def test_prepare_failure_and_size_limit_keep_results_and_allow_retry(self):
        rows = tuple(self.window.model.rows)
        self.service.prepare_full_preview = lambda hit, event: (_ for _ in ()).throw(ConfigurationError("Die Datei ist zu groß."))
        with patch("document_search.ui.main.preview_control.MessageBox.question") as question:
            QTest.mouseClick(self.window.preview.full_preview_button, Qt.MouseButton.LeftButton)
            self.wait(lambda: not self.window.jobs)
            question.assert_not_called()
        self.assertEqual(tuple(self.window.model.rows), rows)
        self.assertIn("zu groß", self.window.preview.message.text())
        self.assertTrue(self.window.preview.full_preview_button.isEnabled())
        self.assertFalse(self.window.preview.online_progress.isVisible())
        self.window.online_preview_controls(replace(self.hits[0], size=MAX_FILE + 1))
        self.assertFalse(self.window.preview.full_preview_button.isEnabled())

    def test_selection_change_before_preparation_delivery_never_authorizes_other_file(self):
        original=self.window.preview_control_part.confirm_full_preview
        def changed(*args):self.select(1);return original(*args)
        with patch.object(self.window.preview_control_part,'confirm_full_preview',side_effect=changed):
            QTest.mouseClick(self.window.preview.full_preview_button,Qt.MouseButton.LeftButton)
            self.wait(lambda:not self.window.jobs)
        self.assertFalse(any(kind=='full' for kind,_,_ in self.calls))
        self.assertEqual(self.window.preview.title.text(),'B.pdf')

    def test_late_read_after_selection_or_search_change_is_never_displayed(self):
        started = threading.Event()

        def blocked(hit, request, event):
            started.set()
            self.release.wait(3)
            return Preview("text", "STALE CONTENT")

        self.service.preview_full = blocked
        with patch("document_search.ui.main.preview_control.MessageBox.question", return_value=QMessageBox.StandardButton.Yes):
            QTest.mouseClick(self.window.preview.full_preview_button, Qt.MouseButton.LeftButton)
            self.wait(started.is_set)
        self.assertEqual(self.window.preview.online_progress.maximum(), 0)
        self.select(1)
        self.window.query_generation += 1
        self.release.set()
        self.wait(lambda: not self.window.jobs)
        self.assertNotIn("STALE", self.window.preview.text.toPlainText())
        self.assertEqual(self.window.preview.title.text(), "B.pdf")

    def test_cancel_and_close_discard_results_without_promising_provider_abort(self):
        started = threading.Event()

        def blocked(hit, request, event):
            started.set()
            self.release.wait(3)
            return Preview("text", "STALE CONTENT")

        self.service.preview_full = blocked
        with patch("document_search.ui.main.preview_control.MessageBox.question", return_value=QMessageBox.StandardButton.Yes):
            QTest.mouseClick(self.window.preview.full_preview_button, Qt.MouseButton.LeftButton)
            self.wait(started.is_set)
        QTest.mouseClick(self.window.preview.full_cancel_button, Qt.MouseButton.LeftButton)
        self.assertIn("weiterlaufen", self.window.preview.message.text())
        self.assertFalse(self.window.preview.online_progress.isVisible())
        self.window.close()
        self.assertTrue(self.window.closing)
        self.release.set()
        self.wait(lambda: not self.window.jobs)
        self.wait(lambda: not self.window.isVisible())
        self.assertNotIn("STALE", self.window.preview.text.toPlainText())
