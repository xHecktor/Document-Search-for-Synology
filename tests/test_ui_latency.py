"""Synthetic latency checks; no NAS, external programs or screenshots."""
import json
import threading
import time
import unittest
from functools import partial
from types import SimpleNamespace
from unittest.mock import Mock, patch
from PySide6.QtCore import QThread, QTimer
from PySide6.QtWidgets import QApplication, QDialog
from document_search import diagnostics
from document_search.ui.latency import StallWatchdog, measured_open, opening_values, run_event_loop
from document_search.ui.dialogs import SettingsDialog
from document_search.config.settings import Config
from tests.waiting import wait_for


class LatencyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])

    def wait_for(self, predicate):
        wait_for(predicate)

    def test_watchdog_records_one_private_stack_per_recovered_stall(self):
        watch=StallWatchdog(self.app);self.addCleanup(watch.stop)
        records=[];diagnostics.add_listener(records.append);self.addCleanup(diagnostics.remove_listener,records.append)
        watch.beat();secret='must-never-be-recorded'
        threading.Event().wait(.45);watch.beat();watch.beat()
        stalls=[record for record in records if record['event']=='ui_stall']
        self.assertEqual(len(stalls),1);self.assertGreater(stalls[0]['elapsed_ms'],250)
        self.assertEqual(stalls[0]['art'], 'python')
        self.assertNotIn(secret,json.dumps(stalls))
        for key in ('frames','end_frames'):
            self.assertLessEqual(len(stalls[0][key].split(';')),12)
            self.assertTrue(all(len(frame.split(':'))==3 and '/' not in frame and '\\' not in frame for frame in stalls[0][key].split(';')))

    def test_watchdog_recognizes_native_qt_without_a_python_handler(self):
        watch = StallWatchdog(self.app)
        self.addCleanup(watch.stop)
        records = []
        diagnostics.add_listener(records.append)
        self.addCleanup(diagnostics.remove_listener, records.append)
        watch.beat()
        run_event_loop(SimpleNamespace(exec=partial(QThread.msleep, 450)))
        watch.beat()
        record = next(record for record in records if record['event'] == 'ui_stall')
        self.assertEqual(record['art'], 'qt')
        self.assertTrue(record['frames'].startswith('latency.py:run_event_loop:'))

    def test_watchdog_reports_while_gui_is_still_blocked(self):
        watch = StallWatchdog(self.app)
        self.addCleanup(watch.stop)
        recorded = threading.Event()
        records = []

        def listener(record):
            if record['event'] == 'ui_stall_ongoing':
                records.append(record)
                recorded.set()

        diagnostics.add_listener(listener)
        self.addCleanup(diagnostics.remove_listener, listener)
        with watch.lock:
            watch.last = time.monotonic() - 5
        self.assertTrue(recorded.wait(1))
        self.assertGreaterEqual(records[0]['elapsed_ms'], 5000)
        self.assertIn('test_ui_latency.py', records[0]['frames'])

    def test_startup_stall_captures_three_frames_per_other_thread(self):
        watch = StallWatchdog(self.app)
        self.addCleanup(watch.stop)
        release = threading.Event()
        worker = threading.Thread(target=release.wait, name='synthetic-background')
        worker.start()
        records = []
        diagnostics.add_listener(records.append)
        try:
            watch.observe_startup()
            with watch.lock:
                watch.last -= .15
            # Runde A (7a): ``gil`` nur, wenn der Wächter in der Zeit selbst zu spät kam.
            watch.watch_late_at = time.monotonic()
            watch.beat()
        finally:
            diagnostics.remove_listener(records.append)
            release.set()
            worker.join()
        record = next(record for record in records if record['event'] == 'ui_startup_stall')
        self.assertEqual(record['art'], 'gil')
        stacks = dict(line.split(': ', 1) for line in record['thread_frames'].splitlines())
        self.assertIn(f'{worker.ident:x}', stacks)
        self.assertTrue(all(len(stack.split(';')) <= 3 for stack in stacks.values()))

    def test_watchdog_limits_late_wake_reports_to_once_per_second(self):
        watch = StallWatchdog(self.app)
        watch.stop()
        self.addCleanup(watch.deleteLater)
        other = Mock()
        other.f_code.co_filename = '/private/path/worker.py'
        other.f_code.co_name = 'worker_function'
        other.f_lineno = 42
        other.f_back = None
        with patch.object(watch.stopped, 'wait', side_effect=(False, False, False, False, True)), \
                patch('document_search.ui.latency.time.monotonic',
                      side_effect=(0, .18, .2, .5, .6, .9, 1.4, 1.7, 1.8)), \
                patch('document_search.ui.latency.sys._current_frames',
                      return_value={watch.thread_id: None, -1: other}) as frames, \
                patch('document_search.ui.latency.diagnostics.event') as event:
            watch.watch()
        self.assertEqual(frames.call_count, 2)
        self.assertEqual(event.call_count, 2)
        for call in event.call_args_list:
            self.assertEqual(call.args, ('gil_wait',))
            self.assertEqual(call.kwargs, dict(elapsed_ms=200., thread_frames='-1: worker.py:worker_function:42'))

    def test_no_native_stack_dump_is_armed(self):
        """Runde nach 0461 (c): faulthandler las fremde Stapel ohne Sperre und beendete das Programm."""
        watch = StallWatchdog(self.app)
        self.addCleanup(watch.stop)
        self.assertFalse(hasattr(watch, 'enable_native_stacks'))
        import document_search.ui.latency as latency
        self.assertFalse(hasattr(latency, 'faulthandler'))

    def test_startup_heartbeat_excludes_wait_for_first_input(self):
        from PySide6.QtWidgets import QLineEdit
        from document_search.testlauf_startup import StartupTyping

        window = QDialog()
        self.addCleanup(window.close)
        window.search_input = QLineEdit(window)
        window.first_paint_at = 10.0
        window.closing = False
        with patch('document_search.testlauf_startup.QTimer.singleShot'):
            measure = StartupTyping(window)
        with patch('document_search.testlauf_startup.perf_counter',
                   side_effect=(10.2, 10.2, 10.201, 10.21)):
            measure.start_at_first_paint()
            measure.beat()
        self.assertEqual(measure.gaps, [10.0])
        self.assertEqual(measure.late_intervals, [])
        self.assertAlmostEqual(measure.input_ready - measure.started, .2)
        measure.heartbeat.stop()
        measure.keyboard.stop()

    def test_opening_separates_first_paint_from_pending_work(self):
        class Window(QDialog):
            @measured_open('synthetic')
            def __init__(self):super().__init__();self.resize(300,220)
        dialog=Window();self.addCleanup(dialog.close)
        meter=dialog._open_measurement;meter.pending.add('synthetic-check')
        dialog.show();self.wait_for(lambda:'erstes_bild_ms' in opening_values(dialog))
        self.assertIn('erstes_bild_ms',opening_values(dialog));self.assertFalse(meter.reported)
        meter.done('synthetic-check');self.assertTrue(meter.reported)
        self.assertGreaterEqual(meter.values['nachladen_ms'],meter.values['erstes_bild_ms'])

    def test_checks_started_after_construction_delay_only_loading_completion(self):
        from PySide6.QtWidgets import QWidget
        from document_search.ui.deferred import submit
        class Window(QDialog):
            @measured_open('synthetic-late-check')
            def __init__(self):super().__init__();self.resize(300,220)
        dialog=Window();self.addCleanup(dialog.close);child=QWidget(dialog)
        gate=threading.Event();self.addCleanup(gate.set)
        submit(child,'synthetic-late-check',lambda cancelled:gate.wait(2),lambda result:None)
        dialog.show();self.wait_for(lambda:'erstes_bild_ms' in opening_values(dialog))
        self.assertTrue(dialog._open_measurement.pending)
        self.assertFalse(dialog._open_measurement.reported)
        gate.set();self.wait_for(lambda:dialog._open_measurement.reported)

    def test_worker_finished_before_constructor_returns_is_not_left_pending(self):
        from document_search.ui.workers import Task
        class Window(QDialog):
            @measured_open('synthetic-fast-check')
            def __init__(self):
                super().__init__();self.resize(300,220)
                task=Task(123456,'synthetic-fast-check',lambda cancelled:None)
                task.run()
        dialog=Window();self.addCleanup(dialog.close)
        dialog.show();self.wait_for(lambda:dialog._open_measurement.reported)
        self.assertFalse(dialog._open_measurement.pending)
        self.assertTrue(dialog._open_measurement.reported)

    def test_storage_scope_check_does_not_build_the_connection_page(self):
        from PySide6.QtWidgets import QWidget
        from document_search.ui.storage_controller import StorageController
        owner=QWidget();self.addCleanup(owner.close);owner.config=Config(dsm_url='https://nas.invalid',username='synthetic')
        dialog=SettingsDialog(owner.config,owner,defer_build=True);self.addCleanup(dialog.close)
        controller=StorageController(owner,dialog=dialog)
        self.assertTrue(controller.matches_dialog());self.assertFalse(dialog._built_pages)
        dialog.url.setText('https://other.invalid')
        self.assertFalse(controller.matches_dialog())

    def test_failed_page_is_reported_and_never_marked_ready(self):
        dialog=SettingsDialog(Config());self.addCleanup(dialog.close)
        from document_search.ui.settings_pages import ensure_page
        with patch('document_search.ui.settings_pages.build_processing',side_effect=RuntimeError('synthetic builder failure')):
            with self.assertRaisesRegex(RuntimeError,'synthetic builder failure'):ensure_page(dialog,'processing')
        self.assertNotIn('processing',dialog._built_pages)
        with self.assertRaisesRegex(RuntimeError,'synthetic builder failure'):ensure_page(dialog,'processing')

    def test_idle_processing_build_yields_and_early_click_resumes_once(self):
        dialog=SettingsDialog(Config(),defer_build=True);self.addCleanup(dialog.close)
        self.assertFalse(dialog._built_pages)
        dialog.show();self.wait_for(lambda:'erstes_bild_ms' in opening_values(dialog))
        self.assertIn('erstes_bild_ms',opening_values(dialog))
        from document_search.ui.settings_pages import ensure_page,advance_page
        ensure_page(dialog,'connection')
        advance_page(dialog,'processing')
        self.assertNotIn('processing',dialog._built_pages)
        dialog.tabs.set_page('processing')
        # The click shows the frame at once; the contents follow in steps (task 50).
        self.assertNotIn('processing',dialog._built_pages)
        self.wait_for(lambda:'processing' in dialog._built_pages)
        picker=dialog.ocr_engine
        dialog.tabs.set_page('connection');dialog.tabs.set_page('processing')
        self.assertIs(picker,dialog.ocr_engine);self.assertEqual(Config.from_settings(dialog.collect_values()),Config())


if __name__=='__main__':unittest.main()
