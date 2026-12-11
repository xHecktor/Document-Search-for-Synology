"""Tolerant document-local PDF search, independent of Synology highlights."""

from dataclasses import dataclass

from PySide6.QtCore import QObject, QRectF, Qt, Signal, QTimer
from PySide6.QtPdf import QPdfDocument

from .document_matches import MatchExcerpt, match_spans, search_patterns, utf16_offsets
from .pdf_text_layer import form_fields


@dataclass(frozen=True)
class PdfMatch:
    page_number: int
    boxes: tuple[QRectF, ...]
    context: MatchExcerpt

    def page(self):
        return self.page_number

    def rectangles(self):
        return self.boxes


class PdfSearch(QObject):
    countChanged = Signal(int)
    textLayerChanged = Signal(object)
    finished = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.document = None
        self.terms = ()
        self.links = []
        self.by_page = {}
        self.has_text = None
        self.searching = False
        self.scan_page = 0
        self.patterns = ()
        self.scan_timer = QTimer(self)
        self.scan_timer.setInterval(0)
        self.scan_timer.timeout.connect(self.scan_text)

    def setDocument(self, document):
        if self.document is not None:
            self.document.statusChanged.disconnect(self.status_changed)
        self.clear()
        self.document = document
        document.statusChanged.connect(self.status_changed, Qt.ConnectionType.QueuedConnection)
        if document.status() == QPdfDocument.Status.Ready:
            self.rebuild()

    def clear(self):
        self.scan_timer.stop()
        self.searching = False
        self.links = []
        self.by_page = {}
        self.has_text = None
        self.countChanged.emit(0)
        self.textLayerChanged.emit(None)

    def status_changed(self, status):
        if status != self.document.status():
            return
        if status == QPdfDocument.Status.Ready:
            self.rebuild()
        else:
            self.clear()

    def setSearchString(self, text):
        self.set_terms((text,))

    def searchString(self):
        return " ".join(self.terms)

    def count(self):
        return len(self.links)

    def resultAtIndex(self, index):
        return self.links[index]

    def links_on_page(self, page):
        return self.by_page.get(page, ())

    def set_terms(self, terms):
        terms = tuple(dict.fromkeys(term.strip() for term in terms if term.strip()))
        if terms != self.terms:
            self.terms = terms
            self.rebuild()

    def rebuild(self):
        self.scan_timer.stop()
        self.patterns = search_patterns(self.terms)
        self.searching = bool(self.patterns) and self._ready()
        self.links = []
        self.by_page = {}
        self.scan_page = 0
        self.countChanged.emit(0)
        if self._ready() and (self.searching or self.has_text is None):
            self.scan_timer.start()
        elif self._ready():
            self.finished.emit()

    def _ready(self):
        return self.document is not None and self.document.status() == QPdfDocument.Status.Ready

    def scan_text(self):
        if not self._ready():
            self.clear()
            return
        page = self.scan_page
        if page < self.document.pageCount():
            text = self.document.getAllText(page).text()
            fields = form_fields(self.document, page)
            if self.has_text is None and (text.strip() or fields):
                self.has_text = True
                self.textLayerChanged.emit(True)
            if self.searching:
                self._collect_page(page, text, fields)
            self.scan_page += 1
        if self.scan_page >= self.document.pageCount() or not self.searching and self.has_text:
            self.scan_timer.stop()
            self.searching = False
            if self.has_text is None:
                self.has_text = False
                self.textLayerChanged.emit(False)
            self.finished.emit()

    def _collect_page(self, page, text, fields):
        matches = []
        spans = tuple(match_spans(text, self.patterns))
        offsets = utf16_offsets(text) if spans else ()
        for index, (start, end) in enumerate(spans):
            selection = self.document.getSelectionAtIndex(page, offsets[start], offsets[end] - offsets[start])
            boxes = tuple(polygon.boundingRect() for polygon in selection.bounds())
            if boxes:
                context = MatchExcerpt(text, spans, index, pdf=True)
                matches.append(PdfMatch(page, boxes, context))
        for value, box in fields:
            field_spans = tuple(match_spans(value, self.patterns))
            matches.extend(PdfMatch(page, (box,), MatchExcerpt(value, field_spans, index))
                           for index in range(len(field_spans)))
        if matches:
            matches.sort(key=lambda match: (round(match.boxes[0].top(), 2), round(match.boxes[0].left(), 2)))
            self.by_page[page] = tuple(enumerate(matches, len(self.links)))
            self.links.extend(matches)
            self.countChanged.emit(len(self.links))
