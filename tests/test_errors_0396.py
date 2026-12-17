"""Synthetic regression coverage for the first 21f corrections."""
import threading, unittest
from dataclasses import replace
from unittest.mock import patch
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication
from document_search.config.settings import Config
from document_search.errors import ConfigurationError, UserCancelled
from document_search.external_tools import ToolInfo
from document_search.windows_setup import run_elevated, owner_hwnd


class SetupApi:
    def __init__(self, error=None): self.error=error;self.closed=[];self.waited=0
    def launch(self, info):
        self.info=info
        if self.error: raise self.error
        return 123
    def wait(self, handle): self.waited+=1;return self.waited>1
    def exit_code(self, handle): return 3010
    def close(self, handle): self.closed.append(handle)


class ErrorCorrectionsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.app=QApplication.instance() or QApplication([])

    def test_saved_diagnostics_are_discarded(self):
        from document_search.ui.pdf_viewer import PdfViewer
        config=Config.from_settings({'preview_render_diagnostics':True,'preview_whole_page':True})
        self.assertFalse(config.preview_render_diagnostics);self.assertFalse(config.preview_whole_page)
        self.assertNotIn('preview_render_diagnostics',config.to_settings());self.assertNotIn('preview_whole_page',config.to_settings())
        viewer=PdfViewer();self.addCleanup(viewer.close);viewer.render_diagnostics=True;viewer.resize(640,800);viewer.show()
        with patch('document_search.ui.render_diagnostics.paint_overlay') as overlay:
            self.app.processEvents();viewer.grab();overlay.assert_not_called()

    def test_elevation_contract_and_process_handle(self):
        api=SetupApi();token=owner_hwnd.set(456)
        try: code,text=run_elevated(['C:/Synthetic/ghostscript-w64.exe','/S'],threading.Event(),api=api)
        finally: owner_hwnd.reset(token)
        self.assertEqual((code,text),(3010,''));self.assertEqual(api.closed,[123])
        self.assertEqual((api.info.lpVerb,api.info.fMask,api.info.nShow,api.info.hwnd),('runas',0x40,1,456))
        self.assertEqual(api.info.lpParameters,'/S');self.assertEqual(api.waited,2)

    def test_uac_declined_and_timeout_close_handle(self):
        error=OSError();error.winerror=1223
        with self.assertRaisesRegex(ConfigurationError,'Administratorrechte abgelehnt, Ghostscript wurde nicht installiert.'):
            run_elevated(['ghostscript-w64.exe'],threading.Event(),api=SetupApi(error))
        api=SetupApi()
        with patch('document_search.windows_setup.time.monotonic',side_effect=[0,2]),self.assertRaisesRegex(ConfigurationError,'time limit'):
            run_elevated(['setup.exe'],threading.Event(),timeout=1,api=api)
        self.assertEqual(api.closed,[123])

    def test_elevated_setup_cancel_releases_handle_and_leaves_process_running(self):
        api = SetupApi()
        event = threading.Event()

        def cancel_while_waiting(handle):
            self.assertEqual(handle, 123)
            event.set()
            return False

        with patch.object(api, 'wait', side_effect=cancel_while_waiting), self.assertRaises(UserCancelled):
            run_elevated(['setup.exe'], event, api=api)
        self.assertEqual(api.closed, [123])

    def test_native_failure_retains_windows_code_in_log_table_and_detail(self):
        from document_search.tool_processes import native_run
        from document_search.ui.component_table import ComponentTable
        from tests.test_ui import UiTests
        fixture=UiTests();fixture.app=self.app;fixture.setUp();self.addCleanup(fixture.tearDown)
        error=OSError();error.winerror=740
        with patch('document_search.console_process.popen',side_effect=error),patch('document_search.diagnostics.event') as log:
            with self.assertRaises(ConfigurationError) as raised:native_run(['synthetic.exe'],threading.Event())
            self.assertEqual(raised.exception.code,740);self.assertIn('740',str(raised.exception));self.assertEqual(log.call_args.kwargs['code'],740)
        updates=fixture.window.tool_updates
        updates.states['ghostscript']=ToolInfo('ghostscript',installed=False,status='Nicht abgeschlossen',message=str(raised.exception))
        panel=ComponentTable(fixture.window,identifiers=['ghostscript'],application=False,management=True);self.addCleanup(panel.close)
        self.assertEqual(panel.table.item(panel.keys.index('ghostscript'),3).text(),'Error');self.assertIn('740',panel.details.text());self.assertIsNone(panel.details.form.row_of(panel.details.progress))
        updates.active['ghostscript']=88;updates.contexts[88]=('ghostscript','install',())
        for text,caption in [('Herunterladen: 12.0 MB von 65.0 MB','Downloading'),('Signatur prüfen','Signature'),('Installieren (Administratorrechte) · Windows fragt nach Administratorrechten','Installing'),('Funktionsprüfung','Checking')]:
            updates.progress(88,'tool_install',text);panel.refresh()
            self.assertEqual(panel.table.item(panel.keys.index('ghostscript'),3).text(),caption);self.assertIn(text,panel.details.text())
        self.assertEqual(panel.details.progress.maximum(),0)
        updates.active.clear();updates.contexts.clear()

    def test_explicit_related_search_uses_real_client_and_preserves_selections(self):
        from tests.test_ui import UiTests
        from tests.test_client import page,hit
        from document_search.search.expansion import SearchVariant
        for initially_checked in (False,True):
            with self.subTest(initially_checked=initially_checked):
                fixture=UiTests();fixture.app=self.app;fixture.setUp()
                try:
                    w=fixture.window;flow=w.search_flow_part.related
                    fixture.transport.responses=[page([hit('Original.pdf','/home/Drive/Original.pdf')])];fixture.search('Tisch')
                    w.expand_check.setChecked(True);query=w.search_state.active.query
                    flow.previewing=False;flow.set_online(True)
                    flow.search_progress.search_variants=(SearchVariant(query,('Tisch',)),SearchVariant(replace(query,text='Pult'),('Pult',),1,1000,'Tisch','Pult'),SearchVariant(replace(query,text='Büro'),('Büro',),2,1000,'Tisch','Büro'))
                    flow.search_progress.fetched_variants={0,2}
                    flow.search_progress.excluded_variants={2} if initially_checked else {1,2}
                    flow.refresh_related_panel();panel=w.filters.related_panel
                    self.assertEqual(panel.checks[1][0].isChecked(),initially_checked)
                    before={i:check.isChecked() for i,(check,_) in panel.checks.items() if i!=1}
                    fixture.transport.responses=[page([hit('Pult.pdf','/home/Drive/Pult.pdf')])]
                    flow.search_related_term('Tisch','Pult');flow.refresh_related_panel()
                    self.assertEqual(flow.single_inflight,{1});self.assertEqual({i:check.isChecked() for i,(check,_) in panel.checks.items() if i!=1},before)
                    fixture.wait(lambda:not w.jobs)
                    self.assertTrue(panel.checks[1][0].isChecked());self.assertEqual(panel.checks[1][1].text(),'1')
                    self.assertEqual({i:check.isChecked() for i,(check,_) in panel.checks.items() if i!=1},before)
                    self.assertEqual(w.model.rowCount(),2)
                    flow.toggle_related_term(1,initially_checked)
                    fixture.transport.responses=[page([hit('Additional.pdf','/home/Drive/Additional.pdf')])]
                    flow.search_related_term('Tisch','Pult');self.assertEqual(flow.single_inflight,{1})
                    fixture.wait(lambda:not w.jobs)
                    self.assertTrue(panel.checks[1][0].isChecked());self.assertEqual(panel.checks[1][1].text(),'2');self.assertEqual(w.model.rowCount(),3)
                    self.assertEqual({i:check.isChecked() for i,(check,_) in panel.checks.items() if i!=1},before)
                finally:fixture.tearDown()

    def test_sidebar_and_footer_dimensions(self):
        from tests.test_ui import UiTests
        from document_search.ui.dialogs import SettingsDialog
        fixture=UiTests();fixture.app=self.app;fixture.setUp();self.addCleanup(fixture.tearDown)
        w=fixture.window;w.resize(1680,1000);self.app.processEvents()
        self.assertGreaterEqual(w.filters.width(),220)
        dialog=SettingsDialog(w.config,w);self.addCleanup(dialog.close);dialog.show();self.app.processEvents()
        footer_height=dialog.footer.height() if hasattr(dialog,'footer') else dialog.changed_notice.parentWidget().height()
        self.assertEqual(footer_height,44)
        before=dialog.height();original=dialog.username.text();dialog.username.setText('synthetic-user');self.app.processEvents()
        self.assertEqual(dialog.height(),before);self.assertEqual(dialog.changed_notice.parentWidget().height(),44);dialog.username.setText(original)

    def test_cached_sidebar_width_below_minimum_is_discarded(self):
        import tempfile
        from pathlib import Path
        from PySide6.QtCore import QSettings
        from PySide6.QtWidgets import QSplitter,QWidget
        from document_search.ui.main.workspace_view import discard_narrow_filter_state
        with tempfile.TemporaryDirectory() as folder:
            settings=QSettings(str(Path(folder)/'layout.ini'),QSettings.Format.IniFormat)
            key='splitters/workspace_view/workspace_widgets/view.splitter'
            settings.setValue(key,[135,1200]);self.assertTrue(discard_narrow_filter_state(settings));self.assertIsNone(settings.value(key))
            splitter=QSplitter();splitter.addWidget(QWidget());splitter.addWidget(QWidget());splitter.resize(1500,700);splitter.setSizes([135,1361])
            settings.setValue('horizontal',splitter.saveState());self.assertTrue(discard_narrow_filter_state(settings));self.assertIsNone(settings.value('horizontal'))
            settings.setValue(key,[240,1200]);self.assertFalse(discard_narrow_filter_state(settings));self.assertEqual(settings.value(key),[240,1200])

    def test_explicit_related_search_paginates_beyond_one_hundred_hits(self):
        import json
        from tests.test_ui import UiTests
        from tests.test_client import page,hit
        fixture=UiTests();fixture.app=self.app;fixture.setUp();self.addCleanup(fixture.tearDown)
        fixture.transport.responses=[page([hit('Original.pdf','/home/Drive/Original.pdf')])];fixture.search('Tisch')
        window=fixture.window;window.expand_check.setChecked(True);flow=window.search_flow_part.related;flow.set_online(True)
        raw=[hit(f'Synthetic-{i}.pdf',f'/home/Drive/Synthetic-{i}.pdf') for i in range(150)]
        fixture.transport.responses=[page(raw[:100],150),page(raw[100:],150)]
        flow.search_related_term('Tisch','Pult');fixture.wait(lambda:not window.jobs)
        requests=[item for item in fixture.transport.requests if item.get('keyword') and json.loads(item['keyword'])=='Pult']
        self.assertEqual([json.loads(item['size']) for item in requests],[100,100]);self.assertEqual([json.loads(item['from']) for item in requests],[0,100])
        variant=flow.search_progress.search_variants[-1];self.assertEqual(window.filters.related_panel.checks[variant.index][1].text(),'150');self.assertEqual(window.model.rowCount(),151)
