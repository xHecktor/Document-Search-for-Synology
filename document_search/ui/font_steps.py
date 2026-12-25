"""Read the installed font families of Windows one by one instead of all in one call of Qt."""
import os
import sys
from pathlib import Path

from PySide6.QtGui import QFontDatabase

_read = set()
_warmed = set()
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
