"""Text files in the preview."""
from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QTextEdit

from ..document_matches import MatchExcerpt, match_spans, search_patterns, utf16_offsets
from ..text_preview import TextPreview, display_text
from ..theme import color as theme_color


class TextView(QObject):
    matches_changed = Signal(int, int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.text = TextPreview()
        self.terms = []
        self.text_matches = []
        self.match_contexts = []
        self.match_index = -1

    def load(self, content, name, *, terms=None):
        if terms is not None:
            self.terms = list(terms)
        self.text.setPlainText(display_text(content, name))
        self.mark_text()

    def clear(self):
        self.text.clear()
        self.text.setExtraSelections([])
        self.text_matches = []
        self.match_contexts = []
        self.match_index = -1

    def search(self, terms):
        self.terms = list(terms)
        self.mark_text()

    def move_match(self, delta):
        if self.text_matches:
            self.match_index = (self.match_index + delta) % len(self.text_matches)
            self.text.setTextCursor(self.text_matches[self.match_index])
            self.text.ensureCursorVisible()
        self.matches_changed.emit(self.match_index, len(self.text_matches))

    def mark_text(self):
        text = self.text.toPlainText()
        spans = tuple(match_spans(text, search_patterns(self.terms), limit=200))
        offsets = utf16_offsets(text) if spans else ()
        selections = []
        self.text_matches = []
        self.match_contexts = []
        for index, (start, end) in enumerate(spans):
            cursor = QTextCursor(self.text.document())
            cursor.setPosition(offsets[start])
            cursor.setPosition(offsets[end], QTextCursor.MoveMode.KeepAnchor)
            selection = QTextEdit.ExtraSelection()
            selection.cursor = cursor
            selection.format.setBackground(theme_color(self.text, "match_background"))
            selection.format.setForeground(theme_color(self.text, "match_text"))
            selections.append(selection)
            self.text_matches.append(cursor)
            self.match_contexts.append(MatchExcerpt(text, spans, index))
        self.text.setExtraSelections(selections)
        self.match_index = -1
        self.move_match(1)
