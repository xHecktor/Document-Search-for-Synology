"""Read the installed font families of Windows one by one instead of all in one call of Qt."""
import os
import sys
import threading
import time
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QTimer
from PySide6.QtGui import QFontDatabase

_read = set()
_warmed = set()
_warming = threading.Event()  # set while a worker reads the files
HEAD_BYTES = 256 * 1024


def warm_font_files(cancelled=None, *, folder=None, platform=sys.platform):
    """Runs on a worker: the first access to a font file is slow, reading it does not hold up the interface."""
    if platform != 'win32':
        return
    folder = Path(folder or Path(os.environ.get('WINDIR', 'C:/Windows')) / 'Fonts')
    try:
        files = sorted(folder.iterdir())
    except OSError:
        return
    _warming.set()
    try:
        for file in files:
            if cancelled is not None and cancelled.is_set():
                return
            if file in _warmed:
                continue
            _warmed.add(file)
            try:
                with file.open('rb') as stream:
                    stream.read(HEAD_BYTES)
            except OSError:
                continue  # only a preparation: Qt reads the file itself
    finally:
        _warming.clear()


def read_font_families(platform=sys.platform):
    """One family per step.

    For a sign the font of the interface does not have, Qt reads every family that was not used yet. After a start
    of the computer this takes seconds, and the interface stands still meanwhile."""
    if platform != 'win32':
        return
    for family in QFontDatabase.families():
        if family not in _read:
            _read.add(family)
            QFontDatabase.styles(family)
            yield


def families_read(platform=sys.platform):
    return platform != 'win32' or _read.issuperset(QFontDatabase.families())


class LateSigns(QObject):
    """Signs the font of the interface does not have, on a page that is hidden at first.

    They appear once the font families are read, at the latest when the page is shown."""

    def __init__(self, page, platform=sys.platform):
        super().__init__(page)
        self.page, self.platform = page, platform
        self.waiting = []
        self.steps = None
        page.installEventFilter(self)

    def add(self, label, text):
        if families_read(self.platform) or self.page.isVisible():
            label.setText(text)
            return
        self.waiting.append((label, text))
        if self.steps is None:
            self.steps = read_font_families(self.platform)
            QTimer.singleShot(0, self, self.advance)

    def show(self):
        waiting, self.waiting = self.waiting, []
        for label, text in waiting:
            label.setText(text)

    def advance(self):
        """One part per turn of the event loop, none while the user types or a worker reads the files."""
        if not self.waiting:
            return
        activity = getattr(self.page.window().parentWidget(), 'activity', None)
        if _warming.is_set() or activity is not None and time.monotonic() - activity.last_input_at < .35:
            QTimer.singleShot(50, self, self.advance)
            return
        started = time.monotonic()
        for _ in self.steps:
            if time.monotonic() - started > .008:
                QTimer.singleShot(0, self, self.advance)
                return
        self.show()

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.Show and self.waiting:
            self.show()
        return False
