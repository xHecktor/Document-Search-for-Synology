"""Work that made the interface pause runs on a worker or in small steps (task 50); no test measures time."""
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from document_search.config.settings import Config, SettingsStore
from document_search.ui.demo import DemoService
from document_search.ui.main_window import MainWindow


class StallTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def window(self):
        config = Config(history_enabled=False, spelling_enabled=False)
        window = MainWindow(
            config, SettingsStore(self.root / 'settings.json'), service=DemoService(config),
            service_factory=DemoService, demo=True, auto_check_updates=False, check_session_on_start=False,
            layout_settings=QSettings(str(self.root / 'layout.ini'), QSettings.Format.IniFormat))
        self.addCleanup(self.close, window)
        return window

    def close(self, window):
        window.close()
        window.deleteLater()
        self.app.processEvents()

    def wait(self, condition):
        # Only a guard against an endless loop, not a limit for the measured work.
        end = time.monotonic() + 60
        while not condition() and time.monotonic() < end:
            self.app.processEvents()
            time.sleep(.002)
        self.assertTrue(condition())

    def prepared(self, window):
        window.prepare_pdf_audit_in_idle()
        self.wait(lambda: window._dialogs.cached_pdf_audit_dialog is not None
                  and window._dialogs.cached_pdf_audit_dialog._build_complete)
        return window._dialogs.cached_pdf_audit_dialog


class AuditPreparationTests(StallTests):
    def test_exchange_jobs_are_read_on_a_worker_and_create_no_file(self):
        from document_search.ui import pdf_audit_exchange
        threads, read = [], pdf_audit_exchange.open_jobs

        def recorded(path):
            threads.append(threading.get_ident())
            return read(path)

        window = self.window()
        with patch.object(pdf_audit_exchange, 'open_jobs', recorded), \
                patch.object(pdf_audit_exchange, 'ExchangeStore', side_effect=AssertionError('no job, no store')):
            dialog = self.prepared(window)
            self.wait(lambda: threads)
            window.open_pdf_audit()
            self.wait(lambda: dialog.exchange.status.text())
        self.assertNotIn(threading.get_ident(), threads)
        self.assertEqual(dialog.exchange.jobs, ())
        self.assertFalse(dialog.exchange.store_path.exists())

    def test_jobs_of_an_older_file_are_read_without_the_table_of_inspections(self):
        import sqlite3
        from contextlib import closing
        from document_search.ocr.exchange import ExchangeStore, open_jobs
        path = self.root / 'external-ocr.sqlite'
        self.assertEqual(open_jobs(path), ())
        self.assertFalse(path.exists())
        with closing(ExchangeStore(path)) as store, store.db:
            store.db.execute("INSERT INTO exports VALUES ('job','2026-01-02','root','{}',0)")
            jobs = store.jobs()
        self.assertEqual(open_jobs(path), jobs)
        with closing(sqlite3.connect(path)) as db, db:
            db.execute('DROP TABLE inspections')
        self.assertEqual(open_jobs(path), jobs)

    def test_hidden_dialog_is_not_fitted_and_opening_fits_it(self):
        from document_search.ui.pdf_audit_dialog import PdfAuditDialog
        calls, fit = [], PdfAuditDialog.fit_steps

        def counted(dialog):
            calls.append(dialog.isVisible())
            fit(dialog)

        window = self.window()
        with patch.object(PdfAuditDialog, 'fit_steps', counted):
            dialog = self.prepared(window)
            dialog.resize(900, 700)
            for _ in range(5):
                self.app.processEvents()
            self.assertEqual(calls, [])
            window.open_pdf_audit()
            self.wait(lambda: calls)
        self.assertTrue(all(calls))

    def test_modules_are_imported_on_a_worker_before_the_dialog_is_built(self):
        from document_search.ui.main import search_preload
        window, order, load = self.window(), [], search_preload.import_module

        def recorded(name):
            order.append((name, threading.get_ident()))
            return load(name)

        with patch.object(search_preload, 'import_module', recorded):
            window.prepare_pdf_audit_in_idle()
            self.assertIsNone(window._dialogs.cached_pdf_audit_dialog)
            self.wait(lambda: window._dialogs.cached_pdf_audit_dialog is not None)
        self.assertEqual([name for name, _ in order], list(search_preload.AUDIT_MODULES))
        self.assertNotIn(threading.get_ident(), {thread for _, thread in order})

    def test_every_preloaded_module_exists(self):
        from importlib import import_module
        from document_search.ui.main.search_preload import AUDIT_MODULES, SETTINGS_MODULES
        for name in (*AUDIT_MODULES, *SETTINGS_MODULES):
            import_module(name)

    def test_names_of_the_target_folder_are_read_on_a_worker(self):
        from document_search.ui import ocr_placement
        threads, read = [], ocr_placement.names_in

        def recorded(folder):
            threads.append(threading.get_ident())
            return read(folder)

        (self.root / 'scan_OCR.pdf').touch()
        with patch.object(ocr_placement, 'names_in', recorded):
            form = ocr_placement.PlacementForm(Config(ocr_name_suffix='_OCR'), job=True)
            self.addCleanup(form.deleteLater)
            form.set_source(self.root / 'scan.pdf')
            self.wait(lambda: 'scan_OCR (2).pdf' in form.example.toolTip())
        self.assertTrue(threads)
        self.assertNotIn(threading.get_ident(), threads)


if __name__ == '__main__':
    unittest.main()
