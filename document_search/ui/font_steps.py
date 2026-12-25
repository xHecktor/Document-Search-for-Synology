"""Read the installed font families of Windows one by one instead of all in one call of Qt."""
import sys

from PySide6.QtGui import QFontDatabase

_read = set()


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
