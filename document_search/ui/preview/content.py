from ..kit import TextField
from dataclasses import dataclass
from PySide6.QtCore import QObject,Signal
from PySide6.QtGui import QPixmap
from PySide6.QtPdf import QPdfDocument
from PySide6.QtWidgets import QLabel, QStackedWidget, QToolButton
from ..theme import Segmented
from ..text_preview import TextPreview
from ..image_preview import ImagePreview
from ..pdf_viewer import PdfViewer
from ..pdf_search import PdfSearch



class ContentTexts(QObject):
    pass


@dataclass(frozen=True)
class ContentControls:
    title: QLabel
    notice: QLabel
    stack: QStackedWidget
    message: QLabel
    text: TextPreview
    pdf: PdfViewer
    image_view: ImagePreview
    document: QPdfDocument
    search_model: PdfSearch
    local_search: TextField
    previous: QToolButton
    next: QToolButton
    match_previous: QToolButton
    match_next: QToolButton
    pdf_display: Segmented
    csv_table: object = None


def download_message(size):
    if size is None:
        return ContentTexts.tr("File information is available. The file size is unknown. Choose “Load preview” to request a preview.")
    from ...formatting import file_size

    return ContentTexts.tr("Large file (%1): choose “Load preview” to request a preview.").replace("%1", file_size(size))


class PreviewContent(QObject):
    page_changed=Signal()
    clear_requested=Signal()
    state_changed=Signal(str)
    pdf_requested=Signal(bytes,object,str)
    table_requested=Signal(object)
    text_requested=Signal(str,str)
    image_requested=Signal(object)
    resize_requested=Signal()
    toolbar_changed=Signal()
    mark_requested=Signal()
    document_cleared=Signal()
    document_shown=Signal(str)
    def __init__(self,controls,*,settings,display_key,parent=None):
        super().__init__(parent)
        self.title=controls.title
        self.notice=controls.notice
        self.stack=controls.stack
        self.message=controls.message
        self.csv_table=controls.csv_table
        self.text=controls.text
        self.pdf=controls.pdf
        self.image_view=controls.image_view
        self.document=controls.document
        self.search_model=controls.search_model
        self.local_search=controls.local_search
        self.previous=controls.previous
        self.next=controls.next
        self.pdf_display=controls.pdf_display
        self.requires_download = False
        self.display_settings=settings;self.display_key=display_key;self.terms=[];self.preview_state='leer';self._pdf_active=False;self.image_pixmap=None
    def clear_document(self):
        self.requires_download = False
        self._pdf_active=False;self._table_active=False;self.clear_requested.emit();self.image_pixmap=None
        self.document_cleared.emit()

    def set_notice(self,text):
        self.notice.setText(text)
        self.notice.setVisible(bool(text))

    def set_state(self, state):
        self.preview_state=state
        self.state_changed.emit(state)


    def content_ready(self):
        current=self.stack.currentWidget()
        if current is self.pdf:
            return self.document.status()==QPdfDocument.Status.Ready and self.document.pageCount()>0 and self.pdf.text_ready() and self.pdf.image_painted
        if current is self.image_view:
            return self.image_pixmap is not None and not self.image_pixmap.isNull()
        return current is self.csv_table or current is self.text and bool(self.text.toPlainText())


    def show_message(self, message, *, state='hinweis'):
        self.clear_document()
        self.message.setText(message)
        self.stack.setCurrentWidget(self.message)
        self.set_state(state)
        self.previous.hide()
        self.next.hide()
        self.set_notice('')
        self.page_changed.emit()


    def show_preview(self, preview, name):
        transition=None
        if preview.kind=='pdf' and self.stack.currentWidget() is self.text and getattr(self.text,'page_mode',False):
            bar=self.text.verticalScrollBar();owner=self.parent()
            transition=(bar.value()/max(1,bar.maximum()),owner.text_part.match_index)
        self.clear_document()
        self.text.set_page_mode(preview.kind == 'text' and preview.awaiting_pages)
        if transition is not None:self.parent().pdf_part.restore_from_text=transition
        self.set_state("laden")
        self.title.setObjectName("previewFilename")
        self.title.setText(name)
        self.title.setToolTip("")
        notice = ContentTexts.tr("Preparing page view …") if preview.awaiting_pages else preview.notice
        self.set_notice(notice)
        self.base_notice = preview.notice
        self.local_search.setText(" ".join(self.terms))
        if preview.kind == "message":
            self.requires_download = preview.requires_download and preview.size is not None
            self.message.setText(download_message(preview.size) if preview.requires_download else preview.content)
            self.stack.setCurrentWidget(self.message)
            self.previous.hide()
            self.next.hide()
        elif preview.kind == 'table':
            self._table_active=True
            self.stack.setCurrentWidget(self.csv_table)
            self.table_requested.emit(preview.content)
            self.text_requested.emit(preview.content.text,name)
            from ...formatting import number
            from ...preview.tabular import MAX_ROWS

            if preview.content.total > MAX_ROWS:
                self.set_notice(ContentTexts.tr("First %1 of %2 rows")
                                .replace("%1", number(MAX_ROWS))
                                .replace("%2", number(preview.content.total)))
            else:
                self.set_notice("")
            self.mark_requested.emit()
            self.toolbar_changed.emit()
        elif preview.kind == "text":
            if not preview.content:
                self.show_message(ContentTexts.tr("The file contains no text that can be displayed."),state="hinweis")
                return
            self.stack.setCurrentWidget(self.text)
            self.text_requested.emit(preview.content,name)
            self.previous.hide()
            self.next.hide()
        elif preview.kind == "image":
            self.image_pixmap = QPixmap.fromImage(preview.content)
            self.image_requested.emit(preview.content)
            self.stack.setCurrentWidget(self.image_view)
            self.previous.hide()
            self.next.hide()
            self.resize_requested.emit()
        else:
            self._pdf_active=True
            self.stack.setCurrentWidget(self.pdf);self.previous.show();self.next.show()
            self.pdf_requested.emit(preview.content,self.terms,preview.notice)
        self.pdf_display_changed(self.pdf_display.currentIndex())
        self.page_changed.emit()
        self.document_shown.emit(preview.kind)
        if self.content_ready() and not getattr(self.text,'page_mode',False):self.set_state('geladen')
        elif preview.kind=='message':self.set_state('hinweis')


    def has_local_text(self):
        return self.stack.currentWidget() is self.text or self.stack.currentWidget() is self.pdf and self.search_model.has_text is True


    def pdf_display_changed(self,index):
        self.display_settings.setValue(self.display_key,index)
        self.pdf.set_display_mode(index)
        if self._pdf_active:
            self.stack.setCurrentWidget(self.pdf)
            self.refresh_pdf_text();self.toolbar_changed.emit()


    def refresh_pdf_text(self):
        if self._pdf_active:self.pdf.viewport().update()

    def text_layer_changed(self, has_text):
        if self.stack.currentWidget() == self.pdf:
            base = getattr(self, "base_notice", "")
            self.set_notice(
                (base + "\n" if base else "")
                + (
                    ContentTexts.tr("This PDF contains no searchable text. Check whether it needs OCR.")
                    if has_text is False
                    else ""
                )
            )
