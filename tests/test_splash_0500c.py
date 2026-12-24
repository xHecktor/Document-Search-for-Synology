"""Splash screen process, channel, sign of life, startup measurement."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
import unittest.mock

from document_search import splash
from document_search.config import legacy_names

ROOT = Path(__file__).resolve().parents[1]


def environment():
    return dict(os.environ, QT_QPA_PLATFORM=os.environ.get('QT_QPA_PLATFORM', 'offscreen'))


def choose_german(folder):
    """The start screen reads the language from the settings; the references are German on every system."""
    (Path(folder) / 'settings.json').write_text('{"ui_language": "de"}', encoding='utf-8')


class SplashProcess:
    """Splash screen process with a channel of its own (like the bootstrap)."""

    def __init__(self, folder=None):
        self.own = tempfile.TemporaryDirectory() if folder is None else None
        folder = self.own.name if self.own else folder
        choose_german(folder)
        self.process = subprocess.Popen(splash.splash_command(folder), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        cwd=ROOT, env=environment())

    def send(self, *lines):
        self.process.stdin.write(''.join(line + '\n' for line in lines).encode('utf-8'))
        self.process.stdin.flush()

    def state(self):
        self.send('state')
        line = self.process.stdout.readline()
        if not line:
            raise AssertionError('The splash screen does not respond.')
        return json.loads(line)

    def end(self, timeout=5):
        return self.process.wait(timeout)

    def close(self):
        if self.process.poll() is None:
            self.process.kill()
        self.process.wait(5)
        if self.own:
            self.own.cleanup()
        for stream in (self.process.stdin, self.process.stdout):
            try:
                stream.close()
            except OSError:
                pass


class SplashProcessTests(unittest.TestCase):
    def test_start_screen_uses_the_language_chosen_in_the_settings(self):
        from document_search.i18n_language import saved_preference

        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.assertEqual(saved_preference(folder), 'auto')
        for text, language in (('{', 'auto'), ('[]', 'auto'), ('{"ui_language": "fr"}', 'auto'), ('{"ui_language": "en"}', 'en')):
            (Path(folder) / 'settings.json').write_text(text, encoding='utf-8')
            self.assertEqual(saved_preference(folder), language)
        channel = splash.start_splash(Path(folder), answers=True)
        self.addCleanup(channel.close)
        self.addCleanup(channel.process.stdout.close)
        self.addCleanup(lambda: channel.process.poll() is None and channel.process.kill())
        channel.step('load')
        channel.send('state\n')
        state = json.loads(channel.process.stdout.readline())
        self.assertEqual(state['title'], 'Starting Document Search for Synology')

    def splash_process(self, folder=None):
        result = SplashProcess(folder)
        self.addCleanup(result.close)
        return result

    def test_steps_version_and_finish(self):
        splash_process = self.splash_process()
        splash_process.send(f'pid {os.getpid()}', 'version 0.44.0', 'step load')
        state = splash_process.state()
        self.assertTrue(state['visible'])
        self.assertEqual(state['title'], 'Document Search for Synology wird gestartet')
        self.assertEqual(state['version'], 'Version 0.44.0')
        self.assertEqual(state['step'], 'Programmteile laden …')
        self.assertIn('Schritt 1 von 3', state['counter'])
        self.assertEqual(state['hint'], 'Anmeldung und Prüfungen laufen danach im Hintergrund weiter; '
                                            'suchen kannst du, sobald das Fenster offen ist.')
        self.assertEqual(state['geometry'][2:], [460, 250])
        # Repeated or earlier steps change nothing. Texts of older senders (no text key) appear unchanged.
        splash_process.send('step settings Einstellungen lesen …', 'step load',
                  'step window window')
        state = splash_process.state()
        self.assertEqual(state['steps'], ['Programmteile laden …', 'Einstellungen lesen …', 'Fenster aufbauen …'])
        self.assertIn('Schritt 3 von 3', state['counter'])
        started = time.perf_counter()
        splash_process.send('done')
        self.assertEqual(splash_process.end(), 0)
        self.assertLess(time.perf_counter() - started, 2)

    def test_update_step_counts_and_new_version_shows_state_c(self):
        with tempfile.TemporaryDirectory() as folder:
            splash.write_times(folder, '0.43.9', {'load': 2.0})
            splash_process = self.splash_process(folder)
            splash_process.send('step update', 'version 0.44.0')
            state = splash_process.state()
            self.assertIn('Schritt 1 von 4', state['counter'])
            self.assertEqual(state['version'], 'Version 0.44.0 · neu installiert')
            self.assertEqual(state['hint'], 'Der erste Start nach einem Update dauert einmalig länger.')
            splash_process.send('step settings take_over')
            self.assertIn('Schritt 3 von 4', splash_process.state()['counter'])
            splash_process.send('done')
            self.assertEqual(splash_process.end(), 0)

    def test_ends_when_channel_closes(self):
        splash_process = self.splash_process()
        splash_process.send('step load')
        splash_process.state()
        splash_process.process.stdin.close()
        self.assertEqual(splash_process.end(), 0)

    def test_ends_when_watched_process_ends_although_channel_stays_open(self):
        sleeper = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])
        self.addCleanup(lambda: sleeper.poll() is None and sleeper.kill())
        splash_process = self.splash_process()
        splash_process.send(f'pid {sleeper.pid}', 'step load')
        self.assertEqual(splash_process.state()['watched'], sleeper.pid)
        sleeper.kill()
        sleeper.wait()
        started = time.perf_counter()
        self.assertEqual(splash_process.end(), 0)
        self.assertLess(time.perf_counter() - started, 2)

    def test_picture_is_saved_on_request(self):
        with tempfile.TemporaryDirectory() as folder:
            splash_process = self.splash_process()
            splash_process.send('step load')
            target = Path(folder) / 'a.png'
            splash_process.send(f'image {target}')
            self.assertEqual(json.loads(splash_process.process.stdout.readline())['image'], 'a.png')
            self.assertGreater(target.stat().st_size, 0)
            splash_process.send('done')
            splash_process.end()

    def test_unknown_channel_is_rejected(self):
        result = subprocess.run([sys.executable, str(ROOT / 'main.py'), '--splash', 'datei'], cwd=ROOT,
                                env=environment(), capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 2)

    def test_process_loads_only_qt_widgets_and_kit(self):
        probe = ('import sys; import document_search.ui.splash_window, document_search.ui.kit; '
                 'print("\\n".join(sorted(sys.modules)))')
        modules = subprocess.run([sys.executable, '-c', probe], cwd=ROOT, env=environment(), capture_output=True,
                                 text=True, timeout=30, check=True).stdout.split()
        own = [name for name in modules if name.startswith('document_search')]
        self.assertTrue(all(name in ('document_search', 'document_search.ui', 'document_search.splash',
                                     'document_search.ui.splash_window', 'document_search.i18n_language',
                                     'document_search.config', 'document_search.config.legacy_names')
                            or name.startswith('document_search.ui.kit')
                            for name in own), own)
        qt = {name for name in modules if name.startswith('PySide6.Qt')}
        self.assertEqual(qt, {'PySide6.QtCore', 'PySide6.QtGui', 'PySide6.QtWidgets'})


CHILD = """
import os, sys
sys.path.insert(0, sys.argv[1])
from document_search import splash
channel = splash.from_environment()
assert splash.ENV_CHANNEL not in os.environ and splash.ENV_PID not in os.environ
assert channel is not None and channel.splash_pid == int(sys.argv[2])
channel.send(f'pid {os.getpid()}\\nversion 0.44.0\\nstep load load\\n')
channel.step('window')
sys.stdin.readline()
channel.before_dialog()
"""


class ChannelTests(unittest.TestCase):
    """Pass the channel from the bootstrap on to main.py, start the splash screen itself."""

    def test_channel_is_inherited_like_from_bootstrap(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        choose_german(folder)
        channel = splash.start_splash(Path(folder), answers=True)
        self.assertIsNotNone(channel)
        process = channel.process
        self.addCleanup(lambda: process.poll() is None and process.kill())
        channel.step('update')
        inherited, options = channel.hand_over()
        child = subprocess.Popen([sys.executable, '-c', CHILD, str(ROOT), str(process.pid)], stdin=subprocess.PIPE,
                                 env={**environment(), **inherited}, **options)
        self.addCleanup(lambda: child.poll() is None and child.kill())
        # The own end stays open (queries as in the test run); the child writes through the inherited one.
        deadline = time.monotonic() + 15
        while True:
            self.assertTrue(channel.send('state\n'))
            state = json.loads(process.stdout.readline())
            if state['step'] == 'Fenster aufbauen …':
                break
            self.assertLess(time.monotonic(), deadline, state)
            self.assertIsNone(child.poll())
            time.sleep(0.1)
        self.assertEqual(state['steps'], ['Update laden …', 'Programmteile laden …', 'Fenster aufbauen …'])
        self.assertIn('Schritt 4 von 4', state['counter'])
        self.assertEqual(state['watched'], child.pid)
        child.stdin.write(b'\n')
        child.stdin.flush()
        self.assertEqual(child.wait(10), 0)
        # before_dialog waited for the end of the splash screen (through the inherited PID).
        self.assertEqual(process.poll(), 0)
        channel.close()
        process.stdout.close()

    def test_own_start_screen_starts_and_finishes(self):
        channel = splash.start_splash(answers=True)
        process = channel.process
        self.addCleanup(lambda: process.poll() is None and process.kill())
        self.assertTrue(channel.send('state\n'))
        self.assertTrue(json.loads(process.stdout.readline())['visible'])
        channel.before_dialog()
        self.assertEqual(process.poll(), 0)
        self.assertFalse(channel.send('alive\n'))
        process.stdout.close()

    def test_write_errors_close_the_channel_silently(self):
        read, write = os.pipe()
        channel = splash.Channel(write)
        os.close(read)
        self.assertFalse(channel.send('alive\n'))
        self.assertFalse(channel.is_open)
        channel.done()

    def test_full_pipe_does_not_block(self):
        read, write = os.pipe()
        self.addCleanup(os.close, read)
        channel = splash.Channel(write)
        started = time.monotonic()
        while channel.send('alive\n' * 100):
            self.assertLess(time.monotonic() - started, 5)
        self.assertFalse(channel.is_open)
        channel.done()


def load_bootstrap():
    import importlib.util
    spec = importlib.util.spec_from_file_location('bootstrap_0500c', ROOT / 'scripts/bootstrap.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FakeChannel:
    def __init__(self):
        self.lines, self.finished = [], 0
        self.is_open = True

    def send(self, text):
        if not self.is_open:
            return False
        self.lines.append(text)
        return True

    def step(self, key, text=None):
        self.lines.append(f'step {key}')

    def done(self):
        self.finished += 1
        self.is_open = False

    def hand_over(self):
        return {splash.ENV_CHANNEL: '7', splash.ENV_PID: '99'}, {'pass_fds': (7,)}


class BootstrapTests(unittest.TestCase):
    """Splash screen before the update and the environment, only when the environment exists."""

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
        with unittest.mock.patch.object(splash, 'start_splash', return_value=channel) as start:
            result = self.bootstrap.open_start_screen(self.root, args, rest)
        return result, start, channel

    def test_no_start_screen_for_testlauf_prepare_only_and_opt_out(self):
        for argv in (['--prepare-only'], ['--testlauf', 'plan.json'], ['--no-splash']):
            result, start, _ = self.open(argv)
            self.assertIsNone(result, argv)
            start.assert_not_called()
        (self.root / '.venv/.dependency-lock.sha256').unlink()
        self.assertIsNone(self.open([])[0])

    def test_update_step_and_settings_folder(self):
        result, start, channel = self.open(['--update', '--settings', str(self.root / 'x/settings.json')])
        self.assertIs(result, channel)
        self.assertEqual(start.call_args.args[0], str((self.root / 'x').resolve()))
        self.assertEqual(channel.lines, [f'pid {os.getpid()}\n', 'step update'])
        self.assertEqual(self.open([])[2].lines[-1], 'step load')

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
        self.assertEqual(environment[splash.ENV_CHANNEL], '7')
        self.assertEqual(environment[splash.ENV_PID], '99')
        self.assertTrue(environment[splash.ENV_BOOTSTRAP_MS].isdigit())
        self.assertEqual(run.call_args.kwargs['pass_fds'], (7,))
        self.assertEqual(channel.finished, 1)
        # The update changes the package list: close the splash screen before pip, start main.py without a channel.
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


def run_main(folder, *extra, channel=None):
    """main.py --measure-start with a settings folder of its own; channel as from the bootstrap."""
    inherited, options = channel.hand_over() if channel is not None else ({}, {})
    process = subprocess.Popen([sys.executable, str(ROOT / 'main.py'), '--settings', str(Path(folder) / 'settings.json'),
                                '--measure-start', *extra], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                               env={**environment(), **inherited}, cwd=ROOT, **options)
    return process


class MainProcessStepsTests(unittest.TestCase):
    """Steps from main.py, finished before a dialog, startup times."""

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        (Path(self.folder.name) / 'migration-0360.json').write_text('{}', encoding='utf-8')
        choose_german(self.folder.name)

    def splash_process(self):
        channel = splash.start_splash(Path(self.folder.name), answers=True)
        process = channel.process
        self.addCleanup(lambda: process.poll() is None and process.kill())
        self.addCleanup(process.stdout.close)
        self.addCleanup(channel.close)
        return channel, process

    def test_main_reports_steps_finishes_and_stores_durations(self):
        channel, splash_process = self.splash_process()
        main = run_main(self.folder.name, channel=channel)
        lines = main.communicate(timeout=120)[0].decode().strip().splitlines()
        # The first line is its own process number.
        self.assertEqual(json.loads(lines[0]), {'pid': main.pid})
        output = json.loads(lines[-1])
        self.assertEqual(main.returncode, 0)
        ready = output['app_ready']
        self.assertTrue(ready['splash'])
        self.assertEqual(set(ready), {'imports_ms', 'aufbau_ms', 'elapsed_ms', 'splash'})
        self.assertLess(ready['imports_ms'], ready['elapsed_ms'])
        self.assertEqual(set(output['steps']), {'load', 'settings', 'window'})
        self.assertEqual(splash_process.wait(5), 0)
        closed = time.perf_counter()
        self.assertLess(closed - output['done_at'], 2)
        times = splash.read_times(self.folder.name)
        self.assertEqual(set(times['steps']), {'load', 'settings', 'window'})

    def test_step_texts_seen_by_the_start_screen(self):
        channel, splash_process = self.splash_process()
        # Read the lines of main.py too and pass them on without “pid” and “done”, so that the splash screen can still
        # be queried afterwards.
        read, write = os.pipe()
        proxy = splash.Channel(write)
        inherited, options = proxy.hand_over()
        main = subprocess.Popen([sys.executable, str(ROOT / 'main.py'), '--settings',
                                 str(Path(self.folder.name) / 'settings.json'), '--measure-start'],
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env={**environment(), **inherited},
                                cwd=ROOT, **options)
        proxy.close()
        lines = []
        with os.fdopen(read, 'rb') as source:
            for raw in source:
                line = raw.decode('utf-8').rstrip('\n')
                lines.append(line)
                if line != 'done' and not line.startswith('pid '):
                    channel.send(raw.decode('utf-8'))
        main.communicate(timeout=120)
        # The channel carries keys; the splash screen shows them in the interface language.
        steps = [line.split(' ')[1:] for line in lines if line.startswith('step ')]
        self.assertEqual(steps, [['load'], ['settings', 'settings'], ['window', 'window']])
        self.assertEqual(lines[0], f'pid {main.pid}')
        self.assertEqual(lines[1], 'version ' + __import__('document_search').__version__)
        self.assertEqual(lines[-1], 'done')
        channel.send('state\n')
        state = json.loads(splash_process.stdout.readline())
        self.assertEqual(state['steps'], ['Programmteile laden …', 'Einstellungen lesen …', 'Fenster aufbauen …'])

    def test_migration_dialog_comes_after_the_start_screen_closed(self):
        channel, splash_process = self.splash_process()
        self.assert_migration_dialog_follows(channel, splash_process)

    def test_migration_dialog_waits_when_the_start_screen_acknowledges_slowly(self):
        channel, splash_process = self.delayed_splash(1.25)
        self.assert_migration_dialog_follows(channel, splash_process)

    def test_migration_dialog_follows_forced_start_screen_shutdown(self):
        channel, splash_process = self.delayed_splash(60)
        self.assert_migration_dialog_follows(channel, splash_process)
        self.assertNotEqual(splash_process.returncode, 0)

    def test_own_unresponsive_start_screen_is_stopped(self):
        channel, splash_process = self.delayed_splash(60)
        self.assertTrue(channel.before_dialog(wait_s=0))
        self.assertIsNotNone(splash_process.poll())
        self.assertNotEqual(splash_process.returncode, 0)

    def delayed_splash(self, seconds):
        child = (
            "import sys, time\n"
            "for line in sys.stdin:\n"
            "    if line.strip() == 'done':\n"
            "        time.sleep(float(sys.argv[1]))\n"
            "        break\n"
        )
        read, write = os.pipe()
        try:
            splash_process = subprocess.Popen([sys.executable, '-c', child, str(seconds)], stdin=read, env=environment())
        finally:
            os.close(read)
        channel = splash.Channel(write, process=splash_process)
        self.addCleanup(channel.close)
        self.addCleanup(self.stop_process, splash_process)
        return channel, splash_process

    @staticmethod
    def stop_process(process):
        if process.poll() is None:
            process.kill()
        process.wait(10)

    def assert_migration_dialog_follows(self, channel, splash_process):
        (Path(self.folder.name) / 'migration-0360.json').unlink()
        (Path(self.folder.name) / 'pdf-audit.sqlite').write_bytes(b'kein sqlite' * 100)
        main = run_main(self.folder.name, channel=channel)
        self.addCleanup(main.stdout.close)
        self.addCleanup(self.stop_process, main)
        self.assertEqual(set(json.loads(main.stdout.readline())), {'pid'})
        line = main.stdout.readline()
        self.assertTrue(line, 'Migration dialog was not reported.')
        output = json.loads(line)
        self.assertEqual(output['dialog'], 'take over old data')
        self.assertIs(output['splash_closed'], True)
        self.assertIsNotNone(splash_process.poll(), 'The splash screen was still open when the dialog came.')


class SignOfLifeTests(unittest.TestCase):
    """“alive” only while the watched thread moves, without a log, without waiting."""

    def setUp(self):
        self.patch = unittest.mock.patch.object(splash.SignOfLife, 'INTERVAL_S', 0.05)
        self.patch.start()
        self.addCleanup(self.patch.stop)

    def channel(self):
        import threading
        read, write = os.pipe()
        os.set_blocking(read, False)
        self.addCleanup(os.close, read)
        channel = splash.Channel(write)
        return channel, read, threading

    def lines(self, read):
        try:
            return os.read(read, 65536).decode().split()
        except BlockingIOError:
            return []

    def test_beats_only_while_watched_thread_moves(self):
        from document_search import diagnostics
        channel, read, threading = self.channel()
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
        beat = splash.SignOfLife(channel, thread.ident)
        beat.start()
        self.addCleanup(beat.join, 2)
        self.addCleanup(channel.done)
        time.sleep(0.4)
        self.lines(read)
        time.sleep(0.45)
        self.assertEqual(self.lines(read), [])
        moving.set()
        time.sleep(0.5)
        self.assertIn('alive', self.lines(read))
        channel.done()
        beat.join(2)
        self.assertFalse(beat.is_alive())
        # A heartbeat can arrive after the previous read and before closing.
        # The close message must be last once the heartbeat thread has stopped.
        remaining = self.lines(read)
        self.assertEqual(remaining[-1:], ['done'])
        self.assertTrue(all(message == 'alive' for message in remaining[:-1]), remaining)
        self.assertEqual(records, [])

    def test_thread_ends_silently_when_start_screen_is_gone(self):
        read, write = os.pipe()
        channel = splash.Channel(write)
        os.close(read)
        beat = splash.SignOfLife(channel)
        beat.start()
        deadline = time.monotonic() + 3
        while beat.is_alive() and time.monotonic() < deadline:
            sum(range(1000))  # the main thread moves: the thread wants to send “alive”
        self.assertFalse(beat.is_alive())
        self.assertFalse(channel.is_open)


class SteadySignTests(unittest.TestCase):
    """The bootstrap sends “alive” as long as git or pip runs."""

    def test_beats_every_tick_while_waiting_and_keeps_pipe(self):
        read, write = os.pipe()
        os.set_blocking(read, False)
        self.addCleanup(os.close, read)
        channel = splash.Channel(write)
        with unittest.mock.patch.object(splash.SteadySign, 'INTERVAL_S', 0.05):
            with splash.alive_during(channel):
                time.sleep(0.3)  # the main thread stands still as in subprocess.run
        beats = os.read(read, 65536).decode().split()
        self.assertGreaterEqual(beats.count('alive'), 4)
        self.assertTrue(channel.is_open)
        channel.done()
        with splash.alive_during(None):
            pass

    def test_enter_and_exit_with_fake_channel(self):
        """Leaving ``alive_during`` must not fail (3.12: ``join`` → ``Thread._stop``)."""
        class Channel:
            is_open = True

            def __init__(self):
                self.alive = 0

            def send(self, text):
                self.alive += text == 'alive\n'
                return True

        channel = Channel()
        with unittest.mock.patch.object(splash.SteadySign, 'INTERVAL_S', 0.05):
            with splash.alive_during(channel) as sign:
                time.sleep(0.12)
        self.assertGreaterEqual(channel.alive, 1)
        self.assertFalse(sign.is_alive())

    def test_no_instance_attribute_shadows_thread_names(self):
        """Guard for 3.13 too: no attribute of our own with a name from ``threading.Thread``."""
        import threading
        # 3.13 no longer has ``_stop``; the names from 3.11/3.12 keep the guard strict there.
        older = {'_stop', '_wait_for_tstate_lock', '_set_tstate_lock', '_reset_internal_locks',
                   '_after_fork', '_tstate_lock', '_is_stopped', '_handle'}
        known = set(dir(threading.Thread)) | older
        own_of_thread = set(vars(threading.Thread()))
        for thread in (splash.SteadySign(object()), splash.SignOfLife(unittest.mock.Mock())):
            with self.subTest(kind=type(thread).__name__):
                shadowed = sorted((set(vars(thread)) - own_of_thread) & known)
                self.assertEqual(shadowed, [])

    def test_bootstrap_wraps_update_and_environment(self):
        bootstrap = load_bootstrap()
        calls = []

        class Recorder:
            def __init__(self, channel):
                self.channel = channel

            def __enter__(self):
                calls.append('on')

            def __exit__(self, *_):
                calls.append('off')

        channel = FakeChannel()
        import contextlib, io
        with contextlib.ExitStack() as stack, contextlib.redirect_stdout(io.StringIO()):
            stack.enter_context(unittest.mock.patch.object(splash, 'alive_during', Recorder))
            stack.enter_context(unittest.mock.patch.object(bootstrap, 'open_start_screen', return_value=channel))
            stack.enter_context(unittest.mock.patch.object(bootstrap, 'environment_ready', return_value=True))
            stack.enter_context(unittest.mock.patch.object(
                bootstrap, 'update_checkout', side_effect=lambda root: calls.append('git') or 'current'))
            stack.enter_context(unittest.mock.patch.object(
                bootstrap, 'prepare_environment', side_effect=lambda root, updated: calls.append('pip') or Path('py')))
            stack.enter_context(unittest.mock.patch.object(bootstrap, 'run_process',
                                                           return_value=subprocess.CompletedProcess([], 0)))
            self.assertEqual(bootstrap.main(['--update']), 0)
        self.assertEqual(calls, ['on', 'git', 'off', 'on', 'pip', 'off'])


class UpdateCaseTests(unittest.TestCase):
    """``update_case`` reads the stderr of the bootstrap too and reports the exit code."""

    CRASH = (
        "import json, sys\n"
        "print(json.dumps({'stellung': {'umgebung': 'gestellt', 'update_s': 0}}), flush=True)\n"
        "print(json.dumps({'counter': 'Schritt 1 von 4', 'step': 'Update laden …',"
        " 'steps': ['Update laden …'], 'no_response': False}), flush=True)\n"
        "for index in range(5000):\n"
        "    sys.stderr.write(f'Zeile {index}\\n')\n"  # more than one pipe buffer
        "sys.stderr.write('x' * 400 + '\\n')\n"
        "sys.stderr.write(\"TypeError: 'Event' object is not callable\\n\")\n"
        "sys.exit(1)\n")

    def test_nonzero_exit_reports_code_and_stderr_tail(self):
        from document_search import console_process, testlauf_startbild

        original = console_process.popen

        def popen(command, *args, **options):
            return original([sys.executable, '-c', self.CRASH], *args, **options)

        class Runner:
            extra = {}

        runner = Runner()
        with unittest.mock.patch.object(testlauf_startbild.console_process, 'popen', popen):
            with self.assertRaises(AssertionError) as raised:
                testlauf_startbild.update_case(runner, {'fall': 'update_lang', 'update_dauer_s': 0})
        self.assertEqual(str(raised.exception),
                         "The bootstrap ended with exit code 1: TypeError: 'Event' object is not callable")
        self.assertEqual(runner.extra['exitcode'], 1)
        tail = runner.extra['stderr_ende']
        self.assertEqual(len(tail), 20)
        self.assertEqual(tail[-2], 'x' * 300)
        self.assertEqual(tail[0], 'Zeile 4982')

    WITHOUT_STDERR = (
        "import json, sys\n"
        "print(json.dumps({'stellung': {'umgebung': 'gestellt', 'update_s': 0}}), flush=True)\n"
        "print(json.dumps({'counter': 'Schritt 1 von 4', 'step': 'Update laden …',"
        " 'steps': ['Update laden …'], 'no_response': False}), flush=True)\n"
        "for index in range(30):\n"
        "    print(f'Text {index}', flush=True)\n"
        "print('y' * 400, flush=True)\n"
        "print('Document Search for Synology wird gestartet …', flush=True)\n"
        "print(json.dumps({'bootstrap_ende': {'exitcode': 3221225477}}), flush=True)\n"
        "sys.exit(1)\n")

    def test_non_json_stdout_lines_are_reported(self):
        """Lines of the bootstrap that are not JSON; without stderr the error names the last stdout line."""
        from document_search import console_process, testlauf_startbild

        original = console_process.popen

        def popen(command, *args, **options):
            return original([sys.executable, '-c', self.WITHOUT_STDERR], *args, **options)

        class Runner:
            extra = {}

        runner = Runner()
        with unittest.mock.patch.object(testlauf_startbild.console_process, 'popen', popen):
            with self.assertRaises(AssertionError) as raised:
                testlauf_startbild.update_case(runner, {'fall': 'update_lang', 'update_dauer_s': 0})
        self.assertEqual(str(raised.exception), 'The bootstrap ended with exit code 1: '
                         'Document Search for Synology wird gestartet … (main.py: 0xC0000005)')
        self.assertEqual(runner.extra['stderr_ende'], [])
        tail = runner.extra['stdout_ende']
        self.assertEqual(len(tail), 20)
        self.assertEqual(tail[0], 'Text 12')
        self.assertEqual(tail[-2], 'y' * 300)
        self.assertEqual(tail[-1], 'Document Search for Synology wird gestartet …')
        self.assertFalse(any(line.startswith('{') for line in tail))
        self.assertEqual(runner.extra['exitcode_main'], 3221225477)


class MeasuredStartCrashTests(unittest.TestCase):
    """``faulthandler`` and waypoints of ``main.py --measure-start`` in the report folder."""

    CRASH_AFTER_WINDOW = (
        "import faulthandler, json, os, sys\n"
        "print(json.dumps({'counter': 'Schritt 1 von 4', 'step': 'Update laden …',"
        " 'steps': ['Update laden …'], 'no_response': False}), flush=True)\n"
        "trace = open(os.environ['SDS_START_TRACE'], 'w', encoding='utf-8')\n"
        "faulthandler.enable(trace)\n"
        "trace.write('12 ms: Fenster sichtbar\\n'); trace.flush()\n"
        "faulthandler._sigsegv()\n")

    def test_update_case_keeps_the_end_of_the_crash_file(self):
        import tempfile
        from pathlib import Path

        from document_search import console_process, testlauf_startbild

        original = console_process.popen

        def popen(command, *args, **options):
            return original([sys.executable, '-c', self.CRASH_AFTER_WINDOW], *args, **options)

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
            env = dict(os.environ, QT_QPA_PLATFORM='offscreen', SDS_START_TRACE=str(path))
            done = subprocess.run([sys.executable, str(root / 'main.py'), '--settings',
                                   str(Path(folder) / 'settings.json'), '--measure-start'],
                                  cwd=root, env=env, capture_output=True, text=True, timeout=120)
            self.assertEqual(done.returncode, 0, done.stderr[-2000:])
            marks = [line.split(': ', 1)[1] for line in path.read_text(encoding='utf-8').splitlines()]
        expected_end = 'End through TerminateProcess' if os.name == 'nt' else 'End through os._exit'
        self.assertEqual(marks, ['Start', 'Building window', 'Window visible', expected_end])


class StartMeasurementTests(unittest.TestCase):
    """app_ready and search_ready, fields in the log."""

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
                                             window_started_at=started, splash=True)
            self.assertNotIn(startup_clock.ENV_BOOTSTRAP_MS, os.environ)
        self.assertEqual(startup_clock.ENV_BOOTSTRAP_MS, splash.ENV_BOOTSTRAP_MS)
        record = records[-1]
        self.assertEqual(record['event'], 'app_ready')
        self.assertEqual(record['imports_ms'], 250.0)
        self.assertEqual(record['bootstrap_ms'], 812)
        self.assertIs(record['splash'], True)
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


class SplashArgumentTests(unittest.TestCase):
    def test_wanted_only_for_normal_window_start(self):
        self.assertTrue(splash.wanted([]))
        self.assertTrue(splash.wanted(['--demo', '--settings', 'x.json']))
        for option in ('--testlauf', '--no-splash', '--self-test', '--prepare-only', '--testlauf=plan.json'):
            self.assertFalse(splash.wanted([option]), option)

    def test_settings_folder_and_command(self):
        folder = str(Path('x/settings.json').resolve().parent)
        self.assertEqual(splash.settings_folder(['--settings', 'x/settings.json']), folder)
        self.assertEqual(splash.settings_folder(['--settings=x/settings.json']), folder)
        self.assertIsNone(splash.settings_folder(['--demo']))
        self.assertEqual(splash.splash_command(executable='py')[1:], [str(ROOT / 'main.py'), '--splash', '-'])
        self.assertEqual(splash.splash_command('C:/x', executable='py')[-1], 'C:/x')

    def test_start_times_round_trip_and_ignore_garbage(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(splash.expected_seconds(splash.read_times(folder), 'load'), 3.0)
            splash.write_times(folder, '0.44.0', {'load': 1.25, 'fremd': 4})
            splash.write_times(folder, '0.44.0', {'window': 2})
            times = splash.read_times(folder)
            self.assertEqual(times, {'version': '0.44.0', 'steps': {'load': 1.25, 'window': 2.0}})
            (Path(folder) / splash.TIMES_FILE).write_text('[1]', encoding='utf-8')
            self.assertEqual(splash.read_times(folder), {})


class Version0470Tests(unittest.TestCase):
    """The update from 0.47.0: its running bootstrap and splash screen know only the old names."""

    def test_channel_under_the_old_names_gets_old_lines(self):
        read, write = os.pipe()
        self.addCleanup(os.close, read)
        old = {legacy_names.SPLASH_ENV_CHANNEL: str(write), legacy_names.SPLASH_ENV_PID: '99'}
        if os.name == 'nt':
            import msvcrt
            old[legacy_names.SPLASH_ENV_CHANNEL] = str(msvcrt.get_osfhandle(write))
        with unittest.mock.patch.dict(os.environ, old):
            channel = splash.from_environment()
            self.assertFalse(set(old) & set(os.environ))
        self.assertTrue(channel.old_names)
        self.assertEqual(channel.splash_pid, 99)
        channel.send('pid 5\nversion 0.48.0\nstep load\n')
        channel.step('settings', 'take_over')
        channel.step('window')
        channel.send('alive\n')
        channel.done()
        self.assertEqual(os.read(read, 65536).decode().splitlines(), [
            'pid 5', 'version 0.48.0', 'schritt laden', 'schritt einstellungen uebernehmen',
            'schritt fenster fenster', 'lebt', 'fertig'])

    def test_new_names_win_over_old_ones(self):
        read, write = os.pipe()
        self.addCleanup(os.close, read)
        inherited, _ = splash.Channel(write).hand_over()
        with unittest.mock.patch.dict(os.environ, {**inherited, legacy_names.SPLASH_ENV_CHANNEL: '12345'}):
            channel = splash.from_environment()
        self.assertFalse(channel.old_names)
        channel.done()
        self.assertEqual(os.read(read, 65536), b'done\n')

    def test_new_splash_screen_understands_the_old_option_and_lines(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        choose_german(folder)
        process = subprocess.Popen([sys.executable, str(ROOT / 'main.py'), legacy_names.SPLASH_OPTION, '-', folder],
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE, cwd=ROOT, env=environment())
        self.addCleanup(process.stdout.close)
        self.addCleanup(process.stdin.close)
        self.addCleanup(lambda: process.poll() is None and process.kill())
        process.stdin.write('schritt update update\nschritt laden\nschritt einstellungen uebernehmen\nlebt\nzustand\n'.encode())
        process.stdin.flush()
        state = json.loads(process.stdout.readline())
        self.assertEqual(state['key_history'], ['update', 'load', 'settings'])
        self.assertEqual(state['step'], 'Einstellungen übernehmen …')
        process.stdin.write(b'fertig\n')
        process.stdin.flush()
        self.assertEqual(process.wait(10), 0)

    def test_old_switch_off_option_still_counts(self):
        self.assertFalse(splash.wanted([legacy_names.SPLASH_OFF_OPTION]))

    def test_start_times_are_taken_over_once(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        old = folder / legacy_names.START_TIMES_FILE
        old.write_text('{"version": "0.47.0", "schritte": {"laden": 1.5, "einstellungen": 0.2, "fenster": 2.5}}\n',
                       encoding='utf-8')
        expected = {'load': 1.5, 'settings': 0.2, 'window': 2.5}
        self.assertEqual(splash.read_times(folder), {'version': '0.47.0', 'steps': expected})
        splash.write_times(folder, '0.48.0', {'load': 1.0})
        self.assertEqual(splash.read_times(folder), {'version': '0.48.0', 'steps': {**expected, 'load': 1.0}})
        self.assertFalse(old.exists())
        stored = json.loads((folder / splash.TIMES_FILE).read_text(encoding='utf-8'))
        self.assertEqual(set(stored), {'version', 'steps'})


if __name__ == '__main__':
    unittest.main()
