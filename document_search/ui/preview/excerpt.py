"""TextView formatting and scrolling for the current excerpt."""

from PySide6.QtCore import QEvent, QObject, QTimer
from PySide6.QtGui import QFont, QTextCharFormat, QTextCursor

from ..document_matches import MatchExcerpt, match_spans, search_patterns, utf16_offsets
from ..kit import tokens
from ...search.highlights import snippet_parts


def nas_excerpt(raw, terms):
    """Keep the NAS marks, joining those that belong to one local match."""
    chunks = snippet_parts(raw)
    text = ''.join(value for value, _ in chunks)
    marks = []
    offset = 0
    for value, marked in chunks:
        end = offset + len(value)
        if marked:
            marks.append((offset, end))
        offset = end
    found = match_spans(text, search_patterns(terms))
    if not marks:
        return MatchExcerpt(text, tuple(found))
    # Prefer the first mark supplied by the index. A local match can join
    # separate NAS marks around a line break without replacing index evidence.
    spans = []
    for start, end in sorted((*marks, *found)):
        if spans and start < spans[-1][1]:
            spans[-1] = spans[-1][0], max(end, spans[-1][1])
        else:
            spans.append((start, end))
    active = next(index for index, (start, end) in enumerate(spans) if start <= marks[0][0] < end)
    return MatchExcerpt(text, tuple(spans), active)


def span_rect(view, span):
    start, end = span
    cursor = QTextCursor(view.document())
    cursor.setPosition(start)
    first = view.cursorRect(cursor)
    cursor.setPosition(end - 1)
    last = view.cursorRect(cursor)
    cursor.setPosition(end)
    after = view.cursorRect(cursor)
    if last.top() == after.top():
        last = last.united(after)
    return first.united(last)


class ExcerptPresentation(QObject):
    def __init__(self, view):
        super().__init__(view)
        self.view = view
        self.spans = ()
        self.parts = ()
        self.colors = ()
        self.center_timer = QTimer(self)
        self.center_timer.setSingleShot(True)
        self.center_timer.timeout.connect(self.center)
        view.viewport().installEventFilter(self)

    def set_parts(self, parts):
        palette = tokens.palette(self.view)
        colors = (palette.find_active, palette.find_match)
        if parts == self.parts and colors == self.colors:
            return
        self.parts, self.colors = parts, colors
        text = ''.join(value for value, _ in parts)
        self.view.setPlainText(text)
        offsets = utf16_offsets(self.view.toPlainText())
        cursor = QTextCursor(self.view.document())
        spans = []
        cursor.beginEditBlock()
        position = 0
        trailing_cr = False
        for value, role in parts:
            # QTextDocument normalizes CRLF even when a mark ends between CR and LF.
            end = position + len(value.replace('\r\n', '\n')) - int(trailing_cr and value.startswith('\n'))
            if role and end > position:
                span = offsets[position], offsets[end]
                char_format = QTextCharFormat()
                char_format.setBackground(palette.color(role))
                if role == 'find_active':
                    char_format.setFontWeight(QFont.Weight.DemiBold)
                cursor.setPosition(span[0])
                cursor.setPosition(span[1], QTextCursor.MoveMode.KeepAnchor)
                cursor.mergeCharFormat(char_format)
                spans.append((span, role))
            position = end
            if value:
                trailing_cr = value.endswith('\r')
        cursor.endEditBlock()
        self.spans = tuple(spans)

    def center(self):
        for span, role in self.spans:
            if role == 'find_active':
                bar = self.view.verticalScrollBar()
                offset = span_rect(self.view, span).center().y() - self.view.viewport().rect().center().y()
                bar.setValue(bar.value() + offset)
                break

    def eventFilter(self, obj, event):
        if event.type() in (QEvent.Type.Resize, QEvent.Type.Show):
            self.center_timer.start(0)
        elif event.type() == QEvent.Type.PaletteChange:
            self.set_parts(self.parts)
            self.center_timer.start(0)
        return False
