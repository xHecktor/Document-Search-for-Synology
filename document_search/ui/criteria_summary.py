"""Compact presentation of the existing condition_sentence output, no encoder."""
from .kit import Button
from .kit import ScrollPane

from .theme import set_margins, set_spacing

from PySide6.QtCore import QEvent, QObject, QSize, Qt
from PySide6.QtGui import QPainter, QPainterPath, QPalette, QPen, QTextLayout, QTextOption
from PySide6.QtWidgets import QApplication, QHBoxLayout, QLabel, QScrollArea, QSizePolicy, QVBoxLayout, QWidget


from .kit import IconButton


class CriteriaSummaryTexts(QObject):
    pass


class StructureHistoryButton(IconButton):
    def __init__(self,redo=False):
        super().__init__('chevron-right' if redo else 'chevron-left',CriteriaSummaryTexts.tr('Redo structure change') if redo else CriteriaSummaryTexts.tr('Undo structure change'))
        self.redo=redo


class CriteriaSummary(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.full_text = ""
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        layout = QVBoxLayout(self)
        set_margins(layout, 'flat')
        set_spacing(layout, compact=False,compound=True)
        head = QHBoxLayout()
        set_margins(head, 'flat')
        self.toggle = Button()
        self.toggle.setText(CriteriaSummaryTexts.tr("Search logic"))
        self.toggle.setCheckable(True)
        self.toggle.setAccessibleName(CriteriaSummaryTexts.tr("Show or hide the complete search logic"))
        self.toggle.toggled.connect(self.expand)
        self.copy = Button()
        self.copy.setText(CriteriaSummaryTexts.tr("Copy"))
        self.copy.setAccessibleName(CriteriaSummaryTexts.tr("Copy the complete search expression"))
        self.copy.setToolTip(CriteriaSummaryTexts.tr("Copy the complete expression including all groups"))
        self.copy.clicked.connect(lambda: QApplication.clipboard().setText(self.full_text))
        head.addWidget(self.toggle)
        head.addStretch()
        head.addWidget(self.copy)
        layout.addLayout(head)
        self.preview = QLabel()
        self.preview.setTextFormat(Qt.TextFormat.PlainText)
        self.preview.setWordWrap(True)
        self.preview.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.preview.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.preview)
        self.full = QLabel()
        self.full.setTextFormat(Qt.TextFormat.PlainText)
        self.full.setWordWrap(True)
        self.full.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.full.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse
                                        | Qt.TextInteractionFlag.TextSelectableByKeyboard)
        self.full.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.full.setAccessibleName(CriteriaSummaryTexts.tr("Complete search logic"))
        self.scroll = ScrollPane(surface='window')
        self.scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setWidget(self.full)
        self.scroll.hide()
        layout.addWidget(self.scroll)
        self.resize_text()

    def set_text(self, text):
        if text != self.full_text:
            self.full_text = text
            self.full.setText(text)
            self.preview.setAccessibleDescription(text)
            self.resize_text()

    def expand(self, expanded):
        self.resize_text()

    def visible_lines(self, expanded=False):
        if getattr(self.window(), 'compact_filter_summary', False) or self.window().height()<400:
            return 1
        return (3 if self.window().height()<500 else 6) if expanded else 2

    def resize_text(self):
        if not hasattr(self,'preview'):
            return
        self.preview.setText(self.full_text)
        self.preview.setAccessibleName(CriteriaSummaryTexts.tr('Complete search logic'))
        self.preview.hide()
        self.scroll.show()
        width=max(1,self.scroll.viewport().width()-self.style().pixelMetric(self.style().PixelMetric.PM_ScrollBarExtent))
        height=max(self.full.fontMetrics().lineSpacing(),self.full.heightForWidth(width))
        self.full.setMinimumHeight(height)
        maximum=self.full.fontMetrics().lineSpacing()*self.visible_lines(self.toggle.isChecked())
        self.scroll.setFixedHeight(min(height,maximum)+2*self.scroll.frameWidth())
        self.toggle.setToolTip(CriteriaSummaryTexts.tr('Show more search logic') if not self.toggle.isChecked() else CriteriaSummaryTexts.tr('Show less search logic'))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.resize_text()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.FontChange:
            self.resize_text()
