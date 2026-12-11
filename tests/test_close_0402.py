"""A real Qt subprocess must exit despite hung work and repeated close clicks."""
import json,os,subprocess,sys,tempfile,time,unittest
from pathlib import Path

SCRIPT=r'''
import sys,threading,time
from pathlib import Path
from PySide6.QtCore import QTimer,QRunnable
from PySide6.QtWidgets import QApplication
from document_search import diagnostics
from tests import test_ui
app=QApplication([]);test_ui.UiTests.app=app
fixture=test_ui.UiTests();fixture.setUp();window=fixture.window
from unittest.mock import patch
diagnostics.configure(Path(sys.argv[1]),enabled=True)
class Hang(QRunnable):
 def run(self):threading.Event().wait(60)
if sys.argv[2]=='pools':
 window.pool.start(Hang())
 import document_search.preview.office_service as office
 office.shutdown=lambda:threading.Event().wait(60)
else:
 window.save_close_settings=lambda:threading.Event().wait(60)
def close():
 Path(sys.argv[1],'close_started.txt').write_text(str(time.monotonic()))
 window.close()
QTimer.singleShot(0,close);QTimer.singleShot(10,window.close)
app.exec()
'''
class Close0402(unittest.TestCase):
    def test_windows_timer_registers_the_native_address_and_waits_for_deletion(self):
        import ctypes
        from ctypes import wintypes
        from unittest.mock import Mock, patch
        from document_search.ui.windows_shutdown_timer import WindowsExitTimer

        # A real native address, registered with the fake Win32 API and never called.
        symbol = ctypes.pythonapi.Py_IsInitialized
        kernel = Mock(TerminateProcess=symbol)
        pseudo_handle = wintypes.HANDLE(-1).value
        kernel.GetCurrentProcess.return_value = pseudo_handle

        def create(handle, queue, callback, context, due, period, flags):
            ctypes.cast(handle, ctypes.POINTER(wintypes.HANDLE))[0] = 123
            self.assertIsNone(queue)
            self.assertEqual(callback.value, ctypes.cast(symbol, ctypes.c_void_p).value)
            self.assertEqual(context, pseudo_handle)
            self.assertEqual((due, period, flags), (14_000, 0, 0x8))
            return True

        kernel.CreateTimerQueueTimer.side_effect = create
        with patch('document_search.ui.windows_shutdown_timer.process_api', return_value=kernel):
            timer = WindowsExitTimer()
            timer.cancel()
            timer.cancel()
        kernel.CreateTimerQueueTimer.assert_called_once()
        kernel.DeleteTimerQueueTimer.assert_called_once()
        queue, handle, completion = kernel.DeleteTimerQueueTimer.call_args.args
        self.assertIsNone(queue)
        self.assertEqual((handle.value, completion.value), (123, pseudo_handle))

    def test_windows_dumps_without_exit_and_cancels_the_separate_timer(self):
        from types import SimpleNamespace
        from unittest.mock import Mock, patch
        from PySide6.QtWidgets import QApplication, QWidget
        from document_search.ui import close_coordinator

        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as folder, \
                patch.object(close_coordinator, 'os', SimpleNamespace(name='nt')), \
                patch.object(close_coordinator, 'WindowsExitTimer') as arm, \
                patch.object(close_coordinator.threading, 'Timer'), \
                patch.object(close_coordinator.faulthandler, 'dump_traceback_later') as dump, \
                patch.object(close_coordinator.faulthandler, 'cancel_dump_traceback_later') as cancel:
            window = QWidget()
            coordinator = close_coordinator.CloseCoordinator(window, (), log_directory=Path(folder), exit_process=Mock())
            dump.assert_called_once_with(12, exit=False, file=coordinator.trace_file)
            arm.assert_called_once_with()
            coordinator.completed()
            arm.return_value.cancel.assert_called_once_with()
            cancel.assert_called_once_with()
            self.assertFalse(Path(folder, 'close-haenger.txt').exists())

    def test_expected_exit_code_uses_the_defined_byte_of_the_windows_callback(self):
        from document_search.testlauf_schliessen import expected_close_code

        self.assertTrue(expected_close_code(0x12345601, map_case=False, platform='win32'))
        self.assertFalse(expected_close_code(0x12345600, map_case=False, platform='win32'))
        self.assertFalse(expected_close_code(0x12345601, map_case=False, platform='linux'))
        self.assertTrue(expected_close_code(1, map_case=False, platform='linux'))
        self.assertTrue(expected_close_code(0, map_case=True, platform='win32'))

    def test_hung_office_and_pool_and_total_guard(self):
        # Abnahme L, Punkt 8a: ein hängender Lesezugriff führt nicht mehr zum harten Beenden ('pools');
        # die hängende Office-Abmeldung (schreibend) und der Gesamtwächter bleiben.
        for mode,expected in (('pools',{'office_service'}),('total',{'total'})):
            with self.subTest(mode=mode),tempfile.TemporaryDirectory() as folder:
                started=time.monotonic()
                result=subprocess.run([sys.executable,'-X','faulthandler','-c',SCRIPT,folder,mode],env={**os.environ,'QT_QPA_PLATFORM':'offscreen','QT_STYLE_OVERRIDE':'Fusion'},capture_output=True,text=True,encoding='utf-8',timeout=16)
                self.assertEqual(result.returncode,0,result.stderr)
                self.assertLess(time.monotonic()-float(Path(folder,'close_started.txt').read_text(encoding='utf-8')),8.7)
                records=[]
                for path in Path(folder).rglob('diagnostics.log'):
                    for line in path.read_text(encoding='utf-8').splitlines():
                        if '{' in line:records.append(json.loads(line[line.index('{'):]))
                self.assertEqual(sum(r['event']=='app_close' for r in records),1,records)
                self.assertTrue(expected<={r.get('step') for r in records if r['event']=='close_timeout'},records)
                self.assertTrue(any(r['event']=='close_step' for r in records) or mode=='total')
                if mode=='pools':
                    self.assertNotIn('pools',{r.get('step') for r in records if r['event']=='close_timeout'})
                    self.assertTrue(any(r['event']=='close_step' and r.get('step')=='reads' and r.get('open_reads')
                                        for r in records),records)

    def test_large_testlauf_report_is_written_only_when_close_ends(self):
        from collections import Counter
        from types import SimpleNamespace
        from unittest.mock import patch
        from document_search.testlauf_report import RunReport
        from document_search.testlauf_steps import ExtendedSteps

        for terminal in ('destroy_window', 'close_timeout'):
            with self.subTest(terminal=terminal), tempfile.TemporaryDirectory() as directory:
                report = RunReport()
                report.data['payload'] = 'synthetic ' * 430_000
                runner = SimpleNamespace(report=report, directory=directory, active={'aktion': 'beenden'},
                                         pending_failure=False, extra={}, diagnostic_counts=Counter(),
                                         diagnostic_durations={}, diagnostic_events=[])
                started = time.monotonic()
                with patch.object(report, 'write', wraps=report.write) as write:
                    for index in range(12):
                        ExtendedSteps.record_diagnostic(runner, {'event': 'close_step', 'step': str(index)})
                    write.assert_not_called()
                    record = {'event': 'close_step', 'step': terminal} if terminal == 'destroy_window' else {
                        'event': 'close_timeout', 'step': 'total'}
                    ExtendedSteps.record_diagnostic(runner, record)
                    ExtendedSteps.record_diagnostic(runner, record)
                    write.assert_called_once_with(directory)
                self.assertLess(time.monotonic() - started, 8)
                encoded = Path(directory, 'bericht.json').read_bytes()
                self.assertGreater(len(encoded), 4_000_000)
                self.assertEqual(json.loads(encoded)['bestanden'], terminal == 'destroy_window')
                # Runde nach 0461b (8): ok steht vor dem Kopieren fest, wahr ohne close_timeout.
                self.assertIs(json.loads(encoded)['schliessen']['ok'], terminal == 'destroy_window')

    def test_office_shutdown_kills_an_unresponsive_owned_process_on_posix(self):
        from unittest.mock import Mock,patch
        from document_search.preview.office_service import OfficeService
        service=OfficeService();process=Mock();service.process=process
        process.wait.side_effect=subprocess.TimeoutExpired('synthetic',.01)
        from types import SimpleNamespace
        kill_group = Mock(side_effect=OSError('synthetic'))
        with (patch('document_search.preview.office_service.os', SimpleNamespace(name='posix', killpg=kill_group)),
              patch('signal.SIGKILL', 9, create=True)):
            service.shutdown(.05)
        kill_group.assert_called_once_with(process.pid, 9)
        process.kill.assert_called_once();self.assertIsNone(service.process)

    def test_office_shutdown_uses_taskkill_for_the_owned_windows_process_tree(self):
        from types import SimpleNamespace
        from unittest.mock import Mock, patch
        from document_search.preview.office_service import OfficeService

        service = OfficeService()
        service.process = process = Mock(pid=101)
        process.wait.side_effect = subprocess.TimeoutExpired('synthetic', .01)
        with (patch('document_search.preview.office_service.os', SimpleNamespace(name='nt')),
              patch('document_search.preview.office_service.console_process.run') as run):
            service.shutdown(.05)
        run.assert_called_once()
        self.assertEqual(run.call_args.args[0], ['taskkill', '/PID', '101', '/T', '/F'])
        process.kill.assert_not_called()
        self.assertIsNone(service.process)

    def test_destroyed_parent_cancels_the_detached_watchdog(self):
        from unittest.mock import Mock,patch
        from PySide6.QtWidgets import QApplication,QWidget
        from shiboken6 import delete
        from document_search.ui.close_coordinator import CloseCoordinator
        app=QApplication.instance() or QApplication([])
        window=QWidget()
        with patch('document_search.ui.close_coordinator.threading.Timer') as timer:
            coordinator=CloseCoordinator(window,(),exit_process=Mock())
            timer.return_value.start.assert_called_once()
            delete(window)
            timer.return_value.cancel.assert_called_once()
