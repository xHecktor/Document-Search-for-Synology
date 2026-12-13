"""Positioned words from public Qt PDF APIs, prepared on a separate document."""
from bisect import bisect_left
from dataclasses import dataclass
import re
from PySide6.QtCore import QObject, QBuffer, QByteArray, QIODevice, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFontMetricsF
from PySide6.QtPdf import QPdfDocument
from ...pdf_audit.readability import unusable_character
from ..kit.tokens import LIGHT



class PositionTextTexts(QObject):
    pass


def unreadable_text_notice():
    return PositionTextTexts.tr("This page also contains unreadable original text (control characters), hidden here.")

@dataclass(frozen=True)
class PositionedWord:
    text: str
    rect: tuple

def positioned_words(document,page,fields=(),cancelled=None):
    whole = document.getAllText(page)
    text=whole.text();words=[];offset=0;previous=0
    filtered = ''.join(' ' if unusable_character(character) else character for character in text)
    hidden = filtered != text
    shift = 0

    def prefix_length(index):
        prefix = document.getSelectionAtIndex(page, 0, index).text()
        return len(prefix.encode('utf-16-le')) // 2

    for match in re.finditer(r'\S+',filtered):
        if cancelled is not None and cancelled.is_set():return (), False
        offset+=len(text[previous:match.start()].encode('utf-16-le'))//2
        start=offset
        count=len(match[0].encode('utf-16-le'))//2
        offset+=count;previous=match.end()
        selection=document.getSelectionAtIndex(page,start + shift,count)
        if hidden and selection.text() != match[0]:
            # Qt's text can omit undecodable glyphs that still occupy selection indices.
            indices = range(max(0, start), max(start, whole.endIndex()) + 1)
            position = bisect_left(indices, start, key=prefix_length)
            if position < len(indices):
                shift = indices[position] - start
                selection = document.getSelectionAtIndex(page, start + shift, count)
        rect=selection.boundingRectangle().normalized()
        if not rect.isEmpty():words.append(PositionedWord(match[0],(rect.x(),rect.y(),rect.width(),rect.height())))
    words.extend(PositionedWord(value,tuple(rect)) if isinstance(rect,(list,tuple)) else PositionedWord(value,(rect.x(),rect.y(),rect.width(),rect.height())) for value,rect in fields)
    return tuple(words), hidden

def extract_page(data,page,fields,cancelled):
    from shiboken6 import delete
    document=QPdfDocument(None);buffer=QBuffer();buffer.setData(QByteArray(data));buffer.open(QIODevice.OpenModeFlag.ReadOnly)
    try:
        document.load(buffer)
        if cancelled.is_set():return (), False
        return positioned_words(document,page,fields,cancelled)
    finally:
        document.close();buffer.close();delete(document);delete(buffer)


@dataclass(frozen=True)
class FieldSelection:
    text_value: str
    rect: object
    def bounds(self):
        from PySide6.QtGui import QPolygonF
        return (QPolygonF(self.rect),)
    def text(self):return self.text_value


def line_word_metrics(words):
    """Group by baseline with a robust height median, including tall outliers."""
    from statistics import median
    groups=[]
    for word in sorted(words,key=lambda word:(word.rect[1]+word.rect[3],word.rect[0])):
        baseline=word.rect[1]+word.rect[3]
        group=next((group for group in groups if abs(baseline-median(w.rect[1]+w.rect[3] for w in group))<=max(1,median(w.rect[3] for w in group)/4)),None)
        if group is None:group=[];groups.append(group)
        group.append(word)
    return tuple((word,median(w.rect[3] for w in group)) for group in groups for word in group)


def paint_position_text(view, painter, page):
    size = view.page_sizes[page]
    words = view.position_words.get(page)
    painter.setPen(Qt.GlobalColor.black)
    if words is None:
        if page in view.failed_text_pages:
            text = PositionTextTexts.tr("Could not determine text positions on the PDF page.")
        else:
            view.request_position_text(page)
            text = PositionTextTexts.tr("Preparing text …")
        painter.drawText(QRectF(20, 20, size.width() - 40, 40), Qt.TextFlag.TextWordWrap, text)
        return
    for word, height in line_word_metrics(words):
        rect = QRectF(*word.rect)
        font = view.font()
        font.setPointSizeF(max(1, height * 72 / view.logicalDpiY()))
        font.setPointSizeF(font.pointSizeF() * height / max(1, QFontMetricsF(font).height()))
        metrics = QFontMetricsF(font)
        painter.save()
        painter.setFont(font)
        painter.translate(rect.left(), rect.bottom() - metrics.descent())
        painter.scale(rect.width() / max(.001, metrics.horizontalAdvance(word.text)), 1)
        painter.drawText(QPointF(), word.text)
        painter.restore()
    if page in view.hidden_text_pages:
        painter.save()
        painter.setPen(QColor(LIGHT.muted))
        painter.drawText(QRectF(12, max(0, size.height() - 40), max(0, size.width() - 24), 38),
                         Qt.AlignmentFlag.AlignBottom | Qt.TextFlag.TextWordWrap, unreadable_text_notice())
        painter.restore()
