"""Menu button for the search scope: filename, content or both."""
from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QActionGroup
from PySide6.QtWidgets import QMenu

from .kit import MenuButton
from .theme import SEARCH_HEIGHT


class ModeSelectorTexts(QObject):
    pass


def search_modes():
    both = ModeSelectorTexts.tr("Filename + document content")
    return (
        (both, both, "all"),
        (ModeSelectorTexts.tr("Filename only"), ModeSelectorTexts.tr("Filename"), "name"),
        (ModeSelectorTexts.tr("Document content only"), ModeSelectorTexts.tr("Content"), "content"),
    )


class ModeSelector(MenuButton):
    """Search mode as a menu button with a combo-box-like API.

    The mode menu edits only the search scope. Related terms have their own switch.
    """

    currentIndexChanged = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent=parent)
        self.setMinimumHeight(SEARCH_HEIGHT)
        self.menu_ = QMenu(self)
        self.group = QActionGroup(self)
        self.group.setExclusive(True)
        self.compact=False
        self.labels = []
        self.actions_ = []
        for long, short, value in search_modes():
            action = self.menu_.addAction(long)
            action.setCheckable(True)
            action.setData(value)
            self.group.addAction(action)
            action.triggered.connect(
                lambda checked=False, a=action: self.setCurrentIndex(
                    self.actions_.index(a)
                )
            )
            self.actions_.append(action)
            self.labels.append(short)
        self.setMenu(self.menu_)
        self.index = -1
        self.setCurrentIndex(0)
        # The text carries the arrow; the style's indicator would overlap it.
        self.setAccessibleName(ModeSelectorTexts.tr("Search mode and options"))
        self.setToolTip(self.actions_[self.index].text())

    def count(self):
        return len(self.actions_)

    def minimumSizeHint(self):
        # The chosen mode is part of the query and must stay fully readable.
        return self.sizeHint()

    def currentIndex(self):
        return self.index

    def currentData(self):
        return self.actions_[self.index].data()

    def findData(self, value):
        return next(
            (i for i, action in enumerate(self.actions_) if action.data() == value), -1
        )

    def setItemText(self, index, text):
        self.labels[index] = text
        self.refresh()

    def setCurrentIndex(self, index):
        if not 0 <= index < len(self.actions_):
            return
        self.actions_[index].setChecked(True)
        if index == self.index:
            return
        self.index = index
        self.refresh()
        self.currentIndexChanged.emit(index)

    def refresh(self):
        suffix = ""
        compact_labels = (ModeSelectorTexts.tr("Name + content"), ModeSelectorTexts.tr("Filename"), ModeSelectorTexts.tr("Content"))
        caption = compact_labels[self.index] if self.compact else self.labels[self.index]
        self.setText(caption+suffix)
        self.setToolTip(self.actions_[self.index].text() + suffix)
        self.setAccessibleDescription(self.toolTip())
