"""Work that made the interface pause runs on a worker or in small steps (task 50); no test measures time."""
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QWidget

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


class SettingsPageTests(StallTests):
    def settings(self):
        window = self.window()
        window.show()
        dialog = window.prepare_settings()
        dialog.show()
        self.wait(lambda: 'general' in dialog._built_pages and not dialog._frame_pending)
        self.addCleanup(dialog.hide)
        return dialog

    def test_click_shows_the_frame_and_the_contents_follow_in_steps(self):
        from document_search.ui import settings_pages
        dialog, steps, advance = self.settings(), [], settings_pages.advance_page

        def counted(target, key):
            steps.append(key)
            return advance(target, key)

        for key in ('processing', 'programs'):
            with self.subTest(page=key), patch.object(settings_pages, 'advance_page', counted):
                steps.clear()
                dialog.tabs.set_page(key)
                self.assertEqual(steps, [])
                host = dialog._page_hosts[key]
                self.assertIs(dialog.tabs.stack.currentWidget(), host)
                self.assertTrue(host._loading.isVisible())
                self.wait(lambda: key in dialog._built_pages and not dialog._frame_pending)
                self.assertGreater(steps.count(key), 30)
                self.assertFalse(host._loading.isVisible())
                self.assertTrue(host.widget().isVisible())
                self.assertTrue(dialog.updatesEnabled())

    def test_access_to_a_field_completes_its_page_at_once(self):
        dialog = self.settings()
        dialog.tabs.set_page('processing')
        self.assertNotIn('processing', dialog._built_pages)
        self.assertIsNotNone(dialog.ocr_engine)
        self.assertIn('processing', dialog._built_pages)
        self.wait(lambda: not dialog._frame_pending)
        self.assertTrue(dialog.updatesEnabled())

    def test_page_left_early_is_finished_later(self):
        dialog = self.settings()
        dialog.tabs.set_page('processing')
        dialog.tabs.set_page('general')
        self.wait(lambda: 'processing' in dialog._built_pages)
        dialog.tabs.set_page('processing')
        self.wait(lambda: not dialog._frame_pending)
        self.assertTrue(dialog.updatesEnabled())

    def test_missing_modules_are_imported_on_a_worker_first(self):
        from document_search.ui.main import search_preload
        dialog, threads = self.settings(), []
        with patch.object(search_preload, 'settings_modules_missing', return_value=True), \
                patch.object(search_preload, 'import_module', lambda name: threads.append(threading.get_ident())):
            dialog.tabs.set_page('photos')
            self.wait(lambda: 'photos' in dialog._built_pages)
        self.assertEqual(len(threads), len(search_preload.SETTINGS_MODULES))
        self.assertNotIn(threading.get_ident(), threads)

    def test_settling_ends_when_a_pass_moves_nothing(self):
        from document_search.ui.settings_session import SETTLE_PASSES, settle_steps
        dialog = self.settings()
        self.assertLess(sum(1 for _ in settle_steps(dialog)), SETTLE_PASSES)

    def test_words_of_foreign_languages_are_collected_in_portions(self):
        from document_search.search import term_groups
        with patch.object(time, 'sleep') as pause:
            words = list(term_groups.in_portions(range(3 * term_groups.PORTION + 1)))
        self.assertEqual(words, list(range(3 * term_groups.PORTION + 1)))
        self.assertEqual([call.args for call in pause.call_args_list], [(0,)] * 3)


class MainWindowTests(StallTests):
    def test_filter_sections_are_built_in_steps_after_the_first_picture(self):
        from document_search.ui.result_filter_panel import ResultFilterPanel
        window, painted, steps = self.window(), [], []
        build = ResultFilterPanel.build_next

        def counted(panel):
            painted.append('first_paint_at' in window.__dict__)
            steps.append(panel)
            return build(panel)

        self.assertFalse(window.filters.built)
        for part in (window.search_input, window.table, window.preview, window.filters.text, window.filters.empty_hint):
            self.assertIs(part.window(), window)
        with patch.object(ResultFilterPanel, 'build_next', counted):
            window.show()
            self.assertEqual(steps, [])
            self.wait(lambda: window.filters.built)
        self.assertGreater(len(steps), 10)
        self.assertTrue(all(painted))

    def test_access_to_a_filter_builds_the_sections_at_once(self):
        window, told = self.window(), []
        filters = window.filters
        filters.changed.connect(told.append)
        filters.availability
        self.assertTrue(filters.built)
        self.assertEqual(told, [])
        self.assertEqual(filters.values(), filters.current)

    def test_deferred_attributes_are_listed_completely(self):
        from document_search.ui.result_filter_panel import ResultFilterPanel
        from document_search.ui.result_filter_sections import SECTION_PARTS
        panel = ResultFilterPanel(None, stepwise=True)
        self.addCleanup(panel.deleteLater)
        before = set(panel.__dict__)
        self.assertFalse(before & SECTION_PARTS)
        with self.assertRaises(AttributeError):
            panel.unknown_part
        self.assertFalse(panel.built)
        panel.complete()
        added = {name for name in set(panel.__dict__) - before if not name.startswith('_')}
        self.assertEqual(added, SECTION_PARTS)

    def test_early_values_reach_the_sections(self):
        from document_search.search.result_filters import ResultFilters
        from document_search.ui.result_filter_panel import ResultFilterPanel
        panel = ResultFilterPanel(None, stepwise=True)
        self.addCleanup(panel.deleteLater)
        panel.set_photos_present(True, 3)
        panel.restore(ResultFilters())
        self.assertFalse(panel.built)
        panel.restore(ResultFilters(name_all='report'))
        self.assertTrue(panel.built)
        self.assertEqual(panel.name_all.text(), 'report')
        self.assertFalse(panel.photos_section.isHidden())
        self.assertFalse(panel.reset_button.isHidden())

    def test_tab_order_of_the_sections_follows_the_text_field(self):
        window, pairs = self.window(), []
        filters = window.filters
        with patch.object(QWidget, 'setTabOrder', lambda *pair: pairs.append(pair)):
            filters.complete()
        order = [second for _, second in pairs]
        self.assertIs(pairs[0][0], filters.text)
        self.assertEqual([first for first, _ in pairs[1:]], order[:-1])
        places = [order.index(part) for part in (
            filters.categories.checkboxes['documents'], filters.categories.checkboxes['directories'],
            filters.extension_groups['documents'].more, filters.extension_groups['documents'].search,
            filters.extension_groups['tables'].search, filters.include_recycle, filters.photos_only,
            filters.original_only, filters.name_all)]
        self.assertEqual(places, sorted(places))

    def test_style_sheet_is_set_before_the_areas_exist(self):
        """Setting it at the end styled every widget of the window a second time."""
        from document_search.ui import main_window
        parts, set_sheet = [], main_window.MainWindow.setStyleSheet

        def counted(window, sheet):
            parts.append(window.centralWidget())
            set_sheet(window, sheet)

        with patch.object(main_window.MainWindow, 'setStyleSheet', counted, create=True):
            self.window()
        self.assertEqual(parts, [None])

    def test_containers_get_their_place_before_their_content(self):
        """Moving a finished area into another container makes Qt measure all of it again."""
        from PySide6.QtCore import QEvent, QObject
        from document_search.ui.main import workspace_view

        class Moves(QObject):
            count = 0

            def eventFilter(self, watched, event):
                self.count += event.type() == QEvent.Type.ParentChange
                return False

        moves, panel = Moves(), workspace_view.ResultFilterPanel

        def watched(*args, **kwargs):
            filters = panel(*args, **kwargs)
            filters.installEventFilter(moves)
            return filters

        with patch.object(workspace_view, 'ResultFilterPanel', watched):
            self.window()
        self.assertEqual(moves.count, 0)


if __name__ == '__main__':
    unittest.main()
