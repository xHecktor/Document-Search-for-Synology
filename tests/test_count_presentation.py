"""API scopes and real Qt signal ordering, using only synthetic result objects."""
from dataclasses import replace
from types import SimpleNamespace
import threading
from document_search.i18n import using_region
from document_search.search.result_filters import ResultFilters
import unittest

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication
from document_search.search.counts import NativeCounts
from document_search.search.count_presentation import CountPresentation
from document_search.search.models import SearchHit
from document_search.search.nas_query import NasQuery
from tests import test_ui as fixture


class CountPresentationTests(unittest.TestCase):
    def test_sources_files_folders_and_local_subset_are_distinct(self):
        self.enterContext(using_region("de_DE"))
        view = CountPresentation(200,10,3,2,visible=190,native_file=1000,drive_enabled=True)
        text = view.heading()
        for fragment in ('1.000 NAS file(s) found','200 file(s), 10 folder(s)',
                         '3 file(s), 2 folder(s) loaded','Total unknown',
                         'Loaded: 215 entries','Displayed: 190'):
            self.assertIn(fragment,text)
        self.assertFalse(view.percentage_allowed(200))
        self.assertEqual(replace(view,visible=215).native_file,1000)
        self.assertIn('Displayed: 215',replace(view,visible=215).summary())

    def test_only_matching_file_denominator_allows_percentage(self):
        ordinary = CountPresentation(10,5,native_file=100,loading=True)
        self.assertTrue(ordinary.percentage_allowed(10))
        for changed in (replace(ordinary,drive_enabled=True),replace(ordinary,variants=2),
            replace(ordinary,native_file=None),replace(ordinary,native_file=0),
            replace(ordinary,incomplete=True),replace(ordinary,universal_applicable=False)):
            self.assertFalse(changed.percentage_allowed(10))
        self.assertFalse(ordinary.percentage_allowed(101))

    def test_count_states_zero_and_variants_do_not_invent_totals(self):
        for state,error,expected in [('pending','','Counting in progress'),
            ('unavailable','Zeitüberschreitung','Count failed'),
            ('canceled','Count request canceled.','Count canceled'),
            ('not_requested','','not requested')]:
            with self.subTest(state=state,error=error):
                text=CountPresentation(0,0,count_state='unavailable' if state == 'canceled' else state,
                                       count_error=error, count_canceled=state == 'canceled').heading()
                self.assertIn(expected,text)
                self.assertIn('unknown',text)
                self.assertNotIn('0 NAS file(s) found',text)
        self.assertIn('0 file(s)',CountPresentation(0,0,native_file=0).summary())
        self.assertIn('original search',CountPresentation(20,0,native_file=10,variants=2).summary())
        self.assertIn('loading status: limited',CountPresentation(1,0,incomplete=True).heading())

    def test_drive_only_has_loaded_counts_and_explicit_unknown_total(self):
        text=CountPresentation(0,0,2,1,visible=3,drive_enabled=True,
            universal_applicable=False,drive_scope='Synology Drive (Meine Dateien)').heading()
        self.assertNotIn('Universal Search',text)
        self.assertNotIn('NAS file(s) found',text)
        self.assertIn('Meine Dateien',text)
        self.assertIn('2 file(s), 1 folder(s)',text)
        self.assertIn('Total unknown',text)


class CountSignalUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])

    setUp=fixture.UiTests.setUp
    tearDown=fixture.UiTests.tearDown
    wait=fixture.UiTests.wait

    def row(self,index,*,directory=False,source='universal'):
        return SearchHit(f'Datei-{index}',f'/Freigabe/Datei-{index}','',directory,
                         doc_id=f'synthetic-{index}',source=source)

    def configure(self):
        w=self.window
        w.preview_button.setChecked(False)
        w.search_state.active=SimpleNamespace(query=NasQuery(text='synthetisch'))
        w.drive.enabled=True
        w.drive.available=True
        w.drive.running=True
        w.drive.status='wird geladen …'
        w.loading=True
        return w

    def assert_native_visible(self,w):
        self.assertEqual(w.results_heading.text(),'Search results')
        self.assertIn('42 file(s)',w.result_status.summary.text())
        self.assertIn('42 NAS file(s) found',w.result_status.extra)
        self.assertFalse(w.results_heading.toolTip())
        self.assertFalse(w.result_status.summary.toolTip())

    def test_native_before_drive_survives_progress_completion_and_sorting(self):
        w=self.configure()
        w.count_id=901
        w.completed(901, 'native_counts', NativeCounts(42, 30, 2, 5, 5))
        w.model.append_rows([(self.row(0),None),(self.row(1,directory=True),None)])
        w.update_load_controls()
        self.assert_native_visible(w)
        w.drive.task=SimpleNamespace(identifier=902,cancelled=threading.Event())
        w.drive.progress(902,'drive',(w.drive.revision,[(self.row(2,source='drive'),None)]))
        w.drive.status='vollständig'
        w.drive.running=False
        w.drive.update_sections()
        w.update_load_controls()
        self.assert_native_visible(w)
        w.table.sortByColumn(0,Qt.SortOrder.AscendingOrder)
        w.drive.update_sections()
        self.assert_native_visible(w)
        self.assertIn('1 file(s), 1 folder(s)',w.result_status.extra)
        self.assertEqual(w.progress.maximum(),0)
        self.assertNotIn('%',w.progress.format())

    def test_drive_before_native_preserves_both_sources_and_filter_subset(self):
        w=self.configure()
        w.model.append_rows([(self.row(1,source='drive'),None),
            (self.row(2,source='drive',directory=True),None)])
        w.update_load_controls()
        self.assertIn('unknown',w.result_status.extra)
        self.assertIn('1 file(s), 1 folder(s)',w.result_status.extra)
        w.count_id=901
        w.completed(901, 'native_counts', NativeCounts(42, 30, 2, 5, 5))
        w.model.append_rows([(self.row(3),None)])
        w.update_load_controls()
        self.assert_native_visible(w)
        # Real proxy filtering changes only the visible subset, not native or loaded.
        w.proxy.set_filters(ResultFilters(text='Datei-3'))
        w.update_load_controls()
        self.assert_native_visible(w)
        self.assertIn('Loaded: 3 entries',w.result_status.extra)
        self.assertIn('Displayed: 1',w.result_status.extra)
        w.proxy.set_filters(ResultFilters())
        w.update_load_controls()
        self.assertIn('Displayed: 3',w.result_status.extra)

    def test_pure_universal_percentage_counts_files_excluding_folders(self):
        w=self.configure()
        w.drive.enabled=False
        w.drive.running=False
        w.native_counts=NativeCounts(10,10,0,0,0)
        w.model.append_rows([(self.row(1),None),(self.row(2,directory=True),None)])
        w.update_load_controls()
        self.assertEqual(w.progress.maximum(),10)
        self.assertEqual(w.progress.value(),1)
        self.assertIn('file(s)',w.progress.format())
        w.count_state='pending'
        w.native_counts=None
        w.update_load_controls()
        self.assertEqual(w.progress.maximum(),0)
        w.count_state='unavailable'
        w.search_flow_part.search_progress.count_canceled=True
        w.count_error='Zählabfrage abgebrochen.'
        w.loading=False
        w.stalled_offset=1
        w.update_load_controls()
        self.assertIn('Count canceled',w.result_status.extra)
        self.assertIn('loading status: limited',w.result_status.extra)
        self.assertTrue(w.progress.isHidden())

    def test_small_window_large_font_keeps_native_number_visible(self):
        w=self.configure()
        w.native_counts=NativeCounts(42,30,2,5,5)
        font=w.font();font.setPointSize(14);w.setFont(font)
        w.resize(1280,800)
        w.update_load_controls()
        self.app.processEvents()
        self.assert_native_visible(w)
        self.assertFalse(w.results_heading.wordWrap())
        self.assertFalse(w.result_status.summary.wordWrap());self.assertEqual(w.statusBar().height(),32)
        self.assertLess(w.results_heading.height(),w.height()/3)

    def test_drive_only_never_reuses_native_count_and_unknown_total_stays_active(self):
        w=self.configure()
        w.search_state.active=SimpleNamespace(query=NasQuery(labels=('synthetic-label',)))
        w.native_counts=NativeCounts(42,30,2,5,5)
        w.model.append_rows([(self.row(1,source='drive'),None)])
        w.loading=False
        w.update_load_controls()
        for text in (w.result_status.extra,):
            self.assertIn('Synology Drive (all areas)',text)
            self.assertIn('Total unknown',text)
            self.assertNotIn('42 NAS file(s)',text)
            self.assertNotIn('Universal Search',text)
        self.assertEqual(w.progress.maximum(),0)

    def test_variants_and_pause_resume_never_use_combined_rows_as_native_numerator(self):
        w=self.configure()
        w.drive.enabled=False
        w.drive.running=False
        w.native_counts=NativeCounts(42,30,2,5,5)
        w.model.append_rows([(self.row(1),None),(replace(self.row(2),variant_index=1),None)])
        w.search_variants=(__import__('document_search.search.expansion',fromlist=['SearchVariant']).SearchVariant(NasQuery(text='Rechnung'),(),0),__import__('document_search.search.expansion',fromlist=['SearchVariant']).SearchVariant(NasQuery(text='Beleg'),(),1))
        w.variant_index=1
        w.update_load_controls()
        self.assertIn('original search',w.result_status.extra)
        self.assertEqual(w.progress.maximum(),0)
        w.loading=False
        w.paused=True
        w.end_state='not_observed'
        w.update_load_controls()
        self.assertIn('loading status: limited',w.result_status.extra)
        self.assertTrue(w.progress.isHidden())
        w.loading=True
        w.paused=False
        w.update_load_controls()
        self.assertFalse(w.progress.isHidden())
        self.assertEqual(w.progress.maximum(),0)
