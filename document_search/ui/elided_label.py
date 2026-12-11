"""One-line label that shortens its text at the end and keeps it as tooltip."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QSizePolicy


class ElidedLabel(QLabel):
    def __init__(self, text="", parent=None):
        super().__init__(parent)
        self.full = ""
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setText(text)

    def setText(self, text):
        self.full = text
        self.setToolTip(text)
        self.refresh()

    def text(self):
        return self.full

    def refresh(self):
        shown = self.fontMetrics().elidedText(self.full, Qt.TextElideMode.ElideRight, max(0, self.width()))
        super().setText(shown if self.width() > 0 else self.full)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.refresh()
