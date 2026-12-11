"""Actual Qt search-button cancellation, isolated from downloads and other workers."""
from dataclasses import replace
from pathlib import Path
import threading
import unittest
from unittest.mock import patch
from PySide6.QtTest import QTest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication
from document_search.search.models import SearchHit,SearchPage
from document_search.search.service import SearchResults
from document_search.drive.api import DriveResult
from document_search.errors import ConfigurationError
from document_search.ui.workers import Task
from tests import test_ui as fixture

HIT=SearchHit('Synthetisch.txt','/Synthetisch/Synthetisch.txt','',False,'txt',4,'1',doc_id='synthetic')

def result(keyword,mode,offset=0,rows=()):return SearchResults(SearchPage(rows,len(rows),offset,2),tuple(None for _ in rows),keyword,mode)

class SearchCancelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    wait=fixture.UiTests.wait
    def setUp(self):
        fixture.UiTests.setUp(self);self.release=threading.Event();self.started=threading.Event()
        w=self.window;w.config=replace(w.config,include_drive_shared=False);w.service.config=w.config
        w.preview_button.setChecked(False)
    def tearDown(self):
        self.release.set();self.window.cancel();self.wait(lambda:not self.window.jobs)
        fixture.UiTests.tearDown(self)
    def begin_blocked(self):
        w=self.window
        def search(keyword,mode,offset,event,**options):
            self.started.set();self.release.wait(3)
            return result(keyword,mode,offset,(HIT,))
        patcher=patch.object(w.service,'search',side_effect=search);patcher.start();self.addCleanup(patcher.stop)
        w.search_input.setText('synthetisch');QTest.mouseClick(w.search_button,Qt.MouseButton.LeftButton)
        self.wait(self.started.is_set)
    def test_same_button_cancels_and_discards_already_queued_late_response(self):
        w=self.window;self.begin_blocked()
        self.assertEqual(w.search_button.text(),'Abbrechen');self.assertTrue(w.search_button.isEnabled())
        old=w.fetch_id;generation=w.query_generation
        QTest.mouseClick(w.search_button,Qt.MouseButton.LeftButton)
        self.assertGreater(w.query_generation,generation);self.assertTrue(w.paused)
        self.assertEqual(w.search_button.text(),'Suchen');self.assertTrue(w.search_aborted)
        self.assertTrue(w.count_presentation().incomplete);self.assertFalse(w.loaded_completely())
        w.completed(old,'fetch',result('synthetisch','all',0,(HIT,)))
        self.release.set();self.wait(lambda:not w.jobs)
        self.assertEqual(w.model.rows,[]);self.assertIn('Suche abgebrochen',w.status.text())
        w.cancel_search();self.assertEqual(w.model.rows,[])
    def test_empty_or_invalid_edited_text_does_not_disable_the_running_cancel_button(self):
        w=self.window;self.begin_blocked()
        for text in ('','""'):
            w.search_input.setText(text);w.update_slow_query_notice()
            self.assertTrue(w.search_button.isEnabled());self.assertEqual(w.search_button.text(),'Abbrechen')
        QTest.mouseClick(w.search_button,Qt.MouseButton.LeftButton)
        self.assertTrue(w.search_aborted);self.release.set();self.wait(lambda:not w.jobs)
        w.search_input.setText('');w.update_slow_query_notice();self.assertFalse(w.search_button.isEnabled())
        self.assertEqual(w.search_button.text(),'Neu suchen' if w.search_bar.compact else 'Suche aktualisieren')
    def test_new_search_can_finish_while_the_cancelled_transport_is_still_returning(self):
        w=self.window;self.begin_blocked();old=w.fetch_id
        QTest.mouseClick(w.search_button,Qt.MouseButton.LeftButton)
        with patch.object(w.service,'search',side_effect=lambda key,mode,offset,event,**opts:result(key,mode,offset)):
            w.search_input.setText('neu');w.start_search()
            self.wait(lambda:not w.search_running() and w.end_state=='observed')
        self.assertFalse(w.search_aborted);self.assertNotEqual(old,w.fetch_id)
        self.release.set();self.wait(lambda:not w.jobs)
        self.assertEqual(w.model.rows,[]);self.assertEqual(w.search_button.text(),'Suchen')
    def test_pagination_timer_and_native_count_wait_are_bound_to_cancelled_generation(self):
        w=self.window;self.begin_blocked();generation=w.query_generation
        w.prefetch_pending=True;w.count_state='pending';w.count_resume=(generation,2)
        w.model.append_rows([(HIT,None)])
        w.cancel_search()
        with patch.object(w.search_flow_part,'fetch_results') as fetch:
            w.scheduled_fetch(generation,2);w.continue_after_count();fetch.assert_not_called()
        self.assertIsNone(w.count_resume);self.assertEqual(len(w.model.rows),1)
        self.assertNotIn('Abruf beendet',w.result_status.summary.text())
    def test_drive_only_cancel_disallows_late_progress_and_completion(self):
        w=self.window;w.nas_filters.base=replace(w.nas_filters.base,where='shared')
        def drive(query,event,**options):
            self.started.set();self.release.wait(3);return True,DriveResult((replace(HIT,source='drive'),)),()
        with patch.object(w.service,'drive_search',side_effect=drive):
            w.search_input.setText('synthetisch');w.start_search();self.wait(self.started.is_set)
            task=w.drive.task;revision=w.drive.revision
            self.assertEqual(w.search_button.text(),'Abbrechen');w.search_button.click()
            self.assertFalse(w.drive.running);self.assertIn('abgebrochen',w.drive.status)
            w.drive.progress(task.identifier,'drive',(revision,[(HIT,None)]))
            self.release.set();self.wait(lambda:not w.jobs)
        self.assertFalse(w.model.rows);self.assertTrue(w.count_presentation().incomplete)
    def test_search_cancel_leaves_independent_transfer_and_ocr_worker_running(self):
        w=self.window;self.begin_blocked();download_started=threading.Event();ocr_started=threading.Event()
        transfer_release=threading.Event();ocr_release=threading.Event()
        self.addCleanup(transfer_release.set);self.addCleanup(ocr_release.set)
        def download(event):download_started.set();transfer_release.wait(3);return Path('synthetic-download')
        w.transfers.manager.add([(('synthetic',),'Synthetisch.txt','universal',download)],group=1)
        w.request_id+=1
        def ocr(event):ocr_started.set();ocr_release.wait(3)
        task=Task(w.request_id,'ocr',ocr);task.signals.finished.connect(w.finished);w.jobs[task.identifier]=task;w.pool.start(task)
        self.wait(lambda:download_started.is_set() and ocr_started.is_set())
        w.search_button.click()
        self.assertFalse(task.cancelled.is_set());self.assertTrue(w.transfers.manager.busy)
        self.assertNotEqual(w.transfers.manager.snapshots()[0].state,'cancelled')
        # Escape uses the same search-only scope on a subsequent active search.
        w.start_search();self.assertTrue(w.search_running());w.escape()
        self.assertFalse(task.cancelled.is_set());self.assertTrue(w.transfers.manager.busy)
        self.assertNotEqual(w.transfers.manager.snapshots()[0].state,'cancelled')
        self.release.set();transfer_release.set();ocr_release.set();self.wait(lambda:not w.jobs and not w.transfers.manager.busy)
        self.assertEqual(w.transfers.manager.snapshots()[0].state,'completed')
    def test_failure_and_success_restore_the_original_dirty_label(self):
        w=self.window
        with patch.object(w.service,'search',side_effect=ConfigurationError('Synthetischer Fehler')):
            w.search_input.setText('synthetisch');w.start_search();self.wait(lambda:not w.jobs)
        self.assertFalse(w.search_running());self.assertEqual(w.search_button.text(),'Suchen')
        w.search_input.setText('geändert');w.prepare_query();self.assertEqual(w.search_button.text(),'Neu suchen' if w.search_bar.compact else 'Suche aktualisieren')
        self.begin_blocked();self.assertEqual(w.search_button.text(),'Abbrechen')
        # Runde nach 0461b (1): geänderter Text während der Suche → der Knopf sucht neu statt abzubrechen.
        w.search_input.setText('weiter geändert');w.prepare_query()
        self.assertEqual(w.search_button.text(),'Neu suchen' if w.search_bar.compact else 'Suche aktualisieren')
        w.search_input.setText('synthetisch');w.prepare_query()
        self.assertEqual(w.search_button.text(),'Abbrechen');w.cancel_search()
        self.assertEqual(w.search_button.text(),'Suchen')
