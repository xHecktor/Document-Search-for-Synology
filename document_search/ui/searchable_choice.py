"""A single, searchable field catalog without accepting arbitrary field names."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCompleter
from .kit import Choice
from .filter_picker import FilterPicker


class SearchableChoice(Choice):
    def __init__(self, parent=None):
        super().__init__(parent=parent)
        self.field_popup=None
        self.setEditable(True)
        self.setInsertPolicy(Choice.InsertPolicy.NoInsert)
        self.completer().setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        self.completer().setFilterMode(Qt.MatchFlag.MatchContains)
        self.completer().setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.completer().activated[str].connect(self.select_label)
        self.lineEdit().editingFinished.connect(self.restore_label)

    def select_label(self, label):
        index = self.findText(label)
        if index >= 0:
            self.setCurrentIndex(index)

    def restore_label(self):
        self.setEditText(self.itemText(self.currentIndex()))

    def showPopup(self):
        if self.field_popup is None:
            self.field_popup=FilterPicker(self,show_footer=False)
            self.field_popup.candidates=lambda:[('Alle Suchfilter',tuple(self.itemData(i) for i in range(self.count())))]
            self.field_popup.field_chosen.connect(self.choose_field)
        self.field_popup.open_at(self)

    def hidePopup(self):
        if self.field_popup is not None:self.field_popup.hide()
        super().hidePopup()

    def choose_field(self,field):
        index=self.findData(field)
        if index>=0:self.setCurrentIndex(index)
        self.hidePopup();self.setFocus(Qt.FocusReason.PopupFocusReason)
