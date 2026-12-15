"""Date fields in the format of the system region that also take an ISO date (task 43 D1, 6d).

The display format comes from ``i18n.date_display_format`` (order and separators of
``QLocale.system()``). Typing or pasting "2026-03-05" works in every region; the field then
shows the date in the region's format.
"""
import re

from PySide6.QtCore import QDate, QDateTime, QTime
from PySide6.QtGui import QValidator

from ..i18n import date_display_format
from . import kit

# An ISO date or the start of one, with an optional time: "2026", "2026-03-0", "2026-03-05 10:30".
_ISO = re.compile(r"\d{1,4}(?:-\d{0,2}(?:-\d{0,2}(?:[ T]\d{0,2}(?::\d{0,2}(?::\d{0,2})?)?)?)?)?")


def iso_moment(text):
    """``QDateTime`` for a complete ISO date or date with time, otherwise an invalid one."""
    text = text.strip()
    if not _ISO.fullmatch(text):
        return QDateTime()
    day_text, _, time_text = text.replace("T", " ").partition(" ")
    day = QDate.fromString(day_text, "yyyy-M-d")
    if not day.isValid() or len(day_text.split("-")) != 3 or len(day_text.split("-")[0]) != 4:
        return QDateTime()
    if not time_text:
        return QDateTime(day, QTime(0, 0))
    for pattern in ("H:m:s", "H:m"):
        moment = QTime.fromString(time_text, pattern)
        if moment.isValid():
            return QDateTime(day, moment)
    return QDateTime()


class _IsoInput:
    """Validation and parsing that also take ISO text; everything else stays as Qt does it."""

    def validate(self, text, pos):
        result = super().validate(text, pos)
        state = result[0] if isinstance(result, tuple) else result
        if state != QValidator.State.Invalid or not _ISO.fullmatch(text.strip()):
            return result
        moment = iso_moment(text)
        within = moment.isValid() and self.minimumDateTime() <= moment <= self.maximumDateTime()
        return (QValidator.State.Acceptable if within else QValidator.State.Intermediate), text, pos

    def dateTimeFromText(self, text):
        moment = iso_moment(text)
        if moment.isValid():
            # A date without a time keeps the time the field has.
            return moment if ":" in text else QDateTime(moment.date(), self.time())
        return super().dateTimeFromText(text)


# The names stay those of the kit fields: text snapshots name widgets by their class.
class DateField(_IsoInput, kit.DateField):
    def __init__(self, parent=None):
        super().__init__(parent, display_format=date_display_format())


class DateTimeField(_IsoInput, kit.DateTimeField):
    def __init__(self, parent=None):
        super().__init__(parent, display_format=date_display_format(with_time=True))

