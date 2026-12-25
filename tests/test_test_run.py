"""Every scenario step drives real Qt widgets with a simulated DSM transport."""
import json
from pathlib import Path
from dataclasses import replace
import time
import unittest

from tests.vocabulary_fixture import VocabularyDirectory
from unittest.mock import Mock, patch
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest

from document_search.auth.session import Session
from document_search.config.settings import Config, SettingsStore
from document_search.drive.api import FILES_API, LABELS_API
from document_search.errors import ConfigurationError, TransportError
from document_search.preview.reader import Preview
from document_search.test_run import TestRun as Runner, validate_plan, load_plan, make_service
from document_search.test_run_report import RunReport, RecordedTransport
from document_search.ui.main_window import MainWindow
from tests import test_ui as ui_fixture
from tests.waiting import COMPLETION_TIMEOUT, wait_for
from tests.fakes import MemoryStore
from tests.test_client import hit, page
from tests.test_drive_api import item


class Backend:
    last_http_status=200
    def __init__(self):
        self.calls=[]
        self.failure=None
    def post(self,values):
        self.calls.append(dict(values))
        if self.failure: raise self.failure
        api=values['api']
        if api=='SYNO.FileStation.List':
            return dict(success=True,data=dict(files=[dict(isdir=False,additional=dict(size=1234,time=dict(mtime=100)))]))
        if api=='SYNO.API.Info':
            return dict(success=True,data={FILES_API:dict(path='entry.cgi',minVersion=1,maxVersion=2),'SYNO.FileStation.List':dict(path='entry.cgi',minVersion=1,maxVersion=2)})
        if api==LABELS_API:
            return dict(success=True,data=dict(items=[dict(label_id=k,name='Synthetisch '+k,color='#aabbcc') for k in ('lab-a','lab-b')]))
        if api==FILES_API:
            return dict(success=True,data=dict(items=[dict(item('drive-one'),name='Freigegeben.txt',size=len('Synthetische Vorschau ä'.encode()))]))
        if api=='SYNO.Finder.FileIndexing.Indicate':
            return dict(success=True,data=dict(file=1,document=1,audio=0,image=0,video=0))
        offset=json.loads(values.get('from','0'))
        return page([hit(name='Beispiel.pdf',share='/home/Drive/Beispiel.pdf')] if offset==0 else [],1)
    def stream(self,values,**kwargs):
        self.calls.append(dict(values))
        yield 'Synthetische Vorschau ä'.encode()


class WaitComparisonTests(unittest.TestCase):
    def compare(self, base, expanded, *, finished=(False, False), error=None):
        from functools import partial
        from types import SimpleNamespace
        from document_search.search.count_presentation import CountPresentation

        results = iter(CountPresentation(files=visible, folders=0, visible=visible,
                                         native_file=native, completed=complete, native_minimum=minimum)
                       for native, visible, complete, minimum in (base, expanded))
        window = SimpleNamespace(
            search_flow_part=SimpleNamespace(
                search_progress=SimpleNamespace(search_variants=(), fetched_variants=()),
                cancel_search=Mock()),
            proxy=SimpleNamespace(), count_presentation=lambda: next(results))
        runner = SimpleNamespace(window=window, execute_extra=lambda _: False, extra={}, report=RunReport(),
                                 search_measurement=(time.monotonic() - 3, 1, 0), draining=False)
        runner.record_search_comparison = partial(Runner.record_search_comparison, runner)
        runner.wait_for = lambda condition, _: self.assertTrue(condition())

        def observe(mode, is_idle, visible):
            runner.extra = {}
            runner.idle = lambda: is_idle
            window.proxy.visible_hits = visible
            Runner.execute(runner, dict(action='wait_until', only_measure=True, comparison=mode, timeout_s=1))

        observe('basis', finished[0], base[1])
        if error is None:
            observe('extended', finished[1], expanded[1])
        else:
            with self.assertRaisesRegex(AssertionError, error):
                observe('extended', finished[1], expanded[1])
        self.assertEqual(window.search_flow_part.cancel_search.call_count, finished.count(False))
        return runner.extra

    def test_known_nas_totals_take_precedence_over_loaded_rows(self):
        values = self.compare((2851, 2853, True, False), (2861, 2365, False, False), finished=(True, False))
        self.assertEqual(values['comparison_scale'], 'nas_files')
        self.assertEqual((values['nas_files_basis'], values['nas_files']), (2851, 2861))
        self.compare((3, 1, False, False), (0, 5, False, False), error='According to Universal Search')

    def test_complete_loads_fall_back_to_visible_rows(self):
        base = (None, 5, True, False)
        values = self.compare(base, (8, 6, True, False), finished=(True, True))
        self.assertEqual(values['comparison_scale'], 'visible_results')
        self.compare(base, (8, 4, True, False), finished=(True, True), error='fewer visible results')

    def test_incomplete_loads_are_reported_without_verdict(self):
        # Idle after an interruption is different from a complete load.
        values = self.compare((5, 5, True, False), (2, 2, False, True), finished=(True, True))
        self.assertEqual(values['comparison_scale'], 'only_measure')
        self.assertIn('at least one load is incomplete', values['comparison_notice'])
        self.assertEqual((values['visible_results_basis'], values['visible_results']), (5, 2))


class UiScenarioTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])
    def setUp(self):
        self.directory=VocabularyDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root=Path(self.directory.name)
        self.backend=Backend()
        self.report=RunReport()
        self.config=Config(dsm_url='https://nas.example.invalid',username='synthetic',include_drive_shared=False,history_enabled=False,spelling_enabled=False,suggest_few=False)
        from document_search.downloads import DownloadStore
        self.service=make_service(self.config,self.report,transport_factory=lambda:self.backend,store=MemoryStore(),download_store=DownloadStore(self.root/'Ablage'))
        self.service.vault().save_session(Session('PRIVATE-SID',time.time()+3600,True))
        self.service.preview=Mock(return_value=Preview('text','Lokale synthetische Vorschau'))
        local_copy=self.root/'Beispiel.txt'
        local_copy.write_text('Lokale synthetische Vorschau',encoding='utf-8')
        original_remote=self.service.remote_file
        self.service.remote_file=lambda hit,event,**options: local_copy if hit.source=='universal' else original_remote(hit,event,**options)
        # Test runs use a synthetic NAS and no remembered Windows shares.
        with patch('document_search.ui.share_autostart.schedule'):
            self.window=MainWindow(self.config,SettingsStore(self.root/'settings.json'),service=self.service)
            self.window.show()
            self.app.processEvents()
        self.window.search_flow_part.connection_changed('connected','Verbunden (synthetisch)','connected')
        self.window.search_flow_part.maybe_probe_related=lambda:None
    def tearDown(self):
        if hasattr(self,'runner') and not self.runner.done:self.runner.cancel()
        self.window.cancel();self.window.close()
        window = self.window
        wait_for(lambda: getattr(window, '_close_ready', False) and not window.isVisible() and not window.jobs
                 and not window.tool_updates.busy and not window.transfers.busy and not window.tiles.jobs,
                 state=lambda: f'close_ready={getattr(window, "_close_ready", False)}, visible={window.isVisible()}, '
                               f'jobs={len(window.jobs)}, tools.busy={window.tool_updates.busy}, '
                               f'transfers.busy={window.transfers.busy}, tile jobs={len(window.tiles.jobs)}')
        from PySide6.QtCore import QThreadPool
        for pool in (self.window.pool,self.window.files.pool,self.window.tool_updates.pool,self.window.transfers.pool,self.window.tiles.pool,self.window.tiles.local_pool,QThreadPool.globalInstance()):
            self.assertTrue(pool.waitForDone(COMPLETION_TIMEOUT * 1000),
                            'Scenario worker must return before temporary-file cleanup')
        self.window.transfers.manager.pool.shutdown(wait=True,cancel_futures=True)
        self.app.processEvents();QTest.qWait(1)
        self.window.layout_settings.sync()
        from document_search import diagnostics
        diagnostics.shutdown()
    def run_steps(self,steps,*,policy='cancel',timeout_s=120):
        # This budget guards delivery of the finished signal. Steps enforce their own measurements.
        self.report.data.update(passed=False,steps=[],nas_calls=[])
        self.runner=Runner(self.window,dict(steps=steps,on_error=policy),self.root/'report',report=self.report)
        codes=[]
        self.runner.finished.connect(codes.append)
        self.runner.start()
        ui_fixture.UiTests.wait(
            self, lambda: bool(codes), timeout=max(timeout_s, 3 * len(steps)),
            state=lambda: f'test run step={self.runner.position + 1}/{len(steps)}, '
                          f'waiting={self.runner.waiting is not None}, finishing={self.runner.finishing}, '
                          f'jobs={len(self.window.jobs)}')
        return codes[0], json.loads((self.root/'report/report.json').read_text(encoding='utf-8'))

    def test_active_painter_warning_fails_only_the_drawing_step(self):
        from PySide6.QtCore import qInstallMessageHandler, qWarning

        def warn(*_):
            qWarning('QBackingStore::endPaint() called with active painter')

        execute = Runner.execute

        def execute_with_warning(runner, step):
            if step['action'] == 'check':
                warn()
            return execute(runner, step)

        messages = []
        previous = qInstallMessageHandler(lambda _kind, _context, message: messages.append(message))
        try:
            with patch.object(Runner, 'execute', execute_with_warning), \
                    patch('document_search.test_run_painting.measure_window_paint', side_effect=warn):
                code, report = self.run_steps([
                    dict(action='paint', results=1, window=[900, 600], view='compact'),
                    dict(action='check', application_filter=0),
                ], policy='continue')
        finally:
            qInstallMessageHandler(previous)
        self.assertEqual(code, 1)
        first, second = report['steps']
        self.assertFalse(first['ok'])
        self.assertEqual(first['values']['qt_end_paint_warnings'], 1)
        self.assertTrue(second['ok'])
        self.assertNotIn('qt_end_paint_warnings', second['values'])
        self.assertEqual(sum('active painter' in message for message in messages), 2)

    def test_label_names_case_insensitive_resolve_and_report(self):
        code, report = self.run_steps([dict(action='label', names=['synthetisch LAB-A'], link='and')])
        self.assertEqual(code, 0, report)
        self.assertEqual(self.window.prepared_query().labels, ('lab-a',))
        self.assertEqual(report['steps'][0]['labels'], [dict(name='synthetisch LAB-A', id='lab-a')])
        self.assertTrue(any(call['api'] == LABELS_API for call in self.backend.calls))

    def test_label_name_missing_fails_clearly(self):
        code, report = self.run_steps([dict(action='label', names=['Fehlt'])])
        self.assertEqual(code, 1)
        self.assertEqual(report['steps'][0]['error']['message'], 'Label “Fehlt” not found')

    def test_label_name_ambiguous_fails_without_changing_query(self):
        rows = [dict(label_id=key, name=name, color='#123456') for key, name in [('a','Beispiel'),('b','BEISPIEL')]]
        with patch.object(self.service, 'drive_labels', return_value=rows):
            code, report = self.run_steps([dict(action='label', names=['Beispiel'])])
        self.assertEqual(code, 1)
        self.assertEqual(report['steps'][0]['error']['message'], 'Label “Beispiel” is ambiguous')
        self.assertFalse(self.window.prepared_query().labels)

    def test_expiry_report_explicit_relogin_without_login_dialog(self):
        from document_search.errors import SessionExpired
        self.backend.failure = SessionExpired(119)
        code, report = self.run_steps([dict(action='search_word',value='Beispiel'),dict(action='search'),dict(action='wait_until',timeout_s=3)])
        self.assertEqual(code, 1)
        self.assertEqual(report['session_errors'], 'Session expired, sign in again')
        self.assertTrue(any(error['message'] == 'Session expired, sign in again' for error in report['interface_errors']))
        self.assertNotIn('PRIVATE-SID', json.dumps(report))

    def test_every_step_type_and_real_widgets_with_fake_requests(self):
        steps=[dict(action='setting',key='page_size',value=50),
               dict(action='search_word',value='Reise'),dict(action='mode',value='content'),
               dict(action='add_filter',field='SYNOMDExtension',operator='exact',value='pdf'),
               dict(action='storage_location',path='/home/Drive'),dict(action='search'),
               dict(action='wait_until',results_min=1,timeout_s=3),dict(action='wait_until',state='done',timeout_s=3),
               dict(action='check',sections={'universal':1,'drive':0},name_contains='Beispiel',status_contains='Loaded'),
               dict(action='mark_results',name='Beispiel.pdf'),dict(action='preview_loading'),
               dict(action='screenshot',name='01-details')]
        code,report=self.run_steps(steps)
        self.assertEqual(code,0,report)
        self.assertEqual(len(report['steps']),len(steps))
        self.assertTrue(all(s['ok'] for s in report['steps']))
        self.assertEqual(self.window.mode.currentData(),'content')
        self.assertEqual(self.window.filters.values().share_prefix,'')
        self.assertEqual(self.window.config.page_size,50)
        self.assertTrue((self.root/'report/01-details.png').read_bytes().startswith(b'\x89PNG'))
        self.assertEqual(report['steps'][10]['values']['preview_details']['state'], 'loaded')
        self.assertTrue(report['nas_calls'])
        self.assertTrue(all('duration_ms' in call and 'http_status' in call and 'dsm_code' in call for call in report['nas_calls']))
        self.assertNotIn('PRIVATE-SID',json.dumps(report))
        self.assertFalse(any('Auth' in c['api'] for c in self.backend.calls))

    def test_label_step_search_and_remote_preview_read_no_external_open(self):
        self.service.startfile=Mock(side_effect=AssertionError('opening externally is forbidden'))
        code,report=self.run_steps([dict(action='label',ids=['lab-a']),dict(action='search'),
            dict(action='wait_until',timeout_s=3),dict(action='check',sections={'drive':1,'universal':0}),
            dict(action='mark_results',name='Freigegeben.txt',source='drive'),dict(action='preview_loading')])
        self.assertEqual(code,0,report)
        self.assertIn('Synthetische Vorschau ä',self.window.preview.text.toPlainText())
        self.assertTrue(any(c['method']=='download' for c in report['nas_calls']))
        self.service.startfile.assert_not_called()

    @unittest.skipUnless('label_match' in __import__('document_search.search.nas_query',fromlist=['NasQuery']).NasQuery.__dataclass_fields__, 'labels with AND need the separate Drive follow-up')
    def test_and_label_step_uses_two_real_requests_after_drive_integration(self):
        code,report=self.run_steps([dict(action='label',ids=['lab-a','lab-b'],link='and'),
            dict(action='search'),dict(action='wait_until',timeout_s=3),dict(action='check',sections={'drive':1,'universal':0})])
        self.assertEqual(code,0,report)
        calls=[call for call in self.backend.calls if call['api']==FILES_API and call.get('method')=='search']
        self.assertEqual({tuple(json.loads(call['labels'])) for call in calls},{('lab-a',),('lab-b',)})

    def test_assertion_failure_continue_or_abort_and_traceback(self):
        for policy,length in (('continue',2),('cancel',1)):
            code,report=self.run_steps([dict(action='check',name_contains='Nicht vorhanden'),dict(action='search_word',value='Danach')],policy=policy)
            self.assertEqual(code,1)
            self.assertFalse(report['passed'])
            self.assertEqual(len(report['steps']),length)
            self.assertIn('AssertionError',report['steps'][0]['error']['traceback'])

    def test_timeout_is_recorded_and_responsive(self):
        code,report=self.run_steps([dict(action='wait_until',results_min=99,timeout_s=.05)])
        self.assertEqual(code,1)
        self.assertEqual(report['steps'][0]['error']['type'],'TimeoutError')

    def test_expired_session_never_opens_login(self):
        self.backend.post=lambda values:dict(success=False,error=dict(code=119))
        with patch.object(self.window,'login',side_effect=AssertionError('no automatic sign-in')) as login:
            code,report=self.run_steps([dict(action='search_word',value='Reise'),dict(action='search'),dict(action='wait_until',timeout_s=3)])
            login.assert_not_called()
        self.assertTrue(any(c['dsm_code']==119 for c in report['nas_calls']))
        self.assertEqual(code,1)

    def test_name_check_respects_result_filters(self):
        code,report=self.run_steps([dict(action='search_word',value='Reise'),dict(action='search'),dict(action='wait_until',timeout_s=3),
            dict(action='storage_location',path='/andere-freigabe'),dict(action='check',name_contains='Beispiel.pdf')])
        self.assertEqual(code,1)
        self.assertEqual(report['steps'][-1]['values']['sections']['universal'],0)
        self.assertFalse(report['steps'][-1]['ok'])

    def test_selection_ignores_names_hidden_by_result_filter(self):
        from document_search.search.models import SearchHit
        self.window.model.append_rows([(SearchHit('Doppelt.pdf',path,path,False),None)
            for path in ('/home/Drive/eins/Doppelt.pdf','/home/Drive/zwei/Doppelt.pdf')])
        code,report=self.run_steps([dict(action='storage_location',path='/home/Drive/eins'),dict(action='mark_results',name='Doppelt.pdf')])
        self.assertEqual(code,0,report)
        self.assertEqual(self.window.selected()[0].share_path,'/home/Drive/eins/Doppelt.pdf')

    def test_metadata_only_message_does_not_count_as_loaded_preview(self):
        mocked=patch('document_search.preview.reader.read_preview',return_value=Preview('message','Keine lokale Zuordnung'))
        mocked.start()
        self.addCleanup(mocked.stop)
        code,report=self.run_steps([dict(action='search_word',value='Reise'),dict(action='search'),dict(action='wait_until',timeout_s=3),
            dict(action='mark_results',name='Beispiel.pdf'),dict(action='preview_loading')])
        self.assertEqual(code,1)
        self.assertIn('No document preview',report['steps'][-1]['error']['message'])

    def test_cancel_stops_wait_and_writes_final_report(self):
        self.runner=Runner(self.window,[dict(action='wait_until',results_min=999,timeout_s=100)],self.root/'report',report=self.report)
        self.runner.start()
        self.app.processEvents()
        self.runner.cancel()
        end=time.monotonic()+2
        while not self.runner.done and time.monotonic()<end:
            self.app.processEvents()
            QTest.qWait(5)
        self.assertTrue(self.runner.done)
        self.assertTrue(self.report.data['canceled'])
        self.assertFalse(self.report.data['passed'])

    def run_installed_vocabulary_with(self, states):
        from types import SimpleNamespace
        from document_search.ui import deferred

        dictionary = self.window._runtime.dictionary
        dictionary.sources_ready = True
        dictionary.program_data = (True, 'synthetic', 'synthetic', 1)
        self.window.config = replace(self.window.config, spelling_enabled=True)
        related = self.window.search_flow_part.related
        spelling = SimpleNamespace(
            dictionaries=[SimpleNamespace(language=code) for code in ('de', 'en')],
            code=lambda item: item.language, engines={},
        )
        ticks, done = [], []
        current = {}

        def poll():
            current.update(states[min(len(ticks), len(states) - 1)])
            spelling.engines = {code: object() for code, state in current.items() if state == 'ready'}
            ticks.append(current.copy())

        def sources():
            return dict(languages={code: {'state': state} for code, state in current.items()})

        submit = deferred.submit

        def submit_measurement(owner, kind, measure, callback, failed=None, **options):
            if kind != 'terms_real':
                return submit(owner, kind, measure, callback, failed, **options)
            done.append(tuple(spelling.engines))
            callback(({'measurement_started': True}, [], []))
            return object()

        with patch.object(related, 'load_sources'), patch.object(related, 'poll_wordlists', poll), \
                patch.object(related, 'wordlist_report', sources), \
                patch.object(related, 'spelling_inputs', return_value=(dictionary, (), spelling)), \
                patch('document_search.ui.deferred.submit', side_effect=submit_measurement):
            code, report = self.run_steps([dict(action='terms_real')])
        return code, report['steps'][0], ticks, done

    def test_installed_vocabulary_waits_for_delayed_wordlists_and_reports_wait(self):
        code, step, ticks, measured = self.run_installed_vocabulary_with([
            {'de': 'waiting', 'en': 'waiting'},
            {'de': 'ready', 'en': 'building'},
            {'de': 'ready', 'en': 'ready'},
        ])
        self.assertEqual(code, 0, step.get('error'))
        self.assertTrue(step['ok'])
        self.assertGreaterEqual(len(ticks), 3)
        self.assertEqual(measured, [('de', 'en')])
        values = step['values']
        self.assertTrue(values['measurement_started'])
        self.assertGreater(values['word_lists_wait_ms'], 0)
        self.assertEqual({code: row['state'] for code, row in values['word_lists']['languages'].items()},
                         {'de': 'done', 'en': 'done'})

    def test_installed_vocabulary_names_the_missing_language(self):
        code, step, _, measured = self.run_installed_vocabulary_with([{'de': 'ready', 'en': 'error'}])
        self.assertEqual(code, 1)
        self.assertIn('are missing: en', step['error']['message'])
        self.assertEqual(measured, [])
        self.assertEqual(step['values']['word_lists']['languages']['en']['state'], 'missing')

    @patch('document_search.ui.test_run_consent.ask_permission', return_value=True)
    def test_cli_preserves_the_spelling_setting_for_installed_vocabulary(self, _approval):
        from document_search.test_run import run_cli

        source = self.root / 'begriffe.json'
        source.write_text(json.dumps([dict(action='terms_real')]), encoding='utf-8')

        def factory(config, report, **options):
            return make_service(config, report, transport_factory=lambda: self.backend,
                                store=self.service.vault().store, **options)

        spelling_enabled = []

        def capture(runner, _step):
            spelling_enabled.append(runner.window.config.spelling_enabled)

        with patch('document_search.test_run.make_service', side_effect=factory), \
                patch.object(Runner, 'execute', capture):
            code = run_cli(self.app, replace(self.config, test_run_enabled=True, spelling_enabled=True),
                           self.window.settings_store, source, self.root / 'cli-begriffe')
        self.assertEqual(code, 0)
        self.assertEqual(spelling_enabled, [True])

    @patch("document_search.ui.test_run_consent.ask_permission",return_value=True)
    def test_cli_returns_real_exit_codes_and_writes_report(self,_approval):
        from document_search.test_run import run_cli
        source=self.root/'scenario.json'
        source.write_text(json.dumps([
            dict(action='check', start_without_search_help=True),
            dict(action='search_word', value='Reise'),
            dict(action='search'),
            dict(action='wait_until', timeout_s=3),
            dict(action='check', sections={'universal': 1}),
        ]), encoding='utf-8')
        def factory(config, report, **options):
            return make_service(config, report, transport_factory=lambda: self.backend,
                                store=self.service.vault().store, **options)
        with patch('document_search.test_run.make_service',side_effect=factory):
            code = run_cli(self.app, replace(self.config, test_run_enabled=True),
                           self.window.settings_store, source, self.root / 'cli',
                           started_at=time.perf_counter() - 6.278, imports_elapsed=3.2)
        report = json.loads((self.root / 'cli/report.json').read_text(encoding='utf-8'))
        self.assertEqual(code, 0, report['steps'][0].get('error'))
        self.assertTrue(report['passed'])
        startup = report['steps'][0]['values']
        self.assertGreaterEqual(startup['start_total_ms'], 6278)
        self.assertGreaterEqual(startup['start_imports_ms'], 3200)
        self.assertLessEqual(startup['window_build_ms'], 3000)
        source.write_text('not json', encoding='utf-8')
        self.assertEqual(run_cli(self.app,replace(self.config,test_run_enabled=True),self.window.settings_store,source,self.root/'cli-error'),1)
        self.assertIn('traceback',json.loads((self.root/'cli-error/report.json').read_text(encoding='utf-8'))['error'])

    @patch("document_search.ui.test_run_consent.ask_permission", return_value=True)
    def test_cli_runs_multiple_plans_with_one_consent_and_isolated_counts(self, approval):
        from document_search import diagnostics
        from document_search.test_run import run_cli

        sources = [self.root / name for name in ('eins.json', 'zwei.json')]
        for source in sources:
            source.write_text(json.dumps([dict(action='check_log',
                                               events=['synthetic'], max=1)]), encoding='utf-8')
        def factory(config, report, **options):
            return make_service(config, report, transport_factory=lambda: self.backend,
                                store=self.service.vault().store, **options)
        start = Runner._start
        def start_with_event(runner):
            start(runner)
            diagnostics.event('synthetic')
        target = self.root / 'several'
        with patch('document_search.test_run.make_service', side_effect=factory), patch.object(Runner, '_start', start_with_event):
            code = run_cli(self.app, replace(self.config, test_run_enabled=True),
                           self.window.settings_store, sources, target)
        report = json.loads((target / 'report.json').read_text(encoding='utf-8'))
        approval.assert_called_once()
        self.assertEqual(code, 0, report)
        self.assertEqual([plan['file'] for plan in report['plans']], ['eins.json', 'zwei.json'])
        for plan in report['plans']:
            self.assertEqual(plan['steps'][0]['number'], 1)
            self.assertEqual(plan['steps'][0]['values']['event_counts'], {'synthetic': 1})
        self.assertEqual(list(target.rglob('report.json')), [target / 'report.json'])

    def test_cli_consent_failure_is_reported_before_the_first_step(self):
        from contextlib import redirect_stderr
        from io import StringIO
        from document_search.errors import ConfigurationError
        from document_search.test_run import run_cli

        reason = 'Bestätigung abgelehnt'
        for label, console in (('console', StringIO()), ('pythonw', None)):
            with self.subTest(label=label):
                target = self.root / label
                with patch('document_search.ui.test_run_consent.require_permission',
                           side_effect=ConfigurationError(reason)), redirect_stderr(console):
                    code = run_cli(self.app, self.config, self.window.settings_store,
                                   self.root / 'unused.json', target)
                self.assertEqual(code, 1)
                if console is not None:
                    self.assertIn(reason, console.getvalue())
                report = json.loads((target / 'report.json').read_text(encoding='utf-8'))
                self.assertEqual(report['error']['message'], reason)
                self.assertFalse(report['steps'])

    def test_worker_traceback_is_reported_and_private_values_stay_out_of_logs(self):
        from document_search import diagnostics
        log=diagnostics.configure(self.root/'logs',True)
        self.addCleanup(lambda:diagnostics.configure(self.root/'logs',False))
        mocked=patch('document_search.preview.reader.read_preview',side_effect=ValueError('PRIVATE-SID'))
        mocked.start()
        self.addCleanup(mocked.stop)
        code,report=self.run_steps([dict(action='search_word',value='Reise'),dict(action='search'),
            dict(action='wait_until',timeout_s=3),dict(action='mark_results',name='Beispiel.pdf'),
            dict(action='preview_loading')])
        self.assertEqual(code,1)
        self.assertTrue(report['exceptions'])
        self.assertIn('ValueError',report['exceptions'][-1]['traceback'])
        self.assertNotIn('PRIVATE-SID',json.dumps(report))
        text=log.read_text(encoding='utf-8')
        for private in ('PRIVATE-SID','Beispiel.pdf','/home/Drive','Reise'):
            self.assertNotIn(private,text)

    @patch("document_search.ui.test_run_consent.ask_permission",return_value=True)
    def test_cli_missing_session_fails_without_network_or_login(self,_approval):
        from document_search.test_run import run_cli
        source=self.root/'empty-session.json'
        source.write_text(json.dumps([dict(action='search_word',value='Reise')]), encoding='utf-8')
        self.service.vault().invalidate_session(self.service.vault().session())
        with patch('document_search.test_run.make_service',return_value=self.service):
            code=run_cli(self.app,replace(self.config,test_run_enabled=True),self.window.settings_store,source,self.root/'no-session')
        self.assertEqual(code,1)
        report=json.loads((self.root/'no-session/report.json').read_text(encoding='utf-8'))
        self.assertIn('No saved DSM session',report['error']['message'])
        self.assertFalse(self.backend.calls)


class ReportAndValidationTests(unittest.TestCase):
    def test_a_written_report_does_not_hold_the_made_up_words_of_the_plans(self):
        from document_search.test_run_report import RunReport

        report = RunReport()
        report.data['steps'] = [{'type': 'sd0490 zwirbelquast', 'zwirbelqusat': 1, 'other': ['Grünzwirbel', 'qzurlaubqz']}]
        with VocabularyDirectory() as directory:
            report.write(directory)
            text = (Path(directory) / 'report.json').read_text(encoding='utf-8')
        for word in ('zwirbel', 'qzurlaub'):
            self.assertNotIn(word, text.casefold())
        self.assertIn('sd0490 zwirb_elquast', text)
        self.assertEqual(report.data['steps'][0]['type'], 'sd0490 zwirbelquast')

    def test_unrecognized_or_writing_steps_and_credentials_are_rejected_upfront(self):
        for step in [dict(action='open'),dict(action='delete'),dict(action='write'),
                     dict(action='setting',key='password',value='secret'),
                     dict(action='search_word',value='Reise',_sid='secret'),
                     dict(action='screenshot',name='../escape'),dict(action='wait_until',timeout_s=-1)]:
            with self.subTest(step=step),self.assertRaises(ConfigurationError):
                validate_plan([step])
    def test_load_bom_and_plain_list(self):
        with VocabularyDirectory() as tmp:
            path=Path(tmp)/'plan.json'
            path.write_text(json.dumps([dict(action='search_word',value='Reise')]),encoding='utf-8-sig')
            self.assertEqual(load_plan(path)['steps'][0]['value'],'Reise')
    def test_redaction_and_api_outcomes_for_post_binary_stream_and_errors(self):
        report=RunReport()
        backend=Mock()
        backend.last_http_status=200
        backend.post.return_value=dict(success=False,error=dict(code=120),data=dict(SynoToken='TOKEN-VALUE'))
        transport=RecordedTransport(backend,report)
        values=dict(api='SYNO.Finder.FileIndexing.Highlight',method='highlight',_sid='SID-VALUE')
        transport.post(values)
        backend.post_binary.return_value=b'fake image'
        transport.post_binary(dict(api='SYNO.Finder.File.Thumbnail',method='get',_sid='SID-VALUE'))
        backend.stream.return_value=iter([b'chunk'])
        list(transport.stream(dict(api=FILES_API,method='download',_sid='SID-VALUE')))
        backend.post.side_effect=TransportError('TOKEN-VALUE _sid=SID-VALUE',kind='timeout',status=504)
        with self.assertRaises(TransportError):transport.post(values)
        encoded=json.dumps(report.clean(report.data))
        self.assertNotIn('TOKEN-VALUE',encoded)
        self.assertNotIn('SID-VALUE',encoded)
        self.assertEqual(report.data['nas_calls'][0]['dsm_code'],120)
        self.assertEqual(report.data['nas_calls'][-1]['http_status'],504)
        self.assertIn('traceback',report.data['nas_calls'][-1]['error'])
    def test_write_and_authentication_apis_are_blocked_before_transport(self):
        inner=Mock()
        transport=RecordedTransport(inner,RunReport())
        for api,method in [('SYNO.API.Auth','login'),(FILES_API,'delete'),('SYNO.FileStation.CreateFolder','create')]:
            with self.assertRaises(ConfigurationError):transport.post(dict(api=api,method=method))
        inner.post.assert_not_called()
