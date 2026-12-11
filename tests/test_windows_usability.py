"""Regression cases from the 0.17.1 Windows screenshots; synthetic data only."""
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import Qt, QSettings, QTimer, QPoint
from PySide6.QtGui import QContextMenuEvent, QDesktopServices
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMenu

from document_search.pdf_audit.analyzer import PdfResult
from document_search.pdf_audit.cache import AuditCache
from document_search.ui.pdf_audit_dialog import PdfAuditDialog, AuditThread
from document_search.ui.main_window import MainWindow
from document_search.ui.criteria_dialog import CriteriaDialog
from document_search.search.models import SearchHit
from document_search.errors import UserCancelled
from tests import test_ui
from tests.test_client import hit


class MainUsabilityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    setUp = test_ui.UiTests.setUp
    tearDown = test_ui.UiTests.tearDown
    wait = test_ui.UiTests.wait

    def test_private_update_has_working_retry_and_release_buttons(self):
        calls = []
        self.window.update_checker = lambda: (calls.append(True) or ("private", ""))
        self.window.open_update_dialog()
        dialog = self.window.update_dialog
        self.wait(lambda: self.window.update_id is None)
        self.assertEqual(len(calls), 1)
        self.assertTrue(dialog.check.isVisible())
        self.assertTrue(dialog.check.isEnabled())
        self.assertFalse(dialog.install.isEnabled())
        self.assertIn("privat", dialog.status.text())
        self.assertEqual(dialog.release.text(), "Release-Seite")
        QTest.mouseClick(dialog.check, Qt.MouseButton.LeftButton)
        self.wait(lambda: self.window.update_id is None)
        self.assertEqual(len(calls), 2)
        from document_search.installer_updates import RELEASE_PAGE
        with patch.object(QDesktopServices, 'openUrl', return_value=True) as opened:
            QTest.mouseClick(dialog.release, Qt.MouseButton.LeftButton)
        self.assertEqual(opened.call_args.args[0].toString(), RELEASE_PAGE)
        self.assertEqual(self.transport.requests, [])
        dialog.close()

    def test_mode_and_connection_are_not_elided_at_small_window_size(self):
        w = self.window
        w.resize(640, 360)
        for status, expected in (("Verbunden ●", "connected"), ("Sitzung abgelaufen ○", "error"),
                                 ("Sitzung wird geprüft ○", "checking"), ("Abgemeldet ○", "signed_out")):
            w.set_connection_status(status)
            self.app.processEvents()
            self.assertEqual(w.connection_button.property('connectionState'), expected)
            self.assertEqual(w.connection_button.text(), status)
            self.assertGreaterEqual(w.connection_button.width(), w.connection_button.sizeHint().width())
        self.assertLessEqual(w.width(), 640)
        self.assertGreaterEqual(w.mode.width(), w.mode.sizeHint().width())
        self.assertIn('Name + Inhalt', w.mode.text())
        self.assertGreater(w.search_input.width(), 50)

    def test_metadata_columns_sort_numerically_and_visibility_survives_restart(self):
        from PySide6.QtGui import QStandardItemModel
        from PySide6.QtWidgets import QTableView
        w = self.window
        # Reproduce a pre-0.17.2 layout, including a user-enabled old column.
        legacy = QTableView()
        legacy_model = QStandardItemModel(0, 11, legacy)
        legacy.setModel(legacy_model)
        for column in range(5, 11):
            legacy.setColumnHidden(column, True)
        legacy.setColumnHidden(9, False)
        state = legacy.horizontalHeader().saveState()
        test_ui.UiTests.close_window(self, w)
        w.layout_settings.setValue('columns', state)
        w.layout_settings.remove('visible_columns')
        w.layout_settings.sync()
        self.window = MainWindow(self.config, w.settings_store, service=self.service)
        w = self.window
        w.show()
        self.assertFalse(w.table.isColumnHidden(9))
        # Teil R7: „Ähnliche Begriffe“ ist dauerhaft an, daher ist „Gefunden über“ sichtbar.
        found_via = w.model.HEADERS.index('Gefunden über')
        self.assertTrue(all(w.table.isColumnHidden(i) for i in range(11, w.model.columnCount()) if i != found_via))
        entries = []
        for name, iso in (('Ten.pdf', '10'), ('Two.pdf', '2'), ('Unknown.pdf', '')):
            payload = hit(name)
            payload['SYNOMDISOSpeed'] = iso
            payload['SYNOMDStarRating'] = iso
            entries.append((SearchHit.from_payload(payload), None))
        w.model.beginResetModel()
        w.model.rows = entries
        w.model.endResetModel()
        column = w.model.HEADERS.index('ISO')
        self.assertTrue(w.table.isColumnHidden(column))
        menu = w.result_column_menu()
        photo = next(action.menu() for action in menu.actions() if action.text() == 'Foto')
        next(action for action in photo.actions() if action.text() == 'ISO').trigger()
        self.assertFalse(w.table.isColumnHidden(column))
        w.table.sortByColumn(column, Qt.SortOrder.AscendingOrder)
        self.assertEqual([w.proxy.index(i, 0).data() for i in range(3)], ['Unknown.pdf', 'Two.pdf', 'Ten.pdf'])
        self.assertEqual(w.proxy.index(0, column).data(), '—')
        store = w.settings_store
        test_ui.UiTests.close_window(self, w)
        self.window = MainWindow(self.config, store, service=self.service)
        self.window.show()
        self.assertFalse(self.window.table.isColumnHidden(column))
        self.assertEqual(self.transport.requests, [])

    def test_full_code_view_preserves_unsaved_values_and_fills_the_window(self):
        dialog = CriteriaDialog([dict(field='SYNOMDTitle', operator='contains', value='Draft', end='')], self.window)
        dialog.show()
        dialog.resize(700, 450)
        self.app.processEvents()
        row = dialog.rows()[0]
        row.value.editor.setText('Uncommitted')
        dialog.view_selector.setCurrentIndex(1)
        self.app.processEvents()
        self.assertFalse(dialog.scroll.isVisible())
        self.assertFalse(dialog.add_button.isVisible())
        self.assertIn('Uncommitted', dialog.native_preview.toPlainText())
        self.assertGreater(dialog.native_preview.height(), dialog.height() * .55)
        self.assertTrue(dialog.native_preview.isReadOnly())
        from document_search.ui.kit import tokens
        self.assertEqual(dialog.native_preview.font().pixelSize(),tokens.FONT_BODY)
        dialog.view_selector.setCurrentIndex(0)
        self.assertIs(dialog.rows()[0], row)
        self.assertEqual(row.value.editor.text(), 'Uncommitted')
        dialog.reject()
        self.assertEqual(self.transport.requests, [])


class PdfUsabilityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.cache_path = self.root / 'cache.sqlite'
        self.settings = QSettings(str(self.root / 'layout.ini'), QSettings.Format.IniFormat)
        self.dialog = PdfAuditDialog(self.cache_path, self.settings)
        self.dialog.show()

    def tearDown(self):
        # Auftrag 44 S: auf das Ende des Prüfthreads warten (höchstens 10 s), statt es sofort zu verlangen;
        # unter Last in der Windows-CI lief er beim Aufräumen noch.
        self.wait()
        self.assertIsNone(self.dialog.worker)
        self.dialog.close()
        self.app.processEvents()
        self.temp.cleanup()

    def wait(self):
        deadline = time.monotonic() + 10
        while self.dialog.worker and time.monotonic() < deadline:
            self.app.processEvents()
            QTest.qWait(5)
        self.assertIsNone(self.dialog.worker)

    def test_scan_is_saved_and_loads_after_window_restart_without_reopening_pdfs(self):
        from tests.test_pdf_audit import fixture
        folder = self.root / 'docs'
        folder.mkdir()
        fixture(folder / 'Scan.pdf', 'scan')
        self.dialog.roots.addItem(str(folder))
        self.dialog.begin()
        self.wait()
        self.assertEqual(self.dialog.model.rowCount(), 1)
        self.assertTrue(self.dialog.sections[1].expanded)
        self.dialog.table.setColumnHidden(2, False)
        self.dialog.close()
        (folder / 'Scan.pdf').unlink()
        self.dialog = PdfAuditDialog(self.cache_path, self.settings)
        self.dialog.show()
        self.assertFalse(self.dialog.table.isColumnHidden(2))
        with patch('document_search.ui.pdf_audit_dialog.PdfAudit.scan', side_effect=AssertionError('PDF scan during load')):
            self.assertFalse(hasattr(self.dialog,"load_last"))
            self.app.processEvents()
            self.wait()
        self.assertEqual(self.dialog.model.rowCount(), 1)
        self.assertTrue(self.dialog.model.saved_snapshot)
        self.assertIn('Gespeicherter Stand vom', self.dialog.status.text())
        self.assertIn('nicht erneut gelesen', self.dialog.status.text())
        self.assertFalse(self.dialog.smb.isChecked())

    def test_partial_scan_is_saved_as_incomplete_and_clear_removes_it(self):
        def scan(roots, cancelled, progress, **kwargs):
            progress(0, 2, None)
            progress(1, 2, PdfResult(str(self.root / 'first.pdf'), 'none', 1, (1,)))
            raise UserCancelled()
        worker = AuditThread(self.cache_path, [str(self.root)], False)
        with patch('document_search.ui.pdf_audit_dialog.PdfAudit.scan', side_effect=scan):
            worker.run()
        cache = AuditCache(self.cache_path)
        try:
            saved = cache.load_scan()
            self.assertFalse(saved['complete'])
            self.assertEqual(saved['total'], 1)
            self.assertEqual(len(saved['results']), 1)
            cache.clear()
            self.assertIsNone(cache.load_scan())
        finally:
            cache.close()

    def test_component_probe_never_processes_selected_pdfs_or_replaces_originals(self):
        from tests.test_ocr import READY
        from PySide6.QtWidgets import QMessageBox
        from document_search.ui.message_dialog import MessageBox as QMessageBox
        d = self.dialog
        d.model.add(PdfResult(str(self.root / 'Selected.pdf'), 'none', 1, (1,)))
        d.table.selectRow(0)
        d.ocr_destination.setCurrentIndex(1)
        with (patch('document_search.ocr.discovery.probe', return_value=READY) as probe,
              patch('document_search.ocr.engine.process_pdf') as process,
              patch.object(QMessageBox, 'question') as confirm):
            d.begin_ocr(probe_only=True)
            self.wait()
        probe.assert_called_once()
        process.assert_not_called()
        confirm.assert_not_called()
        self.assertEqual(d.model.ocr_results, {})
        self.assertIn('Verfügbare OCR-Sprachen', d.status.text())

    def test_right_click_after_sort_preserves_selection_and_copies_displayed_paths(self):
        d = self.dialog
        for name in ('Zulu.pdf', 'Alpha.pdf'):
            d.model.add(PdfResult(str(self.root / name), 'none', 1, (1,)))
        d.open_section(1)
        d.table.sortByColumn(0, Qt.SortOrder.AscendingOrder)
        self.app.processEvents()
        d.table.selectAll()
        point = d.table.visualRect(d.proxy.index(0, 0)).center()
        opened = []
        def close_popup():
            popup = QApplication.activePopupWidget()
            if isinstance(popup, QMenu):
                opened.append([action.text() for action in popup.actions()])
                popup.close()
        QTimer.singleShot(100, close_popup)
        event = QContextMenuEvent(QContextMenuEvent.Reason.Mouse, point, d.table.viewport().mapToGlobal(point))
        QApplication.sendEvent(d.table.viewport(), event)
        self.assertEqual(len(opened), 1)
        self.assertIn('Dateipfade kopieren', opened[0])
        self.assertEqual(len(d.table.selectionModel().selectedRows()), 2)
        menu = d.result_context_menu()
        next(action for action in menu.actions() if action.text() == 'Dateipfade kopieren').trigger()
        self.assertEqual(QApplication.clipboard().text(), str(self.root / 'Alpha.pdf') + '\n' + str(self.root / 'Zulu.pdf'))
        next(action for action in menu.actions() if action.text()=='Gewählte markieren').trigger()
        next(action for action in menu.actions() if action.text() == 'Mit Auswahl zu OCR').trigger()
        self.assertTrue(d.sections[2].expanded)
        self.assertIn('2 PDFs', d.sections[2].title_label.text())

    def test_separate_workspace_window_and_steps_fit_a_small_screen(self):
        d = self.dialog
        d.resize(640, 360)
        self.app.processEvents()
        self.assertEqual(d.windowFlags() & Qt.WindowType.WindowType_Mask, Qt.WindowType.Window)
        self.assertTrue(d.windowFlags() & Qt.WindowType.WindowMinimizeButtonHint)
        self.assertLessEqual(d.width(), 640)
        self.assertLessEqual(d.height(), 360)
        for index in range(3):
            d.open_section(index)
            self.app.processEvents()
            self.assertTrue(d.rect().contains(d.cancel.mapTo(d, QPoint())))
            self.assertTrue(d.sections[index].body.isVisible())
        if os.name == 'nt' and QApplication.platformName() == 'windows':
            import ctypes
            from ctypes import wintypes
            user = ctypes.WinDLL('user32')
            user.GetWindowLongW.argtypes = (wintypes.HWND, ctypes.c_int)
            user.GetWindowLongW.restype = wintypes.LONG
            self.assertTrue(user.GetWindowLongW(int(d.winId()), -20) & 0x40000)
