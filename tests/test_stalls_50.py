"""Work that made the interface pause runs on a worker or in small steps (task 50); no test measures time."""
from dataclasses import replace
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from PySide6.QtCore import QSettings, Qt, QTimer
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

    def test_late_check_does_not_replace_newer_rows(self):
        from document_search.ocr.exchange import ReturnRow
        from document_search.ui import pdf_audit_exchange
        window = self.window()
        dialog = window.open_pdf_audit()
        self.wait(lambda: dialog.settled and dialog.exchange.status.text())
        release, read = threading.Event(), pdf_audit_exchange.open_jobs

        def late(path):
            release.wait(30)
            return read(path)

        exchange = dialog.exchange
        with patch.object(pdf_audit_exchange, 'open_jobs', late):
            exchange.poll()
            self.assertTrue(exchange.reading)
            exchange.show_rows((ReturnRow('scan.pdf', 'waiting', source='/docs/scan.pdf', job='1'),))
            release.set()
            self.wait(lambda: dialog.settled)
        self.assertEqual([row.name for row in exchange.rows], ['scan.pdf'])
        exchange.poll()
        self.wait(lambda: dialog.settled)
        self.assertEqual(exchange.rows, ())

    def test_opening_fits_once_and_paints_in_a_later_turn(self):
        from document_search.ui.pdf_audit_dialog import PdfAuditDialog
        window, order = self.window(), []
        dialog = self.prepared(window)
        fit = PdfAuditDialog.fit_steps

        def fitted(part):
            order.append('fit')
            QTimer.singleShot(0, part, lambda: order.append('next'))
            fit(part)

        with patch.object(PdfAuditDialog, 'repaint', lambda part: order.append('picture'), create=True), \
                patch.object(PdfAuditDialog, 'fit_steps', fitted):
            window.open_pdf_audit()
            self.wait(lambda: 'picture' in order)
        self.assertLess(order.index('next'), order.index('picture'))
        self.assertEqual(order[0], 'fit')
        self.assertTrue(dialog.updatesEnabled())

    def test_resize_before_the_first_picture_is_fitted(self):
        from document_search.ui.pdf_audit_dialog import PdfAuditDialog
        window, widths, fit = self.window(), [], PdfAuditDialog.fit_steps
        dialog = self.prepared(window)

        def resizing(part):
            fit(part)
            widths.append(part.width())
            if len(widths) == 1:
                QTimer.singleShot(0, part, lambda: part.resize(part.width() - 80, part.height()))

        with patch.object(PdfAuditDialog, 'fit_steps', resizing):
            window.open_pdf_audit()
            self.wait(lambda: dialog.settled)
        self.assertEqual(widths[-1], dialog.width())
        self.assertLess(dialog.width(), widths[0])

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

    def test_font_families_are_read_one_per_step(self):
        from document_search.ui import font_steps
        read = []
        with patch.object(font_steps, '_read', set()), patch.object(font_steps, 'QFontDatabase') as database:
            database.families.return_value = ['Synthetic A', 'Synthetic B']
            database.styles.side_effect = read.append
            steps = font_steps.read_font_families('win32')
            next(steps)
            self.assertEqual(read, ['Synthetic A'])
            self.assertEqual(len(list(steps)), 1)
            self.assertEqual(list(font_steps.read_font_families('win32')), [])
            self.assertEqual(list(font_steps.read_font_families('linux')), [])
        self.assertEqual(read, ['Synthetic A', 'Synthetic B'])

    def test_signs_follow_the_font_families_or_the_page(self):
        from PySide6.QtWidgets import QLabel, QWidget
        from document_search.ui import font_steps
        with patch.object(font_steps, '_read', set()), patch.object(font_steps, 'QFontDatabase') as database:
            database.families.return_value = ['Synthetic A', 'Synthetic B']
            for shown in (False, True):
                font_steps._read.clear()
                page = QWidget()
                self.addCleanup(page.deleteLater)
                label = QLabel('', page)
                signs = font_steps.LateSigns(page, 'win32')
                signs.add(label, '>')
                self.assertEqual(label.text(), '')
                if shown:
                    page.show()
                else:
                    self.wait(label.text)
                    self.assertEqual(font_steps._read, {'Synthetic A', 'Synthetic B'})
                self.assertEqual(label.text(), '>')

    def test_font_files_are_read_on_a_worker_before_the_build(self):
        from document_search.ui import font_steps
        threads, window = [], self.window()
        with patch.object(font_steps, 'warm_font_files', lambda: threads.append(threading.get_ident())):
            self.prepared(window)
        self.assertEqual(len(threads), 1)
        self.assertNotEqual(threads[0], threading.get_ident())

    def test_missing_font_folder_and_unreadable_files_are_no_error(self):
        from document_search.ui.font_steps import warm_font_files
        warm_font_files(folder=self.root / 'missing', platform='win32')
        (self.root / 'folder.pdf').mkdir()
        warm_font_files(folder=self.root, platform='win32')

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

    def test_preview_uses_the_settings_of_the_window(self):
        window = self.window()
        self.assertIs(window.preview.display_settings, window.layout_settings)

    def test_preview_follows_the_configured_information_view(self):
        from document_search.ui.main_window import MainWindow
        built, create = [], MainWindow.__init__

        def tabs(window, config, *args, **options):
            built.append(replace(config, preview_information='tabs'))
            create(window, built[-1], *args, **options)

        with patch.object(MainWindow, '__init__', tabs):
            window = self.window()
        self.assertEqual(window.preview.information_mode, 'tabs')

    def test_start_of_a_search_does_not_build_the_sections_at_once(self):
        window = self.window()
        filters = window.filters
        filters.show_spellings('running', {})
        filters.reset_facets()
        filters.reset_stale_counts()
        self.assertFalse(filters.built)
        filters.complete()
        self.assertFalse(filters.spelling_section.isHidden())
        self.assertEqual(filters.spelling_section.summary_text, 'running')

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


class ResultSortingTests(StallTests):
    def model(self, names):
        from document_search.search.models import SearchHit
        from document_search.ui.results_model import ResultsModel, ResultsProxy, SORT_ROLE
        self.rows = [(SearchHit(name, f'/docs/{name}', '2024-03-01 10:00:00', False, 'pdf', size), None)
                     for size, name in enumerate(names)]
        model, proxy = ResultsModel(), ResultsProxy()
        model.insert_rows(self.rows)
        proxy.setSourceModel(model)
        proxy.setSortRole(SORT_ROLE)
        return model, proxy

    def test_keys_of_a_replaced_list_are_not_reused(self):
        from types import SimpleNamespace
        from document_search.ui.results_filter_proxy import ResultSortKeys
        model = SimpleNamespace(rows=[(SimpleNamespace(variant_index=0), 'b')],
                                format_cell=lambda hit, path, column, exact: path)
        keys = ResultSortKeys(model)
        first = keys.for_column(0)
        self.assertIs(keys.for_column(0), first)
        model.rows = [(SimpleNamespace(variant_index=0), name) for name in 'ca']
        self.assertEqual([value for _, value in keys.for_column(0)], [b'\0c', b'\0a'])

    def test_only_the_sorted_column_keeps_keys(self):
        from document_search.ui.results_filter_proxy import ResultSortKeys
        model, proxy = self.model(['b.pdf', 'C.pdf', 'a.pdf'])
        computed, key = [], ResultSortKeys.key

        def counted(keys, row, column):
            computed.append((row, column))
            return key(keys, row, column)

        with patch.object(ResultSortKeys, 'key', counted):
            proxy.sort(0)
            self.assertEqual(proxy.entries, [2, 0, 1])
            proxy.sort(3)
            self.assertEqual(set(model.sort_keys.columns), {3})
            computed.clear()
            proxy.sort(3, Qt.SortOrder.DescendingOrder)
            self.assertEqual(proxy.entries, [2, 1, 0])
            self.assertEqual(computed, [])
            model.insert_rows(self.model(['d.pdf'])[0].rows)
            self.assertEqual(computed, [(3, 3)])
            proxy.sort(-1)
            self.assertEqual(model.sort_keys.columns, {})

    def test_changed_rows_of_a_page_do_not_touch_the_rows_between(self):
        from dataclasses import replace
        from document_search.ui.result_merging import append_merged_rows
        from document_search.ui.results_filter_proxy import ResultSortKeys
        model, proxy = self.model([f'{letter}.pdf' for letter in reversed('abcdef')])
        proxy.sort(0)
        changed, key = [], ResultSortKeys.key

        def counted(keys, row, column):
            changed.append(row)
            return key(keys, row, column)

        rows = [(replace(self.rows[row][0], match_source='content'), None) for row in (0, 5)]
        with patch.object(ResultSortKeys, 'key', counted):
            append_merged_rows(model, rows, merge_variants=True)
        self.assertNotEqual(model.rows[0], self.rows[0])
        self.assertEqual(changed, [0, 5])
        self.assertEqual(proxy.entries, [5, 4, 3, 2, 1, 0])

    def test_rows_are_located_once_for_a_page_with_many_places(self):
        model, proxy = self.model([f'{number:03}.pdf' for number in range(0, 100, 2)])
        proxy.sort(0)
        proxy.source_rows
        page = self.model([f'{number:03}.pdf' for number in range(1, 100, 2)])[0].rows
        inserted = []
        proxy.rowsInserted.connect(lambda *_: inserted.append(proxy._source_rows))
        model.insert_rows(page)
        self.assertGreater(len(inserted), 40)
        self.assertEqual(set(inserted), {None})
        names = [model.rows[row][0].name for row in proxy.entries]
        self.assertEqual(names, sorted(names))
        self.assertEqual(proxy.source_rows, {source: row for row, source in enumerate(proxy.entries)})


class QtStallTests(StallTests):
    """A stall inside Qt names the last event, its receiver and the timers of the app, never a text or path."""
    def stall(self, kind):
        from document_search import diagnostics
        from document_search.ui.latency import StallWatchdog
        records = []
        watch = StallWatchdog(self.app)
        self.addCleanup(watch.deleteLater)
        watch.stop()
        started = time.monotonic() - 1
        watch.last, watch.stall = started, (started, 'latency.py:run_event_loop:1', '', kind)
        listener = records.append
        diagnostics.add_listener(listener)
        try:
            watch.beat()
        finally:
            diagnostics.remove_listener(listener)
        return next(record for record in records if record['event'] == 'ui_stall')

    def test_event_receiver_and_timers_are_named(self):
        from PySide6.QtCore import QEvent
        from document_search.ui import latency
        from document_search.ui.kit import Button
        from document_search.ui.scrolling import install_wheel_routing
        install_wheel_routing()
        window = self.window()
        window.show()
        button = Button('Private words', parent=window)
        button.show()
        self.app.processEvents()
        self.app.sendEvent(button, QEvent(QEvent.Type.ToolTipChange))
        self.assertEqual(latency._last_event[1:], (QEvent.Type.ToolTipChange, Button, button.property('kit')))
        record = self.stall('qt')
        self.assertEqual((record['last_event'], record['receiver'], record['receiver_kit']),
                         ('ToolTipChange', 'Button', button.property('kit')))
        self.assertRegex(record['timers'], r'^\w+:\d+\*?(x\d+)?( \w+:\d+\*?(x\d+)?)*$')
        self.assertIsInstance(record['window_active'], bool)
        self.assertNotIn('Private words', str(record))

    def test_receivers_that_are_taken_down_are_not_asked(self):
        from unittest.mock import Mock
        from PySide6.QtCore import QEvent
        from document_search.ui import latency
        before = latency._last_event
        for kind in (QEvent.Type.Destroy, QEvent.Type.ChildRemoved):
            receiver = Mock()
            latency.note_event(receiver, QEvent(kind))
            self.assertEqual(receiver.mock_calls, [])
        self.assertIs(latency._last_event, before)

    def test_python_stalls_stay_as_they_were(self):
        self.assertNotIn('timers', self.stall('python'))


class SmallPointsTests(StallTests):
    def test_storage_location_dialog_changes_its_height_at_most_once(self):
        from PySide6.QtCore import QEvent, QObject
        from PySide6.QtWidgets import QLayout
        from document_search.ui.mapping_dialog import MappingDialog
        parent = QWidget()
        parent.config = Config()
        self.addCleanup(parent.close)
        dialog = MappingDialog(parent, '/Beispiel', '', 'SMB')
        self.addCleanup(dialog.close)
        heights, minimum = [], []

        class Sizes(QObject):
            def eventFilter(self, watched, event):
                if event.type() == QEvent.Type.Resize and event.size().height() != event.oldSize().height():
                    heights.append(event.size().height())
                return False

        dialog.show()
        sizes = Sizes()
        dialog.installEventFilter(sizes)
        settle = dialog.setMinimumSize
        dialog.setMinimumSize = lambda size: (minimum.append(size), settle(size))
        self.wait(lambda: dialog._build_complete)
        self.app.processEvents()
        self.assertLessEqual(len(heights), 1)
        self.assertEqual(len(minimum), 1)
        self.assertGreaterEqual(dialog.height(), minimum[0].height())
        # A later line of text in the contents does not reach the window.
        self.assertEqual(dialog.layout().sizeConstraint(), QLayout.SizeConstraint.SetNoConstraint)

    def test_check_waits_for_the_first_word_indexes(self):
        import inspect
        from document_search import testlauf_nachtrag_p
        self.assertEqual(testlauf_nachtrag_p.DICTIONARIES_READY_S, 120)
        self.assertIn('DICTIONARIES_READY_S)', inspect.getsource(testlauf_nachtrag_p))

    def dictionary(self, chosen):
        """Installed are three languages; indexes are only named, not built."""
        from types import SimpleNamespace
        from document_search.search import mythes, vocabulary_index
        from document_search.search.mythes import MyThes, SpellingDictionary
        from document_search.search.related_terms import Thesaurus
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root, spelling, thesauri = Path(folder.name), [], []
        for language in ('fr-fr', 'de-de', 'en-us'):
            paths = [root / f'{language}.{end}' for end in ('dic', 'aff', 'dat', 'idx')]
            for path in paths:
                path.write_text('x', encoding='utf-8')
            spelling.append(SpellingDictionary(language, *paths[:2]))
            thesauri.append(MyThes(language, *paths[2:]))
        requested = []

        def prepare(directory, sources, cancelled):
            requested.append([Path(paths[0]).name for _, paths in sources])
            ready = {}
            for source in sources:
                ready[source] = target = vocabulary_index.index_path(directory, *source)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.touch()
            return ready

        for part in (patch.object(mythes, 'discover', lambda **_: tuple(thesauri)),
                     patch.object(mythes, 'discover_spelling', lambda **_: tuple(spelling)),
                     patch.object(vocabulary_index, 'prepare_indexes', prepare)):
            part.start()
            self.addCleanup(part.stop)
        dictionary = Thesaurus(root / 'words.txt', background=True)
        dictionary.document_languages = chosen
        return SimpleNamespace(source=dictionary, requested=requested)

    def test_indexes_of_the_document_languages_come_first(self):
        case = self.dictionary(('en',))
        mythes, spelling, _ = case.source.load_sources('', threading.Event(), urgent=True)
        self.assertEqual(case.requested, [['en-us.dat', 'en-us.dic']])
        self.assertEqual([item.language for item in (*mythes, *spelling)], ['en-us', 'en-us'])
        self.assertTrue(case.source.sources_waiting)
        mythes, spelling, _ = case.source.load_sources('', threading.Event())
        self.assertEqual(case.requested[1][:2], ['en-us.dat', 'en-us.dic'])
        self.assertEqual([item.language for item in mythes], ['fr-fr', 'de-de', 'en-us'])
        self.assertFalse(case.source.sources_waiting)
        # Finished indexes need no second pass at the next start.
        self.assertEqual(len(case.source.load_sources('', threading.Event(), urgent=True)[0]), 3)
        self.assertFalse(case.source.sources_waiting)

    def test_search_is_released_before_the_other_languages(self):
        from document_search.ui import deferred
        case = self.dictionary(('en',))
        window = self.window()
        related = window.search_flow_part.related
        window._runtime.dictionary = case.source
        reads = []

        def submit(owner, name, operation, done, *failed):
            task = type('Task', (), {'cancelled': threading.Event()})()
            if name == 'vocabulary_sources':
                reads.append((operation, done))
            return task

        with patch.object(deferred, 'submit', submit), patch.object(related, 'start_wordlists'), \
                patch.object(related, 'reset_warm_up'):
            related.load_sources(include_open=False)
            self.assertFalse(case.source.sources_ready)
            operation, done = reads.pop()
            done(operation(threading.Event()))
            self.assertTrue(case.source.sources_ready)
            self.assertEqual([item.language for item in case.source.mythes], ['en-us'])
            operation, done = reads.pop()
            done(operation(threading.Event()))
        self.assertEqual(reads, [])
        self.assertEqual(len(case.source.mythes), 3)


    def test_second_reading_keeps_the_running_build_of_the_word_lists(self):
        from types import SimpleNamespace
        from document_search.search import wordlists
        window = self.window()
        related = window.search_flow_part.related
        window._runtime.config = replace(window._runtime.config, spelling_enabled=True)
        window._runtime.dictionary = SimpleNamespace(base_path=self.root / 'OpenThesaurus.txt', spelling_engines={},
                                                     wordlist_states={})
        item = SimpleNamespace(language='de', dictionary='de.dic', affix='de.aff', indexed_path='')
        jobs = [('de', item)]
        with patch.object(wordlists.Setup, 'start', lambda setup: setup), \
                patch.object(related, 'wordlist_jobs', side_effect=lambda: list(jobs)):
            first = related.start_wordlists(restart=False)
            jobs[0] = ('de', SimpleNamespace(**{**vars(item), 'indexed_path': 'index'}))
            self.assertIs(related.start_wordlists(restart=False), first)
            self.assertFalse(first.cancelled.is_set())
            self.assertIsNot(related.start_wordlists(), first)  # "try again" and changed settings
            self.assertTrue(first.cancelled.is_set())
            second = related.wordlist_setup()
            jobs.append(('en', SimpleNamespace(language='en', dictionary='en.dic', affix='en.aff', indexed_path='')))
            self.assertIs(related.start_wordlists(restart=False), second)
            self.assertEqual(list(window._runtime.dictionary.wordlist_states), ['de', 'en'])
            jobs[0] = ('de', SimpleNamespace(**{**vars(item), 'dictionary': 'other.dic'}))
            self.assertIsNot(related.start_wordlists(restart=False), second)
            related.stop_wordlists()

    def test_languages_found_later_join_the_running_build(self):
        from types import SimpleNamespace
        from document_search.search import wordlists
        started, release, built = threading.Event(), threading.Event(), []

        def build(job, cancelled, report):
            built.append(job['code'])
            started.set()
            release.wait(10)
            Path(job['target']).parent.mkdir(parents=True, exist_ok=True)
            Path(job['target']).write_bytes(b'x')
            return True

        def item(code):
            for end in ('dic', 'aff'):
                (self.root / f'{code}.{end}').write_text(code, encoding='utf-8')
            return code, SimpleNamespace(language=code, dictionary=self.root / f'{code}.dic', affix=self.root / f'{code}.aff')

        with patch.object(wordlists, 'list_ready', return_value=True), patch.object(wordlists, 'digest', lambda path: ''), \
                patch.dict(wordlists.SOURCES, {code: ('', '') for code in ('de', 'en', 'fr')}), \
                patch('document_search.search.hunspell.library', return_value=object()), \
                patch.object(wordlists.Setup, 'target', lambda setup, code, _: self.root / 'cache' / f'symspell-{code}-1.sqlite3'):
            german, english, french = item('de'), item('en'), item('fr')
            setup = wordlists.Setup(self.root, self.root / 'cache', [german], builder=build).start()
            self.assertTrue(started.wait(10))
            self.assertTrue(setup.extend([german, english]))
            release.set()
            setup.thread.join(10)
            self.assertEqual((built, setup.summary()), (['de', 'en'], (2, 2)))
            self.assertTrue(setup.extend([german, english, french]))  # the first thread has ended
            setup.thread.join(10)
            self.assertEqual((built, setup.summary()), (['de', 'en', 'fr'], (3, 3)))
            self.assertFalse(setup.extend([english, french]))

    def test_style_is_set_only_once(self):
        """``setStyle`` goes through all widgets; an earlier window deleted meanwhile crashed Qt."""
        from document_search.ui.theme import apply_application_style
        apply_application_style(self.app)
        style = self.app.style()
        apply_application_style(self.app)
        self.assertIs(self.app.style(), style)


if __name__ == '__main__':
    unittest.main()
