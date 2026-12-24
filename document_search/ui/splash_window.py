"""Splash screen process: ``main.py --splash - [folder]``.

Loads only ``QApplication`` and ``kit.StartScreen``. Reads lines from standard
input (protocol in ``document_search/splash.py``) and ends at "done", when
the channel closes, or when the observed process is no longer running.
"""
import json
import os
import sys
import threading
from pathlib import Path

from PySide6.QtCore import QObject

from ..config.legacy_names import splash_line_from_old

PID_INTERVAL_MS = 200
CHANNEL_CLOSED = '\x04'  # from the reading thread: channel closed


# Product name: the same in every language.
PRODUCT = 'Document Search for Synology'


class StartScreenTexts(QObject):
    pass


def step_text(key):
    """Text of a step or text key of the channel (``splash.TEXTS``) in the interface language."""
    texts = {
        'update': StartScreenTexts.tr("Loading update …"),
        'load': StartScreenTexts.tr("Loading program parts …"),
        'settings': StartScreenTexts.tr("Reading settings …"),
        #: Start step when the settings of an earlier version are taken over.
        'take_over': StartScreenTexts.tr("Taking over settings …"),
        'window': StartScreenTexts.tr("Building window …"),
    }
    return texts.get(key)


def _read(signal):
    """Lines from standard input; ``CHANNEL_CLOSED`` at the end."""
    rest = b''
    while True:
        try:
            chunk = os.read(0, 4096)
        except OSError:
            chunk = b''
        if not chunk:
            break
        rest += chunk
        *lines, rest = rest.split(b'\n')
        for line in lines:
            signal.emit(line.decode('utf-8', 'replace').rstrip('\r'))
    signal.emit(CHANNEL_CLOSED)


def _answer(values):
    try:
        os.write(1, (json.dumps(values, ensure_ascii=False) + '\n').encode('utf-8'))
    except OSError:
        pass


class SplashWindow:
    """Controls ``kit.StartScreen`` by the lines of the channel."""

    def __init__(self, app, folder, *, version):
        from PySide6.QtCore import QTimer
        from PySide6.QtGui import QIcon

        from .. import splash
        from .kit import StartScreen

        self.app = app
        self.folder = folder
        self.times = splash.read_times(folder) if folder else {}
        self.with_update = False
        self.current = None
        self.history = []
        self.keys = []  # step keys: independent of the language, for the test run
        self.watch = None
        self.ended = False
        icon = QIcon(str(splash.ROOT / 'Images' / 'app.png'))
        app.setWindowIcon(icon)
        #: %1 version number.
        self.screen = StartScreen(PRODUCT, StartScreenTexts.tr("Version %1").replace('%1', version),
                                  icon=icon, steps=3, stall_after=splash.STALL_S,
                                  hint=StartScreenTexts.tr("Sign-in and checks continue in the background afterwards; you can search as soon as the window is open."))
        self.position()
        self.pid_timer = QTimer(self.screen)
        self.pid_timer.setInterval(PID_INTERVAL_MS)
        self.pid_timer.timeout.connect(self.check_pid)

    def position(self):
        """Centered on the screen of the last window; only reads the geometry."""
        from PySide6.QtCore import QPoint, QSettings
        from PySide6.QtGui import QGuiApplication
        from PySide6.QtWidgets import QWidget

        target = None
        if self.folder and (Path(self.folder) / 'layout.ini').is_file():
            geometry = QSettings(str(Path(self.folder) / 'layout.ini'), QSettings.Format.IniFormat).value('geometry')
            if geometry:
                probe = QWidget()
                try:
                    if probe.restoreGeometry(geometry):
                        target = QGuiApplication.screenAt(probe.geometry().center())
                finally:
                    probe.deleteLater()
        target = target or QGuiApplication.primaryScreen()
        if target is not None:
            area = target.availableGeometry()
            self.screen.move(area.center() - QPoint(self.screen.width() // 2, self.screen.height() // 2))

    def start(self):
        self.screen.start()
        self.pid_timer.start()

    def line(self, line):
        from .. import splash

        if self.ended:
            return
        if line == CHANNEL_CLOSED:
            self.end()
            return
        command, _, rest = splash_line_from_old(line).partition(' ')
        if command == 'pid' and rest.isdigit():
            if self.watch is not None:
                self.watch.close()
            self.watch = splash.ProcessWatch(int(rest))
            self.check_pid()
        elif command == 'version' and rest:
            known = self.times.get('version', '')
            if known and known != rest:
                #: %1 version number after an update.
                self.screen.set_version(StartScreenTexts.tr("Version %1 · newly installed").replace('%1', rest))
                self.screen.set_hint(StartScreenTexts.tr("The first start after an update takes longer once."))
            else:
                self.screen.set_version(StartScreenTexts.tr("Version %1").replace('%1', rest))
        elif command == 'step':
            key, _, text = rest.partition(' ')
            # A text key is shown in the interface language, any other text unchanged.
            self.step(key, step_text(text or key) or text)
        elif command == 'alive':
            self.screen.beat()
        elif command == 'done':
            self.end()
        elif command == 'state':
            _answer(self.state())
        elif command == 'image' and rest:
            ok = self.screen.grab().save(rest)
            _answer({**self.state(), 'image': Path(rest).name if ok else ''})

    def step(self, key, text):
        from .. import splash

        if key not in splash.STEPS:
            return
        if key == 'update':
            self.with_update = True
        active = [name for name in splash.STEPS if name != 'update' or self.with_update]
        if key not in active or (self.current in active and active.index(key) <= active.index(self.current)):
            return
        self.current = key
        self.history.append(text)
        self.keys.append(key)
        self.screen.steps = len(active)
        self.screen.set_step(active.index(key) + 1, text, splash.expected_seconds(self.times, key))

    def check_pid(self):
        if self.watch is not None and not self.watch.running():
            self.end()

    def state(self):
        screen = self.screen
        geometry = screen.geometry()
        return dict(visible=screen.isVisible(), title=screen.windowTitle(), version=screen.version.text(),
                    step=screen.status.text(), counter=screen.counter.text(), bar=screen.bar.value(),
                    no_response=screen.stall.isVisibleTo(screen), stall_text=screen.stall.text(),
                    hint=screen.hint.text(), steps=list(self.history),
                    key=self.current, key_history=list(self.keys),
                    geometry=[geometry.x(), geometry.y(), geometry.width(), geometry.height()],
                    watched=self.watch.pid if self.watch else 0)

    def end(self):
        if self.ended:
            return
        self.ended = True
        self.pid_timer.stop()
        if self.watch is not None:
            self.watch.close()
        self.screen.finish()
        self.app.quit()


def run(args):
    """Entry point ``main.py --splash <channel> [<settings folder>]``; channel ``-`` is stdin."""
    from .. import splash

    if not 1 <= len(args) <= 2 or args[0] != splash.CHANNEL_STDIN:
        return 2
    from PySide6.QtCore import QObject, QStandardPaths, Signal
    from PySide6.QtWidgets import QApplication

    from .. import __version__

    class Channel(QObject):
        line = Signal(str)

    app = QApplication(sys.argv[:1])
    app.setApplicationName('Synology-Document-Search')
    app.setOrganizationName('SynologyDocumentSearch')
    folder = args[1] if len(args) == 2 else QStandardPaths.writableLocation(
        QStandardPaths.StandardLocation.AppLocalDataLocation)
    from ..i18n_language import install_compiled_catalog, resolve_language, saved_preference

    install_compiled_catalog(app, resolve_language(saved_preference(folder)))
    screen = SplashWindow(app, folder, version=__version__)
    channel = Channel()
    channel.line.connect(screen.line)
    threading.Thread(target=_read, args=(channel.line,), name='splash-channel', daemon=True).start()
    screen.start()
    app.exec()
    # The reading thread is inside os.read; exit without cleanup (nothing to save).
    os._exit(0)
