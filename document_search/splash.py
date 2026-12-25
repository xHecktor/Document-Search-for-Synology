"""Splash screen: channel, sign of life and start times without Qt.

The splash screen runs as its own process (``main.py --splash -``, window in
``ui/splash_window.py``). It reads simple text lines from its standard
input; the channel is a local pipe, not a file and not the network.

Lines sent to the splash screen:

- ``pid <n>``: process whose end closes the splash screen (the last one named counts);
- ``version <text>``: version of the starting application (state C after an update);
- ``step <key> [<text key>]``: a step begins (``STEPS``); the splash screen shows the
  text for the text key (default: the step) in its interface language, an unknown
  text unchanged;
- ``alive``: sign of life of the main thread;
- ``done``: the main window is up or a dialog follows; the splash screen ends;
- test run only: ``state`` and ``image <path>``; the answer is a JSON line on
  the standard output of the splash screen.

Version 0.47.0 used German names. During the update from it both versions meet: the splash screen understands
both, and a channel inherited under the old names gets the old lines (``config/legacy_names.py``).

On import this module loads only the standard library; ``main.py`` uses it
before the heavy imports. Nothing here writes to the log.
"""
import json
import os
import sys
import threading
from pathlib import Path

from .config import legacy_names

CHANNEL_STDIN = '-'
ENV_CHANNEL = 'SDS_SPLASH_CHANNEL'
ENV_PID = 'SDS_SPLASH_PID'
ENV_BOOTSTRAP_MS = 'SDS_BOOTSTRAP_MS'  # same name in startup_clock
TIMES_FILE = 'start-times.json'
DEFAULT_STEP_S = 3.0
STALL_S = 15.0
# Keys in order; "update" counts only if the bootstrap reports it.
STEPS = ('update', 'load', 'settings', 'window')
# Text keys of the steps with their English source texts; the start screen process translates them
# (``ui.splash_window.step_text``). This module loads no Qt and sends only keys.
TEXTS = {
    'update': 'Loading update …',
    'load': 'Loading program parts …',
    'settings': 'Reading settings …',
    'take_over': 'Taking over settings …',
    'window': 'Building window …',
}
# Without a main window (check jobs) or switched off explicitly: no splash screen.
WITHOUT = ('--test-run', legacy_names.TEST_RUN_OPTION, '--no-splash', legacy_names.SPLASH_OFF_OPTION, '--self-test', '--verify-dsm-cases',
           '--benchmark-dsm-cases', '--prepare-only', '--help', '-h')
ROOT = Path(__file__).resolve().parents[1]


def wanted(argv):
    """Splash screen only for the normal start with a window."""
    return not any(arg == option or arg.startswith(option + '=') for arg in argv for option in WITHOUT)


def settings_folder(argv):
    """Folder of the settings from ``--settings`` (otherwise ``None``: default place)."""
    for index, arg in enumerate(argv):
        if arg == '--settings' and index + 1 < len(argv):
            return str(Path(argv[index + 1]).resolve().parent)
        if arg.startswith('--settings='):
            return str(Path(arg.split('=', 1)[1]).resolve().parent)
    return None


def splash_command(folder=None, executable=None):
    """Splash screen as its own process of this application (packaged: the app's .exe)."""
    executable = executable or sys.executable
    if getattr(sys, 'frozen', False):
        command = [executable, '--splash', CHANNEL_STDIN]
    else:
        command = [executable, str(ROOT / 'main.py'), '--splash', CHANNEL_STDIN]
    return command + ([folder] if folder else [])


# Start times: a small JSON file next to the settings.

def read_times(folder):
    path = Path(folder) / TIMES_FILE
    old = not path.exists()
    if old:
        path = path.with_name(legacy_names.START_TIMES_FILE)
    try:
        value = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError, TypeError):
        return {}
    if not isinstance(value, dict):
        return {}
    steps = value.get(legacy_names.START_TIMES_STEPS if old else 'steps')
    if old and isinstance(steps, dict):
        steps = {legacy_names.new_name(legacy_names.SPLASH_STEPS, key): seconds for key, seconds in steps.items()}
    steps = {key: float(seconds) for key, seconds in steps.items()
             if key in STEPS and type(seconds) in (int, float) and 0 <= seconds < 3600} \
        if isinstance(steps, dict) else {}
    version = value.get('version')
    return dict(version=version if isinstance(version, str) else '', steps=steps)


def expected_seconds(times, key):
    return times.get('steps', {}).get(key, DEFAULT_STEP_S)


def write_times(folder, version, steps):
    """Duration per step (seconds) of the current start; errors stay silent."""
    old = read_times(folder).get('steps', {})
    merged = {**old, **{key: round(float(value), 3) for key, value in steps.items() if key in STEPS}}
    path = Path(folder) / TIMES_FILE
    temporary = path.with_name(path.name + '.tmp')
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary.write_text(json.dumps(dict(version=version, steps=merged)) + '\n', encoding='utf-8')
        os.replace(temporary, path)
        path.with_name(legacy_names.START_TIMES_FILE).unlink(missing_ok=True)
    except OSError:
        try:
            temporary.unlink()
        except OSError:
            pass


# Watching the process in the splash screen: when the watched process ends, the splash screen ends.

class ProcessWatch:
    """Whether a process is still running; on Windows through an open process handle."""

    def __init__(self, pid, *, can_stop=False):
        self.pid = int(pid)
        self._handle = None
        self._pidfd = None
        self._gone = False
        if os.name == 'nt':
            import ctypes
            from ctypes import wintypes
            kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
            kernel32.OpenProcess.restype = wintypes.HANDLE
            kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
            kernel32.WaitForSingleObject.restype = wintypes.DWORD
            kernel32.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
            kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
            self._kernel32 = kernel32
            # SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION
            access = 0x00100000 | 0x1000
            terminate_access = 0x0001 if can_stop else 0
            self._handle = kernel32.OpenProcess(access | terminate_access, False, self.pid) or None
            if can_stop and self._handle is None:
                self._handle = kernel32.OpenProcess(access, False, self.pid) or None
        elif can_stop and hasattr(os, 'pidfd_open'):
            try:
                self._pidfd = os.pidfd_open(self.pid)
            except ProcessLookupError:
                self._gone = True
            except OSError:
                pass

    def running(self):
        if self._gone:
            return False
        if os.name == 'nt':
            if self._handle is None:
                return False
            return self._kernel32.WaitForSingleObject(self._handle, 0) == 0x102  # WAIT_TIMEOUT
        if self._pidfd is not None:
            from select import POLLIN, poll

            monitor = poll()
            monitor.register(self._pidfd, POLLIN)
            return not monitor.poll(0)
        try:
            os.kill(self.pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        try:
            # Ended but not yet reaped (zombie): counts as ended.
            state = Path(f'/proc/{self.pid}/stat').read_text(encoding='utf-8').rsplit(')', 1)[1].split()[0]
            return state not in ('Z', 'X')
        except (OSError, IndexError):
            return True

    def close(self):
        if self._handle is not None:
            self._kernel32.CloseHandle(self._handle)
            self._handle = None
        if self._pidfd is not None:
            os.close(self._pidfd)
            self._pidfd = None

    def wait(self, seconds):
        from time import monotonic, sleep

        deadline = monotonic() + seconds
        while self.running():
            remaining = deadline - monotonic()
            if remaining <= 0:
                return False
            sleep(min(0.02, remaining))
        return True

    def stop_splash(self, seconds):
        """Stop the splash, including the child of a Windows Python launcher."""
        import signal
        import subprocess
        from time import monotonic

        if not self.running():
            return True
        deadline = monotonic() + seconds
        if os.name == 'nt':
            from . import console_process

            try:
                result = console_process.run(['taskkill', '/PID', str(self.pid), '/T', '/F'],
                                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                             stderr=subprocess.DEVNULL, timeout=seconds, purpose='splash_stop')
                failed = result.returncode != 0
            except (OSError, subprocess.TimeoutExpired):
                failed = True
            if failed and self.running():
                from ctypes import wintypes

                terminate = self._kernel32.TerminateProcess
                terminate.argtypes = (wintypes.HANDLE, wintypes.UINT)
                terminate.restype = wintypes.BOOL
                terminate(self._handle, 1)
        else:
            try:
                if self._pidfd is not None:
                    signal.pidfd_send_signal(self._pidfd, signal.SIGKILL)
                else:
                    os.kill(self.pid, signal.SIGKILL)
            except OSError:
                pass
        return self.wait(max(0, deadline - monotonic()))


# Writing side (main process and bootstrap).

def _non_blocking(fd):
    """Write without waiting: a full pipe counts as a closed splash screen."""
    try:
        os.set_blocking(fd, False)
        return
    except (AttributeError, OSError):
        if os.name != 'nt':
            return
    try:
        import ctypes
        import msvcrt
        from ctypes import wintypes
        mode = wintypes.DWORD(1)  # PIPE_NOWAIT (Python before 3.12)
        ctypes.WinDLL('kernel32').SetNamedPipeHandleState(
            wintypes.HANDLE(msvcrt.get_osfhandle(fd)), ctypes.byref(mode), None, None)
    except (OSError, AttributeError, ImportError):
        pass


class Channel:
    """Lines to the splash screen. Errors while writing end the channel silently."""

    def __init__(self, fd, *, process=None, splash_pid=0, old_names=False):
        self.fd = fd
        self.old_names = old_names  # the splash screen was started by version 0.47.0
        self.process = process
        self.splash_pid = process.pid if process is not None else splash_pid
        self.is_open = True
        self.sign_of_life = None
        self._closed = False
        # Check and write under one lock. Otherwise the sign of life could write "alive" after "done"
        # (it checks ``is_open``, the main thread sends "done", then it writes).
        self._lock = threading.RLock()
        _non_blocking(fd)

    def send(self, text):
        with self._lock:
            if not self.is_open:
                return False
            if self.old_names:
                text = ''.join(legacy_names.splash_line(line) + '\n' for line in text.splitlines())
            data = text.encode('utf-8')
            try:
                written = os.write(self.fd, data)
            except OSError:
                written = -1
            if written != len(data):
                self.is_open = False
            return self.is_open

    def step(self, key, text=None):
        return self.send(f'step {key} {text or key}\n')

    def done(self):
        """Send "done"; the channel is not used after that."""
        with self._lock:
            if self.is_open:
                self.send('done\n')
            self.is_open = False
        thread = self.sign_of_life
        if thread is not None and thread.is_alive():
            thread.stop()  # the thread closes the pipe itself
        else:
            self.close()

    def before_dialog(self, wait_s=5.0):
        """Close the splash before a modal dialog, with a bounded forced shutdown."""
        import subprocess

        if self.process is not None:
            self.done()
            try:
                self.process.wait(wait_s)
            except subprocess.TimeoutExpired:
                if os.name != 'nt':
                    try:
                        self.process.kill()
                        self.process.wait(2)
                    except (OSError, subprocess.TimeoutExpired):
                        return self.process.poll() is not None
                    return True
                watch = ProcessWatch(self.process.pid, can_stop=True)
                try:
                    return watch.stop_splash(2)
                finally:
                    watch.close()
            return True
        if not self.splash_pid:
            self.done()
            return True
        if self.splash_pid == os.getpid():
            self.done()
            return False
        watch = ProcessWatch(self.splash_pid, can_stop=True)
        try:
            self.done()
            return watch.wait(wait_s) or watch.stop_splash(2)
        finally:
            watch.close()

    def close(self):
        with self._lock:
            self.is_open = False
            if not self._closed:
                self._closed = True
                try:
                    os.close(self.fd)
                except OSError:
                    pass

    def hand_over(self):
        """Pass the channel on to ``main.py``: (environment, Popen arguments)."""
        import subprocess
        os.set_inheritable(self.fd, True)
        if os.name == 'nt':
            import msvcrt
            handle = msvcrt.get_osfhandle(self.fd)
            info = subprocess.STARTUPINFO()
            info.lpAttributeList = {'handle_list': [handle]}
            value, options = str(handle), dict(startupinfo=info, close_fds=True)
        else:
            value, options = str(self.fd), dict(pass_fds=(self.fd,))
        return {ENV_CHANNEL: value, ENV_PID: str(self.splash_pid)}, options


class SignOfLife(threading.Thread):
    """Sends "alive" every second, but only if the main thread has moved.

    Compares the top frame (object, file, line) like ``StallWatchdog``;
    reads no frame values and writes nothing to the log. Ends with "done"
    or at the first write error and then closes the pipe.
    """
    INTERVAL_S = 1.0

    def __init__(self, channel, thread_id=None):
        super().__init__(name='splash-sign-of-life', daemon=True)
        self.channel = channel
        self.thread_id = thread_id or threading.main_thread().ident
        self._end = threading.Event()
        channel.sign_of_life = self

    def position(self):
        frame = sys._current_frames().get(self.thread_id)
        if frame is None:
            return None
        return id(frame), frame.f_code.co_filename, frame.f_lineno

    def run(self):
        try:
            last = self.position()
            while not self._end.wait(self.INTERVAL_S) and self.channel.is_open:
                current = self.position()
                if current != last:
                    last = current
                    if not self.channel.send('alive\n'):
                        break
        finally:
            self.channel.close()

    def stop(self):
        self._end.set()


class SteadySign(threading.Thread):
    """Bootstrap: "alive" every second while git or pip is running.

    The main thread then waits for a child process on purpose; the timeouts
    of these calls protect against a real hang. Does not close the pipe.
    """
    INTERVAL_S = 1.0

    def __init__(self, channel):
        super().__init__(name='splash-steady-sign', daemon=True)
        self.channel = channel
        self._end = threading.Event()

    def run(self):
        while self.channel.is_open and self.channel.send('alive\n') and not self._end.wait(self.INTERVAL_S):
            pass

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *_):
        self._end.set()
        self.join(self.INTERVAL_S + 1)


def alive_during(channel):
    """Context for long child processes in the bootstrap; without a channel no effect."""
    from contextlib import nullcontext
    return SteadySign(channel) if channel is not None else nullcontext()


def start_splash(folder=None, *, executable=None, answers=False):
    """Start the splash screen process; ``None`` if that fails (then without a splash screen)."""
    import subprocess
    from . import console_process
    read, write = os.pipe()
    try:
        process = console_process.popen(splash_command(folder, executable), stdin=read,
                                        stdout=subprocess.PIPE if answers else subprocess.DEVNULL,
                                        stderr=subprocess.DEVNULL, cwd=str(ROOT), purpose='splash')
    except (OSError, ValueError):
        os.close(write)
        return None
    finally:
        os.close(read)
    return Channel(write, process=process)


def from_environment():
    """Channel inherited from the bootstrap (environment variable); children do not inherit it further."""
    old_value = os.environ.pop(legacy_names.SPLASH_ENV_CHANNEL, '')
    old_pid = os.environ.pop(legacy_names.SPLASH_ENV_PID, '')
    value = os.environ.pop(ENV_CHANNEL, '')
    pid = os.environ.pop(ENV_PID, '')
    old_names = not value and bool(old_value)
    if old_names:
        value, pid = old_value, old_pid
    if not value.isdigit():
        return None
    try:
        if os.name == 'nt':
            import msvcrt
            fd = msvcrt.open_osfhandle(int(value), os.O_WRONLY)
        else:
            fd = int(value)
            os.fstat(fd)
        os.set_inheritable(fd, False)
    except (OSError, ValueError, OverflowError):
        return None
    return Channel(fd, splash_pid=int(pid) if pid.isdigit() else 0, old_names=old_names)


def connect(argv, *, version):
    """In the main process before the heavy imports: take over the channel or start the splash screen."""
    channel = from_environment()
    if channel is None and wanted(argv):
        channel = start_splash(settings_folder(argv))
    if channel is not None:
        # One write for pid, version and the first step ("Loading program parts …").
        channel.send(f'pid {os.getpid()}\nversion {version}\nstep load\n')
        SignOfLife(channel).start()
    return channel


class StartSteps:
    """Steps of the main process with durations for ``start-times.json``.

    The main thread only calls ``step`` and ``done`` (one write each).
    """

    def __init__(self, channel, started_at):
        from time import perf_counter
        self._clock = perf_counter
        self.channel = channel
        self.durations = {}
        self._key = 'load'
        self._since = started_at
        self.done_at = None

    def _finish_step(self):
        now = self._clock()
        if self._key is not None:
            self.durations[self._key] = now - self._since
        return now

    def step(self, key, text=None):
        if self.done_at is not None:
            return
        self._since = self._finish_step()
        self._key = key
        if self.channel is not None:
            self.channel.step(key, text)

    def done(self):
        if self.done_at is None:
            self.done_at = self._finish_step()
            self._key = None
        if self.channel is not None:
            self.channel.done()

    def before_dialog(self):
        """Close the start screen before reporting a startup error."""
        if self.done_at is None:
            self.done_at = self._clock()
            self._key = None
        return self.channel.before_dialog() if self.channel is not None else True

    def save(self, folder, version):
        if self.durations:
            write_times(folder, version, self.durations)
