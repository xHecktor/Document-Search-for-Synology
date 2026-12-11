"""Probe the real shutdown path in an isolated application process."""
import json
import os
import re
import shutil
import signal
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from uuid import uuid4


JOB_NAME_ENV = 'SDS_TESTLAUF_CLOSE_JOB'
STOP_TIMEOUT = 4


def subprocess_close_step(runner, step):
    from PySide6.QtWidgets import QApplication

    case = step['fall']
    runner.extra['fall'] = case
    if case == 'karte_laedt' and (sys.platform != 'win32' or QApplication.platformName() == 'offscreen'):
        runner.extra['uebersprungen'] = 'Der Kartenstart benötigt WebView2 mit sichtbarem Fenster unter Windows.'
        return
    probe = CloseProbe(step, runner.directory)
    runner.close_probe = probe
    runner.extra['unterprozess_pid'] = probe.child.pid
    runner.wait_for(lambda: probe.finished(runner.extra), probe.startup_limit + probe.close_limit + 1)


class CloseProbe:
    startup_limit = 20

    def __init__(self, step, report_directory):
        from . import console_process

        self.step = step
        self.map_case = step['fall'] == 'karte_laedt'
        self.close_limit = (step['prozess_endet_hoechstens_ms'] / 1000 if self.map_case
                            else step['prozess_endet_hoechstens_s'])
        self.artifacts = Path(report_directory) / f'schliessen_{step["fall"]}'
        self.artifacts.mkdir(parents=True, exist_ok=True)
        self.directory = TemporaryDirectory(prefix='sds-testlauf-close-', ignore_cleanup_errors=True)
        self.root = Path(self.directory.name)
        self.start = None
        self.job = None
        try:
            environment = dict(os.environ, WEBVIEW2_USER_DATA_FOLDER=str(self.root / 'webview2'))
            if os.name == 'nt':
                from .windows_job import WindowsJob

                name = f'Local\\SDS-CloseProbe-{uuid4().hex}'
                self.job = WindowsJob.create(name, kill_on_close=True)
                environment[JOB_NAME_ENV] = name
            with (self.root / 'stderr.txt').open('wb') as stderr:
                self.child = console_process.popen(
                    [sys.executable, '-m', 'document_search.testlauf_schliessen', str(self.root), json.dumps(step)],
                    cwd=Path(__file__).resolve().parents[1], env=environment, close_fds=True,
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=stderr,
                    start_new_session=os.name != 'nt',
                    purpose='testlauf_close')
        except OSError:
            if self.job is not None:
                self.job.close()
            self.save_logs()
            self.directory.cleanup()
            raise
        self.startup_deadline = monotonic() + self.startup_limit

    def finished(self, measurements):
        code = self.child.poll()
        marker = self.root / 'closing.json'
        if self.start is None and marker.exists():
            self.start = json.loads(marker.read_text(encoding='utf-8'))
            measurements.update({key: value for key, value in self.start.items() if key not in ('zeit', 'thread')})
        if self.start is None:
            if code is not None:
                with (self.root / 'stderr.txt').open('rb') as stderr:
                    end = stderr.seek(0, 2)
                    stderr.seek(max(0, end - 1500))
                    measurements['unterprozess_stderr'] = stderr.read().decode('utf-8', errors='replace')
                raise AssertionError(f'Unterprozess endete vor dem Schließen (Exitcode {code}).')
            if monotonic() >= self.startup_deadline:
                raise AssertionError('Der Unterprozess hat das Schließen nicht gestartet.')
            return False
        duration = monotonic() - self.start['zeit']
        if duration > self.close_limit:
            raise AssertionError(f'Der Unterprozess brauchte länger als {self.close_limit:g} s zum Schließen.')
        if code is None:
            return False
        trace = self.root / 'logs' / 'close-haenger.txt'
        measurements.update(prozess_ende_ms=round(duration * 1000, 2), exitcode=code, close_haenger_datei=trace.exists())
        if self.map_case and not self.start['karte_laedt']:
            raise AssertionError('Beim Schließen war der Start der Karte bereits abgeschlossen.')
        if not expected_close_code(code, map_case=self.map_case, platform=sys.platform):
            raise AssertionError(f'Unerwarteter Exitcode beim Schließen: {code}.')
        if trace.exists() != self.step['close_haenger_datei']:
            raise AssertionError('close-haenger.txt fehlt oder wurde unerwartet erzeugt.')
        if not self.map_case:
            stack = main_thread_stack(trace.read_text(encoding='utf-8', errors='replace'), self.start['thread'])
            function = self.step['stapel_enthaelt_funktion']
            found = any(line.strip().endswith(f' in {function}') for line in stack)
            measurements['stapel_enthaelt_funktion'] = found
            if not found:
                raise AssertionError(f'{function} fehlt im Stapel des Hauptthreads.')
        return True

    def close(self, measurements):
        try:
            self.stop_process_tree()
        finally:
            try:
                measurements['unterprozess_protokolle'] = self.save_logs()
            finally:
                self.directory.cleanup()
                if self.root.exists():
                    measurements['unterprozess_tempordner'] = str(self.root)
                    measurements['unterprozess_aufraeumreste'] = sorted(
                        path.relative_to(self.root).as_posix() for path in self.root.rglob('*'))

    def stop_process_tree(self):
        if self.job is not None:
            try:
                self.job.terminate_and_wait(STOP_TIMEOUT)
            finally:
                self.job.close()
                try:
                    self.child.wait(timeout=STOP_TIMEOUT)
                except subprocess.TimeoutExpired:
                    # The venv launcher may itself be outside the worker's job.
                    self.child.kill()
                    self.child.wait(timeout=STOP_TIMEOUT)
            return
        try:
            os.killpg(self.child.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        finally:
            self.child.wait(timeout=STOP_TIMEOUT)
        if sys.platform == 'linux':
            wait_for_linux_group(self.child.pid)

    def save_logs(self):
        names = []
        for relative in ('logs/diagnostics.log', 'logs/close-haenger.txt', 'stderr.txt'):
            source = self.root / relative
            if source.is_file():
                shutil.copyfile(source, self.artifacts / source.name)
                names.append(f'{self.artifacts.name}/{source.name}')
        return names


def expected_close_code(code, *, map_case, platform):
    if map_case:
        return code == 0
    # Win64 supplies TRUE as a BOOLEAN. Only the low byte of the UINT passed
    # to TerminateProcess is specified by the timer callback's signature.
    return (code & 0xff if platform == 'win32' else code) == 1


def wait_for_linux_group(group):
    """Wait for descendants to release their handles, ignoring already dead zombies."""
    deadline = monotonic() + STOP_TIMEOUT
    while True:
        for process in Path('/proc').iterdir():
            if not process.name.isdecimal():
                continue
            try:
                fields = (process / 'stat').read_bytes().rsplit(b')', 1)[1].split()
            except OSError:  # Process disappeared or belongs to a different user.
                continue
            if int(fields[2]) == group and fields[0] not in (b'Z', b'X'):
                break
        else:
            return
        if monotonic() >= deadline:
            raise TimeoutError('Die Prozessgruppe des Unterprozesses ist noch aktiv.')
        sleep(.02)


def join_close_job():
    if job_name := os.environ.get(JOB_NAME_ENV):
        from .windows_job import WindowsJob

        # Join before opening WebView2 or starting workers. This is the actual
        # Python process, even when Popen was started through a venv launcher.
        WindowsJob.join_current_process(job_name)


def main_thread_stack(trace, thread):
    stack = []
    selected = False
    for line in trace.splitlines():
        header = re.match(r'(?:Current thread|Thread) 0x([0-9a-f]+)', line, re.IGNORECASE)
        if header:
            selected = int(header[1], 16) == thread
        elif selected:
            stack.append(line)
    return stack


def blockieren(seconds):
    import ctypes

    if sys.platform == 'win32':
        sleep = ctypes.PyDLL('kernel32').Sleep
        sleep.restype = None
        seconds *= 1000
    else:
        sleep = ctypes.PyDLL(None).sleep
        sleep.restype = ctypes.c_uint
    sleep.argtypes = (ctypes.c_uint,)
    sleep(seconds)  # PyDLL keeps the GIL during the native call.


def delay_map_page(server, seconds):
    class SlowStart(server.RequestHandlerClass):
        def do_GET(self):
            if self.path.endswith('/index.html'):
                sleep(seconds)
            super().do_GET()

    server.RequestHandlerClass = SlowStart


def run_probe(root, step):
    from threading import get_ident

    from PySide6.QtCore import QCoreApplication, QEvent, QTimer, Qt
    from PySide6.QtWidgets import QApplication

    from . import diagnostics
    from .config.settings import Config, SettingsStore
    from .testlauf_karte_start import synthetic_hits
    from .ui.demo import DemoService
    from .ui.main_window import MainWindow
    from .ui.photo_map_web import initialize_webview
    from .ui.theme import apply_application_style

    map_case = step['fall'] == 'karte_laedt'
    initialize_webview()
    app = QApplication([])
    app.setApplicationName('Synology-Document-Search-Schliessprobe')
    app.setOrganizationName('SynologyDocumentSearch')
    apply_application_style(app)
    diagnostics.configure(root / 'logs')
    config = Config(result_view=step.get('ansicht', 'compact'), spelling_enabled=False, photos_tile_contact='')
    window = MainWindow(config, SettingsStore(root / 'settings.json'), service=DemoService(config), demo=True)
    window.setWindowTitle('Document Search for Synology · Schließprobe')
    map_started = None
    close_timer = QTimer(window)
    close_timer.setSingleShot(True)
    close_timer.setTimerType(Qt.TimerType.PreciseTimer)

    def close():
        now = monotonic()
        values = dict(zeit=now, thread=get_ident())
        if map_case:
            values.update(karte_laedt=window.tiles.photo_map.load_timer.isActive(),
                          seit_kartenstart_ms=round((now - map_started) * 1000, 2))
        pending = root / 'closing.tmp'
        pending.write_text(json.dumps(values), encoding='utf-8')
        pending.replace(root / 'closing.json')
        window.close()

    def on_map_start(record):
        nonlocal map_started
        if record['event'] != 'photo_map_load':
            return
        state = record.get('state')
        delay = step['schliessen_nach_kartenstart_ms']
        if state == 'starting' and map_started is None:
            map_started = monotonic()
            close_timer.start(delay)
        elif state == 'qml_start':
            # Keep the native view loading even on machines that get through WebView2 startup in under 100 ms.
            delay_map_page(window.tiles.photo_map.service.server, delay / 1000 + .25)

    close_timer.timeout.connect(close)
    if map_case:
        diagnostics.add_listener(on_map_start)
        window.model.append_rows((hit, None) for hit in synthetic_hits('Schließprobe', [(50, 10)]))
    else:
        window.save_close_settings = lambda: blockieren(step['blockieren_s'])
        QTimer.singleShot(0, window, close)
    window.show()
    code = app.exec()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    if map_case:
        diagnostics.remove_listener(on_map_start)
    return code


if __name__ == '__main__':
    join_close_job()
    sys.exit(run_probe(Path(sys.argv[1]), json.loads(sys.argv[2])))
