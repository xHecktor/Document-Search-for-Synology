"""Synthetic steps from the shipped test plan 0500b."""
import json
from pathlib import Path
import threading
import unittest
from unittest.mock import Mock, patch

from document_search.testlauf import validate_plan
from tests import test_kit_testlauf as setup

PLAN = Path(__file__).resolve().parents[1] / 'tests/fixtures/pruefplaene/0500b-haenger-beheben.json'


def plan_steps(*actions):
    steps = json.loads(PLAN.read_text(encoding='utf-8'))['schritte']
    return validate_plan([step for step in steps if step['aktion'] in actions])['schritte']


class AcceptanceTests(unittest.TestCase):
    setUpClass = classmethod(setup.InspectionTests.setUpClass.__func__)
    setUp = setup.InspectionTests.setUp
    _fixture_teardown = setup.InspectionTests._fixture_teardown
    tearDown = setup.InspectionTests.tearDown
    run_steps = setup.InspectionTests.run_steps

    def test_paged_results_update_facets_after_the_last_page(self):
        step, = plan_steps('treffer_nachladen_3000')
        step = validate_plan([dict(step, kein_haenger_qt_ueber_ms=200)])['schritte'][0]
        code, report = self.run_steps([step], timeout_s=35)
        step = report['schritte'][0]
        values = step['messwerte']
        self.assertEqual(code, 0, (step.get('fehler', {}).get('meldung'), values.get('python_haenger')))
        self.assertLessEqual(values['suchleiste_neu_gemessen'], 3)
        self.assertGreaterEqual(values['trefferfilter_neu_aufgebaut'], 2)
        self.assertLessEqual(values['trefferfilter_neu_aufgebaut'], 8)
        self.assertEqual(values['trefferfilter_pdf'], 3000)
        self.assertIn('qt_haenger', values)
        self.assertEqual(values['qt_anteile']['modell_einfuegen']['aufrufe'], 30)
        for part in ('zeichnen', 'ansicht_layout', 'facetten', 'abschnitte'):
            self.assertGreater(values['qt_anteile'][part]['aufrufe'], 0, part)
            self.assertGreater(values['qt_anteile'][part]['max_ms'], 0, part)

    def test_qt_limit_reports_and_fails_a_qt_stall(self):
        from document_search import diagnostics
        from document_search.ui.results_model import ResultsProxy

        original = ResultsProxy.set_sections

        def sections(proxy, *args, **kwargs):
            diagnostics.event('ui_stall', kind='qt', elapsed_ms=201)
            return original(proxy, *args, **kwargs)

        with patch.object(ResultsProxy, 'set_sections', sections):
            code, report = self.run_steps(
                [dict(aktion='treffer_nachladen_3000', kein_haenger_qt_ueber_ms=200)], timeout_s=35)
        step = report['schritte'][0]
        self.assertEqual(code, 1)
        self.assertIn('Qt stall above 200 ms', step['fehler']['meldung'])
        self.assertIn(201, [stall['elapsed_ms'] for stall in step['messwerte']['qt_haenger']])

    def test_qt_limit_requires_a_positive_integer(self):
        from document_search.errors import ConfigurationError

        for value in (0, -1, True, 2.5):
            with self.subTest(value=value), self.assertRaises(ConfigurationError):
                validate_plan([dict(aktion='treffer_nachladen_3000', kein_haenger_qt_ueber_ms=value)])

    def test_sorting_on_every_requested_column(self):
        code, report = self.run_steps(plan_steps('sortieren_last'), timeout_s=25)
        step = report['schritte'][0]
        self.assertEqual(code, 0, (step.get('fehler', {}).get('meldung'), step['messwerte'].get('sortierdauer_ms')))
        self.assertEqual(set(step['messwerte']['sortierdauer_ms']), {'datum', 'name', 'groesse', 'relevanz'})

    def test_https_requests_share_one_tls_context(self):
        code, report = self.run_steps(plan_steps('tls_kontext'))
        step = report['schritte'][0]
        self.assertEqual(code, 0, step.get('fehler', {}).get('meldung'))
        self.assertEqual(step['messwerte']['anfragen'], 20)
        self.assertEqual(step['messwerte']['tls_kontexte'], 1)

    def test_network_location_uses_minimum_and_checks_interfaces_in_worker(self):
        code, report = self.run_steps(plan_steps('netzlage'), timeout_s=25)
        steps = report['schritte']
        self.assertEqual(code, 0, [step.get('fehler', {}).get('meldung') for step in steps])
        load, quiet, confirmation, interfaces = [step['messwerte'] for step in steps]
        self.assertEqual((load['netzlage'], load['latenz_ms']), ('heimnetz', 6))
        self.assertEqual((quiet['netzlage'], quiet['latenz_ms']), ('extern', 31))
        self.assertEqual((confirmation['netzlage'], confirmation['latenz_ms']), ('heimnetz', 6))
        for result, latencies in ((load, [31, 31, 6]), (quiet, [31, 31]), (confirmation, [31, 6])):
            readings = result['messungen']
            self.assertEqual([row['latenz_ms'] for row in readings], latencies)
            self.assertEqual([row['aufbauten'] for row in readings], [5] * len(latencies))
            self.assertEqual([row['netzlage'] for row in readings[:-1]], ['heimnetz'] * (len(latencies) - 1))
            self.assertEqual([row['wiederholung_ms'] for row in readings], [5000] * (len(latencies) - 1) + [None])
        self.assertTrue(interfaces['aenderung_erkannt'])
        self.assertTrue(interfaces['im_arbeiter'])

    def test_teardown_keeps_saved_map_without_activating_it(self):
        window = self.window
        window.set_result_view('map')
        with patch.object(window.tiles.photo_map, 'start', wraps=window.tiles.photo_map.start) as start:
            code, report = self.run_steps(plan_steps('tls_kontext'))
        self.assertEqual(code, 0, report['schritte'][0].get('fehler'))
        self.assertEqual(report['ausgangszustand']['ansicht'], 'map')
        self.assertEqual(window.layout_settings.value('result_view'), 'map')
        self.assertEqual(window.tiles.mode, 'compact')
        start.assert_not_called()

    def test_close_plan_runs_in_a_child_and_verifies_the_native_trace(self):
        import sys

        code, report = self.run_steps(plan_steps('schliessen_unterprozess'), timeout_s=55)
        steps = report['schritte']
        self.assertEqual(code, 0, [(step.get('fehler'), step['messwerte']) for step in steps])
        map_result, blocked = (step['messwerte'] for step in steps)
        if sys.platform != 'win32' or self.app.platformName() == 'offscreen':
            self.assertIn('uebersprungen', map_result)
        else:
            self.assertTrue(map_result['karte_laedt'])
            self.assertLessEqual(map_result['prozess_ende_ms'], 3000)
            self.assertFalse(map_result['close_haenger_datei'])
        self.assertTrue(blocked['close_haenger_datei'])
        self.assertTrue(blocked['stapel_enthaelt_funktion'])
        self.assertLessEqual(blocked['prozess_ende_ms'], 15000)
        self.assertTrue(self.window.isVisible())
        self.assertFalse(self.window.closing)
        paths = blocked['unterprozess_protokolle']
        self.assertEqual({Path(path).name for path in paths}, {'close-hang.txt', 'diagnostics.log', 'stderr.txt'})
        self.assertTrue(all((self.runner.directory / path).is_file() for path in paths))

    def test_cancelling_the_close_probe_reaps_the_child(self):
        from PySide6.QtCore import QTimer

        def wait_for_cancel(_):
            QTimer.singleShot(0, self.runner.cancel)
            return False

        probe = Mock(startup_limit=20, close_limit=15)
        probe.child.pid = 42
        probe.finished.side_effect = wait_for_cancel
        _, blocked = plan_steps('schliessen_unterprozess')
        with patch('document_search.testlauf_schliessen.CloseProbe', return_value=probe):
            code, report = self.run_steps([blocked])
        self.assertEqual(code, 1)
        self.assertTrue(report['abgebrochen'])
        self.assertEqual(len(report['schritte']), 1)
        probe.close.assert_called_once()

    def test_child_startup_failure_archives_error_output(self):
        import sys

        from document_search import console_process
        from document_search.testlauf import Testlauf

        launch = console_process.popen

        def exit_before_close(command, **kwargs):
            code = ("from document_search.testlauf_schliessen import join_close_job; join_close_job(); "
                    "import sys; sys.stderr.write('Synthetischer Startfehler'); sys.exit(2)")
            return launch([sys.executable, '-c', code], **kwargs)

        def fail_recovery(runner, failed_action):
            raise OSError('synthetic cleanup error')

        _, blocked = plan_steps('schliessen_unterprozess')
        with patch('document_search.console_process.popen', side_effect=exit_before_close), \
                patch.object(Testlauf, 'recover_failed_step', new=fail_recovery):
            code, report = self.run_steps([blocked, dict(aktion='fenster')], policy='weiter')
        self.assertEqual(code, 1)
        self.assertTrue(report['beendet'])
        step, following = report['schritte']
        self.assertIn('exit code 2', step['fehler']['meldung'])
        self.assertEqual(step['folgefehler'][0]['typ'], 'OSError')
        self.assertTrue(following['ok'])
        paths = step['messwerte']['unterprozess_protokolle']
        self.assertEqual(paths, ['schliessen_haupt_thread_blockiert/stderr.txt'])
        self.assertEqual((self.runner.directory / paths[0]).read_bytes(), b'Synthetischer Startfehler')

    def test_failed_probe_ends_the_process_tree_and_completes_the_report(self):
        import errno
        import os
        import shutil
        import sys
        from contextlib import nullcontext

        from document_search import console_process
        from document_search.testlauf_schliessen import CloseProbe

        worker = r'''
import os
from pathlib import Path
import sys, time

root = Path(sys.argv[1])
if os.name == 'nt':
    import ctypes
    from ctypes import wintypes

    create_file = ctypes.WinDLL('kernel32', use_last_error=True).CreateFileW
    create_file.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                            wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE)
    create_file.restype = wintypes.HANDLE
    locked = create_file(str(root / 'locked.dat'), 0x80000000, 0, None, 3, 0x80, None)
    if locked == wintypes.HANDLE(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
else:
    import fcntl
    locked = (root / 'locked.dat').open('rb')
    fcntl.flock(locked, fcntl.LOCK_EX)
(root / 'holding').touch()
time.sleep(60)
'''
        probe_code = r'''
import json, subprocess, sys
from pathlib import Path
from time import monotonic, sleep
from document_search.testlauf_schliessen import join_close_job

join_close_job()
root = Path(sys.argv[1])
(root / 'locked.dat').touch()
worker = subprocess.Popen([sys.executable, '-c', sys.argv[2], str(root)],
                          creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
while not (root / 'holding').exists() and worker.poll() is None:
    sleep(.01)
if worker.poll() is not None:
    sys.exit(3)
pending = root / 'closing.tmp'
pending.write_text(json.dumps({'zeit': monotonic()}), encoding='utf-8')
pending.replace(root / 'closing.json')
worker.wait()
'''
        original_launch = console_process.popen
        original_stop = CloseProbe.stop_process_tree
        unlink = os.unlink
        stopped = []

        def launch(command, **options):
            return original_launch([sys.executable, '-c', probe_code, command[-2], worker], **options)

        def stop(probe):
            locked = probe.root / 'locked.dat'
            self.addCleanup(shutil.rmtree, probe.root, ignore_errors=True)
            if os.name == 'nt':
                with self.assertRaises(PermissionError):
                    locked.unlink()
                original_stop(probe)
                # With the handle released this works before directory cleanup.
                locked.unlink()
            else:
                import fcntl

                with locked.open('rb') as handle:
                    with self.assertRaises(BlockingIOError):
                        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    original_stop(probe)
                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            stopped.append(True)
            # Also exercise a secondary error in the original failing step.
            raise PermissionError('Synthetischer Fehler nach dem Beenden des Prozessbaums')

        def simulate_windows_sharing_violation(path, *args, **kwargs):
            if Path(path).name == 'locked.dat':
                raise PermissionError(errno.EACCES, 'Synthetisch gesperrt', path)
            return unlink(path, *args, **kwargs)

        _, blocked = plan_steps('schliessen_unterprozess')
        blocked = dict(blocked, prozess_endet_hoechstens_s=1)
        sharing = (patch('os.unlink', side_effect=simulate_windows_sharing_violation)
                   if os.name != 'nt' else nullcontext())
        with patch.object(console_process, 'popen', side_effect=launch), \
                patch.object(CloseProbe, 'stop_process_tree', stop), sharing:
            code, report = self.run_steps([blocked, dict(aktion='fenster')], policy='weiter', timeout_s=30)
        self.assertEqual(stopped, [True])
        self.assertEqual(code, 1)
        self.assertTrue(report['beendet'])
        self.assertNotIn('fehler', report)
        failed, following = report['schritte']
        self.assertFalse(failed['ok'])
        self.assertIn('longer than 1 s', failed['fehler']['meldung'])
        self.assertEqual(failed['folgefehler'][0]['typ'], 'PermissionError')
        self.assertTrue(following['ok'])
        measurements = failed['messwerte']
        self.assertIn('schliessen_haupt_thread_blockiert/stderr.txt', measurements['unterprozess_protokolle'])
        if os.name != 'nt':
            self.assertEqual(measurements['unterprozess_aufraeumreste'], ['locked.dat'])
        else:
            self.assertNotIn('unterprozess_aufraeumreste', measurements)

    def test_close_cancels_the_queued_dictionary_start(self):
        related = self.window.search_flow_part.related
        previous = getattr(related, '_source_start_timer', None)
        if previous is not None:
            previous.stop()
        related._sources_scheduled = False
        related.schedule_sources()
        self.assertTrue(related._source_start_timer.isActive())
        related.warm_timer.start()

        with patch('document_search.ui.deferred.submit') as submit, \
                patch.object(related, 'wordlist_jobs') as wordlist_jobs:
            self.window.close()
            self.app.processEvents()
            self.assertTrue(self.window.closing)
            related.load_sources(include_open=False)
            related.start_wordlists()
            related.reset_warm_up()
            related.start_warm_up()
        self.assertFalse(related._source_start_timer.isActive())
        self.assertFalse(related.warm_timer.isActive())
        submit.assert_not_called()
        wordlist_jobs.assert_not_called()

    def test_unexpected_main_window_close_archives_the_running_child(self):
        from PySide6.QtCore import QTimer

        from document_search.testlauf_schliessen import CloseProbe

        def finish_or_close(probe, measurements):
            if (probe.root / 'closing.json').is_file() and (probe.root / 'logs/diagnostics.log').is_file():
                QTimer.singleShot(0, self.window.close)
                return False
            return original(probe, measurements)

        original = CloseProbe.finished
        _, blocked = plan_steps('schliessen_unterprozess')
        with patch.object(CloseProbe, 'finished', finish_or_close):
            code, report = self.run_steps([blocked], timeout_s=25)
        self.assertEqual(code, 1)
        self.assertTrue(report['abgebrochen'])
        self.assertTrue(report['beendet'])
        origin = report['unerwartetes_schliessen']
        self.assertEqual(origin['ereignis'], 'Close')
        self.assertFalse(origin['spontan'])
        self.assertIn('window_close_requested', origin['hauptthread_stapel'])
        self.assertEqual(origin['schritt'], dict(nummer=1, aktion='schliessen_unterprozess'))
        paths = report['schritte'][0]['messwerte']['unterprozess_protokolle']
        self.assertIn('schliessen_haupt_thread_blockiert/diagnostics.log', paths)
        self.assertIn('schliessen_haupt_thread_blockiert/stderr.txt', paths)
        self.assertTrue(all((self.runner.directory / path).is_file() for path in paths))


class CloseWindowsJobTests(unittest.TestCase):
    def test_windows_job_waits_until_its_last_worker_exits(self):
        import ctypes

        from document_search.testlauf_schliessen import CloseProbe, STOP_TIMEOUT
        from document_search.windows_job import Accounting, Extended, WindowsJob

        api = Mock()
        api.CreateJobObjectW.return_value = 10
        api.OpenJobObjectW.return_value = 11
        api.GetCurrentProcess.return_value = 12

        def verify_limits(handle, kind, value, size):
            limits = ctypes.cast(value, ctypes.POINTER(Extended)).contents
            self.assertEqual(limits.BasicLimitInformation.LimitFlags, 0x2000)
            return True

        active = iter((1, 0))

        def query(handle, kind, value, size, returned):
            ctypes.cast(value, ctypes.POINTER(Accounting)).contents.ActiveProcesses = next(active)
            return True

        api.SetInformationJobObject.side_effect = verify_limits
        api.QueryInformationJobObject.side_effect = query
        probe = object.__new__(CloseProbe)
        probe.child = Mock()
        with patch('document_search.windows_job.kernel', return_value=api):
            probe.job = WindowsJob.create('Local\\SyntheticCloseJob', kill_on_close=True)
            WindowsJob.join_current_process('Local\\SyntheticCloseJob')
            probe.stop_process_tree()
        api.AssignProcessToJobObject.assert_called_once_with(11, 12)
        api.TerminateJobObject.assert_called_once_with(10, 1)
        self.assertEqual(api.QueryInformationJobObject.call_count, 2)
        self.assertEqual([call.args for call in api.CloseHandle.call_args_list], [(11,), (10,)])
        probe.child.wait.assert_called_once_with(timeout=STOP_TIMEOUT)


class FirstSearchTests(unittest.TestCase):
    def test_caption_changes_keep_the_search_button_width(self):
        from PySide6.QtWidgets import QApplication

        from document_search.config.settings import Config
        from document_search.ui.search_bar import SearchBar

        app = QApplication.instance() or QApplication([])
        bar = SearchBar(Config(), window_width=1000)
        self.addCleanup(bar.close)
        bar.setFixedSize(1000, 100)
        bar.show()
        app.processEvents()
        bar.sync_control_sizes(force=True)
        width = bar.search_button.width()
        with patch('document_search.ui.theme.matching_control_sizes') as measure:
            for searching, caption in ((True, 'Cancel'), (False, 'Search')) * 3:
                bar.set_searching(searching)
                bar.sync_control_sizes()
                app.processEvents()
                self.assertEqual(bar.search_button.text(), caption)
                self.assertEqual(bar.search_button.width(), width)
        measure.assert_not_called()

    def test_imports_start_in_a_worker_after_showing_main_window(self):
        from document_search.testlauf_echter_weg import _wait
        from document_search.ui.main.search_preload import SEARCH_PREVIEW_MODULES
        from tests.main_parts_fixture import composition

        calls = []
        gui_thread = threading.get_ident()
        with patch('document_search.ui.network_location.QUIET_START_MS', 100), patch(
                'document_search.ui.main.search_preload.import_module',
                side_effect=lambda name: calls.append((name, threading.get_ident()))), patch(
                'document_search.ui.main.search_preload.preload_settings'):  # follows and would join the list
            composition(self)
            _wait(lambda: len(calls) == len(SEARCH_PREVIEW_MODULES), 5, 'Vorladung fehlt.')
        self.assertEqual(tuple(name for name, _ in calls), SEARCH_PREVIEW_MODULES)
        self.assertTrue(all(thread != gui_thread for _, thread in calls))

    def test_real_plan_flags_only_in_scope_python_stalls_and_main_thread_imports(self):
        from document_search.testlauf_haenger import search_stall_failures

        step, = plan_steps('echt_haenger')
        python_limit = step['kein_haenger_python_ueber_ms']
        qt_limit = step['kein_haenger_qt_an']['update_load_controls']
        sort = dict(event='ui_stall', kind='python', elapsed_ms=python_limit + 1, frames='results_model.py:sort:150')
        unrelated = dict(sort, frames='photo_map.py:show_on_map:50')
        below_limit = dict(sort, elapsed_ms=python_limit)
        qt = dict(sort, kind='qt')
        qt_load = dict(qt, elapsed_ms=qt_limit + 1, end_frames='search_presentation.py:update_load_controls:175')
        importing = dict(sort, frames='<frozen importlib._bootstrap>:_find_and_load:40')
        background_import = dict(sort, frames=unrelated['frames'], thread_frames=importing['frames'])
        sections = dict(sort, frames='results_model.py:set_sections:354')
        self.assertEqual(search_stall_failures(step, [
            sort, sections, unrelated, below_limit, qt, qt_load, dict(qt_load, elapsed_ms=qt_limit),
            importing, background_import
        ]), ([sort, sections], [importing], [qt_load]))
