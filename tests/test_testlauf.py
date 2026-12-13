"""Every scenario step drives real Qt widgets with a simulated DSM transport."""
import json
from pathlib import Path
from dataclasses import replace
import threading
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
from document_search.testlauf import Testlauf as Runner, validate_plan, load_plan, make_service
from document_search.testlauf_report import RunReport, RecordedTransport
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
            Runner.execute(runner, dict(aktion='warten_bis', nur_messen=True, vergleich=mode, timeout_s=1))

        observe('basis', finished[0], base[1])
        if error is None:
            observe('erweitert', finished[1], expanded[1])
        else:
            with self.assertRaisesRegex(AssertionError, error):
                observe('erweitert', finished[1], expanded[1])
        self.assertEqual(window.search_flow_part.cancel_search.call_count, finished.count(False))
        return runner.extra

    def test_known_nas_totals_take_precedence_over_loaded_rows(self):
        values = self.compare((2851, 2853, True, False), (2861, 2365, False, False), finished=(True, False))
        self.assertEqual(values['vergleich_massstab'], 'nas_dateien')
        self.assertEqual((values['nas_dateien_basis'], values['nas_dateien']), (2851, 2861))
        self.compare((3, 1, False, False), (0, 5, False, False), error='laut Universal Search')

    def test_complete_loads_fall_back_to_visible_rows(self):
        base = (None, 5, True, False)
        values = self.compare(base, (8, 6, True, False), finished=(True, True))
        self.assertEqual(values['vergleich_massstab'], 'sichtbare_treffer')
        self.compare(base, (8, 4, True, False), finished=(True, True), error='weniger sichtbare Treffer')

    def test_incomplete_loads_are_reported_without_verdict(self):
        # Idle after an interruption is different from a complete load.
        values = self.compare((5, 5, True, False), (2, 2, False, True), finished=(True, True))
        self.assertEqual(values['vergleich_massstab'], 'nur_messen')
        self.assertIn('mindestens eine Ladung ist unvollständig', values['vergleich_hinweis'])
        self.assertEqual((values['sichtbare_treffer_basis'], values['sichtbare_treffer']), (5, 2))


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
        # Testdurchläufe verwenden eine synthetische NAS und keine gemerkten Windows-Freigaben.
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
    def run_steps(self,steps,*,policy='abbrechen',timeout_s=120):
        # This budget guards delivery of the finished signal. Steps enforce their own measurements.
        self.report.data.update(bestanden=False,schritte=[],nas_aufrufe=[])
        self.runner=Runner(self.window,dict(schritte=steps,bei_fehler=policy),self.root/'report',report=self.report)
        codes=[]
        self.runner.finished.connect(codes.append)
        self.runner.start()
        ui_fixture.UiTests.wait(
            self, lambda: bool(codes), timeout=max(timeout_s, 3 * len(steps)),
            state=lambda: f'Testlauf step={self.runner.position + 1}/{len(steps)}, '
                          f'waiting={self.runner.waiting is not None}, finishing={self.runner.finishing}, '
                          f'jobs={len(self.window.jobs)}')
        return codes[0], json.loads((self.root/'report/bericht.json').read_text(encoding='utf-8'))

    def test_active_painter_warning_fails_only_the_drawing_step(self):
        from PySide6.QtCore import qInstallMessageHandler, qWarning

        def warn(*_):
            qWarning('QBackingStore::endPaint() called with active painter')

        execute = Runner.execute

        def execute_with_warning(runner, step):
            if step['aktion'] == 'pruefe':
                warn()
            return execute(runner, step)

        messages = []
        previous = qInstallMessageHandler(lambda _kind, _context, message: messages.append(message))
        try:
            with patch.object(Runner, 'execute', execute_with_warning), \
                    patch('document_search.testlauf_zeichnen.measure_window_paint', side_effect=warn):
                code, report = self.run_steps([
                    dict(aktion='zeichnen', treffer=1, fenster=[900, 600], ansicht='compact'),
                    dict(aktion='pruefe', anwendungsfilter=0),
                ], policy='weiter')
        finally:
            qInstallMessageHandler(previous)
        self.assertEqual(code, 1)
        first, second = report['schritte']
        self.assertFalse(first['ok'])
        self.assertEqual(first['messwerte']['qt_end_paint_warnungen'], 1)
        self.assertTrue(second['ok'])
        self.assertNotIn('qt_end_paint_warnungen', second['messwerte'])
        self.assertEqual(sum('active painter' in message for message in messages), 2)

    def test_label_names_case_insensitive_resolve_and_report(self):
        code, report = self.run_steps([dict(aktion='kennzeichnung', namen=['synthetisch LAB-A'], verknuepfung='und')])
        self.assertEqual(code, 0, report)
        self.assertEqual(self.window.prepared_query().labels, ('lab-a',))
        self.assertEqual(report['schritte'][0]['kennzeichnungen'], [dict(name='synthetisch LAB-A', id='lab-a')])
        self.assertTrue(any(call['api'] == LABELS_API for call in self.backend.calls))

    def test_label_name_missing_fails_clearly(self):
        code, report = self.run_steps([dict(aktion='kennzeichnung', namen=['Fehlt'])])
        self.assertEqual(code, 1)
        self.assertEqual(report['schritte'][0]['fehler']['meldung'], 'Kennzeichnung ‚Fehlt‘ nicht gefunden')

    def test_label_name_ambiguous_fails_without_changing_query(self):
        rows = [dict(label_id=key, name=name, color='#123456') for key, name in [('a','Beispiel'),('b','BEISPIEL')]]
        with patch.object(self.service, 'drive_labels', return_value=rows):
            code, report = self.run_steps([dict(aktion='kennzeichnung', namen=['Beispiel'])])
        self.assertEqual(code, 1)
        self.assertEqual(report['schritte'][0]['fehler']['meldung'], 'Kennzeichnung ‚Beispiel‘ ist mehrdeutig')
        self.assertFalse(self.window.prepared_query().labels)

    def test_expiry_report_explicit_relogin_without_login_dialog(self):
        from document_search.errors import SessionExpired
        self.backend.failure = SessionExpired(119)
        code, report = self.run_steps([dict(aktion='suchwort',wert='Beispiel'),dict(aktion='suchen'),dict(aktion='warten_bis',timeout_s=3)])
        self.assertEqual(code, 1)
        self.assertEqual(report['sitzungsfehler'], 'Sitzung abgelaufen, neu anmelden')
        self.assertTrue(any(error['meldung'] == 'Sitzung abgelaufen, neu anmelden' for error in report['oberflaechenfehler']))
        self.assertNotIn('PRIVATE-SID', json.dumps(report))

    def test_every_step_type_and_real_widgets_with_fake_requests(self):
        steps=[dict(aktion='einstellung',schluessel='page_size',wert=50),
               dict(aktion='suchwort',wert='Reise'),dict(aktion='modus',wert='content'),
               dict(aktion='filter_hinzufuegen',feld='SYNOMDExtension',operator='exact',wert='pdf'),
               dict(aktion='speicherort',pfad='/home/Drive'),dict(aktion='suchen'),
               dict(aktion='warten_bis',treffer_mindestens=1,timeout_s=3),dict(aktion='warten_bis',zustand='fertig',timeout_s=3),
               dict(aktion='pruefe',abschnitte={'universal':1,'drive':0},name_enthaelt='Beispiel',status_enthaelt='geladen'),
               dict(aktion='markiere_treffer',name='Beispiel.pdf'),dict(aktion='vorschau_laden'),
               dict(aktion='screenshot',name='01-details')]
        code,report=self.run_steps(steps)
        self.assertEqual(code,0,report)
        self.assertEqual(len(report['schritte']),len(steps))
        self.assertTrue(all(s['ok'] for s in report['schritte']))
        self.assertEqual(self.window.mode.currentData(),'content')
        self.assertEqual(self.window.filters.values().share_prefix,'')
        self.assertEqual(self.window.config.page_size,50)
        self.assertTrue((self.root/'report/01-details.png').read_bytes().startswith(b'\x89PNG'))
        self.assertEqual(report['schritte'][10]['messwerte']['vorschau_details']['zustand'], 'geladen')
        self.assertTrue(report['nas_aufrufe'])
        self.assertTrue(all('dauer_ms' in call and 'http_status' in call and 'dsm_code' in call for call in report['nas_aufrufe']))
        self.assertNotIn('PRIVATE-SID',json.dumps(report))
        self.assertFalse(any('Auth' in c['api'] for c in self.backend.calls))

    def test_label_step_search_and_remote_preview_read_no_external_open(self):
        self.service.startfile=Mock(side_effect=AssertionError('Externes Öffnen verboten'))
        code,report=self.run_steps([dict(aktion='kennzeichnung',ids=['lab-a']),dict(aktion='suchen'),
            dict(aktion='warten_bis',timeout_s=3),dict(aktion='pruefe',abschnitte={'drive':1,'universal':0}),
            dict(aktion='markiere_treffer',name='Freigegeben.txt',quelle='drive'),dict(aktion='vorschau_laden')])
        self.assertEqual(code,0,report)
        self.assertIn('Synthetische Vorschau ä',self.window.preview.text.toPlainText())
        self.assertTrue(any(c['methode']=='download' for c in report['nas_aufrufe']))
        self.service.startfile.assert_not_called()

    @unittest.skipUnless('label_match' in __import__('document_search.search.nas_query',fromlist=['NasQuery']).NasQuery.__dataclass_fields__, 'UND-Kennzeichnungen benötigen die getrennte Drive-Nacharbeit')
    def test_and_label_step_uses_two_real_requests_after_drive_integration(self):
        code,report=self.run_steps([dict(aktion='kennzeichnung',ids=['lab-a','lab-b'],verknuepfung='und'),
            dict(aktion='suchen'),dict(aktion='warten_bis',timeout_s=3),dict(aktion='pruefe',abschnitte={'drive':1,'universal':0})])
        self.assertEqual(code,0,report)
        calls=[call for call in self.backend.calls if call['api']==FILES_API and call.get('method')=='search']
        self.assertEqual({tuple(json.loads(call['labels'])) for call in calls},{('lab-a',),('lab-b',)})

    def test_assertion_failure_continue_or_abort_and_traceback(self):
        for policy,length in (('weiter',2),('abbrechen',1)):
            code,report=self.run_steps([dict(aktion='pruefe',name_enthaelt='Nicht vorhanden'),dict(aktion='suchwort',wert='Danach')],policy=policy)
            self.assertEqual(code,1)
            self.assertFalse(report['bestanden'])
            self.assertEqual(len(report['schritte']),length)
            self.assertIn('AssertionError',report['schritte'][0]['fehler']['traceback'])

    def test_timeout_is_recorded_and_responsive(self):
        code,report=self.run_steps([dict(aktion='warten_bis',treffer_mindestens=99,timeout_s=.05)])
        self.assertEqual(code,1)
        self.assertEqual(report['schritte'][0]['fehler']['typ'],'TimeoutError')

    def test_expired_session_never_opens_login(self):
        self.backend.post=lambda values:dict(success=False,error=dict(code=119))
        with patch.object(self.window,'login',side_effect=AssertionError('Kein automatischer Login')) as login:
            code,report=self.run_steps([dict(aktion='suchwort',wert='Reise'),dict(aktion='suchen'),dict(aktion='warten_bis',timeout_s=3)])
            login.assert_not_called()
        self.assertTrue(any(c['dsm_code']==119 for c in report['nas_aufrufe']))
        self.assertEqual(code,1)

    def test_name_check_respects_result_filters(self):
        code,report=self.run_steps([dict(aktion='suchwort',wert='Reise'),dict(aktion='suchen'),dict(aktion='warten_bis',timeout_s=3),
            dict(aktion='speicherort',pfad='/andere-freigabe'),dict(aktion='pruefe',name_enthaelt='Beispiel.pdf')])
        self.assertEqual(code,1)
        self.assertEqual(report['schritte'][-1]['messwerte']['abschnitte']['universal'],0)
        self.assertFalse(report['schritte'][-1]['ok'])

    def test_selection_ignores_names_hidden_by_result_filter(self):
        from document_search.search.models import SearchHit
        self.window.model.append_rows([(SearchHit('Doppelt.pdf',path,path,False),None)
            for path in ('/home/Drive/eins/Doppelt.pdf','/home/Drive/zwei/Doppelt.pdf')])
        code,report=self.run_steps([dict(aktion='speicherort',pfad='/home/Drive/eins'),dict(aktion='markiere_treffer',name='Doppelt.pdf')])
        self.assertEqual(code,0,report)
        self.assertEqual(self.window.selected()[0].share_path,'/home/Drive/eins/Doppelt.pdf')

    def test_metadata_only_message_does_not_count_as_loaded_preview(self):
        mocked=patch('document_search.preview.reader.read_preview',return_value=Preview('message','Keine lokale Zuordnung'))
        mocked.start()
        self.addCleanup(mocked.stop)
        code,report=self.run_steps([dict(aktion='suchwort',wert='Reise'),dict(aktion='suchen'),dict(aktion='warten_bis',timeout_s=3),
            dict(aktion='markiere_treffer',name='Beispiel.pdf'),dict(aktion='vorschau_laden')])
        self.assertEqual(code,1)
        self.assertIn('keine Dokumentvorschau',report['schritte'][-1]['fehler']['meldung'])

    def test_cancel_stops_wait_and_writes_final_report(self):
        self.runner=Runner(self.window,[dict(aktion='warten_bis',treffer_mindestens=999,timeout_s=100)],self.root/'report',report=self.report)
        self.runner.start()
        self.app.processEvents()
        self.runner.cancel()
        end=time.monotonic()+2
        while not self.runner.done and time.monotonic()<end:
            self.app.processEvents()
            QTest.qWait(5)
        self.assertTrue(self.runner.done)
        self.assertTrue(self.report.data['abgebrochen'])
        self.assertFalse(self.report.data['bestanden'])

    def run_installed_vocabulary_with(self, states):
        from types import SimpleNamespace
        from document_search.ui import deferred

        dictionary = self.window._runtime.dictionary
        dictionary.sources_ready = True
        dictionary.program_data = (True, 'synthetisch', 'synthetisch', 1)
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
            spelling.engines = {code: object() for code, state in current.items() if state == 'bereit'}
            ticks.append(current.copy())

        def sources():
            return dict(sprachen={code: {'zustand': state} for code, state in current.items()})

        submit = deferred.submit

        def submit_measurement(owner, kind, measure, callback, failed=None, **options):
            if kind != 'begriffe_echt':
                return submit(owner, kind, measure, callback, failed, **options)
            done.append(tuple(spelling.engines))
            callback(({'messung_gestartet': True}, [], []))
            return object()

        with patch.object(related, 'load_sources'), patch.object(related, 'poll_wordlists', poll), \
                patch.object(related, 'wordlist_report', sources), \
                patch.object(related, 'spelling_inputs', return_value=(dictionary, (), spelling)), \
                patch('document_search.ui.deferred.submit', side_effect=submit_measurement):
            code, report = self.run_steps([dict(aktion='begriffe_echt')])
        return code, report['schritte'][0], ticks, done

    def test_installed_vocabulary_waits_for_delayed_wordlists_and_reports_wait(self):
        code, step, ticks, measured = self.run_installed_vocabulary_with([
            {'de': 'wartet', 'en': 'wartet'},
            {'de': 'bereit', 'en': 'baut'},
            {'de': 'bereit', 'en': 'bereit'},
        ])
        self.assertEqual(code, 0, step.get('fehler'))
        self.assertTrue(step['ok'])
        self.assertGreaterEqual(len(ticks), 3)
        self.assertEqual(measured, [('de', 'en')])
        values = step['messwerte']
        self.assertTrue(values['messung_gestartet'])
        self.assertGreater(values['wortlisten_wartezeit_ms'], 0)
        self.assertEqual({code: row['zustand'] for code, row in values['wortlisten']['sprachen'].items()},
                         {'de': 'fertig', 'en': 'fertig'})

    def test_installed_vocabulary_names_the_missing_language(self):
        code, step, _, measured = self.run_installed_vocabulary_with([{'de': 'bereit', 'en': 'fehler'}])
        self.assertEqual(code, 1)
        self.assertIn('fehlen: en', step['fehler']['meldung'])
        self.assertEqual(measured, [])
        self.assertEqual(step['messwerte']['wortlisten']['sprachen']['en']['zustand'], 'fehlt')

    @patch('document_search.ui.testlauf_consent.ask_permission', return_value=True)
    def test_cli_preserves_the_spelling_setting_for_installed_vocabulary(self, _approval):
        from document_search.testlauf import run_cli

        source = self.root / 'begriffe.json'
        source.write_text(json.dumps([dict(aktion='begriffe_echt')]), encoding='utf-8')

        def factory(config, report, **options):
            return make_service(config, report, transport_factory=lambda: self.backend,
                                store=self.service.vault().store, **options)

        spelling_enabled = []

        def capture(runner, _step):
            spelling_enabled.append(runner.window.config.spelling_enabled)

        with patch('document_search.testlauf.make_service', side_effect=factory), \
                patch.object(Runner, 'execute', capture):
            code = run_cli(self.app, replace(self.config, testlauf_enabled=True, spelling_enabled=True),
                           self.window.settings_store, source, self.root / 'cli-begriffe')
        self.assertEqual(code, 0)
        self.assertEqual(spelling_enabled, [True])

    @patch("document_search.ui.testlauf_consent.ask_permission",return_value=True)
    def test_cli_returns_real_exit_codes_and_writes_report(self,_approval):
        from document_search.testlauf import run_cli
        source=self.root/'scenario.json'
        source.write_text(json.dumps([
            dict(aktion='pruefe', start_ohne_suchhilfe=True),
            dict(aktion='suchwort', wert='Reise'),
            dict(aktion='suchen'),
            dict(aktion='warten_bis', timeout_s=3),
            dict(aktion='pruefe', abschnitte={'universal': 1}),
        ]), encoding='utf-8')
        def factory(config, report, **options):
            return make_service(config, report, transport_factory=lambda: self.backend,
                                store=self.service.vault().store, **options)
        with patch('document_search.testlauf.make_service',side_effect=factory):
            code = run_cli(self.app, replace(self.config, testlauf_enabled=True),
                           self.window.settings_store, source, self.root / 'cli',
                           started_at=time.perf_counter() - 6.278, imports_elapsed=3.2)
        report = json.loads((self.root / 'cli/bericht.json').read_text(encoding='utf-8'))
        self.assertEqual(code, 0, report['schritte'][0].get('fehler'))
        self.assertTrue(report['bestanden'])
        startup = report['schritte'][0]['messwerte']
        self.assertGreaterEqual(startup['start_gesamt_ms'], 6278)
        self.assertGreaterEqual(startup['startimporte_ms'], 3200)
        self.assertLessEqual(startup['fensteraufbau_ms'], 3000)
        source.write_text('not json', encoding='utf-8')
        self.assertEqual(run_cli(self.app,replace(self.config,testlauf_enabled=True),self.window.settings_store,source,self.root/'cli-error'),1)
        self.assertIn('traceback',json.loads((self.root/'cli-error/bericht.json').read_text(encoding='utf-8'))['fehler'])

    @patch("document_search.ui.testlauf_consent.ask_permission", return_value=True)
    def test_cli_runs_multiple_plans_with_one_consent_and_isolated_counts(self, approval):
        from document_search import diagnostics
        from document_search.testlauf import run_cli

        sources = [self.root / name for name in ('eins.json', 'zwei.json')]
        for source in sources:
            source.write_text(json.dumps([dict(aktion='protokoll_pruefen',
                                               ereignisse=['synthetisch'], hoechstens=1)]), encoding='utf-8')
        def factory(config, report, **options):
            return make_service(config, report, transport_factory=lambda: self.backend,
                                store=self.service.vault().store, **options)
        start = Runner._start
        def start_with_event(runner):
            start(runner)
            diagnostics.event('synthetisch')
        target = self.root / 'mehrere'
        with patch('document_search.testlauf.make_service', side_effect=factory), patch.object(Runner, '_start', start_with_event):
            code = run_cli(self.app, replace(self.config, testlauf_enabled=True),
                           self.window.settings_store, sources, target)
        report = json.loads((target / 'bericht.json').read_text(encoding='utf-8'))
        approval.assert_called_once()
        self.assertEqual(code, 0, report)
        self.assertEqual([plan['datei'] for plan in report['plaene']], ['eins.json', 'zwei.json'])
        for plan in report['plaene']:
            self.assertEqual(plan['schritte'][0]['nummer'], 1)
            self.assertEqual(plan['schritte'][0]['messwerte']['ereignis_anzahlen'], {'synthetisch': 1})
        self.assertEqual(list(target.rglob('bericht.json')), [target / 'bericht.json'])

    def test_cli_consent_failure_is_reported_before_the_first_step(self):
        from contextlib import redirect_stderr
        from io import StringIO
        from document_search.errors import ConfigurationError
        from document_search.testlauf import run_cli

        reason = 'Bestätigung abgelehnt'
        for label, console in (('konsole', StringIO()), ('pythonw', None)):
            with self.subTest(label=label):
                target = self.root / label
                with patch('document_search.ui.testlauf_consent.require_permission',
                           side_effect=ConfigurationError(reason)), redirect_stderr(console):
                    code = run_cli(self.app, self.config, self.window.settings_store,
                                   self.root / 'unused.json', target)
                self.assertEqual(code, 1)
                if console is not None:
                    self.assertIn(reason, console.getvalue())
                report = json.loads((target / 'bericht.json').read_text(encoding='utf-8'))
                self.assertEqual(report['fehler']['meldung'], reason)
                self.assertFalse(report['schritte'])

    def test_worker_traceback_is_reported_and_private_values_stay_out_of_logs(self):
        from document_search import diagnostics
        log=diagnostics.configure(self.root/'logs',True)
        self.addCleanup(lambda:diagnostics.configure(self.root/'logs',False))
        mocked=patch('document_search.preview.reader.read_preview',side_effect=ValueError('PRIVATE-SID'))
        mocked.start()
        self.addCleanup(mocked.stop)
        code,report=self.run_steps([dict(aktion='suchwort',wert='Reise'),dict(aktion='suchen'),
            dict(aktion='warten_bis',timeout_s=3),dict(aktion='markiere_treffer',name='Beispiel.pdf'),
            dict(aktion='vorschau_laden')])
        self.assertEqual(code,1)
        self.assertTrue(report['ausnahmen'])
        self.assertIn('ValueError',report['ausnahmen'][-1]['traceback'])
        self.assertNotIn('PRIVATE-SID',json.dumps(report))
        text=log.read_text(encoding='utf-8')
        for private in ('PRIVATE-SID','Beispiel.pdf','/home/Drive','Reise'):
            self.assertNotIn(private,text)

    @patch("document_search.ui.testlauf_consent.ask_permission",return_value=True)
    def test_cli_missing_session_fails_without_network_or_login(self,_approval):
        from document_search.testlauf import run_cli
        source=self.root/'empty-session.json'
        source.write_text(json.dumps([dict(aktion='suchwort',wert='Reise')]), encoding='utf-8')
        self.service.vault().invalidate_session(self.service.vault().session())
        with patch('document_search.testlauf.make_service',return_value=self.service):
            code=run_cli(self.app,replace(self.config,testlauf_enabled=True),self.window.settings_store,source,self.root/'no-session')
        self.assertEqual(code,1)
        report=json.loads((self.root/'no-session/bericht.json').read_text(encoding='utf-8'))
        self.assertIn('Keine gespeicherte DSM-Sitzung',report['fehler']['meldung'])
        self.assertFalse(self.backend.calls)


class ReportAndValidationTests(unittest.TestCase):
    def test_unrecognized_or_writing_steps_and_credentials_are_rejected_upfront(self):
        for step in [dict(aktion='oeffnen'),dict(aktion='loeschen'),dict(aktion='schreiben'),
                     dict(aktion='einstellung',schluessel='password',wert='secret'),
                     dict(aktion='suchwort',wert='Reise',_sid='secret'),
                     dict(aktion='screenshot',name='../escape'),dict(aktion='warten_bis',timeout_s=-1)]:
            with self.subTest(step=step),self.assertRaises(ConfigurationError):
                validate_plan([step])
    def test_load_bom_and_plain_list(self):
        with VocabularyDirectory() as tmp:
            path=Path(tmp)/'plan.json'
            path.write_text(json.dumps([dict(aktion='suchwort',wert='Reise')]),encoding='utf-8-sig')
            self.assertEqual(load_plan(path)['schritte'][0]['wert'],'Reise')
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
        self.assertEqual(report.data['nas_aufrufe'][0]['dsm_code'],120)
        self.assertEqual(report.data['nas_aufrufe'][-1]['http_status'],504)
        self.assertIn('traceback',report.data['nas_aufrufe'][-1]['fehler'])
    def test_write_and_authentication_apis_are_blocked_before_transport(self):
        inner=Mock()
        transport=RecordedTransport(inner,RunReport())
        for api,method in [('SYNO.API.Auth','login'),(FILES_API,'delete'),('SYNO.FileStation.CreateFolder','create')]:
            with self.assertRaises(ConfigurationError):transport.post(dict(api=api,method=method))
        inner.post.assert_not_called()
