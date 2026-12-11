"""Auftrag 42 Q-a: Plan 0500a über die Produktionsschritte, mit gestellter NAS."""
from dataclasses import replace
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import unittest
from unittest.mock import patch

from PySide6.QtCore import QCoreApplication, QEvent, QObject, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

from document_search.api.client import SEARCH_API
from document_search.errors import ConfigurationError
from document_search.testlauf import load_plan, validate_plan
from document_search.ui.splitter_metrics import (
    MeasuredApplication, QtEventApplication, TestlaufApplication, event_identity,
)
from main import application_class
from tests import test_testlauf as setup
from tests.test_client import hit, page

PLAN = Path(__file__).resolve().parents[1] / 'tests/fixtures/pruefplaene/0500a-haenger-messung.json'


class InstrumentedQtTests(unittest.TestCase):
    def run_with_testlauf_application(self, *classes, debug):
        names = [f'{__name__}.{cls.__name__}' for cls in classes]
        result = subprocess.run([sys.executable, '-m', 'unittest', '-v', *names],
                                cwd=PLAN.parents[3], capture_output=True, text=True,
                                env=dict(os.environ, SDS_QT_EREIGNISSE=str(int(debug))),
                                encoding='utf-8', timeout=60)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_default_plan(self):
        self.run_with_testlauf_application(PlanTests, debug=False)

    def test_opt_in_plan_and_dispatch(self):
        self.run_with_testlauf_application(PlanTests, QtDispatchTests, debug=True)


def load_tests(loader, _suite, _pattern):
    return loader.loadTestsFromTestCase(InstrumentedQtTests)


class PlanTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or TestlaufApplication([])

    def setUp(self):
        self.enterContext(patch('document_search.search.mythes.installation_roots', return_value=()))
        setup.UiScenarioTests.setUp(self)

    tearDown = setup.UiScenarioTests.tearDown
    run_steps = setup.UiScenarioTests.run_steps

    def test_synthetic_steps_from_0500a(self):
        steps = [step for step in load_plan(PLAN)['schritte'] if not step['aktion'].startswith('echt_')]
        self.assertEqual([step['fall'] for step in steps], ['gil', 'qt', 'python'])
        before = len(self.backend.calls)
        # This plan injects stalls into an already opened window.
        with patch.object(self.app.ui_watchdog, 'startup_until', 0), \
                patch.object(self.window.settings_store, 'save') as save:
            code, report = self.run_steps(steps, policy='weiter', timeout_s=20)
        self.assertEqual(code, 0, [(step.get('fehler', {}).get('meldung'), step['messwerte']['haenger_nach_art'])
                                  for step in report['schritte']])
        save.assert_not_called()
        self.assertEqual(len(self.backend.calls), before)
        gil, qt, python = [row['messwerte'] for row in report['schritte']]
        self.assertTrue(any('haenger_art_gil_halter' in row['thread_frames'] for row in gil['gil_wait']))
        debug = self.app.event_timing is not None
        self.assertIs(qt['qt_ereignis_geprueft'], debug)
        self.assertTrue(any(row['art'] == 'qt' for row in qt['ui_stall']))
        self.assertEqual(qt['ui_startup_stall'], [])
        # Unter Windows liefert QtDispatchTiming bei diesem Hänger keine Werte.
        # Die Messung bleibt offen (Roadmap, Thema Hänger).
        if os.name != 'nt':
            cycles = [row for row in qt['qt_dispatch_cycle'] if row['elapsed_ms'] >= 250]
            self.assertTrue(cycles, qt)
            for row in cycles:
                self.assertEqual({row['dispatch_from'], row['dispatch_to']}, {'aboutToBlock', 'awake'})
                self.assertFalse({'widget', 'object_name', 'window'} & row.keys())
        if debug:
            self.assertTrue(any(row['kind'] == 'Timer' and row['widget'] == 'QTimer'
                                and row['object_name'] == 'haenger_art_qt' and row['window'] == self.window.windowTitle()
                                for row in qt['qt_ui_event']))
        else:
            self.assertEqual(qt['qt_ui_event'], [])
        self.assertTrue(any('haenger_art_python' in row['frames'] for row in python['ui_stall']))

    def test_real_action_types_search_and_sorts_through_menu_with_fake_nas(self):
        step = next(step for step in load_plan(PLAN)['schritte'] if step['aktion'] == 'echt_haenger')
        step = dict(step, tippen='überweisung')
        config = replace(self.window.config, load_step=1)
        self.window.config = self.window.service.config = config
        previous_post = self.backend.post
        offsets = []

        def fake_post(request):
            if request['api'] != SEARCH_API:
                return previous_post(request)
            offset = json.loads(request['from'])
            offsets.append(offset)
            name = f'Rechnung {offset}.pdf'
            return page([hit(name=name, share=f'/home/Drive/{name}')] if offset < 2 else [], total=2)

        with patch.object(self.backend, 'post', side_effect=fake_post):
            code, report = self.run_steps([step], timeout_s=15)
        result = report['schritte'][0]
        self.assertEqual(code, 0, result.get('fehler'))
        values = result['messwerte']
        self.assertEqual(values['gesucht'], 'überweisung')
        self.assertEqual(values['sortieren'], ['datum', 'relevanz'])
        self.assertEqual(values['treffer'], 2)
        self.assertIn(1, offsets)
        self.assertEqual(set(values['haenger_nach_art']), {'gil', 'qt', 'python'})
        self.assertIn('gil_wait', values)

    def test_plan_rejects_mismatched_cases_and_non_boolean_parameters(self):
        gil, _, _, real = load_plan(PLAN)['schritte']
        for invalid in (dict(gil, art='qt'), dict(gil, dauer_ms=True), dict(real, alle_seiten=1),
                        dict(real, sortieren='datum'), dict(real, sortieren=['name'])):
            with self.subTest(step=invalid), self.assertRaises(ConfigurationError):
                validate_plan([invalid])


class QtDispatchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or TestlaufApplication([])

    def test_application_selects_native_notify_by_default(self):
        with patch.dict(os.environ, {'SDS_QT_EREIGNISSE': '0'}):
            self.assertIs(application_class(testlauf=False), MeasuredApplication)
            self.assertIs(application_class(testlauf=True), TestlaufApplication)
        with patch.dict(os.environ, {'SDS_QT_EREIGNISSE': '1'}):
            self.assertIs(application_class(testlauf=False), QtEventApplication)
            self.assertIs(application_class(testlauf=True), TestlaufApplication)
        self.assertNotIn('notify', MeasuredApplication.__dict__)

    def test_dispatch_times_user_events_once(self):
        # Runde A: Filter am Anwendungsobjekt; das Ereignis endet mit dem nächsten Ereignis oder ``aboutToBlock``.
        # Gemessen werden Zustellungen aus der Ereignisschleife (hier ``qWait``); ein direktes ``sendEvent`` aus
        # Python, nach dem Python weiterläuft, zählt als Python-Arbeit (``ui_stall`` der Art ``python``).
        events = []

        class Receiver(QWidget):
            def event(self, event):
                if event.type() == QEvent.Type.User:
                    events.append(event.type())
                    time.sleep(.06)
                    return False
                return super().event(event)

        widget = Receiver()
        widget.setObjectName('messobjekt')
        widget.setWindowTitle('Messfenster')
        with patch('document_search.ui.splitter_metrics.diagnostics.event') as record:
            QCoreApplication.postEvent(widget, QEvent(QEvent.Type.User))
            QTest.qWait(100)
        self.assertEqual(events, [QEvent.Type.User])
        calls = [call for call in record.call_args_list if call.args == ('qt_ui_event',)]
        self.assertEqual(len(calls), 1, record.call_args_list)
        values = calls[0].kwargs
        self.assertEqual({key: values[key] for key in ('widget', 'kind', 'object_name', 'window')},
                         dict(widget='Receiver', kind='User', object_name='messobjekt', window='Messfenster'))
        self.assertGreaterEqual(values['elapsed_ms'], 55)

    def test_python_work_outside_an_event_is_not_timed(self):
        # Runde A: Lücke zwischen zwei Ereignissen, in der der zustellende Rahmen weiterläuft, zählt nicht.
        QTest.qWait(10)
        with patch('document_search.ui.splitter_metrics.diagnostics.event') as record:
            QCoreApplication.sendEvent(QWidget(), QEvent(QEvent.Type.User))
            time.sleep(.06)
            QTest.qWait(10)
        self.assertEqual([call for call in record.call_args_list if call.args == ('qt_ui_event',)], [])

    def test_no_python_notify_override(self):
        # Runde A, Punkt 1: keine Python-Überschreibung von ``notify``.
        for cls in (MeasuredApplication, QtEventApplication, TestlaufApplication):
            self.assertNotIn('notify', cls.__dict__)

    def test_testlauf_tick_is_not_a_qt_event_but_nested_app_events_are(self):
        # Runde A, Punkt 2: ``Testlauf.tick`` (Schritt, Bericht) meldet die eigene Zustellung ab.
        app = QApplication.instance()

        class Slow(QWidget):
            def event(self, event):
                if event.type() == QEvent.Type.User:
                    time.sleep(.06)
                return super().event(event)

        slow = Slow()
        slow.setObjectName('app_ereignis')

        class Runner(QObject):
            def tick(self):
                app.event_timing.exclude_current()
                QCoreApplication.postEvent(slow, QEvent(QEvent.Type.User))
                QTest.qWait(80)
                time.sleep(.06)

        runner = Runner()
        with patch('document_search.ui.splitter_metrics.diagnostics.event') as record:
            QTimer.singleShot(0, runner.tick)
            QTest.qWait(300)
        names = [call.kwargs['object_name'] for call in record.call_args_list if call.args == ('qt_ui_event',)]
        self.assertEqual(names, ['app_ereignis'])

    def test_debug_filter_skips_widget_construction_events(self):
        timing = self.app.event_timing
        widget = QWidget()
        for kind in (QEvent.Type.ChildAdded, QEvent.Type.ChildPolished, QEvent.Type.Polish,
                     QEvent.Type.PolishRequest, QEvent.Type.Create):
            with self.subTest(kind=kind), patch('document_search.ui.splitter_metrics.event_identity') as identity:
                self.assertFalse(timing.eventFilter(widget, QEvent(kind)))
                identity.assert_not_called()

    def test_debug_filter_does_not_keep_receiver_or_frame(self):
        from weakref import ref

        class LocalValue:
            pass

        def deliver():
            widget = QWidget()
            local_value = LocalValue()
            QCoreApplication.sendEvent(widget, QEvent(QEvent.Type.User))
            return ref(widget), ref(local_value)

        receiver, frame_local = deliver()
        self.assertIsNone(receiver())
        self.assertIsNone(frame_local())


    def test_event_identity_uses_safe_title_for_file_named_windows(self):
        widget = QWidget()
        widget.setWindowTitle('Private Datei')
        widget.setProperty('diagnosticWindowTitle', 'Ordnerinhalt')
        widget.show()
        self.addCleanup(widget.close)
        self.assertEqual(event_identity(QWidget(widget))['window'], 'Ordnerinhalt')
        self.assertEqual(event_identity(widget.windowHandle())['window'], 'Ordnerinhalt')

    def test_forwarded_delivery_is_timed_once(self):
        class ForwardOnce(QObject):
            forwarding = False

            def eventFilter(self, receiver, event):
                if event.type() != QEvent.Type.User or self.forwarding:
                    return False
                self.forwarding = True
                try:
                    return QCoreApplication.sendEvent(receiver, event)
                finally:
                    self.forwarding = False

        class Slow(QWidget):
            def event(self, event):
                if event.type() == QEvent.Type.User:
                    time.sleep(.06)
                return super().event(event)

        widget = Slow()
        forwarder = ForwardOnce(widget)
        widget.installEventFilter(forwarder)
        with patch('document_search.ui.splitter_metrics.diagnostics.event') as record:
            QCoreApplication.postEvent(widget, QEvent(QEvent.Type.User))
            QTest.qWait(100)
        self.assertEqual(len([call for call in record.call_args_list if call.args == ('qt_ui_event',)]), 1)
