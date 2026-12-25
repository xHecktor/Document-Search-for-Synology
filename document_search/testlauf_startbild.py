"""Splash screen and start measurement in the test run (plan 0500c).

Each case starts a real splash screen (``main.py --splash -``) and, except for ``haenger``, a real ``main.py
--measure-start`` with an empty settings folder in a temporary folder: no request to the NAS, no trace in the user's
settings. The test run keeps its own side of the channel open and asks for the state of the splash screen through it
(``state``, ``image``). ``echt_start`` starts the app with a copy of the user's settings.
"""
import json
import os
from pathlib import Path
import queue
import shutil
import signal
import statistics
import subprocess
import sys
import tempfile
import threading
from time import perf_counter, sleep

from . import console_process, splash
from .testlauf_wait import wait_ms

APP_READY_FIELDS = ('imports_ms', 'aufbau_ms', 'elapsed_ms', 'startbild')
# Not copied: logs, caches, browser profiles, map tiles, updates.
COPY_SKIP = ('logs', 'cache', 'browser-profiles', 'map-tiles', 'updates', 'api-diagnostics-private', '*.part', '*.tmp')
MIGRATION_MARKER = 'migration-0360.json'
START_TRACE = 'SDS_START_TRACE'  # read in ``main.py``
STDERR_LINES = 20  # update_lang: end of stderr in the report
STDERR_WIDTH = 300


# Report names (``bericht.json``) for the values of the splash screen and of ``main.py --measure-start``.
REPORT_NAMES = {
    'visible': 'sichtbar', 'title': 'titel', 'step': 'schritt', 'counter': 'zaehler', 'bar': 'balken',
    'no_response': 'keine_rueckmeldung', 'stall_text': 'haenger_text', 'hint': 'hinweis', 'steps': 'schritte',
    'key': 'schluessel', 'key_history': 'schluessel_verlauf', 'geometry': 'geometrie', 'watched': 'beobachtet',
    'image': 'bild', 'done_at': 'fertig_um', 'dialog_at': 'dialog_um', 'splash_closed': 'startbild_zu',
    'splash': 'startbild', 'build_ms': 'aufbau_ms',
}


def report_values(value):
    """A line of these processes with the names of the report; ``app_ready`` is nested."""
    if not isinstance(value, dict):
        return value
    return {REPORT_NAMES.get(key, key): report_values(item) if key == 'app_ready' else item
            for key, item in value.items()}


def _wait(predicate, seconds, message):
    from .testlauf_echter_weg import _wait as wait
    wait(predicate, seconds, message)


def main_command(*args):
    if getattr(sys, 'frozen', False):
        return [sys.executable, *args]
    return [sys.executable, str(splash.ROOT / 'main.py'), *args]


def start_main(folder, *extra, channel=None):
    """``main.py --measure-start`` with its own settings folder; channel as from the bootstrap."""
    inherited, options = channel.hand_over() if channel is not None else ({}, {})
    environment = {key: value for key, value in os.environ.items()
                   if key not in (splash.ENV_CHANNEL, splash.ENV_PID, splash.ENV_BOOTSTRAP_MS)}
    process = console_process.popen(
        main_command('--settings', str(Path(folder) / 'settings.json'), '--measure-start', *extra),
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, cwd=str(splash.ROOT),
        env={**environment, **inherited}, purpose='splash_check', **options)
    if channel is not None:
        os.set_inheritable(channel.fd, False)
    return Output(process)


def _terminate(pid):
    """End a process by its number (Windows: TerminateProcess)."""
    try:
        os.kill(pid, signal.SIGTERM if os.name == 'nt' else signal.SIGKILL)
    except (OSError, OverflowError):
        pass


class Output:
    """Reads the JSON lines of a process in a thread; remembers its end.

    ``main.py --measure-start`` first reports ``{"pid": …}``: the number of the real Python process (on Windows
    ``python.exe`` of the virtual environment starts it as a separate process). This line goes to ``real_pid``. Lines
    that are not JSON are collected in ``text`` (only ``update_lang`` evaluates them).
    """

    def __init__(self, process):
        self.process = process
        self.lines = queue.Queue()
        self.ended_at = None
        self.real_pid = None
        self.text = []
        threading.Thread(target=self._read, daemon=True).start()
        threading.Thread(target=self._wait, daemon=True).start()

    def _read(self):
        try:
            for raw in self.process.stdout:
                try:
                    value = json.loads(raw)
                except ValueError:
                    self.text.append(raw.decode('utf-8', 'replace') if isinstance(raw, bytes) else raw)
                    continue
                if isinstance(value, dict) and set(value) == {'pid'} and self.real_pid is None:
                    self.real_pid = value['pid']
                else:
                    self.lines.put(report_values(value))
        except (OSError, ValueError):
            pass

    def _wait(self):
        self.process.wait()
        self.ended_at = perf_counter()

    def next(self, seconds, message):
        deadline = perf_counter() + seconds
        while True:
            try:
                return self.lines.get_nowait()
            except queue.Empty:
                pass
            if perf_counter() >= deadline:
                raise AssertionError(message)
            wait_ms(10)

    def kill_real(self):
        """End the real process and its launcher."""
        if self.real_pid is not None and self.real_pid != self.process.pid and self.process.poll() is None:
            _terminate(self.real_pid)
        if self.process.poll() is None:
            self.process.kill()

    def stop(self):
        self.kill_real()
        try:
            self.process.wait(10)
        except subprocess.TimeoutExpired:
            pass
        if self.process.stdout is not None:
            try:
                self.process.stdout.close()
            except OSError:
                pass


class Probe:
    """Splash screen with an open test-run side of the channel; questions only from the main thread."""

    def __init__(self, folder):
        self.channel = splash.start_splash(str(folder), answers=True)
        if self.channel is None:
            raise AssertionError('The splash screen could not be started.')
        self.output = Output(self.channel.process)
        self.last = {}

    @property
    def pid(self):
        return self.channel.process.pid

    @property
    def ended_at(self):
        return self.output.ended_at

    def ask(self, command='state', seconds=3):
        """Answer of the splash screen, or ``None`` if it has already ended."""
        if self.ended_at is not None or not self.channel.send(command + '\n'):
            return None
        deadline = perf_counter() + seconds
        while True:
            try:
                self.last = self.output.lines.get_nowait()
                return self.last
            except queue.Empty:
                pass
            if self.ended_at is not None:
                return None
            if perf_counter() >= deadline:
                raise AssertionError('The splash screen does not respond.')
            wait_ms(10)

    def picture(self, runner, name):
        number = getattr(getattr(runner, 'report', None), 'step_number', 0) or 0
        filename = f'{number:02d}-{name}.png'
        answer = self.ask(f'image {Path(runner.directory) / filename}')
        if not answer or answer.get('bild') != filename:
            raise OSError('The picture of the splash screen could not be saved.')
        return filename

    def until(self, predicate, seconds, message):
        def ready():
            state = self.ask()
            return state is not None and predicate(state)
        _wait(ready, seconds, lambda: f'{message} Last: {self.state_summary()}')

    def state_summary(self):
        keys = ('schritt', 'schluessel', 'zaehler', 'keine_rueckmeldung', 'schritte', 'beobachtet')
        return {key: self.last.get(key) for key in keys}

    def close(self):
        self.channel.close()
        self.output.stop()


class _Folder:
    def __init__(self, marker=True):
        self.directory = tempfile.TemporaryDirectory(prefix='sds-startbild-')
        self.path = Path(self.directory.name)
        if marker:
            (self.path / MIGRATION_MARKER).write_text('{"version": "0.36.0"}\n', encoding='utf-8')

    def __enter__(self):
        return self.path

    def __exit__(self, *_):
        for _attempt in range(20):
            try:
                self.directory.cleanup()
                return
            except OSError:
                sleep(0.1)  # Windows: the process is just releasing files


def splash_step(runner, step):
    case = step['fall']
    runner.extra['fall'] = case
    {'ablauf': flow_case, 'hauptprozess_endet': main_ends_case, 'haenger': stall_case,
     'dialog_vorher': dialog_case, 'update_lang': update_case}[case](runner, step)


# Test plans name the steps with their German texts (as of 0500c); keys are compared, because splash screen and test
# run can run in different languages.
STEP_KEYS = {
    'Update laden …': 'update', 'Programmteile laden …': 'load', 'Einstellungen lesen …': 'settings',
    'Einstellungen übernehmen …': 'settings', 'Fenster aufbauen …': 'window',
    **{text: ('settings' if key == 'take_over' else key) for key, text in splash.TEXTS.items()},
}


def step_keys(texts):
    """Step keys for texts or keys of a test plan; ``None`` if nothing is given."""
    if texts is None:
        return None
    return [STEP_KEYS.get(text, text) for text in texts]


def flow_case(runner, step):
    """Steps from main.py until "done"; picture A at the first step; closing after "done"."""
    expected = step_keys(step.get('schritte')) or ['load', 'settings', 'window']
    limit = step.get('schliesst_bei_fertig_ms', 500)
    with _Folder() as folder:
        probe = Probe(folder)
        main = None
        try:
            started = perf_counter()
            main = start_main(folder, channel=probe.channel)
            probe.until(lambda state: state.get('schluessel') == expected[0] and main.real_pid is not None
                        and state['beobachtet'] == main.real_pid,
                        30, 'The splash screen does not show the first step from main.py.')
            first = dict(probe.last)
            if step.get('bild'):
                runner.extra['bild_a'] = probe.picture(runner, 'startbild-a')
            while probe.ended_at is None and perf_counter() - started < 120:
                probe.ask()  # the last state before the end contains all steps
                wait_ms(20)
            result = main.next(30, 'main.py reports no visible window.')
            _wait(lambda: probe.ended_at is not None, 5, 'The splash screen does not close after “done”.')
            closed_ms = round((probe.ended_at - result['fertig_um']) * 1000)
            seen = probe.last.get('schluessel_verlauf', [])
            runner.extra.update(schritte=probe.last.get('schritte', []), schluessel=seen, erster_zustand=_public(first), schliesst_nach_fertig_ms=closed_ms,
                                grenze_ms=limit, schrittdauer_s=result.get('schritte'), app_ready=result.get('app_ready'))
            if seen != expected:
                raise AssertionError(f'Steps in the splash screen: {seen}, expected {expected}.')
            if closed_ms > limit:
                raise AssertionError(f'The splash screen closed {closed_ms} ms after “done” (limit {limit} ms).')
            if not first['sichtbar'] or first['geometrie'][2:] != [460, 250]:
                raise AssertionError('The splash screen is not visible or not 460 × 250.')
        finally:
            if main is not None:
                main.stop()
            probe.close()


def main_ends_case(runner, step):
    """The main process breaks off: the splash screen ends through the PID although the channel stays open."""
    limit = step.get('schliesst_nach_ms', 2000)
    with _Folder() as folder:
        probe = Probe(folder)
        main = None
        try:
            main = start_main(folder, channel=probe.channel)
            probe.until(lambda state: main.real_pid is not None and state['beobachtet'] == main.real_pid
                        and state['schritte'], 30, 'main.py does not report to the splash screen.')
            # End the real process (the reported number), then the launcher.
            _terminate(main.real_pid)
            killed = perf_counter()
            main.kill_real()
            main.process.wait(10)
            _wait(lambda: probe.ended_at is not None, limit / 1000 + 3,
                  'The splash screen stays after the main process has ended.')
            closed_ms = round((probe.ended_at - killed) * 1000)
            runner.extra.update(schritt_beim_ende=probe.last.get('schritt'), schliesst_nach_ms=closed_ms,
                                grenze_ms=limit, kanal_offen=True, pid_echt=main.real_pid,
                                pid_starter=main.process.pid)
            if closed_ms > limit:
                raise AssertionError(f'The splash screen closed {closed_ms} ms after the main process (limit {limit}'
                                     ' ms).')
        finally:
            if main is not None:
                main.stop()
            probe.close()


class _Beat(splash.SignOfLife):
    """Heartbeat of the test run; only remembers the time of each beat."""
    beat_at = 0.0

    def position(self):
        self.beat_at = perf_counter()
        return super().position()


def splash_standstill(seconds):
    """The main thread stands still at one place (test run only)."""
    sleep(seconds)


def stall_case(runner, step):
    """The test run is the main process: heartbeat thread as in main.py, then a 16 s standstill."""
    from .ui.latency import testlauf_work

    seconds = step.get('stillstand_s', 16)
    with _Folder() as folder:
        probe = Probe(folder)
        beat = None
        try:
            probe.channel.send(f'pid {os.getpid()}\nstep load\n')
            beat = _Beat(splash.Channel(os.dup(probe.channel.fd)))
            beat.start()
            probe.until(lambda state: state.get('schluessel') == 'load', 10, 'The splash screen shows no first step.')
            wait_ms(1200)  # the main thread moves: heartbeats go out
            before = probe.ask()
            # Start the standstill shortly before the next beat: the beat then sends "alive" once more, after that
            # nothing; after 15 s the splash screen shows state D.
            _wait(lambda: perf_counter() >= beat.beat_at + beat.INTERVAL_S - 0.15, 3, 'The heartbeat is missing.')
            during = {}

            def look():
                sleep(seconds - 0.4)
                during['zustand'] = probe_state(probe, runner, step.get('bild'))

            watcher = threading.Thread(target=look, daemon=True)
            watcher.start()
            stalled_at = perf_counter()
            with testlauf_work():
                splash_standstill(seconds)
            watcher.join(5)
            stalled_ms = round((perf_counter() - stalled_at) * 1000)
            state = during.get('zustand') or {}
            _wait(lambda: not (probe.ask() or {}).get('keine_rueckmeldung', True), 4,
                  'The hint stays after the next heartbeat.')
            runner.extra.update(stillstand_ms=stalled_ms, vorher=_public(before), waehrenddessen=_public(state),
                                bild_d=state.get('bild', ''), danach_keine_rueckmeldung=probe.last['keine_rueckmeldung'])
            if before.get('keine_rueckmeldung'):
                raise AssertionError('State D was shown before the standstill.')
            if not state.get('keine_rueckmeldung') or not state.get('haenger_text'):
                raise AssertionError(f'After a standstill of {seconds - 0.4:.1f} s the splash screen does not show'
                                     ' state D.')
        finally:
            if beat is not None:
                beat.channel.done()
            probe.channel.send('done\n')
            probe.close()


def probe_state(probe, runner, picture):
    """From a helper thread (the main thread stands still): state and picture D directly through the channel."""
    number = getattr(getattr(runner, 'report', None), 'step_number', 0) or 0
    filename = f'{number:02d}-startbild-d.png'
    command = f'image {Path(runner.directory) / filename}' if picture else 'state'
    if not probe.channel.send(command + '\n'):
        return {}
    try:
        return probe.output.lines.get(timeout=3)
    except queue.Empty:
        return {}


def dialog_case(runner, step):
    """Error with old data at the start: the splash screen is closed before the dialog appears."""
    with _Folder(marker=False) as folder:
        # Broken check database in the temporary folder: migrate fails before any copy.
        (folder / 'pdf-audit.sqlite').write_bytes(b'keine Datenbank ' * 64)
        probe = Probe(folder)
        main = None
        try:
            main = start_main(folder, channel=probe.channel)
            result = main.next(60, 'main.py does not show the dialog about the old data.')
            # Before the dialog main.py waits for the end of the splash screen and reports whether it is closed.
            _wait(lambda: probe.ended_at is not None, 2, 'The splash screen stays open during the dialog.')
            closed_before = result.get('startbild_zu') is True
            runner.extra.update(dialog=result.get('dialog'), geschlossen_vor_dialog=closed_before,
                                abstand_ms=round((result['dialog_um'] - probe.ended_at) * 1000)
                                if probe.ended_at is not None else None)
            if step.get('geschlossen_vor_dialog', True) and not closed_before:
                raise AssertionError('The splash screen was still open during the dialog.')
        finally:
            if main is not None:
                main.stop()
            probe.close()


def update_case(runner, step):
    """Real bootstrap with ``--update``, staged update step (no network, no git).

    Without heartbeats of the bootstrap the splash screen showed "No response" after 15 s.
    """
    if getattr(sys, 'frozen', False):
        raise AssertionError('update_lang needs the bootstrap from the checkout.')
    seconds = step.get('update_dauer_s', 20)
    expected = step_keys(step.get('schritte_beginnen_mit')) or ['update', 'load']
    environment = {key: value for key, value in os.environ.items()
                   if key not in (splash.ENV_CHANNEL, splash.ENV_PID, splash.ENV_BOOTSTRAP_MS)}
    # ``main.py --measure-start`` writes a crash (``faulthandler``) and its waypoints to this file in the report
    # folder; the end of the file is in ``faulthandler_ende``.
    directory = getattr(runner, 'directory', None)
    crash_path = Path(directory) / 'startmessung-update_lang.txt' if directory is not None else None
    if crash_path is not None:
        environment[START_TRACE] = str(crash_path)
    with _Folder() as folder:
        # stderr to a file (does not fill up like an unread pipe), read at the end.
        error_path = folder / 'bootstrap-stderr.txt'
        error_file = open(error_path, 'wb')
        try:
            process = console_process.popen(
                [sys.executable, '-m', 'document_search.testlauf_update_lang', str(seconds), '--update',
                 '--settings', str(folder / 'settings.json'), '--measure-start'],
                stdout=subprocess.PIPE, stderr=error_file, cwd=str(splash.ROOT), env=environment,
                purpose='splash_check')
        except BaseException:
            error_file.close()
            raise
        output = Output(process)
        lines = []
        try:
            def finished():
                while True:
                    try:
                        lines.append(output.lines.get_nowait())
                    except queue.Empty:
                        break
                return output.ended_at is not None
            _wait(finished, seconds + 90, 'The bootstrap with a staged update does not end.')
            finished()
        finally:
            output.stop()
            error_file.close()
            code = process.returncode
            error_tail = _tail(error_path)
            output_tail = _last_lines(output.text)
            runner.extra.update(exitcode=code, stderr_ende=error_tail, stdout_ende=output_tail,
                                faulthandler_ende=_tail(crash_path) if crash_path is not None else [])
    states = [line for line in lines if isinstance(line, dict) and 'zaehler' in line]
    result = next((line for line in lines if isinstance(line, dict) and 'fertig_um' in line), {})
    stalled = [state for state in states if state.get('keine_rueckmeldung')]
    update_states = [state for state in states if state.get('schluessel') == 'update']
    history = states[-1].get('schluessel_verlauf', []) if states else []
    setup = next((line['stellung'] for line in lines if isinstance(line, dict) and 'stellung' in line), {})
    # Exit code as the bootstrap got it from main.py (before SystemExit, not shortened).
    raw = next((line['bootstrap_ende'].get('exitcode') for line in lines
                if isinstance(line, dict) and isinstance(line.get('bootstrap_ende'), dict)), None)
    runner.extra.update(stellung=setup, zustaende=len(states), zustaende_update=len(update_states),
                        update_zaehler_zuletzt=update_states[-1].get('zaehler') if update_states else '',
                        keine_rueckmeldung=bool(stalled),
                        haenger_text=stalled[0].get('haenger_text', '') if stalled else '',
                        schritte=states[-1].get('schritte', []) if states else [], schluessel=history, app_ready=result.get('app_ready'),
                        bootstrap_ms=(result.get('app_ready') or {}).get('bootstrap_ms'),
                        exitcode_main=raw)
    if not states:
        raise AssertionError('The splash screen of the bootstrap did not respond.')
    if code != 0:
        last = (error_tail or output_tail or [''])[-1]
        detail = f' (main.py: 0x{raw & 0xFFFFFFFF:08X})' if isinstance(raw, int) and raw != code else ''
        raise AssertionError(f'The bootstrap ended with exit code {code}: {last}{detail}')
    if bool(stalled) != step.get('keine_rueckmeldung', False):
        raise AssertionError('The splash screen showed “No response” during the update.' if stalled
                             else 'The splash screen showed no “No response”.')
    if not update_states:
        raise AssertionError('“Loading update …” was not shown.')
    if history[:len(expected)] != expected:
        raise AssertionError(f'Steps in the splash screen: {history}, expected at the start {expected}.')
    if not result:
        raise AssertionError('main.py reports no visible window after the bootstrap.')


def _last_lines(lines, count=STDERR_LINES, width=STDERR_WIDTH):
    """Last ``count`` non-empty lines, each at most ``width`` characters."""
    return [line.rstrip('\r\n')[:width] for line in lines if line.strip()][-count:]


def _tail(path, count=STDERR_LINES, width=STDERR_WIDTH):
    """Last ``count`` lines of a file, each at most ``width`` characters."""
    try:
        text = Path(path).read_text(encoding='utf-8', errors='replace')
    except OSError:
        return []
    return _last_lines(text.splitlines(), count, width)


def _public(state):
    return {key: value for key, value in (state or {}).items() if key not in ('hinweis', 'titel')}


def copy_settings(source, target):
    """Copy of the user's settings folder without logs and caches (read-only)."""
    shutil.copytree(source, target, ignore=shutil.ignore_patterns(*COPY_SKIP), dirs_exist_ok=True)
    if not (Path(target) / MIGRATION_MARKER).exists():
        # Without the marker main.py would take over old data (copies outside the folder).
        (Path(target) / MIGRATION_MARKER).write_text('{"version": "0.36.0"}\n', encoding='utf-8')


def real_start_step(runner, step):
    """Start until the window is visible, with and without the splash screen, ``wiederholungen`` times each, median."""
    repeats = step.get('wiederholungen', 3)
    limit = step.get('mehrkosten_startbild_hoechstens_ms', 300)
    source = Path(runner.window.settings_store.path).parent
    with _Folder(marker=False) as folder:
        copy_settings(source, folder)
        runs = {'ohne': [], 'mit': []}
        ready = {}
        for index in range(repeats * 2):
            kind = ('ohne', 'mit')[index % 2]
            started = perf_counter()
            main = start_main(folder, *(['--no-splash'] if kind == 'ohne' else []))
            try:
                result = main.next(120, f'Start {index + 1} ({kind} splash screen) reports no visible window.')
                _wait(lambda: main.ended_at is not None, 10, 'main.py does not end after the start measurement.')
            finally:
                main.stop()
            runs[kind].append(round((result['fertig_um'] - started) * 1000))
            ready[kind] = result.get('app_ready', {})
            wait_ms(500)
        medians = {kind: statistics.median(values) for kind, values in runs.items()}
        extra_ms = medians['mit'] - medians['ohne']
        missing = {kind: [key for key in APP_READY_FIELDS if key not in values] for kind, values in ready.items()}
        runner.extra.update(sichtbar_ms=runs, median_ms=medians, mehrkosten_ms=extra_ms, grenze_ms=limit,
                            app_ready=ready, app_ready_fehlt=missing)
        if extra_ms > limit:
            raise AssertionError(f'The splash screen costs {extra_ms} ms (limit {limit} ms).')
        if step.get('app_ready', True) and any(missing.values()):
            raise AssertionError(f'app_ready without fields: {missing}.')
        if ready['mit'].get('startbild') is not True or ready['ohne'].get('startbild') is not False:
            raise AssertionError('app_ready names the splash screen wrongly.')
