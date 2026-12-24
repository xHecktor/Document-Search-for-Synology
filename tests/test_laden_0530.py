"""Abnahme L „Laden und Speicher“ (Plan 0530): jeder Schritt außer ``echt_*`` läuft grün."""
from contextlib import contextmanager, nullcontext
import json
import unittest
from pathlib import Path
from types import SimpleNamespace
from document_search.i18n import using_region

PLAN = Path(__file__).resolve().parents[1] / 'tests/fixtures/pruefplaene/0530-laden-speicher.json'
ENGLISH_PLAN = PLAN.with_name('0530-laden-speicher-en.json')
# The plan expects German settings texts and German numeric grouping.
GERMAN_CASES = ('ladeschritt_einstellung', 'speicher_einstellung')


@contextmanager
def in_plan_language(step, language='de'):
    from PySide6.QtWidgets import QApplication

    from document_search import i18n

    german = step['fall'] in GERMAN_CASES
    region = using_region('de_DE') if german else nullcontext()
    with i18n.using_language(QApplication.instance(), language if german else None), region:
        yield


def plan_0530(action=None, path=PLAN):
    steps = json.loads(path.read_text(encoding='utf-8'))['schritte']
    return [step for step in steps if action is None or step['aktion'] == action]


class PlanTests(unittest.TestCase):
    def runner(self):
        from tests.test_nachtrag_42_r import window_runner

        runner = window_runner(self)
        runner.window.resize(1400, 800)
        runner.window.show()
        runner.surface_dialogs = set()
        self.addCleanup(runner.window.close)
        return runner

    def test_settings_dialog_is_announced_and_closed(self):
        """Runde L1, Punkt 1: der Schritt meldet die Einstellungen an und wartet, bis sie zu sind."""
        from PySide6.QtWidgets import QApplication

        from document_search.testlauf_laden import load_step
        from document_search.ui.dialogs import SettingsDialog

        runner = self.runner()
        seen = []

        class Known(set):
            def add(self, item):
                seen.append(item.windowTitle())
                super().add(item)

        runner.surface_dialogs = Known()
        for step in plan_0530('laden'):
            if step['fall'] in GERMAN_CASES:
                with self.subTest(fall=step['fall']), in_plan_language(step):
                    load_step(runner, step)
                    self.assertFalse(runner.surface_dialogs)
                    self.assertFalse([widget for widget in QApplication.topLevelWidgets()
                                      if isinstance(widget, SettingsDialog)])
        self.assertTrue(seen and all(title.startswith('Einstellungen') for title in seen))

    def test_measurement_failure_keeps_output(self):
        """Runde L1, Punkt 4: endet der Messprozess mit Fehler, stehen Rückgabe, stdout und stderr im Bericht."""
        import subprocess
        from unittest import mock

        from document_search import console_process
        from document_search.testlauf_laden import load_step

        step = next(step for step in plan_0530('laden') if step['fall'] == 'speicher_messung')
        failed = subprocess.CompletedProcess([], 1, stdout='\n'.join(f'zeile {n}' for n in range(30))
                                             + '\n{"fehler": "OSError", "stelle": "testlauf_laden.py:x:1"}\n',
                                             stderr='Traceback\nOSError: kaputt\n')
        runner = SimpleNamespace(extra={}, window=None)
        with mock.patch.object(console_process, 'run', return_value=failed), self.assertRaises(AssertionError) as caught:
            load_step(runner, step)
        self.assertIn('OSError', str(caught.exception))
        self.assertEqual(runner.extra['rueckgabe'], 1)
        self.assertEqual(len(runner.extra['stdout']), 20)
        self.assertEqual(runner.extra['stderr'][-1], 'OSError: kaputt')
        self.assertEqual(runner.extra['fall'], 'speicher_messung')

    def test_main_search_count_leaves_out_spellings(self):
        """Runde L1, Punkt 5: ``geladen_hauptsuche`` ohne Treffer der Schreibweisen (S-d/S-e) und ohne Drive."""
        from document_search.search.models import SearchHit
        from document_search.testlauf_laden import loaded, main_search

        rows = [(SearchHit('a.pdf', '/a/a.pdf', '', False), None),
                (SearchHit('b.pdf', '/a/b.pdf', '', False, spelling='getrennt'), None),
                (SearchHit('c.pdf', '/a/c.pdf', '', False, spelling='ue statt ü', spelling_source='inhalt'), None),
                (SearchHit('d.pdf', '/d.pdf', '', False, source='drive'), None)]
        window = SimpleNamespace(model=SimpleNamespace(rows=rows))
        self.assertEqual((loaded(window), main_search(window)), (3, 1))

    def test_plan_is_valid_and_rejects_bad_steps(self):
        from document_search.errors import ConfigurationError
        from document_search.testlauf import load_plan, validate_plan

        plan = load_plan(PLAN)
        self.assertEqual({step['aktion'] for step in plan['schritte']}, {'laden', 'echt_laden'})
        first, second = plan['schritte'][:2]
        for invalid in (dict(first, fall='unbekannt'), dict(second, ladeschritt=-1), dict(second, knoepfe=['Weiter']),
                        dict(second, seiten='20'), dict(first, ladeschritt=1000), dict(second, bild='ja'),
                        {'aktion': 'echt_laden', 'ladeschritt': 1000}):
            with self.subTest(step=invalid), self.assertRaises(ConfigurationError):
                validate_plan([invalid])

    def test_every_step_except_real_ones(self):
        from document_search.testlauf_laden import load_step

        runner = self.runner()
        for number, step in enumerate(plan_0530('laden'), 1):
            runner.report.step_number = number
            with self.subTest(number=number, fall=step['fall']), in_plan_language(step):
                values = load_step(runner, step)
                self.assertEqual(values['fall'], step['fall'])

    def test_english_plan_differs_only_in_compared_texts(self):
        from document_search.testlauf import load_plan
        from document_search.testlauf_laden import load_step

        self.assertEqual(load_plan(ENGLISH_PLAN)['sprache'], 'en')
        texts = {'zeilen_leistung', 'anzeige', 'anzeige_danach'}
        german, english = plan_0530(), plan_0530(path=ENGLISH_PLAN)
        self.assertEqual([{key: value for key, value in step.items() if key not in texts} for step in english],
                         [{key: value for key, value in step.items() if key not in texts} for step in german])
        runner = self.runner()
        for number, step in enumerate(english, 1):
            if step.get('fall') in GERMAN_CASES:
                runner.report.step_number = number
                with self.subTest(number=number), in_plan_language(step, 'en'):
                    load_step(runner, step)

    def test_connection_steps_like_windows(self):
        """Runde L1, Punkte 2 und 3: Schritte 24 und 25 ohne Wecken durch ``shutdown`` (wie unter Windows)."""
        import socket
        from unittest import mock

        from document_search.testlauf_laden import load_step

        runner = self.runner()
        steps = [step for step in plan_0530('laden') if step['fall'] == 'abbruch_verbindung']
        self.assertEqual(len(steps), 2)
        with mock.patch.object(socket.socket, 'shutdown', lambda *args: None):
            for step in steps:
                with self.subTest(schliessen=step.get('schliessen', False)):
                    values = load_step(runner, step)
                    self.assertEqual(values['ergebnis'], 'UserCancelled')
        self.assertTrue(values['schritte'])
        self.assertFalse([row for row in values['schritte'] if row.endswith(': error')])

    def test_real_step_with_staged_service(self):
        """``echt_laden`` mit gestelltem Dienst statt NAS (Ablauf und Bericht)."""
        from dataclasses import replace

        from document_search.testlauf_laden import LoadingSearch, real_step
        from document_search.testlauf_runde_0460g import _stage_search, _unstage_search

        runner = self.runner()
        runtime = runner.window.search_flow_part.runtime
        saved = runtime.service, runtime.config
        stage = LoadingSearch(saved[0], hits=2500)
        _stage_search(runtime, stage)
        runtime.config = replace(runtime.config, spelling_enabled=False, name_spellings=False,
                                 content_spellings=False, include_drive_shared=False, page_size=20)
        try:
            for step in plan_0530('echt_laden'):
                with self.subTest(ladeschritt=step['ladeschritt']):
                    values = real_step(runner, dict(step, bild=False))
                    if step['ladeschritt']:
                        self.assertEqual([row['geladen'] for row in values['klicks']], [2000, 2500])
                        self.assertEqual(values['nachgeladen'], 0)
                    else:
                        self.assertEqual(values['geladen'], 2500)
        finally:
            _unstage_search(runtime, saved[0])
            runtime.config = saved[1]


class TransportAbortTests(unittest.TestCase):
    """Punkt 8a ohne Fenster: Abbruch im Handschlag und beim Warten auf die Antwort."""

    def test_cancel_closes_a_silent_connection(self):
        import threading
        import time

        from document_search.api.transport import HttpsTransport, nas_request_slots
        from document_search.errors import UserCancelled
        from document_search.testlauf_laden import SilentServer

        server = SilentServer(10)
        self.addCleanup(server.close)
        transport = HttpsTransport(server.url, timeout=30)
        cancelled = threading.Event()
        threading.Timer(.3, cancelled.set).start()
        started = time.monotonic()
        with self.assertRaises(UserCancelled):
            with transport.response({'api': 'SYNO.Test'}, cancelled=cancelled):
                pass
        self.assertLess(time.monotonic() - started, 1.5)
        self.assertEqual(nas_request_slots(transport.base_url).snapshot()[0], 0)

    def test_cancel_without_shutdown_wakeup(self):
        """Runde L1, Punkt 2: wie unter Windows weckt ``shutdown`` den Handschlag nicht; die Zeitscheiben
        beenden ihn trotzdem in höchstens 300 ms nach dem Abbruchsignal."""
        import socket
        import threading
        import time
        from unittest import mock

        from document_search.api import transport as module
        from document_search.errors import UserCancelled
        from document_search.testlauf_laden import SilentServer

        server = SilentServer(10)
        self.addCleanup(server.close)
        transport = module.HttpsTransport(server.url, timeout=30)
        cancelled = threading.Event()
        set_at = []
        threading.Timer(.3, lambda: (set_at.append(time.monotonic()), cancelled.set())).start()
        with mock.patch.object(socket.socket, 'shutdown', lambda *args: None), self.assertRaises(UserCancelled):
            with transport.response({'api': 'SYNO.Test'}, cancelled=cancelled):
                pass
        self.assertLessEqual(time.monotonic() - set_at[0], .3)

    def test_sliced_read_keeps_deadline_and_data(self):
        import socket
        import threading
        import time

        from document_search.api.transport import _AbortWatch, _sliced

        left, right = socket.socketpair()
        self.addCleanup(left.close)
        self.addCleanup(right.close)
        cancelled = threading.Event()
        watch = _AbortWatch(cancelled)
        buffer = bytearray(8)
        left.settimeout(30)
        threading.Timer(.2, right.sendall, (b'abc',)).start()
        self.assertEqual(_sliced(left, left.recv_into, watch)(buffer), 3)
        self.assertEqual(left.gettimeout(), 30)
        left.settimeout(.2)
        started = time.monotonic()
        with self.assertRaises(socket.timeout):
            _sliced(left, left.recv_into, watch)(buffer)
        self.assertLess(time.monotonic() - started, .5)
        left.settimeout(30)
        threading.Timer(.2, cancelled.set).start()
        started = time.monotonic()
        with self.assertRaises(ConnectionAbortedError):
            _sliced(left, left.recv_into, watch)(buffer)
        self.assertLess(time.monotonic() - started, .5)
        self.assertEqual(left.gettimeout(), 30)


class ResultMemoryTests(unittest.TestCase):
    def test_estimate_pages_and_display(self):
        self.enterContext(using_region("de_DE"))
        from document_search.formatting import number
        from document_search.search.models import SearchHit
        from document_search.search.result_memory import (FIXED_BYTES, ResultMemory, default_memory_mb,
                                                          estimate_hit, hits_for_memory, page_size)

        hit = SearchHit('a.pdf', '/a/a.pdf', '', False, snippets=('xyz',))
        self.assertEqual(estimate_hit(hit), FIXED_BYTES + 2 * (len('a.pdf') + len('/a/a.pdf') + 3))
        self.assertEqual([default_memory_mb(16384), default_memory_mb(1024)], [4096, 512])
        self.assertEqual(number(hits_for_memory(4096)), '400.000')
        self.assertEqual(number(hits_for_memory(1024)), '100.000')
        self.assertEqual(page_size(0, first_page=20, loaded_in_step=0, load_step=1000), 20)
        self.assertEqual(page_size(920, first_page=20, loaded_in_step=920, load_step=1000), 80)
        self.assertIsNone(page_size(1000, first_page=20, loaded_in_step=1000, load_step=1000))
        self.assertEqual(page_size(5000, first_page=20, loaded_in_step=5000, load_step=0), 100)
        memory = ResultMemory(1)
        stop = memory.drive_stop()
        memory.add_rows([(hit, None)] * 100)
        self.assertFalse(memory.reached)
        self.assertTrue(stop((hit,) * 100))
        self.assertFalse(memory.reached)
