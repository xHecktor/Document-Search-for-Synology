"""Regressions for accidental windows, final widget parents and scoped metrics."""
import time
import unittest
from unittest.mock import patch
from PySide6.QtCore import QObject, QEvent, QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget, QVBoxLayout, QDialog
from document_search import diagnostics
from document_search.ui.kit import Button, Splitter, ElidedLabel
from document_search.ui.splitter_metrics import MeasuredApplication, watch_splitters
from document_search.ui.latency import StallWatchdog, testlauf_work
from document_search.testlauf_window_metrics import foreign_windows, upper_space
from document_search.testlauf_geometry import geometry_data


class NacharbeitTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.app = QApplication.instance() or QApplication([])

    def settle(self):
        for _ in range(8): self.app.processEvents()

    def test_foreign_window_is_geometry_only_and_expected_dialog_is_allowed(self):
        main=QWidget();main.setWindowTitle('Hauptfenster');main.show();self.addCleanup(main.close)
        dialog=QDialog(main);dialog.window=main;dialog.show();self.addCleanup(dialog.close)
        foreign=QWidget();foreign.setWindowTitle('Versehentlich');foreign.resize(123,87);foreign.show();self.addCleanup(foreign.close)
        rows=foreign_windows(main,dialog)
        self.assertEqual(rows,[dict(klasse='QWidget',titel='Versehentlich',breite=123,hoehe=87)])
        self.assertEqual(set(rows[0]),{'klasse','titel','breite','hoehe'})

    def test_standalone_filter_chips_remain_owned_by_the_panel(self):
        from document_search.ui.result_filter_panel import ResultFilterPanel
        from document_search.search.result_filters import ResultFilters
        panel=ResultFilterPanel(None);self.addCleanup(panel.close)
        panel.restore(ResultFilters(name_none='Synthetisch'));panel.show();self.settle()
        self.assertIs(panel.active_bar.parentWidget(),panel)
        self.assertFalse(panel.active_bar.isWindow())
        self.assertFalse(foreign_windows(panel))

    def test_diagnosis_keeps_log_path_in_dialog_after_refresh(self):
        from tests.main_parts_fixture import composition
        from document_search.ui.dialogs import SettingsDialog
        w=composition(self);dialog=SettingsDialog(w.config,w);self.addCleanup(dialog.close)
        dialog.tabs.set_page('diagnosis');dialog.show();dialog.refresh_diagnosis();self.settle()
        self.assertIs(dialog.logs_location.window(),dialog)
        self.assertFalse(foreign_windows(w,dialog))
        self.assertFalse(any(label.isWindow() for label in dialog.findChildren(ElidedLabel)))

    def test_program_table_starts_at_top_and_processing_builds_with_final_parent(self):
        from tests.main_parts_fixture import composition
        from document_search.ui.dialogs import SettingsDialog
        from document_search.ui.processing_tasks import ProcessingTasks
        from document_search.ui.kit import Section
        original=ProcessingTasks.build_steps;parents=[]
        def build_steps(tasks):
            parents.append(tasks.parentWidget())
            yield from original(tasks)
        with patch.object(ProcessingTasks,'build_steps',build_steps):
            w=composition(self);dialog=SettingsDialog(w.config,w);self.addCleanup(dialog.close)
            dialog.tabs.set_page('programs');dialog.resize(1200,800);dialog.show();self.settle()
            host=dialog._page_hosts['programs'];table=dialog.components.table
            self.assertLessEqual(upper_space(dialog),24)
            self.assertLess(table.mapTo(host.viewport(),QPoint()).y(),120)
            dialog.tabs.set_page('processing')
        self.assertTrue(parents)
        self.assertIsInstance(parents[0].parentWidget(),Section)
        self.assertIs(dialog.processing_tasks.parentWidget(),parents[0])

    def test_notify_is_native_and_paint_filter_exists_only_during_drag(self):
        self.assertNotIn('notify',MeasuredApplication.__dict__)
        root=QWidget();QVBoxLayout(root);self.addCleanup(root.close)
        split=Splitter(Qt.Orientation.Horizontal,parent=root);root.layout().addWidget(split)
        split.addWidget(Button('Links'));split.addWidget(Button('Rechts'));root.resize(700,300);root.show();self.settle()
        watch_splitters(root);paint=self.app._drag_paint_filter;records=[];diagnostics.add_listener(records.append)
        self.addCleanup(diagnostics.remove_listener,records.append)
        self.assertIsNone(paint.pending)
        handle=split.handle(1);QTest.mousePress(handle,Qt.MouseButton.LeftButton)
        self.assertIsNotNone(paint.pending)
        QTest.mouseMove(handle,QPoint(18,20));root.update();self.settle()
        QTest.mouseRelease(handle,Qt.MouseButton.LeftButton);self.settle()
        self.assertIsNone(paint.pending)
        rows=[r for r in records if r['event']=='splitter_drag']
        self.assertEqual(len(rows),1)
        self.assertGreaterEqual(rows[0]['movements'],1)
        self.assertIn('paint_frames',rows[0]);self.assertIn('paint_mean_ms',rows[0])

    def test_drag_switches_result_delegate_once_per_viewport_paint(self):
        from document_search.search.models import SearchHit
        from document_search.ui.kit import Table
        from document_search.ui.result_delegate import configure_result_delegates
        from document_search.ui.results_model import ResultsModel, ResultsProxy

        root = QWidget()
        self.addCleanup(root.close)
        layout = QVBoxLayout(root)
        splitter = Splitter(Qt.Orientation.Horizontal, parent=root)
        layout.addWidget(splitter)
        splitter.addWidget(Button('Links'))
        table = Table(fill=0)
        splitter.addWidget(table)
        model, proxy = ResultsModel(table), ResultsProxy(table)
        proxy.setSourceModel(model)
        table.setModel(proxy)
        for column in range(1, model.columnCount()):
            table.setColumnHidden(column, True)
        configure_result_delegates(table)
        model.append_rows([(SearchHit(f'{i}.pdf', f'/{i}.pdf', '', False), None) for i in range(10)])
        root.resize(1000, 400)
        root.show()
        splitter.setSizes([200, 800])
        self.settle()
        watch_splitters(root)

        delegate = table.itemDelegateForColumn(0)
        handle = splitter.handle(1)
        with patch.object(delegate, 'begin_drag_frame', wraps=delegate.begin_drag_frame) as begin:
            table.viewport().repaint()
            begin.assert_not_called()
            QTest.mousePress(handle, Qt.MouseButton.LeftButton)
            try:
                table.viewport().repaint()
                begin.assert_called_once()
                self.assertGreater(len(delegate._drag_pixmaps), 1)
            finally:
                QTest.mouseRelease(handle, Qt.MouseButton.LeftButton)
                self.settle()
        self.assertFalse(delegate._drag_pixmaps)
        self.assertIs(delegate._paint_for_frame, type(delegate).paint_cell)

    def test_evidence_pause_is_nested_exception_safe_and_app_stalls_resume(self):
        watch=StallWatchdog(self.app);previous=getattr(self.app,'ui_watchdog',None);self.app.ui_watchdog=watch
        self.addCleanup(setattr,self.app,'ui_watchdog',previous);self.addCleanup(watch.stop)
        records=[];diagnostics.add_listener(records.append);self.addCleanup(diagnostics.remove_listener,records.append)
        QTest.qWait(80)
        with self.assertRaisesRegex(ValueError,'synthetisch'),testlauf_work():
            with testlauf_work():time.sleep(.45)
            raise ValueError('synthetisch')
        QTest.qWait(80);self.assertEqual(watch.pause_depth,0)
        self.assertFalse([r for r in records if r['event']=='ui_stall'])
        time.sleep(.45);QTest.qWait(150)
        self.assertEqual(len([r for r in records if r['event']=='ui_stall']),1)

    def test_every_settings_page_has_at_most_24_pixels_empty_top(self):
        from tests.main_parts_fixture import composition
        from document_search.ui.dialogs import SettingsDialog
        from document_search.ui.settings_pages import PAGE_KEYS
        w=composition(self);dialog=SettingsDialog(w.config,w);self.addCleanup(dialog.close)
        dialog.resize(1200,800);dialog.show()
        for key in PAGE_KEYS:
            dialog.tabs.set_page(key);self.settle()
            with self.subTest(page=key,size='1200x800'):
                self.assertLessEqual(upper_space(dialog),24)
            dialog.showMaximized();self.settle()
            with self.subTest(page=key,size='maximiert'):
                self.assertLessEqual(upper_space(dialog),24)
            dialog.showNormal();dialog.resize(1200,800);self.settle()

    def test_unvisited_scroll_bodies_are_not_constructed(self):
        from document_search.ui.dialogs import SettingsDialog
        from document_search.config.settings import Config
        from document_search.ui.kit import ScrollPane
        dialog=SettingsDialog(Config(),defer_build=True);self.addCleanup(dialog.close)
        self.assertFalse(any(isinstance(host,ScrollPane) for host in dialog._page_hosts.values()))
        dialog.tabs.set_page('search')
        self.assertIsInstance(dialog._page_hosts['search'],ScrollPane)
        self.assertIs(dialog.tabs.stack.currentWidget(),dialog._page_hosts['search'])
        self.assertEqual(sum(isinstance(host,ScrollPane) for host in dialog._page_hosts.values()),1)

    def test_deferred_dialog_paints_before_building_and_keeps_direct_access(self):
        from document_search.ui.deferred_dialog import DeferredContents
        from document_search.ui.latency import measured_open
        order=[]
        class Dialog(DeferredContents,QDialog):
            _content_fields={'button'}
            @measured_open('synthetisch')
            def __init__(self):
                super().__init__();QVBoxLayout(self);self.start_contents(self.build())
            def build(self):
                order.append('build');self.button=Button('Fertig');self.layout().addWidget(self.button);yield
            def paintEvent(self,event):
                order.append('paint');super().paintEvent(event)
        dialog=Dialog();self.addCleanup(dialog.close)
        self.assertFalse(order);dialog.show()
        deadline=time.monotonic()+2
        while not dialog._build_complete and time.monotonic()<deadline:QTest.qWait(5)
        self.assertTrue(dialog._build_complete)
        self.assertLess(order.index('paint'),order.index('build'))
        self.assertIn('first_picture_ms',dialog._open_measurement.values)
        self.assertFalse(dialog._open_measurement.pending)
        direct=Dialog();self.addCleanup(direct.close)
        self.assertEqual(direct.button.text(),'Fertig');self.assertTrue(direct._build_complete)

    def test_protocol_counts_only_app_stalls(self):
        from collections import Counter
        from types import SimpleNamespace
        from document_search.testlauf_steps import ExtendedSteps
        from document_search.testlauf_report import RunReport
        runner=SimpleNamespace(report=RunReport(),diagnostic_counts=Counter(),diagnostic_events=[],active=None)
        ExtendedSteps.record_diagnostic(runner,dict(event='ui_stall',source='testlauf'))
        self.assertEqual(runner.diagnostic_counts['ui_stall'],0)
        ExtendedSteps.record_diagnostic(runner,dict(event='ui_stall'))
        self.assertEqual(runner.diagnostic_counts['ui_stall'],1)
        self.assertEqual(len(runner.diagnostic_events),2)

    def test_empty_space_over_24_pixels_is_rejected(self):
        from types import SimpleNamespace
        from document_search.ui.kit import ScrollPane, Section
        from document_search.testlauf_window_metrics import window_metrics, assert_window_metrics
        dialog=QDialog();self.addCleanup(dialog.close);layout=QVBoxLayout(dialog)
        body=QWidget();rows=QVBoxLayout(body);rows.addSpacing(60);rows.addWidget(Section('Erster Abschnitt'));rows.addStretch()
        host=ScrollPane(body);layout.addWidget(host)
        dialog._page_hosts={'test':host};dialog.tabs=SimpleNamespace(stack=SimpleNamespace(currentWidget=lambda:host))
        dialog.resize(1200,800);dialog.show();self.settle()
        data=window_metrics(dialog)
        self.assertGreater(data['oberer_leerraum'],24)
        with self.assertRaisesRegex(AssertionError,'empty space'):assert_window_metrics(dialog,data)

    def test_collapsed_splitter_content_is_excluded_but_expanded_labels_are_checked(self):
        from PySide6.QtWidgets import QLabel, QSizePolicy
        root=QWidget();QVBoxLayout(root);self.addCleanup(root.close)
        split=Splitter(Qt.Orientation.Horizontal,parent=root);root.layout().addWidget(split)
        left=QWidget();label=QLabel('Absichtlich zu langer Titel im eingeklappten Bereich');label.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred);QVBoxLayout(left).addWidget(label)
        right=QWidget();QVBoxLayout(right).addWidget(Button('Inhalt'))
        split.addWidget(left);split.addWidget(right);root.resize(800,300);root.show();self.settle()
        split.setSizes([40,760]);self.settle()
        self.assertEqual(split.sizes()[0],40)
        self.assertFalse(geometry_data(root)['text_gekuerzt'])
        split.setSizes([100,700]);self.settle()
        self.assertTrue(geometry_data(root)['text_gekuerzt'])


class TestlaufDispatchTests(unittest.TestCase):
    def test_sidebar_metrics_remain_scoped_to_the_testlauf_sidebar(self):
        from PySide6.QtGui import QWindow
        from PySide6.QtWidgets import QTableView
        from document_search.ui.splitter_metrics import TestlaufEventMetrics

        window = QWidget()
        self.addCleanup(window.deleteLater)
        window.table = QTableView(window)
        window.filter_scroll = QWidget(window)
        window.filter_scroll.setProperty('sidebarRegion', 'Trefferfilter')
        measured = QWidget(window.filter_scroll)
        other = QWidget(window)
        native = QWindow()
        self.addCleanup(native.deleteLater)
        metrics = TestlaufEventMetrics(window)
        event = QEvent(QEvent.Type.LayoutRequest)
        # Region at the start of the delivery (filter on the application object), duration afterwards.
        regions = [metrics.sidebar_region(receiver, event, event.type()) for receiver in (measured, other, native)]
        self.assertEqual(regions, [dict(name='Trefferfilter', kind='LayoutRequest', widget='QWidget',
                                        size=measured.width() * measured.height()), None, None])
