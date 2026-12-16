"""Auftrag 42 Q-c: Startbild und Startmessung im Testlauf (Plan 0500c).

Jeder Fall startet ein echtes Startbild (``main.py --startbild -``) und, außer
bei ``haenger``, einen echten ``main.py --startmessung`` mit leerem
Einstellungsordner in einem Temp-Ordner: keine Anfrage an die NAS, keine Spur in
den Einstellungen des Anwenders. Der Testlauf hält eine eigene Seite des Kanals offen und
fragt darüber den Zustand des Startbilds ab (``zustand``, ``bild``).
``echt_start`` startet die App mit einer Kopie der Einstellungen des Anwenders.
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

from . import console_process, startbild
from .testlauf_wait import wait_ms

APP_READY_FIELDS = ('imports_ms', 'aufbau_ms', 'elapsed_ms', 'startbild')
# Nicht mitkopieren: Protokolle, Zwischenspeicher, Browserprofile, Kartenkacheln, Updates.
COPY_SKIP = ('logs', 'cache', 'browser-profiles', 'map-tiles', 'updates', 'api-diagnostics-private', '*.part', '*.tmp')
MIGRATION_MARKER = 'migration-0360.json'
STARTMESSUNG_PROTOKOLL = 'SDS_STARTMESSUNG_PROTOKOLL'  # Runde A, Punkt 5 (``main.py``)
STDERR_ZEILEN = 20  # update_lang: Ende von stderr im Bericht (Runde Q-c2)
STDERR_BREITE = 300


def _wait(predicate, seconds, message):
    from .testlauf_echter_weg import _wait as wait
    wait(predicate, seconds, message)


def main_command(*args):
    if getattr(sys, 'frozen', False):
        return [sys.executable, *args]
    return [sys.executable, str(startbild.ROOT / 'main.py'), *args]


def start_main(folder, *extra, channel=None):
    """``main.py --startmessung`` mit eigenem Einstellungsordner; Kanal wie vom Bootstrap."""
    inherited, options = channel.weitergeben() if channel is not None else ({}, {})
    environment = {key: value for key, value in os.environ.items()
                   if key not in (startbild.ENV_KANAL, startbild.ENV_PID, startbild.ENV_BOOTSTRAP_MS)}
    process = console_process.popen(
        main_command('--settings', str(Path(folder) / 'settings.json'), '--startmessung', *extra),
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, cwd=str(startbild.ROOT),
        env={**environment, **inherited}, purpose='startbild_pruefung', **options)
    if channel is not None:
        os.set_inheritable(channel.fd, False)
    return Output(process)


def _terminate(pid):
    """Prozess über seine Nummer beenden (Windows: TerminateProcess)."""
    try:
        os.kill(pid, signal.SIGTERM if os.name == 'nt' else signal.SIGKILL)
    except (OSError, OverflowError):
        pass


class Output:
    """Liest die JSON-Zeilen eines Prozesses in einem Thread; merkt sich das Ende.

    ``main.py --startmessung`` meldet zuerst ``{"pid": …}``: die Nummer des echten
    Python-Prozesses (unter Windows startet ``python.exe`` der virtuellen Umgebung ihn
    als eigenen Prozess, Runde Q-c1). Diese Zeile landet in ``real_pid``. Zeilen, die
    kein JSON sind, sammelt ``text`` (Runde Q-c3; nur ``update_lang`` wertet sie aus).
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
                    self.lines.put(value)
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
        """Echten Prozess und Starter beenden (Runde Q-c1, 2)."""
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
    """Startbild mit offener Testlauf-Seite des Kanals; Fragen nur aus dem Hauptthread."""

    def __init__(self, folder):
        self.channel = startbild.starten(str(folder), antworten=True)
        if self.channel is None:
            raise AssertionError('Das Startbild konnte nicht gestartet werden.')
        self.output = Output(self.channel.prozess)
        self.last = {}

    @property
    def pid(self):
        return self.channel.prozess.pid

    @property
    def ended_at(self):
        return self.output.ended_at

    def ask(self, command='zustand', seconds=3):
        """Antwort des Startbilds oder ``None``, wenn es schon beendet ist."""
        if self.ended_at is not None or not self.channel.senden(command + '\n'):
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
                raise AssertionError('Das Startbild antwortet nicht.')
            wait_ms(10)

    def picture(self, runner, name):
        number = getattr(getattr(runner, 'report', None), 'step_number', 0) or 0
        filename = f'{number:02d}-{name}.png'
        answer = self.ask(f'bild {Path(runner.directory) / filename}')
        if not answer or answer.get('bild') != filename:
            raise OSError('Bild des Startbilds konnte nicht gespeichert werden.')
        return filename

    def until(self, predicate, seconds, message):
        def ready():
            state = self.ask()
            return state is not None and predicate(state)
        _wait(ready, seconds, lambda: f'{message} Zuletzt: {self.state_summary()}')

    def state_summary(self):
        keys = ('schritt', 'schluessel', 'zaehler', 'keine_rueckmeldung', 'schritte', 'beobachtet')
        return {key: self.last.get(key) for key in keys}

    def close(self):
        self.channel.schliessen()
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
                sleep(0.1)  # Windows: Prozess gibt Dateien gerade frei


def startbild_step(runner, step):
    case = step['fall']
    runner.extra['fall'] = case
    {'ablauf': flow_case, 'hauptprozess_endet': main_ends_case, 'haenger': stall_case,
     'dialog_vorher': dialog_case, 'update_lang': update_case}[case](runner, step)


# Prüfpläne nennen die Schritte mit ihren deutschen Texten (Stand 0500c); verglichen werden Schlüssel,
# weil Startbild und Testlauf in verschiedenen Sprachen laufen können.
STEP_KEYS = {
    'Update laden …': 'update', 'Programmteile laden …': 'laden', 'Einstellungen lesen …': 'einstellungen',
    'Einstellungen übernehmen …': 'einstellungen', 'Fenster aufbauen …': 'fenster',
    **{text: ('einstellungen' if key == 'uebernehmen' else key) for key, text in startbild.TEXTE.items()},
}


def step_keys(texts):
    """Schrittschlüssel zu Texten oder Schlüsseln eines Prüfplans; ``None`` ohne Angabe."""
    if texts is None:
        return None
    return [STEP_KEYS.get(text, text) for text in texts]


def flow_case(runner, step):
    """Schritte aus main.py bis „fertig“; Bild A beim ersten Schritt; Schließen nach „fertig“."""
    expected = step_keys(step.get('schritte')) or ['laden', 'einstellungen', 'fenster']
    limit = step.get('schliesst_bei_fertig_ms', 500)
    with _Folder() as folder:
        probe = Probe(folder)
        main = None
        try:
            started = perf_counter()
            main = start_main(folder, channel=probe.channel)
            probe.until(lambda state: state.get('schluessel') == expected[0] and main.real_pid is not None
                        and state['beobachtet'] == main.real_pid,
                        30, 'Das Startbild zeigt den ersten Schritt aus main.py nicht.')
            first = dict(probe.last)
            if step.get('bild'):
                runner.extra['bild_a'] = probe.picture(runner, 'startbild-a')
            while probe.ended_at is None and perf_counter() - started < 120:
                probe.ask()  # letzter Zustand vor dem Ende enthält alle Schritte
                wait_ms(20)
            result = main.next(30, 'main.py meldet kein sichtbares Fenster.')
            _wait(lambda: probe.ended_at is not None, 5, 'Das Startbild schließt nach „fertig“ nicht.')
            closed_ms = round((probe.ended_at - result['fertig_um']) * 1000)
            seen = probe.last.get('schluessel_verlauf', [])
            runner.extra.update(schritte=probe.last.get('schritte', []), schluessel=seen, erster_zustand=_public(first), schliesst_nach_fertig_ms=closed_ms,
                                grenze_ms=limit, schrittdauer_s=result.get('schritte'), app_ready=result.get('app_ready'))
            if seen != expected:
                raise AssertionError(f'Schritte im Startbild: {seen}, erwartet {expected}.')
            if closed_ms > limit:
                raise AssertionError(f'Startbild schloss {closed_ms} ms nach „fertig“ (Grenze {limit} ms).')
            if not first['sichtbar'] or first['geometrie'][2:] != [460, 250]:
                raise AssertionError('Startbild nicht sichtbar oder nicht 460 × 250.')
        finally:
            if main is not None:
                main.stop()
            probe.close()


def main_ends_case(runner, step):
    """Hauptprozess bricht ab: Startbild endet über die PID, obwohl der Kanal offen bleibt."""
    limit = step.get('schliesst_nach_ms', 2000)
    with _Folder() as folder:
        probe = Probe(folder)
        main = None
        try:
            main = start_main(folder, channel=probe.channel)
            probe.until(lambda state: main.real_pid is not None and state['beobachtet'] == main.real_pid
                        and state['schritte'], 30, 'main.py meldet sich nicht beim Startbild.')
            # Den echten Prozess beenden (die gemeldete Nummer), dann den Starter.
            _terminate(main.real_pid)
            killed = perf_counter()
            main.kill_real()
            main.process.wait(10)
            _wait(lambda: probe.ended_at is not None, limit / 1000 + 3,
                  'Das Startbild bleibt nach dem Ende des Hauptprozesses stehen.')
            closed_ms = round((probe.ended_at - killed) * 1000)
            runner.extra.update(schritt_beim_ende=probe.last.get('schritt'), schliesst_nach_ms=closed_ms,
                                grenze_ms=limit, kanal_offen=True, pid_echt=main.real_pid,
                                pid_starter=main.process.pid)
            if closed_ms > limit:
                raise AssertionError(f'Startbild schloss {closed_ms} ms nach dem Hauptprozess (Grenze {limit} ms).')
        finally:
            if main is not None:
                main.stop()
            probe.close()


class _Takt(startbild.Lebenszeichen):
    """Lebenszeichen des Testlaufs; merkt sich nur den Zeitpunkt jedes Takts."""
    takt_um = 0.0

    def stelle(self):
        self.takt_um = perf_counter()
        return super().stelle()


def startbild_stillstand(seconds):
    """Hauptthread steht an einer Stelle (nur Testlauf)."""
    sleep(seconds)


def stall_case(runner, step):
    """Der Testlauf ist der Hauptprozess: Lebenszeichen-Thread wie in main.py, dann 16 s Stillstand."""
    from .ui.latency import testlauf_work

    seconds = step.get('stillstand_s', 16)
    with _Folder() as folder:
        probe = Probe(folder)
        beat = None
        try:
            probe.channel.senden(f'pid {os.getpid()}\nschritt laden\n')
            beat = _Takt(startbild.Kanal(os.dup(probe.channel.fd)))
            beat.start()
            probe.until(lambda state: state.get('schluessel') == 'laden', 10, 'Startbild ohne ersten Schritt.')
            wait_ms(1200)  # Hauptthread bewegt sich: Lebenszeichen gehen raus
            before = probe.ask()
            # Stillstand kurz vor dem nächsten Takt beginnen: der Takt sendet dann noch einmal „lebt“,
            # danach nichts mehr; nach 15 s zeigt das Startbild Zustand D.
            _wait(lambda: perf_counter() >= beat.takt_um + beat.TAKT_S - 0.15, 3, 'Lebenszeichen-Takt fehlt.')
            during = {}

            def look():
                sleep(seconds - 0.4)
                during['zustand'] = probe_state(probe, runner, step.get('bild'))

            watcher = threading.Thread(target=look, daemon=True)
            watcher.start()
            stalled_at = perf_counter()
            with testlauf_work():
                startbild_stillstand(seconds)
            watcher.join(5)
            stalled_ms = round((perf_counter() - stalled_at) * 1000)
            state = during.get('zustand') or {}
            _wait(lambda: not (probe.ask() or {}).get('keine_rueckmeldung', True), 4,
                  'Der Hinweis bleibt nach dem nächsten Lebenszeichen stehen.')
            runner.extra.update(stillstand_ms=stalled_ms, vorher=_public(before), waehrenddessen=_public(state),
                                bild_d=state.get('bild', ''), danach_keine_rueckmeldung=probe.last['keine_rueckmeldung'])
            if before.get('keine_rueckmeldung'):
                raise AssertionError('Zustand D schon vor dem Stillstand.')
            if not state.get('keine_rueckmeldung') or 'Keine Rückmeldung seit' not in state.get('haenger_text', ''):
                raise AssertionError(f'Startbild zeigt nach {seconds - 0.4:.1f} s Stillstand nicht Zustand D.')
        finally:
            if beat is not None:
                beat.kanal.fertig()
            probe.channel.senden('fertig\n')
            probe.close()


def probe_state(probe, runner, picture):
    """Aus einem Hilfsthread (Hauptthread steht): Zustand und Bild D direkt über den Kanal."""
    number = getattr(getattr(runner, 'report', None), 'step_number', 0) or 0
    filename = f'{number:02d}-startbild-d.png'
    command = f'bild {Path(runner.directory) / filename}' if picture else 'zustand'
    if not probe.channel.senden(command + '\n'):
        return {}
    try:
        return probe.output.lines.get(timeout=3)
    except queue.Empty:
        return {}


def dialog_case(runner, step):
    """Altdaten-Fehler beim Start: Startbild ist zu, bevor der Dialog kommt."""
    with _Folder(marker=False) as folder:
        # Kaputte Prüfdatenbank im Temp-Ordner: migrate scheitert vor jeder Kopie.
        (folder / 'pdf-audit.sqlite').write_bytes(b'keine Datenbank ' * 64)
        probe = Probe(folder)
        main = None
        try:
            main = start_main(folder, channel=probe.channel)
            result = main.next(60, 'main.py zeigt den Dialog zu den Altdaten nicht.')
            # main.py wartet vor dem Dialog auf das Ende des Startbilds und meldet, ob es zu ist.
            _wait(lambda: probe.ended_at is not None, 2, 'Das Startbild bleibt beim Dialog offen.')
            closed_before = result.get('startbild_zu') is True
            runner.extra.update(dialog=result.get('dialog'), geschlossen_vor_dialog=closed_before,
                                abstand_ms=round((result['dialog_um'] - probe.ended_at) * 1000)
                                if probe.ended_at is not None else None)
            if step.get('geschlossen_vor_dialog', True) and not closed_before:
                raise AssertionError('Das Startbild war beim Dialog noch offen.')
        finally:
            if main is not None:
                main.stop()
            probe.close()


def update_case(runner, step):
    """Runde Q-c1 (3): echter Bootstrap mit ``--update``, Update-Schritt gestellt (ohne Netz, ohne git).

    Ohne Lebenszeichen des Bootstraps zeigte das Startbild nach 15 s „Keine Rückmeldung“.
    """
    if getattr(sys, 'frozen', False):
        raise AssertionError('update_lang braucht den Bootstrap aus dem Checkout.')
    seconds = step.get('update_dauer_s', 20)
    expected = step_keys(step.get('schritte_beginnen_mit')) or ['update', 'laden']
    environment = {key: value for key, value in os.environ.items()
                   if key not in (startbild.ENV_KANAL, startbild.ENV_PID, startbild.ENV_BOOTSTRAP_MS)}
    # Runde A, Punkt 5: ``main.py --startmessung`` meldet einen Absturz (``faulthandler``) und seine
    # Wegmarken in diese Datei im Berichtsordner; ihr Ende steht unter ``faulthandler_ende``.
    directory = getattr(runner, 'directory', None)
    crash_path = Path(directory) / 'startmessung-update_lang.txt' if directory is not None else None
    if crash_path is not None:
        environment[STARTMESSUNG_PROTOKOLL] = str(crash_path)
    with _Folder() as folder:
        # Runde Q-c2: stderr in eine Datei (läuft nicht voll wie eine ungelesene Pipe), am Ende lesen.
        error_path = folder / 'bootstrap-stderr.txt'
        error_file = open(error_path, 'wb')
        try:
            process = console_process.popen(
                [sys.executable, '-m', 'document_search.testlauf_update_lang', str(seconds), '--update',
                 '--settings', str(folder / 'settings.json'), '--startmessung'],
                stdout=subprocess.PIPE, stderr=error_file, cwd=str(startbild.ROOT), env=environment,
                purpose='startbild_pruefung')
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
            _wait(finished, seconds + 90, 'Bootstrap mit gestelltem Update endet nicht.')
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
    # Runde Q-c3 (3): Exitcode, wie ihn der Bootstrap von main.py bekam (vor SystemExit, ungekürzt).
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
        raise AssertionError('Das Startbild des Bootstraps hat nicht geantwortet.')
    if code != 0:
        last = (error_tail or output_tail or [''])[-1]
        detail = f' (main.py: 0x{raw & 0xFFFFFFFF:08X})' if isinstance(raw, int) and raw != code else ''
        raise AssertionError(f'Bootstrap endete mit Exitcode {code}: {last}{detail}')
    if bool(stalled) != step.get('keine_rueckmeldung', False):
        raise AssertionError('Startbild zeigte „Keine Rückmeldung“ während des Updates.' if stalled
                             else 'Startbild zeigte keine „Keine Rückmeldung“.')
    if not update_states:
        raise AssertionError('„Update laden …“ war nicht zu sehen.')
    if history[:len(expected)] != expected:
        raise AssertionError(f'Schritte im Startbild: {history}, erwartet am Anfang {expected}.')
    if not result:
        raise AssertionError('main.py meldet nach dem Bootstrap kein sichtbares Fenster.')


def _last_lines(lines, count=STDERR_ZEILEN, width=STDERR_BREITE):
    """Letzte ``count`` nicht leeren Zeilen, je höchstens ``width`` Zeichen (Runde Q-c2/Q-c3)."""
    return [line.rstrip('\r\n')[:width] for line in lines if line.strip()][-count:]


def _tail(path, count=STDERR_ZEILEN, width=STDERR_BREITE):
    """Letzte ``count`` Zeilen einer Datei, je höchstens ``width`` Zeichen (Runde Q-c2)."""
    try:
        text = Path(path).read_text(encoding='utf-8', errors='replace')
    except OSError:
        return []
    return _last_lines(text.splitlines(), count, width)


def _public(state):
    return {key: value for key, value in (state or {}).items() if key not in ('hinweis', 'titel')}


def copy_settings(source, target):
    """Kopie des Einstellungsordners des Anwenders ohne Protokolle und Zwischenspeicher (nur lesen)."""
    shutil.copytree(source, target, ignore=shutil.ignore_patterns(*COPY_SKIP), dirs_exist_ok=True)
    if not (Path(target) / MIGRATION_MARKER).exists():
        # Ohne Marker würde main.py Altdaten übernehmen (Kopien außerhalb des Ordners).
        (Path(target) / MIGRATION_MARKER).write_text('{"version": "0.36.0"}\n', encoding='utf-8')


def echt_start_step(runner, step):
    """Start bis sichtbares Fenster mit und ohne Startbild, je ``wiederholungen``-mal, Median."""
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
            main = start_main(folder, *(['--ohne-startbild'] if kind == 'ohne' else []))
            try:
                result = main.next(120, f'Start {index + 1} ({kind} Startbild) meldet kein sichtbares Fenster.')
                _wait(lambda: main.ended_at is not None, 10, 'main.py endet nach der Startmessung nicht.')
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
            raise AssertionError(f'Startbild kostet {extra_ms} ms (Grenze {limit} ms).')
        if step.get('app_ready', True) and any(missing.values()):
            raise AssertionError(f'app_ready ohne Felder: {missing}.')
        if ready['mit'].get('startbild') is not True or ready['ohne'].get('startbild') is not False:
            raise AssertionError('app_ready nennt das Startbild falsch.')
