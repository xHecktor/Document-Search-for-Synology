"""Source evidence, actual Qt layout and dialogs, entirely synthetic."""
from dataclasses import replace
from types import SimpleNamespace
import threading
import unittest
from PySide6.QtCore import QPoint, QTimer
from PySide6.QtWidgets import QApplication, QLabel, QScrollArea
from document_search.i18n import using_region
from document_search.drive.api import DriveResult
from document_search.search.counts import NativeCounts
from document_search.search.count_presentation import CountPresentation
from document_search.search.models import SearchHit
from document_search.search.nas_query import NasQuery
from document_search.search.result_filters import ResultFilters
from tests import test_ui as fixture

class SourceCountTests(unittest.TestCase):
    def test_drive_total_requires_proven_pagination_not_loaded_amount(self):
        view=CountPresentation(0,0,2,1,visible=3,drive_enabled=True,universal_applicable=False)
        self.assertIn('Total unknown',view.heading())
        complete=replace(view,drive_complete=True,drive_state='vollständig')
        self.assertIn('Total: 3 entries (all pages loaded)',complete.heading())
        self.assertNotIn('unknown',complete.heading())
        self.assertEqual(complete.summary(),'Displayed: 3 · Loaded: 3 · Drive: 3 loaded')
        self.assertFalse(complete.percentage_allowed(3))
    def test_known_native_files_survive_unknown_drive_and_filters(self):
        view=CountPresentation(4,2,1,1,visible=3,native_file=42,drive_enabled=True,
                               universal_state='vollständig',drive_state='abgebrochen')
        self.assertIn('Universal Search: 42 NAS file(s) found',view.heading())
        self.assertIn('Drive, Total unknown',view.heading())
        self.assertIn('Displayed: 3',view.summary())
        self.assertIn('Loaded: 8',view.summary())
        self.assertIn('Hidden: 5',view.heading())
        self.assertNotIn('50',view.summary())

class ResultStatusUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    setUp=fixture.UiTests.setUp
    tearDown=fixture.UiTests.tearDown
    wait=fixture.UiTests.wait
    def configure(self, *, only_drive=False):
        w=self.window;w.preview_button.setChecked(False)
        w.search_state.active=SimpleNamespace(query=NasQuery(text='synthetisch',where='shared' if only_drive else 'everywhere'))
        from document_search.search.coordinator import SearchResultCache
        w.model.cache=SearchResultCache(1)
        w.native_counts=NativeCounts(42,42,0,0,0);w.count_state='confirmed'
        w.end_state='observed';w.paused=False;w.loading=False
        w.drive.enabled=True;w.drive.available=True;w.drive.running=True
        w.drive.task=SimpleNamespace(identifier=902,cancelled=threading.Event())
        return w
    def hit(self,index, *, source='universal',directory=False):
        return SearchHit(f'Datei-{index}',f'/Synthetisch/Datei-{index}','',directory,source=source,doc_id=f'synthetic-{index}')
    def test_header_static_and_drive_completion_keeps_native_count_and_filter_subset(self):
        w=self.configure();w.model.append_rows([(self.hit(1),None),(self.hit(2,directory=True),None)])
        w.drive.progress(902,'drive',(w.drive.revision,[(self.hit(3,source='drive'),None)]))
        w.update_load_controls()
        self.assertEqual(w.results_heading.text(),'Search results')
        self.assertIn('42 file(s)',w.result_status.summary.text())
        self.assertIn('Drive, Total unknown',w.result_status.extra)
        rows=[(self.hit(3,source='drive'),None)]
        w.drive.completed(902,'drive',(True,DriveResult(tuple(hit for hit,_ in rows),True),(),rows))
        self.assertIn('Drive, Total: 1 entries',w.result_status.extra)
        self.assertNotIn('Total unknown',w.result_status.extra)
        w.proxy.set_filters(ResultFilters(text='Datei-1'));w.update_load_controls()
        self.assertIn('Displayed: 1',w.result_status.summary.text())
        self.assertIn('Loaded: 3',w.result_status.summary.text())
        self.assertIn('Hidden: 2',w.result_status.extra)
        self.assertIn('Local result filters',w.result_status.extra)
        self.assertIn('42 NAS file(s)',w.result_status.extra)
    def test_pure_drive_no_spurious_universal_unknown_or_technical_total(self):
        w=self.configure(only_drive=True)
        rows=[(self.hit(1,source='drive'),None)]
        w.drive.completed(902,'drive',(True,DriveResult(tuple(hit for hit,_ in rows),True),(),rows))
        self.assertNotIn('Universal Search',w.result_status.extra)
        self.assertNotIn('Search.total',w.result_status.extra)
        self.assertNotIn('unknown',w.result_status.extra)
        self.assertEqual(w.result_status.summary.text(),'Displayed: 1 · Loaded: 1 · Drive: 1 loaded')
    def test_failure_abort_and_limited_pagination_have_source_specific_states(self):
        w=self.configure();w.loading=True;w.end_state='not_observed'
        w.drive.failed(902,'drive','Synthetischer Timeout',False)
        w.cancel_search();w.update_load_controls()
        self.assertIn('Universal Search, loading status: canceled',w.result_status.extra)
        self.assertIn('Drive, loading status: failed',w.result_status.extra)
        self.assertIn('42 NAS file(s)',w.result_status.extra)
        w.drive.task=SimpleNamespace(identifier=903,cancelled=threading.Event())
        w.drive.completed(903,'drive',(True,DriveResult((),False,'Treffergrenze'),(),[]))
        self.assertIn('Drive, loading status: limited',w.result_status.extra)
        self.assertIn('Total unknown',w.result_status.extra)
    def test_narrow_large_font_account_is_rightmost_and_full_counts_remain_available(self):
        w=self.configure();w.drive.running=False;w.update_load_controls()
        font=w.font();font.setPointSize(14);w.setFont(font)
        for widget in (w.result_status.summary,w.result_status.details_button,w.account_controls.button,w.transfers.button,w.results_heading):
            widget.setFont(font)
        w.resize(900,700);self.app.processEvents()
        w.set_connection_status('connected');self.app.processEvents()
        pos=lambda widget: widget.mapTo(w,QPoint()).x()
        self.assertGreater(pos(w.account_controls.button),pos(w.transfers.button))
        self.assertIs(w.result_status.details_button.parentWidget(),w.result_status)
        self.assertTrue(w.account_controls.button.isVisible())
        self.assertFalse(w.result_status.summary.wordWrap())
        self.assertFalse(w.connection_button.isVisible())
        self.assertTrue(w.status_footer.rect().contains(w.account_controls.button.mapTo(w.status_footer, QPoint())))
        self.assertGreaterEqual(w.result_status.summary.height(), w.result_status.summary.heightForWidth(w.result_status.summary.width()))
        self.assertNotIn('…',w.result_status.summary.text())
        self.assertIn('Displayed:',w.result_status.summary.text())
        self.assertIn('42 file(s)',w.result_status.summary.text())
        self.assertEqual(w.results_heading.text(),'Search results')
        self.assertLessEqual(w.results_heading.height(),w.results_heading.fontMetrics().lineSpacing()*2)
        w.set_connection_status('expired');self.app.processEvents()
        self.assertIn('expired',w.account_controls.button.toolTip())
        self.assertGreater(pos(w.account_controls.button),pos(w.transfers.button))
    def test_progress_visibility_and_total_text_keep_footer_layout(self):
        self.enterContext(using_region("de_DE"))
        from PySide6.QtCore import QEvent, QObject
        from PySide6.QtWidgets import QVBoxLayout, QWidget
        from document_search.search.count_presentation import CountPresentation
        from document_search.ui.kit import ProgressBar
        from document_search.ui.results_status import ResultsFooter, SearchResultsStatus

        window = QWidget()
        self.addCleanup(window.close)
        progress = ProgressBar()
        status = SearchResultsStatus(QLabel(parent=window), window, progress=progress)
        footer = ResultsFooter(status, (), window)
        summary = status.summary
        QVBoxLayout(window).addWidget(footer)
        progress.hide()
        window.resize(900, 200)
        window.show()
        for _ in range(5):
            self.app.processEvents()
        before = (footer.geometry(), summary.geometry(), progress.parentWidget().geometry())
        requests = []

        class LayoutRequests(QObject):
            def eventFilter(self, receiver, event):
                if event.type() == QEvent.Type.LayoutRequest:
                    requests.append(receiver)
                return False

        # Runde N2: Ein- und Ausblenden des Balkens darf die Fußzeile neu ordnen (keine Lücke vor
        # „Downloads“); Werte und Texte bleiben im festen Platz (Z1).
        progress.show()
        self.app.processEvents()
        self.assertTrue(progress.parentWidget().isVisible())
        observer = LayoutRequests(footer)
        for widget in (window, footer, footer.controls, status):
            widget.installEventFilter(observer)
        progress.setRange(0, 900000)
        progress.setValue(200000)
        progress.setFormat('%v / %m Dateien (%p%)')
        summary.present(CountPresentation(200000, 500, visible=100000, native_file=900000, searched=True))
        self.app.processEvents()
        self.assertIn('100.000', summary.text())
        self.assertEqual(requests, [])
        progress.hide()
        for _ in range(5):
            self.app.processEvents()
        self.assertTrue(progress.parentWidget().isHidden())
        self.assertEqual((footer.geometry(), summary.geometry()), before[:2])

    def test_details_click_opens_source_details_with_scrollable_font_sized_dialog(self):
        w=self.configure();w.update_load_controls();seen=[]
        def inspect():
            dialog=self.app.activeModalWidget()
            try:
                self.assertEqual(dialog.windowTitle(),'Result details')
                self.assertTrue(dialog.findChildren(QScrollArea))
                text='\n'.join(label.text() for label in dialog.findChildren(QLabel))
                self.assertIn('Universal Search',text);self.assertIn('Drive',text)
                self.assertIn('Local result filters',text)
                self.assertLessEqual(dialog.height(),dialog.screen().availableGeometry().height())
                seen.append(True)
            finally:dialog.reject()
        QTimer.singleShot(0,inspect);w.result_status.details_button.click()
        self.assertEqual(seen,[True])
