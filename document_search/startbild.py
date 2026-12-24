"""Splash screen: channel, sign of life and start times without Qt.

The splash screen runs as its own process (``main.py --startbild -``, window in
``ui/startbild_fenster.py``). It reads simple text lines from its standard
input; the channel is a local pipe, not a file and not the network.

Lines sent to the splash screen:

- ``pid <n>``: process whose end closes the splash screen (the last one named counts);
- ``version <text>``: version of the starting application (state C after an update);
- ``schritt <schluessel> [<textschluessel>]``: a step begins (``SCHRITTE``); the splash screen shows the
  text for ``textschluessel`` (default: the step) in its interface language, an unknown
  text unchanged;
- ``lebt``: sign of life of the main thread;
- ``fertig``: the main window is up or a dialog follows; the splash screen ends;
- test run only: ``zustand`` and ``bild <pfad>``; the answer is a JSON line on
  the standard output of the splash screen.

On import this module loads only the standard library; ``main.py`` uses it
before the heavy imports. Nothing here writes to the log.
"""
import json
import os
import sys
import threading
from pathlib import Path

KANAL_STDIN = '-'
ENV_KANAL = 'SDS_STARTBILD_KANAL'
ENV_PID = 'SDS_STARTBILD_PID'
ENV_BOOTSTRAP_MS = 'SDS_BOOTSTRAP_MS'  # same name in startup_clock
ZEITEN_DATEI = 'startzeiten.json'
STANDARD_DAUER_S = 3.0
STILLSTAND_S = 15.0
# Keys in order; "update" counts only if the bootstrap reports it.
SCHRITTE = ('update', 'laden', 'einstellungen', 'fenster')
# Text keys of the steps with their English source texts; the start screen process translates them
# (``ui.startbild_fenster.step_text``). This module loads no Qt and sends only keys.
TEXTE = {
    'update': 'Loading update …',
    'laden': 'Loading program parts …',
    'einstellungen': 'Reading settings …',
    'uebernehmen': 'Taking over settings …',
    'fenster': 'Building window …',
}
# Without a main window (check jobs) or switched off explicitly: no splash screen.
OHNE = ('--testlauf', '--ohne-startbild', '--self-test', '--verify-dsm-cases', '--benchmark-dsm-cases',
        '--prepare-only', '--help', '-h')
ROOT = Path(__file__).resolve().parents[1]


def gewuenscht(argv):
    """Splash screen only for the normal start with a window."""
    return not any(arg == option or arg.startswith(option + '=') for arg in argv for option in OHNE)


def einstellungsordner(argv):
    """Folder of the settings from ``--settings`` (otherwise ``None``: default place)."""
    for index, arg in enumerate(argv):
        if arg == '--settings' and index + 1 < len(argv):
            return str(Path(argv[index + 1]).resolve().parent)
        if arg.startswith('--settings='):
            return str(Path(arg.split('=', 1)[1]).resolve().parent)
    return None


def befehl(ordner=None, executable=None):
    """Splash screen as its own process of this application (packaged: the app's .exe)."""
    executable = executable or sys.executable
    if getattr(sys, 'frozen', False):
        command = [executable, '--startbild', KANAL_STDIN]
    else:
        command = [executable, str(ROOT / 'main.py'), '--startbild', KANAL_STDIN]
    return command + ([ordner] if ordner else [])


# Start times: a small JSON file next to the settings.

def zeiten_lesen(ordner):
    try:
        value = json.loads((Path(ordner) / ZEITEN_DATEI).read_text(encoding='utf-8'))
    except (OSError, ValueError, TypeError):
        return {}
    if not isinstance(value, dict):
        return {}
    steps = value.get('schritte')
    steps = {key: float(seconds) for key, seconds in steps.items()
             if key in SCHRITTE and type(seconds) in (int, float) and 0 <= seconds < 3600} \
        if isinstance(steps, dict) else {}
    version = value.get('version')
    return dict(version=version if isinstance(version, str) else '', schritte=steps)


def erwartet(zeiten, schluessel):
    return zeiten.get('schritte', {}).get(schluessel, STANDARD_DAUER_S)


def zeiten_schreiben(ordner, version, schritte):
    """Duration per step (seconds) of the current start; errors stay silent."""
    old = zeiten_lesen(ordner).get('schritte', {})
    merged = {**old, **{key: round(float(value), 3) for key, value in schritte.items() if key in SCHRITTE}}
    path = Path(ordner) / ZEITEN_DATEI
    temporary = path.with_name(path.name + '.tmp')
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary.write_text(json.dumps(dict(version=version, schritte=merged)) + '\n', encoding='utf-8')
        os.replace(temporary, path)
    except OSError:
        try:
            temporary.unlink()
        except OSError:
            pass


# Watching the process in the splash screen: when the watched process ends, the splash screen ends.

class Beobachter:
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

    def laeuft(self):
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

    def schliessen(self):
        if self._handle is not None:
            self._kernel32.CloseHandle(self._handle)
            self._handle = None
        if self._pidfd is not None:
            os.close(self._pidfd)
            self._pidfd = None

    def warten(self, seconds):
        from time import monotonic, sleep

        deadline = monotonic() + seconds
        while self.laeuft():
            remaining = deadline - monotonic()
            if remaining <= 0:
                return False
            sleep(min(0.02, remaining))
        return True

    def startbild_beenden(self, seconds):
        """Stop the splash, including the child of a Windows Python launcher."""
        import signal
        import subprocess
        from time import monotonic

        if not self.laeuft():
            return True
        deadline = monotonic() + seconds
        if os.name == 'nt':
            from . import console_process

            try:
                result = console_process.run(['taskkill', '/PID', str(self.pid), '/T', '/F'],
                                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                             stderr=subprocess.DEVNULL, timeout=seconds, purpose='startbild_stop')
                failed = result.returncode != 0
            except (OSError, subprocess.TimeoutExpired):
                failed = True
            if failed and self.laeuft():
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
        return self.warten(max(0, deadline - monotonic()))


# Writing side (main process and bootstrap).

def _nicht_blockierend(fd):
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


class Kanal:
    """Lines to the splash screen. Errors while writing end the channel silently."""

    def __init__(self, fd, *, prozess=None, bild_pid=0):
        self.fd = fd
        self.prozess = prozess
        self.bild_pid = prozess.pid if prozess is not None else bild_pid
        self.offen = True
        self.lebenszeichen = None
        self._geschlossen = False
        # Check and write under one lock. Otherwise the sign of life could write "lebt" after "fertig"
        # (it checks ``offen``, the main thread sends "fertig", then it writes).
        self._sperre = threading.RLock()
        _nicht_blockierend(fd)

    def senden(self, text):
        with self._sperre:
            if not self.offen:
                return False
            data = text.encode('utf-8')
            try:
                written = os.write(self.fd, data)
            except OSError:
                written = -1
            if written != len(data):
                self.offen = False
            return self.offen

    def schritt(self, schluessel, text=None):
        return self.senden(f'schritt {schluessel} {text or schluessel}\n')

    def fertig(self):
        """Send "fertig"; the channel is not used after that."""
        with self._sperre:
            if self.offen:
                self.senden('fertig\n')
            self.offen = False
        thread = self.lebenszeichen
        if thread is not None and thread.is_alive():
            thread.beenden()  # the thread closes the pipe itself
        else:
            self.schliessen()

    def vor_dialog(self, warten_s=5.0):
        """Close the splash before a modal dialog, with a bounded forced shutdown."""
        import subprocess

        if self.prozess is not None:
            self.fertig()
            try:
                self.prozess.wait(warten_s)
            except subprocess.TimeoutExpired:
                if os.name != 'nt':
                    try:
                        self.prozess.kill()
                        self.prozess.wait(2)
                    except (OSError, subprocess.TimeoutExpired):
                        return self.prozess.poll() is not None
                    return True
                watch = Beobachter(self.prozess.pid, can_stop=True)
                try:
                    return watch.startbild_beenden(2)
                finally:
                    watch.schliessen()
            return True
        if not self.bild_pid:
            self.fertig()
            return True
        if self.bild_pid == os.getpid():
            self.fertig()
            return False
        watch = Beobachter(self.bild_pid, can_stop=True)
        try:
            self.fertig()
            return watch.warten(warten_s) or watch.startbild_beenden(2)
        finally:
            watch.schliessen()

    def schliessen(self):
        with self._sperre:
            self.offen = False
            if not self._geschlossen:
                self._geschlossen = True
                try:
                    os.close(self.fd)
                except OSError:
                    pass

    def weitergeben(self):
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
        return {ENV_KANAL: value, ENV_PID: str(self.bild_pid)}, options


class Lebenszeichen(threading.Thread):
    """Sends "lebt" every second, but only if the main thread has moved.

    Compares the top frame (object, file, line) like ``StallWatchdog``;
    reads no frame values and writes nothing to the log. Ends with "fertig"
    or at the first write error and then closes the pipe.
    """
    TAKT_S = 1.0

    def __init__(self, kanal, thread_id=None):
        super().__init__(name='startbild-lebenszeichen', daemon=True)
        self.kanal = kanal
        self.thread_id = thread_id or threading.main_thread().ident
        self._ende = threading.Event()
        kanal.lebenszeichen = self

    def stelle(self):
        frame = sys._current_frames().get(self.thread_id)
        if frame is None:
            return None
        return id(frame), frame.f_code.co_filename, frame.f_lineno

    def run(self):
        try:
            last = self.stelle()
            while not self._ende.wait(self.TAKT_S) and self.kanal.offen:
                current = self.stelle()
                if current != last:
                    last = current
                    if not self.kanal.senden('lebt\n'):
                        break
        finally:
            self.kanal.schliessen()

    def beenden(self):
        self._ende.set()


class Dauerzeichen(threading.Thread):
    """Bootstrap: "lebt" every second while git or pip is running.

    The main thread then waits for a child process on purpose; the timeouts
    of these calls protect against a real hang. Does not close the pipe.
    """
    TAKT_S = 1.0

    def __init__(self, kanal):
        super().__init__(name='startbild-dauerzeichen', daemon=True)
        self.kanal = kanal
        self._ende = threading.Event()

    def run(self):
        while self.kanal.offen and self.kanal.senden('lebt\n') and not self._ende.wait(self.TAKT_S):
            pass

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *_):
        self._ende.set()
        self.join(self.TAKT_S + 1)


def lebend(kanal):
    """Context for long child processes in the bootstrap; without a channel no effect."""
    from contextlib import nullcontext
    return Dauerzeichen(kanal) if kanal is not None else nullcontext()


def starten(ordner=None, *, executable=None, antworten=False):
    """Start the splash screen process; ``None`` if that fails (then without a splash screen)."""
    import subprocess
    from . import console_process
    read, write = os.pipe()
    try:
        process = console_process.popen(befehl(ordner, executable), stdin=read,
                                        stdout=subprocess.PIPE if antworten else subprocess.DEVNULL,
                                        stderr=subprocess.DEVNULL, cwd=str(ROOT), purpose='startbild')
    except (OSError, ValueError):
        os.close(write)
        return None
    finally:
        os.close(read)
    return Kanal(write, prozess=process)


def aus_umgebung():
    """Channel inherited from the bootstrap (environment variable); children do not inherit it further."""
    value = os.environ.pop(ENV_KANAL, '')
    pid = os.environ.pop(ENV_PID, '')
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
    return Kanal(fd, bild_pid=int(pid) if pid.isdigit() else 0)


def verbinden(argv, *, version):
    """In the main process before the heavy imports: take over the channel or start the splash screen."""
    kanal = aus_umgebung()
    if kanal is None and gewuenscht(argv):
        kanal = starten(einstellungsordner(argv))
    if kanal is not None:
        # One write for pid, version and the first step ("Loading program parts …").
        kanal.senden(f'pid {os.getpid()}\nversion {version}\nschritt laden\n')
        Lebenszeichen(kanal).start()
    return kanal


class Startschritte:
    """Steps of the main process with durations for ``startzeiten.json``.

    The main thread only calls ``schritt`` and ``fertig`` (one write each).
    """

    def __init__(self, kanal, started_at):
        from time import perf_counter
        self._clock = perf_counter
        self.kanal = kanal
        self.dauer = {}
        self._schluessel = 'laden'
        self._seit = started_at
        self.fertig_um = None

    def _abschliessen(self):
        now = self._clock()
        if self._schluessel is not None:
            self.dauer[self._schluessel] = now - self._seit
        return now

    def schritt(self, schluessel, text=None):
        if self.fertig_um is not None:
            return
        self._seit = self._abschliessen()
        self._schluessel = schluessel
        if self.kanal is not None:
            self.kanal.schritt(schluessel, text)

    def fertig(self):
        if self.fertig_um is None:
            self.fertig_um = self._abschliessen()
            self._schluessel = None
        if self.kanal is not None:
            self.kanal.fertig()

    def vor_dialog(self):
        """Close the start screen before reporting a startup error."""
        if self.fertig_um is None:
            self.fertig_um = self._clock()
            self._schluessel = None
        return self.kanal.vor_dialog() if self.kanal is not None else True

    def sichern(self, ordner, version):
        if self.dauer:
            zeiten_schreiben(ordner, version, self.dauer)
