"""Auftrag 42 Q-c: Startbild-Prozess, Kanal, Lebenszeichen, Startmessung."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
import unittest.mock

from document_search import startbild

ROOT = Path(__file__).resolve().parents[1]


def environment():
    return dict(os.environ, QT_QPA_PLATFORM=os.environ.get('QT_QPA_PLATFORM', 'offscreen'))


def choose_german(folder):
    """The start screen reads the language from the settings; the references are German on every system."""
    (Path(folder) / 'settings.json').write_text('{"ui_language": "de"}', encoding='utf-8')


class Bild:
    """Startbild-Prozess mit eigenem Kanal (wie der Bootstrap)."""

    def __init__(self, ordner=None):
        self.eigener = tempfile.TemporaryDirectory() if ordner is None else None
        ordner = self.eigener.name if self.eigener else ordner
        choose_german(ordner)
        self.process = subprocess.Popen(startbild.befehl(ordner), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        cwd=ROOT, env=environment())

    def send(self, *lines):
        self.process.stdin.write(''.join(line + '\n' for line in lines).encode('utf-8'))
        self.process.stdin.flush()

    def zustand(self):
        self.send('zustand')
        line = self.process.stdout.readline()
        if not line:
            raise AssertionError('Startbild antwortet nicht.')
        return json.loads(line)

    def ende(self, timeout=5):
        return self.process.wait(timeout)

    def close(self):
        if self.process.poll() is None:
            self.process.kill()
        self.process.wait(5)
        if self.eigener:
            self.eigener.cleanup()
        for stream in (self.process.stdin, self.process.stdout):
            try:
                stream.close()
            except OSError:
                pass


class StartbildProzessTests(unittest.TestCase):
    def test_start_screen_uses_the_language_chosen_in_the_settings(self):
        from document_search.i18n_language import saved_preference

        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.assertEqual(saved_preference(folder), 'auto')
        for text, language in (('{', 'auto'), ('[]', 'auto'), ('{"ui_language": "fr"}', 'auto'), ('{"ui_language": "en"}', 'en')):
            (Path(folder) / 'settings.json').write_text(text, encoding='utf-8')
            self.assertEqual(saved_preference(folder), language)
        kanal = startbild.starten(Path(folder), antworten=True)
        self.addCleanup(kanal.schliessen)
        self.addCleanup(kanal.prozess.stdout.close)
        self.addCleanup(lambda: kanal.prozess.poll() is None and kanal.prozess.kill())
        kanal.schritt('laden')
        kanal.senden('zustand\n')
        state = json.loads(kanal.prozess.stdout.readline())
        self.assertEqual(state['titel'], 'Starting Document Search for Synology')

    def bild(self, ordner=None):
        result = Bild(ordner)
        self.addCleanup(result.close)
        return result

    def test_steps_version_and_finish(self):
        bild = self.bild()
        bild.send(f'pid {os.getpid()}', 'version 0.44.0', 'schritt laden')
        state = bild.zustand()
        self.assertTrue(state['sichtbar'])
        self.assertEqual(state['titel'], 'Document Search for Synology wird gestartet')
        self.assertEqual(state['version'], 'Version 0.44.0')
        self.assertEqual(state['schritt'], 'Programmteile laden …')
        self.assertIn('Schritt 1 von 3', state['zaehler'])
        self.assertEqual(state['hinweis'], 'Anmeldung und Prüfungen laufen danach im Hintergrund weiter; '
                                            'suchen kannst du, sobald das Fenster offen ist.')
        self.assertEqual(state['geometrie'][2:], [460, 250])
        # Wiederholte oder frühere Schritte ändern nichts. Texte älterer Sender (kein Textschlüssel)
        # erscheinen unverändert.
        bild.send('schritt einstellungen Einstellungen lesen …', 'schritt laden',
                  'schritt fenster fenster')
        state = bild.zustand()
        self.assertEqual(state['schritte'], ['Programmteile laden …', 'Einstellungen lesen …', 'Fenster aufbauen …'])
        self.assertIn('Schritt 3 von 3', state['zaehler'])
        started = time.perf_counter()
        bild.send('fertig')
        self.assertEqual(bild.ende(), 0)
        self.assertLess(time.perf_counter() - started, 2)

    def test_update_step_counts_and_new_version_shows_state_c(self):
        with tempfile.TemporaryDirectory() as folder:
            startbild.zeiten_schreiben(folder, '0.43.9', {'laden': 2.0})
            bild = self.bild(folder)
            bild.send('schritt update', 'version 0.44.0')
            state = bild.zustand()
            self.assertIn('Schritt 1 von 4', state['zaehler'])
            self.assertEqual(state['version'], 'Version 0.44.0 · neu installiert')
            self.assertEqual(state['hinweis'], 'Der erste Start nach einem Update dauert einmalig länger.')
            bild.send('schritt einstellungen uebernehmen')
            self.assertIn('Schritt 3 von 4', bild.zustand()['zaehler'])
            bild.send('fertig')
            self.assertEqual(bild.ende(), 0)

    def test_ends_when_channel_closes(self):
        bild = self.bild()
        bild.send('schritt laden')
        bild.zustand()
        bild.process.stdin.close()
        self.assertEqual(bild.ende(), 0)

    def test_ends_when_watched_process_ends_although_channel_stays_open(self):
        sleeper = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])
        self.addCleanup(lambda: sleeper.poll() is None and sleeper.kill())
        bild = self.bild()
        bild.send(f'pid {sleeper.pid}', 'schritt laden')
        self.assertEqual(bild.zustand()['beobachtet'], sleeper.pid)
        sleeper.kill()
        sleeper.wait()
        started = time.perf_counter()
        self.assertEqual(bild.ende(), 0)
        self.assertLess(time.perf_counter() - started, 2)

    def test_picture_is_saved_on_request(self):
        with tempfile.TemporaryDirectory() as folder:
            bild = self.bild()
            bild.send('schritt laden')
            target = Path(folder) / 'a.png'
            bild.send(f'bild {target}')
            self.assertEqual(json.loads(bild.process.stdout.readline())['bild'], 'a.png')
            self.assertGreater(target.stat().st_size, 0)
            bild.send('fertig')
            bild.ende()

    def test_unknown_channel_is_rejected(self):
        result = subprocess.run([sys.executable, str(ROOT / 'main.py'), '--startbild', 'datei'], cwd=ROOT,
                                env=environment(), capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 2)

    def test_process_loads_only_qt_widgets_and_kit(self):
        probe = ('import sys; import document_search.ui.startbild_fenster, document_search.ui.kit; '
                 'print("\\n".join(sorted(sys.modules)))')
        modules = subprocess.run([sys.executable, '-c', probe], cwd=ROOT, env=environment(), capture_output=True,
                                 text=True, timeout=30, check=True).stdout.split()
        own = [name for name in modules if name.startswith('document_search')]
        self.assertTrue(all(name in ('document_search', 'document_search.ui', 'document_search.startbild',
                                     'document_search.ui.startbild_fenster', 'document_search.i18n_language')
                            or name.startswith('document_search.ui.kit')
                            for name in own), own)
        qt = {name for name in modules if name.startswith('PySide6.Qt')}
        self.assertEqual(qt, {'PySide6.QtCore', 'PySide6.QtGui', 'PySide6.QtWidgets'})


CHILD = """
import os, sys
sys.path.insert(0, sys.argv[1])
from document_search import startbild
kanal = startbild.aus_umgebung()
assert startbild.ENV_KANAL not in os.environ and startbild.ENV_PID not in os.environ
assert kanal is not None and kanal.bild_pid == int(sys.argv[2])
kanal.senden(f'pid {os.getpid()}\\nversion 0.44.0\\nschritt laden laden\\n')
kanal.schritt('fenster')
sys.stdin.readline()
kanal.vor_dialog()
"""


class KanalTests(unittest.TestCase):
    """Punkt 2: Kanal vom Bootstrap an main.py vererben, Startbild selbst starten."""

    def test_channel_is_inherited_like_from_bootstrap(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        choose_german(folder)
        kanal = startbild.starten(Path(folder), antworten=True)
        self.assertIsNotNone(kanal)
        process = kanal.prozess
        self.addCleanup(lambda: process.poll() is None and process.kill())
        kanal.schritt('update')
        inherited, options = kanal.weitergeben()
        child = subprocess.Popen([sys.executable, '-c', CHILD, str(ROOT), str(process.pid)], stdin=subprocess.PIPE,
                                 env={**environment(), **inherited}, **options)
        self.addCleanup(lambda: child.poll() is None and child.kill())
        # Die eigene Seite bleibt offen (Abfragen wie im Testlauf); das Kind schreibt über die geerbte.
        deadline = time.monotonic() + 15
        while True:
            self.assertTrue(kanal.senden('zustand\n'))
            state = json.loads(process.stdout.readline())
            if state['schritt'] == 'Fenster aufbauen …':
                break
            self.assertLess(time.monotonic(), deadline, state)
            self.assertIsNone(child.poll())
            time.sleep(0.1)
        self.assertEqual(state['schritte'], ['Update laden …', 'Programmteile laden …', 'Fenster aufbauen …'])
        self.assertIn('Schritt 4 von 4', state['zaehler'])
        self.assertEqual(state['beobachtet'], child.pid)
        child.stdin.write(b'\n')
        child.stdin.flush()
        self.assertEqual(child.wait(10), 0)
        # vor_dialog wartete auf das Ende des Startbilds (über die geerbte PID).
        self.assertEqual(process.poll(), 0)
        kanal.schliessen()
        process.stdout.close()

    def test_own_start_screen_starts_and_finishes(self):
        kanal = startbild.starten(antworten=True)
        process = kanal.prozess
        self.addCleanup(lambda: process.poll() is None and process.kill())
        self.assertTrue(kanal.senden('zustand\n'))
        self.assertTrue(json.loads(process.stdout.readline())['sichtbar'])
        kanal.vor_dialog()
        self.assertEqual(process.poll(), 0)
        self.assertFalse(kanal.senden('lebt\n'))
        process.stdout.close()

    def test_write_errors_close_the_channel_silently(self):
        read, write = os.pipe()
        kanal = startbild.Kanal(write)
        os.close(read)
        self.assertFalse(kanal.senden('lebt\n'))
        self.assertFalse(kanal.offen)
        kanal.fertig()

    def test_full_pipe_does_not_block(self):
        read, write = os.pipe()
        self.addCleanup(os.close, read)
        kanal = startbild.Kanal(write)
        started = time.monotonic()
        while kanal.senden('lebt\n' * 100):
            self.assertLess(time.monotonic() - started, 5)
        self.assertFalse(kanal.offen)
        kanal.fertig()


def load_bootstrap():
    import importlib.util
    spec = importlib.util.spec_from_file_location('bootstrap_0500c', ROOT / 'scripts/bootstrap.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FakeChannel:
    def __init__(self):
        self.lines, self.finished = [], 0
        self.offen = True

    def senden(self, text):
        if not self.offen:
            return False
        self.lines.append(text)
        return True

    def schritt(self, key, text=None):
        self.lines.append(f'schritt {key}')

    def fertig(self):
        self.finished += 1
        self.offen = False

    def weitergeben(self):
        return {startbild.ENV_KANAL: '7', startbild.ENV_PID: '99'}, {'pass_fds': (7,)}


class BootstrapTests(unittest.TestCase):
    """Punkt 2: Startbild vor Update und Umgebung, nur bei bestehender Umgebung."""

    def setUp(self):
        import hashlib
        self.bootstrap = load_bootstrap()
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name)
        (self.root / 'requirements.lock').write_text('PySide6==6.10.3\n', encoding='utf-8')
        python = self.bootstrap.environment_python(self.root)
        python.parent.mkdir(parents=True)
        python.touch()
        packages = self.root / '.venv' / ('Lib/site-packages' if os.name == 'nt' else 'lib/python3.12/site-packages')
        (packages / 'PySide6').mkdir(parents=True)
        self.checksum = hashlib.sha256((self.root / 'requirements.lock').read_bytes()).hexdigest()
        (self.root / '.venv/.dependency-lock.sha256').write_text(self.checksum + '\n', encoding='ascii')

    def test_environment_ready_needs_pyside_and_current_lock(self):
        self.assertTrue(self.bootstrap.environment_ready(self.root))
        (self.root / 'requirements.lock').write_text('PySide6==6.11.0\n', encoding='utf-8')
        self.assertFalse(self.bootstrap.environment_ready(self.root))
        self.assertFalse(self.bootstrap.environment_ready(self.root / 'fehlt'))

    def open(self, argv):
        import argparse
        parser = argparse.ArgumentParser()
        for option in ('--update', '--no-update', '--prepare-only'):
            parser.add_argument(option, action='store_true')
        args, rest = parser.parse_known_args(argv)
        channel = FakeChannel()
        with unittest.mock.patch.object(startbild, 'starten', return_value=channel) as start:
            result = self.bootstrap.open_start_screen(self.root, args, rest)
        return result, start, channel

    def test_no_start_screen_for_testlauf_prepare_only_and_opt_out(self):
        for argv in (['--prepare-only'], ['--testlauf', 'plan.json'], ['--ohne-startbild']):
            result, start, _ = self.open(argv)
            self.assertIsNone(result, argv)
            start.assert_not_called()
        (self.root / '.venv/.dependency-lock.sha256').unlink()
        self.assertIsNone(self.open([])[0])

    def test_update_step_and_settings_folder(self):
        result, start, channel = self.open(['--update', '--settings', str(self.root / 'x/settings.json')])
        self.assertIs(result, channel)
        self.assertEqual(start.call_args.args[0], str((self.root / 'x').resolve()))
        self.assertEqual(channel.lines, [f'pid {os.getpid()}\n', 'schritt update'])
        self.assertEqual(self.open([])[2].lines[-1], 'schritt laden')

    def test_main_hands_channel_to_main_py_and_closes_before_pip(self):
        bootstrap = self.bootstrap
        channel = FakeChannel()
        completed = subprocess.CompletedProcess([], 0)
        patches = (unittest.mock.patch.object(bootstrap, 'ROOT', self.root),
                   unittest.mock.patch.object(bootstrap, 'open_start_screen', return_value=channel),
                   unittest.mock.patch.object(bootstrap, 'prepare_environment',
                                              return_value=bootstrap.environment_python(self.root)),
                   unittest.mock.patch.object(bootstrap, 'run_process', return_value=completed))
        import contextlib, io
        with contextlib.ExitStack() as stack, contextlib.redirect_stdout(io.StringIO()):
            for item in patches:
                stack.enter_context(item)
            run = bootstrap.run_process
            self.assertEqual(bootstrap.main([]), 0)
        environment = run.call_args.kwargs['env']
        self.assertEqual(environment[startbild.ENV_KANAL], '7')
        self.assertEqual(environment[startbild.ENV_PID], '99')
        self.assertTrue(environment[startbild.ENV_BOOTSTRAP_MS].isdigit())
        self.assertEqual(run.call_args.kwargs['pass_fds'], (7,))
        self.assertEqual(channel.finished, 1)
        # Update ändert die Paketliste: Startbild vor pip schließen, main.py ohne Kanal starten.
        channel = FakeChannel()

        def update(root):
            (self.root / 'requirements.lock').write_text('PySide6==6.11.0\n', encoding='utf-8')
            return 'updated'

        with contextlib.ExitStack() as stack, contextlib.redirect_stdout(io.StringIO()):
            for item in patches[:1] + patches[2:]:
                stack.enter_context(item)
            stack.enter_context(unittest.mock.patch.object(bootstrap, 'open_start_screen', return_value=channel))
            stack.enter_context(unittest.mock.patch.object(bootstrap, 'update_checkout', side_effect=update))
            run = bootstrap.run_process
            self.assertEqual(bootstrap.main(['--update']), 0)
        self.assertEqual(channel.finished, 1)
        self.assertNotIn('env', run.call_args.kwargs)


def run_main(folder, *extra, kanal=None):
    """main.py --startmessung mit eigenem Einstellungsordner; Kanal wie vom Bootstrap."""
    inherited, options = kanal.weitergeben() if kanal is not None else ({}, {})
    process = subprocess.Popen([sys.executable, str(ROOT / 'main.py'), '--settings', str(Path(folder) / 'settings.json'),
                                '--startmessung', *extra], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                               env={**environment(), **inherited}, cwd=ROOT, **options)
    return process


class HauptprozessSchritteTests(unittest.TestCase):
    """Punkt 3: Schritte aus main.py, fertig vor Dialog, Startzeiten."""

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        (Path(self.folder.name) / 'migration-0360.json').write_text('{}', encoding='utf-8')
        choose_german(self.folder.name)

    def bild(self):
        kanal = startbild.starten(Path(self.folder.name), antworten=True)
        process = kanal.prozess
        self.addCleanup(lambda: process.poll() is None and process.kill())
        self.addCleanup(process.stdout.close)
        self.addCleanup(kanal.schliessen)
        return kanal, process

    def test_main_reports_steps_finishes_and_stores_durations(self):
        kanal, bild = self.bild()
        main = run_main(self.folder.name, kanal=kanal)
        lines = main.communicate(timeout=120)[0].decode().strip().splitlines()
        # Runde Q-c1 (1): erste Zeile ist die eigene Prozessnummer.
        self.assertEqual(json.loads(lines[0]), {'pid': main.pid})
        output = json.loads(lines[-1])
        self.assertEqual(main.returncode, 0)
        ready = output['app_ready']
        self.assertTrue(ready['startbild'])
        self.assertEqual(set(ready), {'imports_ms', 'aufbau_ms', 'elapsed_ms', 'startbild'})
        self.assertLess(ready['imports_ms'], ready['elapsed_ms'])
        self.assertEqual(set(output['schritte']), {'laden', 'einstellungen', 'fenster'})
        self.assertEqual(bild.wait(5), 0)
        closed = time.perf_counter()
        self.assertLess(closed - output['fertig_um'], 2)
        zeiten = startbild.zeiten_lesen(self.folder.name)
        self.assertEqual(set(zeiten['schritte']), {'laden', 'einstellungen', 'fenster'})

    def test_step_texts_seen_by_the_start_screen(self):
        kanal, bild = self.bild()
        # Zeilen von main.py mitlesen und ohne „pid“ und „fertig“ weiterreichen, damit das
        # Startbild danach noch abgefragt werden kann.
        read, write = os.pipe()
        proxy = startbild.Kanal(write)
        inherited, options = proxy.weitergeben()
        main = subprocess.Popen([sys.executable, str(ROOT / 'main.py'), '--settings',
                                 str(Path(self.folder.name) / 'settings.json'), '--startmessung'],
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env={**environment(), **inherited},
                                cwd=ROOT, **options)
        proxy.schliessen()
        lines = []
        with os.fdopen(read, 'rb') as source:
            for raw in source:
                line = raw.decode('utf-8').rstrip('\n')
                lines.append(line)
                if line != 'fertig' and not line.startswith('pid '):
                    kanal.senden(raw.decode('utf-8'))
        main.communicate(timeout=120)
        # Der Kanal trägt Schlüssel; das Startbild zeigt sie in der Oberflächensprache.
        steps = [line.split(' ')[1:] for line in lines if line.startswith('schritt ')]
        self.assertEqual(steps, [['laden'], ['einstellungen', 'einstellungen'], ['fenster', 'fenster']])
        self.assertEqual(lines[0], f'pid {main.pid}')
        self.assertEqual(lines[1], 'version ' + __import__('document_search').__version__)
        self.assertEqual(lines[-1], 'fertig')
        kanal.senden('zustand\n')
        state = json.loads(bild.stdout.readline())
        self.assertEqual(state['schritte'], ['Programmteile laden …', 'Einstellungen lesen …', 'Fenster aufbauen …'])

    def test_migration_dialog_comes_after_the_start_screen_closed(self):
        kanal, bild = self.bild()
        self.assert_migration_dialog_follows(kanal, bild)

    def test_migration_dialog_waits_when_the_start_screen_acknowledges_slowly(self):
        kanal, bild = self.delayed_splash(1.25)
        self.assert_migration_dialog_follows(kanal, bild)

    def test_migration_dialog_follows_forced_start_screen_shutdown(self):
        kanal, bild = self.delayed_splash(60)
        self.assert_migration_dialog_follows(kanal, bild)
        self.assertNotEqual(bild.returncode, 0)

    def test_own_unresponsive_start_screen_is_stopped(self):
        kanal, bild = self.delayed_splash(60)
        self.assertTrue(kanal.vor_dialog(warten_s=0))
        self.assertIsNotNone(bild.poll())
        self.assertNotEqual(bild.returncode, 0)

    def delayed_splash(self, seconds):
        child = (
            "import sys, time\n"
            "for line in sys.stdin:\n"
            "    if line.strip() == 'fertig':\n"
            "        time.sleep(float(sys.argv[1]))\n"
            "        break\n"
        )
        read, write = os.pipe()
        try:
            bild = subprocess.Popen([sys.executable, '-c', child, str(seconds)], stdin=read, env=environment())
        finally:
            os.close(read)
        kanal = startbild.Kanal(write, prozess=bild)
        self.addCleanup(kanal.schliessen)
        self.addCleanup(self.stop_process, bild)
        return kanal, bild

    @staticmethod
    def stop_process(process):
        if process.poll() is None:
            process.kill()
        process.wait(10)

    def assert_migration_dialog_follows(self, kanal, bild):
        (Path(self.folder.name) / 'migration-0360.json').unlink()
        (Path(self.folder.name) / 'pdf-audit.sqlite').write_bytes(b'kein sqlite' * 100)
        main = run_main(self.folder.name, kanal=kanal)
        self.addCleanup(main.stdout.close)
        self.addCleanup(self.stop_process, main)
        self.assertEqual(set(json.loads(main.stdout.readline())), {'pid'})
        line = main.stdout.readline()
        self.assertTrue(line, 'Migration dialog was not reported.')
        output = json.loads(line)
        self.assertEqual(output['dialog'], 'Altdaten übernehmen')
        self.assertIs(output['startbild_zu'], True)
        self.assertIsNotNone(bild.poll(), 'Startbild noch offen, als der Dialog kam.')


class LebenszeichenTests(unittest.TestCase):
    """Punkt 4: „lebt“ nur bei Bewegung des beobachteten Threads, ohne Protokoll, ohne Warten."""

    def setUp(self):
        self.patch = unittest.mock.patch.object(startbild.Lebenszeichen, 'TAKT_S', 0.05)
        self.patch.start()
        self.addCleanup(self.patch.stop)

    def channel(self):
        import threading
        read, write = os.pipe()
        os.set_blocking(read, False)
        self.addCleanup(os.close, read)
        kanal = startbild.Kanal(write)
        return kanal, read, threading

    def lines(self, read):
        try:
            return os.read(read, 65536).decode().split()
        except BlockingIOError:
            return []

    def test_beats_only_while_watched_thread_moves(self):
        from document_search import diagnostics
        kanal, read, threading = self.channel()
        moving, stop = threading.Event(), threading.Event()

        def worker():
            moving.wait()
            while not stop.is_set():
                sum(range(200))

        thread = threading.Thread(target=worker, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 2)
        self.addCleanup(moving.set)
        self.addCleanup(stop.set)
        records = []
        diagnostics.add_listener(records.append)
        self.addCleanup(diagnostics.remove_listener, records.append)
        beat = startbild.Lebenszeichen(kanal, thread.ident)
        beat.start()
        self.addCleanup(beat.join, 2)
        self.addCleanup(kanal.fertig)
        time.sleep(0.4)
        self.lines(read)
        time.sleep(0.45)
        self.assertEqual(self.lines(read), [])
        moving.set()
        time.sleep(0.5)
        self.assertIn('lebt', self.lines(read))
        kanal.fertig()
        beat.join(2)
        self.assertFalse(beat.is_alive())
        # A heartbeat can arrive after the previous read and before closing.
        # The close message must be last once the heartbeat thread has stopped.
        remaining = self.lines(read)
        self.assertEqual(remaining[-1:], ['fertig'])
        self.assertTrue(all(message == 'lebt' for message in remaining[:-1]), remaining)
        self.assertEqual(records, [])

    def test_thread_ends_silently_when_start_screen_is_gone(self):
        read, write = os.pipe()
        kanal = startbild.Kanal(write)
        os.close(read)
        beat = startbild.Lebenszeichen(kanal)
        beat.start()
        deadline = time.monotonic() + 3
        while beat.is_alive() and time.monotonic() < deadline:
            sum(range(1000))  # der Hauptthread bewegt sich: der Thread will „lebt“ senden
        self.assertFalse(beat.is_alive())
        self.assertFalse(kanal.offen)


class DauerzeichenTests(unittest.TestCase):
    """Runde Q-c1 (3): Bootstrap sendet „lebt“, solange git oder pip laufen."""

    def test_beats_every_tick_while_waiting_and_keeps_pipe(self):
        read, write = os.pipe()
        os.set_blocking(read, False)
        self.addCleanup(os.close, read)
        kanal = startbild.Kanal(write)
        with unittest.mock.patch.object(startbild.Dauerzeichen, 'TAKT_S', 0.05):
            with startbild.lebend(kanal):
                time.sleep(0.3)  # Hauptthread steht wie in subprocess.run
        beats = os.read(read, 65536).decode().split()
        self.assertGreaterEqual(beats.count('lebt'), 4)
        self.assertTrue(kanal.offen)
        kanal.fertig()
        with startbild.lebend(None):
            pass

    def test_enter_and_exit_with_fake_channel(self):
        """Runde Q-c2: Verlassen von ``lebend`` darf nicht scheitern (3.12: ``join`` → ``Thread._stop``)."""
        class Kanal:
            offen = True

            def __init__(self):
                self.lebt = 0

            def senden(self, text):
                self.lebt += text == 'lebt\n'
                return True

        kanal = Kanal()
        with unittest.mock.patch.object(startbild.Dauerzeichen, 'TAKT_S', 0.05):
            with startbild.lebend(kanal) as zeichen:
                time.sleep(0.12)
        self.assertGreaterEqual(kanal.lebt, 1)
        self.assertFalse(zeichen.is_alive())

    def test_no_instance_attribute_shadows_thread_names(self):
        """Runde Q-c2: Wache auch unter 3.13 – kein eigenes Attribut mit einem Namen aus ``threading.Thread``."""
        import threading
        # 3.13 kennt ``_stop`` nicht mehr; die Namen aus 3.11/3.12 halten die Wache dort scharf.
        aeltere = {'_stop', '_wait_for_tstate_lock', '_set_tstate_lock', '_reset_internal_locks',
                   '_after_fork', '_tstate_lock', '_is_stopped', '_handle'}
        bekannt = set(dir(threading.Thread)) | aeltere
        eigen_von_thread = set(vars(threading.Thread()))
        for thread in (startbild.Dauerzeichen(object()), startbild.Lebenszeichen(unittest.mock.Mock())):
            with self.subTest(klasse=type(thread).__name__):
                verdeckt = sorted((set(vars(thread)) - eigen_von_thread) & bekannt)
                self.assertEqual(verdeckt, [])

    def test_bootstrap_wraps_update_and_environment(self):
        bootstrap = load_bootstrap()
        calls = []

        class Recorder:
            def __init__(self, channel):
                self.channel = channel

            def __enter__(self):
                calls.append('an')

            def __exit__(self, *_):
                calls.append('aus')

        channel = FakeChannel()
        import contextlib, io
        with contextlib.ExitStack() as stack, contextlib.redirect_stdout(io.StringIO()):
            stack.enter_context(unittest.mock.patch.object(startbild, 'lebend', Recorder))
            stack.enter_context(unittest.mock.patch.object(bootstrap, 'open_start_screen', return_value=channel))
            stack.enter_context(unittest.mock.patch.object(bootstrap, 'environment_ready', return_value=True))
            stack.enter_context(unittest.mock.patch.object(
                bootstrap, 'update_checkout', side_effect=lambda root: calls.append('git') or 'current'))
            stack.enter_context(unittest.mock.patch.object(
                bootstrap, 'prepare_environment', side_effect=lambda root, updated: calls.append('pip') or Path('py')))
            stack.enter_context(unittest.mock.patch.object(bootstrap, 'run_process',
                                                           return_value=subprocess.CompletedProcess([], 0)))
            self.assertEqual(bootstrap.main(['--update']), 0)
        self.assertEqual(calls, ['an', 'git', 'aus', 'an', 'pip', 'aus'])


class UpdateFallTests(unittest.TestCase):
    """Runde Q-c2: ``update_case`` liest stderr des Bootstraps mit und meldet den Exitcode."""

    ABSTURZ = (
        "import json, sys\n"
        "print(json.dumps({'stellung': {'umgebung': 'gestellt', 'update_s': 0}}), flush=True)\n"
        "print(json.dumps({'zaehler': 'Schritt 1 von 4', 'schritt': 'Update laden …',"
        " 'schritte': ['Update laden …'], 'keine_rueckmeldung': False}), flush=True)\n"
        "for index in range(5000):\n"
        "    sys.stderr.write(f'Zeile {index}\\n')\n"  # mehr als ein Pipe-Puffer
        "sys.stderr.write('x' * 400 + '\\n')\n"
        "sys.stderr.write(\"TypeError: 'Event' object is not callable\\n\")\n"
        "sys.exit(1)\n")

    def test_nonzero_exit_reports_code_and_stderr_tail(self):
        from document_search import console_process, testlauf_startbild

        original = console_process.popen

        def popen(command, *args, **options):
            return original([sys.executable, '-c', self.ABSTURZ], *args, **options)

        class Runner:
            extra = {}

        runner = Runner()
        with unittest.mock.patch.object(testlauf_startbild.console_process, 'popen', popen):
            with self.assertRaises(AssertionError) as raised:
                testlauf_startbild.update_case(runner, {'fall': 'update_lang', 'update_dauer_s': 0})
        self.assertEqual(str(raised.exception),
                         "Bootstrap endete mit Exitcode 1: TypeError: 'Event' object is not callable")
        self.assertEqual(runner.extra['exitcode'], 1)
        tail = runner.extra['stderr_ende']
        self.assertEqual(len(tail), 20)
        self.assertEqual(tail[-2], 'x' * 300)
        self.assertEqual(tail[0], 'Zeile 4982')

    OHNE_STDERR = (
        "import json, sys\n"
        "print(json.dumps({'stellung': {'umgebung': 'gestellt', 'update_s': 0}}), flush=True)\n"
        "print(json.dumps({'zaehler': 'Schritt 1 von 4', 'schritt': 'Update laden …',"
        " 'schritte': ['Update laden …'], 'keine_rueckmeldung': False}), flush=True)\n"
        "for index in range(30):\n"
        "    print(f'Text {index}', flush=True)\n"
        "print('y' * 400, flush=True)\n"
        "print('Document Search for Synology wird gestartet …', flush=True)\n"
        "print(json.dumps({'bootstrap_ende': {'exitcode': 3221225477}}), flush=True)\n"
        "sys.exit(1)\n")

    def test_non_json_stdout_lines_land_in_stdout_ende(self):
        """Runde Q-c3: Nicht-JSON-Zeilen des Bootstraps; ohne stderr nennt der Fehler die letzte stdout-Zeile."""
        from document_search import console_process, testlauf_startbild

        original = console_process.popen

        def popen(command, *args, **options):
            return original([sys.executable, '-c', self.OHNE_STDERR], *args, **options)

        class Runner:
            extra = {}

        runner = Runner()
        with unittest.mock.patch.object(testlauf_startbild.console_process, 'popen', popen):
            with self.assertRaises(AssertionError) as raised:
                testlauf_startbild.update_case(runner, {'fall': 'update_lang', 'update_dauer_s': 0})
        self.assertEqual(str(raised.exception), 'Bootstrap endete mit Exitcode 1: '
                         'Document Search for Synology wird gestartet … (main.py: 0xC0000005)')
        self.assertEqual(runner.extra['stderr_ende'], [])
        tail = runner.extra['stdout_ende']
        self.assertEqual(len(tail), 20)
        self.assertEqual(tail[0], 'Text 12')
        self.assertEqual(tail[-2], 'y' * 300)
        self.assertEqual(tail[-1], 'Document Search for Synology wird gestartet …')
        self.assertFalse(any(line.startswith('{') for line in tail))
        self.assertEqual(runner.extra['exitcode_main'], 3221225477)


class StartmessungAbsturzTests(unittest.TestCase):
    """Runde A, Punkt 5: ``faulthandler`` und Wegmarken von ``main.py --startmessung`` im Berichtsordner."""

    ABSTURZ_NACH_FENSTER = (
        "import faulthandler, json, os, sys\n"
        "print(json.dumps({'zaehler': 'Schritt 1 von 4', 'schritt': 'Update laden …',"
        " 'schritte': ['Update laden …'], 'keine_rueckmeldung': False}), flush=True)\n"
        "protokoll = open(os.environ['SDS_STARTMESSUNG_PROTOKOLL'], 'w', encoding='utf-8')\n"
        "faulthandler.enable(protokoll)\n"
        "protokoll.write('12 ms: Fenster sichtbar\\n'); protokoll.flush()\n"
        "faulthandler._sigsegv()\n")

    def test_update_case_keeps_the_end_of_the_crash_file(self):
        import tempfile
        from pathlib import Path

        from document_search import console_process, testlauf_startbild

        original = console_process.popen

        def popen(command, *args, **options):
            return original([sys.executable, '-c', self.ABSTURZ_NACH_FENSTER], *args, **options)

        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)

        class Runner:
            extra = {}
            directory = Path(folder.name)

        runner = Runner()
        with unittest.mock.patch.object(testlauf_startbild.console_process, 'popen', popen):
            with self.assertRaises(AssertionError):
                testlauf_startbild.update_case(runner, {'fall': 'update_lang', 'update_dauer_s': 0})
        tail = runner.extra['faulthandler_ende']
        self.assertEqual(tail[0], '12 ms: Fenster sichtbar')
        self.assertTrue(any('Fatal Python error' in line for line in tail), tail)
        self.assertTrue((Path(folder.name) / 'startmessung-update_lang.txt').exists())

    def test_main_writes_waypoints_and_ends_cleanly(self):
        import os
        import subprocess
        import tempfile
        from pathlib import Path

        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'bericht' / 'startmessung.txt'
            env = dict(os.environ, QT_QPA_PLATFORM='offscreen', SDS_STARTMESSUNG_PROTOKOLL=str(path))
            done = subprocess.run([sys.executable, str(root / 'main.py'), '--settings',
                                   str(Path(folder) / 'settings.json'), '--startmessung'],
                                  cwd=root, env=env, capture_output=True, text=True, timeout=120)
            self.assertEqual(done.returncode, 0, done.stderr[-2000:])
            marks = [line.split(': ', 1)[1] for line in path.read_text(encoding='utf-8').splitlines()]
        expected_end = 'Ende über TerminateProcess' if os.name == 'nt' else 'Ende über os._exit'
        self.assertEqual(marks, ['Start', 'Fenster wird gebaut', 'Fenster sichtbar', expected_end])


class StartmessungTests(unittest.TestCase):
    """Punkt 5: app_ready und search_ready, Felder im Protokoll."""

    def events(self):
        from document_search import diagnostics
        records = []
        diagnostics.add_listener(records.append)
        self.addCleanup(diagnostics.remove_listener, records.append)
        return records

    def test_app_ready_fields_pass_the_allowlist(self):
        from document_search import startup_clock
        records = self.events()
        started = time.perf_counter()
        with unittest.mock.patch.dict(os.environ, {startup_clock.ENV_BOOTSTRAP_MS: '812'}):
            values = startup_clock.app_ready(imports_finished_at=startup_clock.STARTED_AT + 0.25,
                                             window_started_at=started, startbild=True)
            self.assertNotIn(startup_clock.ENV_BOOTSTRAP_MS, os.environ)
        self.assertEqual(startup_clock.ENV_BOOTSTRAP_MS, startbild.ENV_BOOTSTRAP_MS)
        record = records[-1]
        self.assertEqual(record['event'], 'app_ready')
        self.assertEqual(record['imports_ms'], 250.0)
        self.assertEqual(record['bootstrap_ms'], 812)
        self.assertIs(record['startbild'], True)
        for key in ('aufbau_ms', 'elapsed_ms'):
            self.assertEqual(record[key], values[key])
        self.assertGreaterEqual(record['elapsed_ms'], record['aufbau_ms'])

    def test_search_ready_once(self):
        from PySide6.QtCore import QObject, Signal
        from document_search import startup_clock

        class Source(QObject):
            checked = Signal()

        source = Source()
        records = self.events()
        startup_clock.watch_search_ready(source.checked)
        source.checked.emit()
        source.checked.emit()
        ready = [row for row in records if row['event'] == 'search_ready']
        self.assertEqual(len(ready), 1)
        self.assertGreater(ready[0]['elapsed_ms'], 0)


class StartbildArgumenteTests(unittest.TestCase):
    def test_wanted_only_for_normal_window_start(self):
        self.assertTrue(startbild.gewuenscht([]))
        self.assertTrue(startbild.gewuenscht(['--demo', '--settings', 'x.json']))
        for option in ('--testlauf', '--ohne-startbild', '--self-test', '--prepare-only', '--testlauf=plan.json'):
            self.assertFalse(startbild.gewuenscht([option]), option)

    def test_settings_folder_and_command(self):
        folder = str(Path('x/settings.json').resolve().parent)
        self.assertEqual(startbild.einstellungsordner(['--settings', 'x/settings.json']), folder)
        self.assertEqual(startbild.einstellungsordner(['--settings=x/settings.json']), folder)
        self.assertIsNone(startbild.einstellungsordner(['--demo']))
        self.assertEqual(startbild.befehl(executable='py')[1:], [str(ROOT / 'main.py'), '--startbild', '-'])
        self.assertEqual(startbild.befehl('C:/x', executable='py')[-1], 'C:/x')

    def test_start_times_round_trip_and_ignore_garbage(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(startbild.erwartet(startbild.zeiten_lesen(folder), 'laden'), 3.0)
            startbild.zeiten_schreiben(folder, '0.44.0', {'laden': 1.25, 'fremd': 4})
            startbild.zeiten_schreiben(folder, '0.44.0', {'fenster': 2})
            zeiten = startbild.zeiten_lesen(folder)
            self.assertEqual(zeiten, {'version': '0.44.0', 'schritte': {'laden': 1.25, 'fenster': 2.0}})
            (Path(folder) / startbild.ZEITEN_DATEI).write_text('[1]', encoding='utf-8')
            self.assertEqual(startbild.zeiten_lesen(folder), {})


if __name__ == '__main__':
    unittest.main()
