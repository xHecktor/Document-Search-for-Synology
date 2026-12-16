"""The user's five immutable SVG resources, with one renderer and legend."""
from functools import lru_cache
from pathlib import Path
from types import MappingProxyType
from PySide6.QtCore import QObject, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QGridLayout, QLabel, QVBoxLayout
from ..storage_status import STATUSES,UNKNOWN
from .kit import Section, Hint, Button, ButtonRow

class StorageLegendTexts(QObject):
    pass


ASSET_FILES = MappingProxyType({name: Path(__file__).parent / 'resources' / 'storage' / (name + '.svg') for name in STATUSES})


@lru_cache(maxsize=5)
def status_icon(name):
    if name not in ASSET_FILES:
        raise ValueError('Unknown storage status icon')
    icon = QIcon(str(ASSET_FILES[name]))
    if icon.isNull():
        raise ValueError('Storage status icon is missing or invalid')
    return icon


def draw_status_badge(painter, rect, name):
    icon = status_icon(name)
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    icon.paint(painter, rect.toRect())
    painter.restore()


class StorageLegend(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(StorageLegendTexts.tr("Icons in the result list"))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16,16,16,16);layout.setSpacing(12)
        layout.setProperty('marginMode','kit');layout.setProperty('spacingMode','inherited')
        section=Section(StorageLegendTexts.tr("Storage status"));layout.addWidget(section)
        grid = QGridLayout()
        side = self.fontMetrics().height() * 2
        for row, status in enumerate((*STATUSES.values(),UNKNOWN)):
            label = QLabel()
            if status.icon:label.setPixmap(status_icon(status.icon).pixmap(16,16))
            label.setAccessibleName(status.text)
            grid.addWidget(label, row, 0)
            caption=status.text
            text = Hint('\n'.join((caption, status.explanation)))
            text.setWordWrap(True)
            grid.addWidget(text, row, 1)
        section.add_layout(grid)
        note = Hint(StorageLegendTexts.tr("Filters, file information and icons use the same storage states. Origin and labels are separate metadata."))
        note.setWordWrap(True)
        layout.addWidget(note)
        close=Button(StorageLegendTexts.tr("Close"));close.clicked.connect(self.reject)
        layout.addWidget(ButtonRow([close]))
        self.resize(self.fontMetrics().horizontalAdvance('M') * 55, self.sizeHint().height())


def show_storage_legend(parent):
    StorageLegend(parent).exec()
