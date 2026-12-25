"""PDF pages in the preview: loading, page, zoom, text search and form fields."""
from dataclasses import dataclass
from PySide6.QtCore import QObject,Qt,Signal,QBuffer,QByteArray,QIODevice
from PySide6.QtPdf import QPdfDocument
from PySide6.QtPdfWidgets import QPdfView
from ..pdf_viewer import PdfViewer
from ..pdf_search import PdfSearch
from PySide6.QtWidgets import QLabel, QToolButton
from ..kit import Choice, NumberField, TextField
from ..theme import set_enabled,Segmented




class PdfViewTexts(QObject):
    pass


@dataclass(frozen=True)
class PdfControls:
    zoom: Choice
    zoom_percent: NumberField
    page_input: NumberField
    page_indicator: QLabel
    match_previous: QToolButton
    match_next: QToolButton
    local_search: TextField
    notice: QLabel
    pdf_display: Segmented


class PdfView(QObject):
    metadata_ready=Signal(object)
    toolbar_changed=Signal()
    matches_changed=Signal(int,int)
    state_changed=Signal(str)
    message_requested=Signal(str,str)
    display_requested=Signal(int)
    text_layer_changed=Signal(object)
    def __init__(self,controls,parent=None):
        super().__init__(parent)
        self.zoom=controls.zoom
        self.zoom_percent=controls.zoom_percent
        self.page_input=controls.page_input
        self.page_indicator=controls.page_indicator
        self.notice=controls.notice
        self.pdf_display=controls.pdf_display
        self.pdf=PdfViewer(parent);self.document=QPdfDocument(self);self.search_model=PdfSearch(self)
        self.pdf.setDocument(self.document);self.pdf.setPageMode(QPdfView.PageMode.MultiPage);self.pdf.setZoomMode(QPdfView.ZoomMode.FitToWidth)
        self.search_model.setDocument(self.document);self.pdf.setSearchModel(self.search_model)
        self.buffer=None;self.terms=[];self.match_index=-1;self.pending_match_delta=0;self._applying_zoom=False
        self.search_model.countChanged.connect(self.pdf_matches_changed)
        self.search_model.textLayerChanged.connect(self.text_layer_changed.emit)
        self.pdf.pageNavigator().currentPageChanged.connect(self.update_page_indicator)
        self.pdf.zoomFactorChanged.connect(self.sync_zoom_factor);self.pdf.zoomModeChanged.connect(self.sync_zoom_mode)
        self.document.statusChanged.connect(self.pdf_status, Qt.ConnectionType.QueuedConnection)
        self.pdf.firstImagePainted.connect(lambda:self.state_changed.emit("loaded"))
    def load(self,data,terms,notice):
        from ..pdf_text_layer import load_form_fields
        self.terms=list(terms)
        from ...preview.pdf_metadata import read_metadata
        try:self.metadata_ready.emit(read_metadata(data))
        except Exception:pass
        self.document._sds_pdf_bytes=data
        load_form_fields(self.document,data)
        self.buffer=QBuffer(self);self.buffer.setData(QByteArray(data));self.buffer.open(QIODevice.OpenModeFlag.ReadOnly)
        self.pdf.resume_document();self.document.load(self.buffer)
        self.pdf.document_changed()
    def clear(self):
        self.document._sds_pdf_bytes = b''
        self.document._sds_form_fields = {}
        self.pdf.prepare_close()
        self.document.close()
        self.search_model.clear()
        self.search_model.set_terms(())
        if self.buffer:self.buffer.close();self.buffer.deleteLater();self.buffer=None
        self.match_index=-1;self.pending_match_delta=0;self._restoring_match=None;self.restore_from_text=None;self._restoring_fraction=None
    def search(self, text):
        self.terms = [text] if text.strip() else []
        self.search_model.set_terms(self.terms)

    def move_match(self,delta):
        count=self.search_model.count()
        if count:
            self.match_index=(self.match_index+delta)%count;self.pdf.setCurrentSearchResultIndex(self.match_index)
        elif self.search_model.terms:self.pending_match_delta=delta
        self.matches_changed.emit(self.match_index,count)
    def pdf_status(self,status):
        if status != self.document.status():return
        if status==QPdfDocument.Status.Error:self.message_requested.emit(PdfViewTexts.tr("Can't preview this PDF. The file may be encrypted or damaged."),'error')
        elif status==QPdfDocument.Status.Ready:
            self.display_requested.emit(self.pdf_display.currentIndex())
            self.search_model.set_terms(self.terms)
            transition=getattr(self,'restore_from_text',None)
            if transition is not None:
                self.restore_from_text=None
                from PySide6.QtCore import QTimer
                def restore():
                    if self.document.status()!=QPdfDocument.Status.Ready:return
                    fraction,index=transition;self._restoring_fraction=fraction
                    bar=self.pdf.verticalScrollBar();bar.setValue(round(fraction*bar.maximum()));self.pdf.navigation_revision+=1
                    if index>=0:
                        self._restoring_match=index;self.pdf_matches_changed()
                QTimer.singleShot(0,self.pdf,restore)
        self.update_page_indicator()

    def apply_zoom(self, *args):
        mode = self.zoom.currentData()
        self._applying_zoom = True
        try:
            if mode in ("custom", "actual"):
                self.pdf.setZoomFactor(
                    self.zoom_percent.value() / 100 if mode == "custom" else 1.0
                )
            else:
                self.pdf.setZoomMode(
                    QPdfView.ZoomMode.FitInView
                    if mode in ("page","spread")
                    else QPdfView.ZoomMode.FitToWidth
                )
        finally:
            self._applying_zoom = False


    def sync_zoom_factor(self, value):
        # The 100% preset already uses Custom internally. A later zoom changes
        # only the factor, so mode synchronization cannot rely on modeChanged.
        self.sync_zoom_mode(self.pdf.zoomMode())
        self.zoom_percent.blockSignals(True)
        self.zoom_percent.setValue(round(value * 100))
        self.zoom_percent.blockSignals(False)


    def sync_zoom_mode(self, mode):
        if self._applying_zoom:
            return
        key = (
            "page"
            if mode == QPdfView.ZoomMode.FitInView
            else "width" if mode == QPdfView.ZoomMode.FitToWidth else "custom"
        )
        self.zoom.blockSignals(True)
        self.zoom.setCurrentIndex(self.zoom.findData(key))
        self.zoom.blockSignals(False)



    def set_layout(self,key,checked):
        self.pdf.set_layout(**{key:checked})

    def rotate(self):
        # Rotate an in-memory copy; the user's document is never rewritten.
        import io
        from pypdf import PdfReader,PdfWriter
        data=getattr(self.document,'_sds_pdf_bytes',b'')
        if not data:return
        page=self.pdf.pageNavigator().currentPage();writer=PdfWriter();writer.clone_document_from_reader(PdfReader(io.BytesIO(data)))
        for item in writer.pages:item.rotate(90)
        stream=io.BytesIO();writer.write(stream)
        self.clear();self.load(stream.getvalue(),self.terms,'')
        self.document._sds_pdf_bytes=stream.getvalue()
        from PySide6.QtCore import QTimer
        QTimer.singleShot(0,self.pdf,lambda:self.pdf.go_to(page))

    def restore_zoom(self, mode, percent):
        if mode=='spread':self.pdf.set_two_page_mode(True);mode='page'
        self.zoom.blockSignals(True)
        self.zoom_percent.blockSignals(True)
        self.zoom.setCurrentIndex(max(0, self.zoom.findData(mode)))
        self.zoom_percent.setValue(percent)
        self.zoom.blockSignals(False)
        self.zoom_percent.blockSignals(False)
        self.apply_zoom()


    def update_page_indicator(self, *_):
        count=self.document.pageCount()
        page=self.pdf.pageNavigator().currentPage()+1 if count else 0
        self.page_indicator.setText(PdfViewTexts.tr("of %Ln", "", count) if count else "")
        self.page_input.blockSignals(True)
        self.page_input.setMaximum(max(1,count));self.page_input.setValue(max(1,page))
        self.page_input.blockSignals(False)
        set_enabled(self.page_input,bool(count),PdfViewTexts.tr("Open a PDF preview first."))
        self.toolbar_changed.emit()


    def jump(self, delta):
        navigator = self.pdf.pageNavigator()
        page = max(
            0, min(self.document.pageCount() - 1, navigator.currentPage() + delta)
        )
        navigator.jump(page, navigator.currentLocation(), navigator.currentZoom())


    def pdf_matches_changed(self, *args):
        count = self.search_model.count()
        if count and getattr(self,'_restoring_match',None) is not None:
            self.match_index=min(self._restoring_match,count-1);self._restoring_match=None;self.pdf.setCurrentSearchResultIndex(self.match_index,center=False)
            fraction=getattr(self,'_restoring_fraction',None)
            if fraction is not None:
                bar=self.pdf.verticalScrollBar();bar.setValue(round(fraction*bar.maximum()));self.pdf.navigation_revision+=1;self._restoring_fraction=None
        elif count and self.match_index < 0:
            self.match_index = count-1 if self.pending_match_delta<0 else 0
            self.pending_match_delta=0
            self.pdf.setCurrentSearchResultIndex(self.match_index)
        elif count:
            self.match_index = min(self.match_index, count - 1)
        else:
            self.match_index = -1
        if count:
            self.pending_match_delta = 0
        self.matches_changed.emit(self.match_index,count)
