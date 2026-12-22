"""Auftrag 32: filter lifetime, native input, reusable drafts and bounded logs."""
import json
import tempfile
import threading
import time
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch, Mock
from PySide6.QtCore import QObject, QEvent, QPoint, QPointF, QSettings, Qt, SIGNAL
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget
from shiboken6 import delete, isValid
from document_search.config.settings import Config
from document_search.ui.document_preview import DocumentPreview
from document_search.ui.window_input import application_filters
from tests.main_parts_fixture import composition
from tests.waiting import wait_for, wait_for_stable


class EventFilterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])

    def test_main_window_has_no_persistent_application_filter(self):
        installed=set()
        install,remove=QObject.installEventFilter,QObject.removeEventFilter
        def add(target,observer):
            if target is self.app:installed.add(observer)
            return install(target,observer)
        def discard(target,observer):
            if target is self.app:installed.discard(observer)
            return remove(target,observer)
        with patch.object(QObject,'installEventFilter',add),patch.object(QObject,'removeEventFilter',discard):
            owner=composition(self);owner.show()
            for _ in range(8):self.app.processEvents()
            self.assertFalse(installed)
            self.assertEqual(len(application_filters()),0)
            from document_search.testlauf_widgets import WindowObserver
            observer=WindowObserver(owner)
            self.assertEqual(len(application_filters()),0)
            self.assertFalse(installed)
            observer.stop()
            self.assertEqual(len(application_filters()),0)
            self.assertFalse(installed)

    def test_native_window_input_records_activity_and_routes_wheel_once(self):
        owner=composition(self);owner.show();owner.filter_button.setChecked(True)
        owner.search_flow_part.connection_changed('connected','Verbunden (synthetisch)','connected')
        from document_search.search.models import SearchHit
        owner.model.append_rows([(SearchHit('Synthetic.pdf','/Synthetic/Synthetic.pdf','',False,extension='pdf'),None)])
        owner.update_load_controls()
        owner.filters.set_facets({'categories':{'documents':40},'extensions':{'pdf':40},'shares':{f'share-{i}':i+1 for i in range(12)}})
        owner.filters.extra.set_expanded(True)
        for _ in range(4):self.app.processEvents()
        target=owner.filters.min_bytes.amount
        owner.filter_scroll.ensureWidgetVisible(target);self.app.processEvents()
        point=target.mapToGlobal(target.rect().center())
        before=target.value();bar=owner.filter_scroll.verticalScrollBar();scroll=bar.value()
        self.assertGreaterEqual(scroll,35)
        event=QWheelEvent(QPointF(owner.mapFromGlobal(point)),QPointF(point),QPoint(0,35),QPoint(),
            Qt.MouseButton.NoButton,Qt.KeyboardModifier.NoModifier,Qt.ScrollPhase.ScrollUpdate,False)
        QApplication.sendEvent(owner.windowHandle(),event)
        self.assertEqual(bar.value(),scroll-35)
        self.assertEqual(target.value(),before)
        owner.activity.last_input=None
        QTest.mouseClick(owner.windowHandle(),Qt.MouseButton.LeftButton,pos=owner.search_input.mapTo(owner,owner.search_input.rect().center()))
        self.assertIsNotNone(owner.activity.last_input)
        self.assertIsNotNone(owner.service.sessions().last_user_activity)

    def test_scoped_input_and_wheel_filters_stop_idempotently(self):
        from document_search.ui.window_input import WindowInput
        from document_search.ui.scrolling import WheelRouting
        owner=composition(self);owner.show()
        for _ in range(4):self.app.processEvents()
        callback=Mock(return_value=False)
        watch=WindowInput(owner,callback,owner)
        wheel=WheelRouting(self.app)
        watch.attach_windows()
        watch.attach_windows()
        QTest.keyClick(owner.windowHandle(), Qt.Key.Key_F20)
        callback.assert_called_once()
        callback.reset_mock()
        self.assertTrue(wheel.widgets)
        watch.stop();watch.stop();wheel.stop();wheel.stop()
        self.assertFalse(wheel.widgets)
        watch.attach_windows()
        wheel.register_tree(owner)
        self.assertFalse(wheel.widgets)
        QTest.keyClick(owner.windowHandle(),Qt.Key.Key_F20)
        callback.assert_not_called()

    def test_native_windows_are_reobserved_without_destroyed_receivers(self):
        from document_search.ui.window_input import WindowInput

        callback = Mock(return_value=False)
        watch = WindowInput(self.app, callback)
        self.addCleanup(delete, watch)
        self.addCleanup(watch.stop)
        for _ in range(20):
            window = QWidget()
            try:
                window.show()
                handle = window.windowHandle()
                watch.attach_windows()
                self.assertEqual(handle.receivers(SIGNAL("destroyed(QObject*)")), 0)
                self.assertEqual(handle.receivers(SIGNAL("destroyed()")), 0)
                callback.reset_mock()
                QTest.keyClick(handle, Qt.Key.Key_F20)
                callback.assert_called_once()
            finally:
                delete(window)
            self.assertFalse(isValid(handle))

    def test_retained_settings_discard_draft_and_reload_current_configuration(self):
        owner=composition(self)
        dialog=owner.prepare_settings('files');dialog.show();self.app.processEvents()
        original=dialog.download_cache_mb.value();dialog.download_cache_mb.setValue(original+1)
        dialog.reject();owner.finish_settings(dialog,dialog.result())
        owner.config=replace(owner.config,history_limit=321)
        again=owner.prepare_settings('search')
        self.assertIs(again,dialog);self.assertEqual(again.history_limit.value(),321)
        self.assertEqual(again.download_cache_mb.value(),original)
        self.assertEqual(Config.from_settings(again.collect_values()),owner.config)
        self.assertFalse(again.save_button.isEnabled())
        again.reject();owner.finish_settings(again,again.result())

    def test_reopening_settings_ten_times_keeps_the_label_count(self):
        from PySide6.QtWidgets import QLabel
        from document_search.ui.settings_pages import ensure_page
        owner = composition(self)
        dialog = owner.prepare_settings('processing')
        for name in dialog._page_hosts:
            ensure_page(dialog, name)
        dialog.show()
        wait_for(lambda: not dialog._frame_pending)
        dialog.reject()
        owner.finish_settings(dialog, dialog.result())
        labels = len(dialog.findChildren(QLabel))
        for _ in range(10):
            current = owner.prepare_settings('processing')
            self.assertIs(current, dialog)
            current.show()
            wait_for(lambda: not current._frame_pending)
            self.assertEqual(len(current.findChildren(QLabel)), labels)
            current.reject()
            owner.finish_settings(current, current.result())

    def test_settings_are_built_when_requested_and_keep_equal_margins(self):
        from document_search.ui.settings_pages import PAGE_KEYS, ensure_page

        owner = composition(self)
        wait_for(lambda: not owner.jobs)
        self.assertIsNone(owner.settingsFlow.cached_dialog)
        dialog = owner.prepare_settings('programs')
        self.assertEqual(dialog._built_pages, {'programs'})
        self.assertFalse(dialog.isVisible())
        for key in PAGE_KEYS:
            ensure_page(dialog, key)
            dialog.tabs.set_page(key)
            self.assertFalse(dialog._page_hosts[key].widget().isHidden())
        margins = {host.widget().layout().contentsMargins().left() for host in dialog._page_hosts.values()}
        self.assertEqual(margins, {16})

    def test_reopening_does_not_reload_an_incomplete_placement_form(self):
        from document_search.ui.settings_pages import advance_page,ensure_page
        owner=composition(self)
        dialog=owner.prepare_settings('connection')
        while 'placement' not in dialog.__dict__:advance_page(dialog,'processing')
        self.assertNotIn('processing',dialog._built_pages)
        self.assertFalse(hasattr(dialog.placement,'example'))
        dialog.reject();owner.finish_settings(dialog,dialog.result())
        self.assertIs(owner.prepare_settings('files'),dialog)
        ensure_page(dialog,'processing')
        self.assertEqual(Config.from_settings(dialog.collect_values()),owner.config)
        dialog.reject();owner.finish_settings(dialog,dialog.result())

    def test_three_preview_modes_and_menu_preference_roundtrip(self):
        with tempfile.TemporaryDirectory() as folder:
            settings=QSettings(str(Path(folder)/'layout.ini'),QSettings.Format.IniFormat)
            pane=DocumentPreview(settings=settings);self.addCleanup(pane.close)
            pane.resize(600,600);pane.show()
            for mode,tabbed in (('beside',False),('tabs',True),('auto',True)):
                pane.set_information_mode(mode)
                self.app.processEvents();pane.set_layout('right')
                self.assertEqual(pane.tabs.isVisible(),tabbed)
                if not tabbed:self.assertEqual(pane.splitter.orientation(),Qt.Orientation.Vertical)
            pane.tools.information_actions['tabs'].trigger()
            reopened=DocumentPreview(settings=settings);self.addCleanup(reopened.close)
            self.assertEqual(reopened.information_mode,'tabs')
            pane.resize(1000,600);pane.set_information_mode('auto');self.app.processEvents();pane.set_layout('right')
            self.assertTrue(pane.tabs.isHidden())
            self.assertEqual(pane.splitter.orientation(),Qt.Orientation.Horizontal)
            self.assertEqual(Config.from_settings(Config(preview_information='tabs').to_settings()).preview_information,'tabs')


class RouteLogTests(unittest.TestCase):
    def test_progress_and_final_batches_share_one_detail_budget(self):
        from document_search.search.route_diagnostics import summarized_routes,record
        @summarized_routes
        def batch():
            for _ in range(30):record('drive','unknown','no_access_evidence')
        @summarized_routes
        def search():batch();batch()
        with patch('document_search.search.route_diagnostics.event') as event:search()
        summaries=[call.kwargs for call in event.call_args_list if call.args[0]=='storage_route_summary']
        self.assertEqual(len(summaries),1);self.assertEqual(summaries[0]['count'],60)
        self.assertEqual(sum(call.args[0]=='storage_route' for call in event.call_args_list),20)

    def test_summary_retains_all_counts_with_at_most_twenty_deviations(self):
        from document_search import diagnostics
        from document_search.search.route_diagnostics import summarized_routes,record
        events=[];diagnostics.add_listener(events.append);self.addCleanup(diagnostics.remove_listener,events.append)
        @summarized_routes
        def search():
            for _ in range(100):record('universal','local','classified')
            for _ in range(30):record('drive','nas_only','nas_only_no_local_route')
            for _ in range(25):record('drive','unavailable','nas_only_mapped_path_unavailable')
            record('drive','cached','classified')
            record('drive','smb','classified')
        search();search()
        summaries=[row for row in events if row['event']=='storage_route_summary']
        self.assertEqual(len(summaries),2)
        for row in summaries:
            self.assertEqual(row['count'],157)
            self.assertEqual(row['route_details'],20)
            self.assertEqual(json.loads(row['routes']),[
                dict(state='cached',reason='classified',count=1),
                dict(state='local',reason='classified',count=100),
                dict(state='nas_only',reason='nas_only_no_local_route',count=30),
                dict(state='smb',reason='classified',count=1),
                dict(state='unavailable',reason='nas_only_mapped_path_unavailable',count=25)])
        details=[row for row in events if row['event']=='storage_route']
        self.assertEqual(len(details),40);self.assertTrue(all(row['state']=='unavailable' for row in details))

    def test_concurrent_searches_keep_separate_summaries_on_failure(self):
        from document_search.search.route_diagnostics import summarized_routes,record
        barrier=threading.Barrier(2)
        @summarized_routes
        def search(state):
            for _ in range(3):record('universal',state,'classified')
            barrier.wait()
            if state=='unknown':raise ValueError('synthetic')
        def run(state):
            try:search(state)
            except ValueError:pass
        with patch('document_search.search.route_diagnostics.event') as event:
            threads=[threading.Thread(target=run,args=(state,)) for state in ('local','unknown')]
            for thread in threads:thread.start()
            for thread in threads:thread.join(5);self.assertFalse(thread.is_alive())
        summaries=[call.kwargs for call in event.call_args_list if call.args[0]=='storage_route_summary']
        self.assertEqual(sorted(row['count'] for row in summaries),[3,3])
        self.assertTrue(all(len(json.loads(row['routes']))==1 for row in summaries))


class AcceptanceMetricTests(unittest.TestCase):
    from tests import test_testlauf_erweiterung as fixture
    setUpClass=classmethod(fixture.ExtendedUiTests.setUpClass.__func__)
    setUp=fixture.ExtendedUiTests.setUp
    tearDown=fixture.ExtendedUiTests.tearDown
    run_steps=fixture.ExtendedUiTests.run_steps
    add_hits=fixture.ExtendedUiTests.add_hits

    def test_preview_modes_and_filter_count_are_measurable_without_saving(self):
        from tests.test_testlauf_erweiterung import step
        from document_search.preview.reader import Preview
        hit,_=self.add_hits()[0]
        self.window.preview.show_details(hit,None,'')
        self.window.preview.show_preview(Preview('text','Synthetic text'),'Synthetic.txt')
        with patch.object(self.window.settings_store,'save') as save:
            code,report=self.run_steps([step('pruefe',anwendungsfilter=1)]+[
                step('vorschau_layout',wert='rechts',informationen=mode,breite=600)
                for mode in ('beside','tabs','auto')])
        self.assertEqual(code,0,[(row.get('fehler')) for row in report['schritte']])
        save.assert_not_called()
        for row,expected in zip(report['schritte'][1:],[[],['Document','Information'],['Document','Information']]):
            self.assertEqual(row['messwerte']['reiter'],expected)
            self.assertLessEqual(row['messwerte']['abstand_oben'],8)
            self.assertEqual(row['messwerte']['vorschaubreite'],600)

    def test_new_plan_parameters_are_validated_strictly(self):
        from document_search.testlauf import validate_plan,load_plan
        from document_search.errors import ConfigurationError
        load_plan('tests/fixtures/pruefplaene/0400-handpruefung.json')
        for record in (dict(aktion='pruefe',anwendungsfilter=True),
            dict(aktion='vorschau_layout',wert='rechts',informationen='invalid'),
            dict(aktion='vorschau_layout',wert='rechts',breite=100),
            dict(aktion='protokoll_pruefen',ereignisse=['ui_stall'],hoechstens=0,erstes_bild_ms=0)):
            with self.assertRaises(ConfigurationError):validate_plan([record])

    def test_pdf_viewer_minimums_keep_900px_request_inside_window(self):
        from document_search.ui.pdf_audit_dialog import PdfAuditDialog
        dialog=PdfAuditDialog(self.root/'audit.sqlite',self.window.layout_settings,self.window)
        self.addCleanup(dialog.close)
        dialog.resize(900,560);dialog.show()
        pane=dialog.page_preview.preview
        wait_for_stable(lambda: (dialog.size(), dialog.page_preview.size(),
                                 pane.pane_header.geometry(), pane.notice.geometry(), pane.message.geometry()),
                        ready=lambda: dialog._build_complete and dialog.isVisible())
        for widget in (pane.pane_header,pane.notice,pane.message):
            if not widget.isVisible():continue
            point=widget.mapTo(dialog,QPoint())
            self.assertLessEqual(point.x()+widget.width(),dialog.width())
        self.assertGreaterEqual(dialog.page_preview.width(),dialog.page_preview.minimumWidth())
        pane.tools.information_actions['tabs'].trigger()
        self.assertEqual(self.window.config.preview_information,'tabs')
        self.assertEqual(self.window.preview.information_mode,'tabs')
        self.window.preview.set_information_mode('beside')
        self.assertEqual(pane.information_mode,'beside')

    def test_pdf_and_search_header_are_measurable(self):
        from tests.test_testlauf_erweiterung import step
        self.window.resize(1100, 760)
        code, report = self.run_steps([
            step('oberflaeche', bereich='suchkopf'),
            step('suchwort', wert='sommerurlaub reisebericht dokumentensammlung jahresübersicht ' * 10),
            step('oberflaeche', bereich='suchkopf', gekuerzt=True),
            step('oberflaeche', bereich='pdf_pruefung', vorschau=True, ablageformular=True, markierungskopf=True),
            step('oberflaeche', bereich='pdf_pruefung', vorschau=False, markierungskopf=True),
        ], policy='weiter')
        errors = [(entry['nummer'], entry.get('fehler'),
                   {key: value for key, value in entry['messwerte'].items() if key in (
                       'ungezeichnet','oberkanten','liste_breite','mit_datei','ocr_wechsel',
                       'suchkopf_hoehe','satz_zeilen','gekuerzt','satz_rechts','ablageformular','markierungskopf')})
                  for entry in report['schritte'] if not entry['ok']]
        self.assertEqual(code, 0, errors)
        with_preview, without_preview = (entry['messwerte'] for entry in report['schritte'][-2:])
        for metrics in (with_preview, without_preview):
            self.assertEqual(metrics['markierungskopf']['text'], '')
            self.assertFalse(metrics['markierungskopf']['gekuerzt'])
        filing = with_preview['ablageformular']
        self.assertEqual(set(filing), {'intern', 'extern'})
        for values in filing.values():
            self.assertEqual({mode: option['trennlinien'] for mode, option in values['optionen'].items()},
                             dict(replace=0, adjacent=0, subfolder=0, folder=0))

    def test_recycle_sections_and_duration_filter_are_measurable(self):
        from tests.test_testlauf_erweiterung import step
        from document_search import diagnostics
        from document_search.testlauf import Testlauf
        hit, path = self.add_hits(1)[0]
        self.window.model.append_rows([(replace(hit, share_path='/Freigabe/#recycle/Beispiel.txt'), path)])
        self.window.refresh_facets()
        original = Testlauf.protocol_step
        def protocol(runner, parameters):
            for elapsed in (999, 1000, 1001, None):
                diagnostics.event('ui_stall', elapsed_ms=elapsed)
            original(runner, parameters)
        with patch.object(Testlauf, 'protocol_step', protocol):
            code, report = self.run_steps([
                step('einstellung', schluessel='sections', wert=True),
                step('oberflaeche', bereich='papierkorb'),
                step('einstellung', schluessel='hide_recycle', wert=False),
                step('oberflaeche', bereich='papierkorb'),
                step('einstellung', schluessel='sections', wert=False),
                step('oberflaeche', bereich='papierkorb'),
                step('protokoll_pruefen', ereignisse=['ui_stall'], hoechstens=2, ab_ms=1000),
            ])
        self.assertEqual(code, 0, [entry.get('fehler') for entry in report['schritte']])
        self.assertEqual(report['schritte'][-1]['messwerte']['ereignis_anzahl'], 2)
