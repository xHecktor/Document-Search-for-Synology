"""Synthetic section, menu-lifetime and acceptance-plan regressions."""
from collections import Counter
from types import SimpleNamespace
import gc
import threading
import unittest
from unittest.mock import patch
from PySide6.QtCore import Qt,QPoint
from PySide6.QtTest import QTest
from shiboken6 import isValid,delete
from document_search import diagnostics
from document_search.errors import ConfigurationError
from document_search.search.models import SearchHit
from document_search.search.result_filters import ResultFilters
from document_search.testlauf import validate_plan
from document_search.testlauf_steps import ExtendedSteps
from document_search.ui.results_model import SECTION_ROLE
from tests import test_testlauf as fixture


class SectionAndMenuTests(unittest.TestCase):
    setUpClass=classmethod(fixture.UiScenarioTests.setUpClass.__func__)
    setUp=fixture.UiScenarioTests.setUp
    tearDown=fixture.UiScenarioTests.tearDown
    run_steps=fixture.UiScenarioTests.run_steps

    def seed(self,drive=False):
        w=self.window;w.drive.enabled=True;w.drive.available=True;w.drive.outcome='';w.drive.complete=True
        hits=[SearchHit('Synthetic A.txt','/Synthetic/A.txt','',False)]
        if drive:hits.append(SearchHit('Synthetic B.txt','/Synthetic/B.txt','',False,source='drive',doc_id='drive:synthetic'))
        w.model.append_rows([(hit,None) for hit in hits]);w.update_load_controls();self.app.processEvents()

    def click_header(self,source):
        w=self.window
        index=next(w.proxy.index(row,0) for row in w.proxy.header_positions if w.proxy.index(row,0).data(SECTION_ROLE)==source)
        w.table.scrollTo(index);self.app.processEvents()
        QTest.mouseClick(w.table.viewport(),Qt.MouseButton.LeftButton,pos=w.table.visualRect(index).center())
        self.app.processEvents()

    def test_single_section_can_be_collapsed_and_reopened_without_filtering(self):
        self.seed();w=self.window;notice=w.connection_notice
        before=w.filters.pane_header.detail.text();self.assertEqual(before,'1 von 1')
        self.click_header('universal')
        self.assertEqual(w.proxy.rowCount(),1);self.assertEqual(w.proxy.visible_hits,1)
        self.assertIs(notice.body_stack.currentWidget(),notice.result_widget)
        self.assertEqual(w.filters.pane_header.detail.text(),before)
        self.assertIn('Deine Dateien (1)',w.proxy.index(0,0).data())
        self.assertEqual(w.count_presentation().hidden,0);self.assertFalse(w.empty_notice.text())
        self.click_header('universal')
        self.assertEqual(w.proxy.rowCount(),2);self.assertFalse(w.proxy.collapsed)

    def test_two_collapsed_headers_remain_but_real_filter_exclusion_uses_empty_page(self):
        self.seed(drive=True);w=self.window;notice=w.connection_notice
        self.click_header('universal');self.click_header('drive')
        self.assertEqual(w.proxy.rowCount(),2);self.assertEqual(w.proxy.visible_hits,2)
        self.assertIs(notice.body_stack.currentWidget(),notice.result_widget)
        self.assertEqual(w.filters.pane_header.detail.text(),'2 von 2')
        w.proxy.set_filters(ResultFilters(text='not-present-synthetic'));w.update_load_controls()
        self.assertEqual(w.proxy.visible_hits,0);self.assertIs(notice.body_stack.currentWidget(),notice.empty_scroll)
        self.assertIn('Keine Treffer',notice.empty.title.text())
        w.proxy.set_filters(ResultFilters());w.update_load_controls()
        self.assertEqual(w.proxy.rowCount(),2);self.assertIs(notice.body_stack.currentWidget(),notice.result_widget)
        self.click_header('drive');self.assertEqual(w.proxy.rowCount(),3)

    def test_append_sort_and_filters_keep_collapse_until_new_search(self):
        self.seed();w=self.window;self.click_header('universal')
        w.proxy.sort(0);w.proxy.sort(5);w.proxy.set_filters(ResultFilters())
        w.model.append_rows([(SearchHit('Synthetic C.txt','/Synthetic/C.txt','',False),None)])
        self.assertEqual(w.proxy.collapsed,{'universal'});self.assertEqual(w.proxy.rowCount(),1)
        self.assertIn('(2)',w.proxy.index(0,0).data())
        w.search_input.setText('new-synthetic-query');w.start_search()
        self.assertFalse(w.proxy.collapsed)

    def test_plan_actions_measure_headers_and_record_automatic_reopening(self):
        self.seed();w=self.window
        code,report=self.run_steps([dict(aktion='abschnitt',quelle='universal',zustand='aus'),dict(aktion='abschnitt',quelle='universal',zustand='ein'),dict(aktion='abschnitt',quelle='universal',zustand='aus'),dict(aktion='markiere_treffer',name='Synthetic A.txt'),dict(aktion='protokoll_pruefen',ereignisse=['ui_exception'],hoechstens=0)])
        self.assertEqual(code,0,report)
        closed,opened=report['schritte'][0]['messwerte'],report['schritte'][1]['messwerte']
        self.assertEqual(closed['sichtbare_seite'],'liste');self.assertEqual(closed['trefferfilter_kopf'],'1 von 1')
        self.assertTrue(closed['kopfzeilen'][0]['eingeklappt']);self.assertFalse(opened['kopfzeilen'][0]['eingeklappt'])
        self.assertEqual(report['schritte'][3]['messwerte']['automatisch_aufgeklappte_abschnitte'],['universal'])
        self.assertEqual(report['schritte'][4]['messwerte']['ereignis_anzahl'],0)

    def test_menu_clear_after_splitter_and_selection_preserves_owned_commands(self):
        self.seed();w=self.window;batch=w.batch;records=[]
        diagnostics.add_listener(records.append);self.addCleanup(lambda:diagnostics.remove_listener(records.append))
        w.detach_preview();self.app.processEvents();self.assertEqual(type(w.preview.window()).__name__,'WorkspaceDialog')
        w.preview.details_button.setChecked(True);handle=w.preview.splitter.handle(1)
        QTest.mousePress(handle,Qt.MouseButton.LeftButton,pos=handle.rect().center())
        QTest.mouseMove(handle,handle.rect().center()+QPoint(0,30))
        QTest.mouseRelease(handle,Qt.MouseButton.LeftButton,pos=handle.rect().center())
        batch.preview_menu.clear();gc.collect();w.dock_preview()
        self.assertTrue(isValid(batch.selected_preview_action));self.assertTrue(isValid(batch.all_button))
        w.table.setCurrentIndex(w.proxy.index(1,0));batch.update_controls();self.app.processEvents()
        self.assertEqual(batch.preview_menu.actions(),[batch.selected_preview_action,batch.visible_preview_action])
        self.assertIs(batch.selected_preview_action.parent(),batch)
        with patch.object(batch,'start') as start:
            batch.selected_preview_action.trigger();start.assert_called_once_with('preview')
        self.assertEqual(sum(row['event']=='preview_menu_action_removed' for row in records),2)
        popup=batch.preview_menu;delete(popup);batch.update_controls()
        self.assertFalse(isValid(popup));self.assertTrue(isValid(batch.preview_menu));self.assertTrue(isValid(batch.selected_preview_action))
        self.assertIs(batch.all_button.menu(),batch.preview_menu)
        self.assertEqual(sum(row['event']=='preview_menu_destroyed' for row in records),1)
        self.assertFalse([row for row in records if row['event']=='ui_exception'])


class ProtocolTests(unittest.TestCase):
    def test_counts_cover_run_start_even_after_detail_log_limit(self):
        controller=SimpleNamespace(report=SimpleNamespace(lock=threading.RLock()),diagnostic_counts=Counter(),diagnostic_events=[],extra={})
        for _ in range(2050):ExtendedSteps.record_diagnostic(controller,dict(event='synthetic_event'))
        self.assertEqual(len(controller.diagnostic_events),2000)
        with self.assertRaises(AssertionError):ExtendedSteps.protocol_step(controller,dict(ereignisse=['synthetic_event'],hoechstens=2049))
        self.assertEqual(controller.extra['ereignis_anzahl'],2050)
        ExtendedSteps.protocol_step(controller,dict(ereignisse=['synthetic_event'],hoechstens=2050))

    def test_validation_rejects_bad_states_and_event_limits(self):
        bad=[dict(aktion='abschnitt',quelle='other',zustand='aus'),dict(aktion='abschnitt',quelle='drive',zustand='toggle'),dict(aktion='protokoll_pruefen',ereignisse=[],hoechstens=0),dict(aktion='protokoll_pruefen',ereignisse=['ui_exception'],hoechstens=True),dict(aktion='protokoll_pruefen',ereignisse=['ui_exception','ui_exception'],hoechstens=0)]
        for step in bad:
            with self.subTest(step=step),self.assertRaises(ConfigurationError):validate_plan([step])
