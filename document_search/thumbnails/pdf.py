"""First-page miniatures using the existing Qt PDF engine and guarded reads."""
from PySide6.QtCore import QBuffer,QByteArray,QIODevice,QSize,Qt
from PySide6.QtPdf import QPdfDocument
from ..preview.reader import read_document_bytes
from ..errors import ConfigurationError,UserCancelled
from PySide6.QtCore import QObject


class PdfTexts(QObject):
    pass



def pdf_thumbnail(path,cancelled,edge=512):
    data=read_document_bytes(path,cancelled)
    if not data.startswith(b'%PDF-'):
        raise ConfigurationError(lambda: PdfTexts.tr("No valid PDF thumbnail available."))
    buffer=QBuffer()
    buffer.setData(QByteArray(data))
    buffer.open(QIODevice.OpenModeFlag.ReadOnly)
    document=QPdfDocument()
    try:
        document.load(buffer)
        if cancelled.is_set():
            raise UserCancelled()
        if document.status()!=QPdfDocument.Status.Ready or document.pageCount()<1:
            raise ConfigurationError(lambda: PdfTexts.tr("No PDF thumbnail available."))
        points=document.pagePointSize(0)
        size=points.toSize().scaled(QSize(edge,edge),Qt.AspectRatioMode.KeepAspectRatio)
        image=document.render(0,size)
        if cancelled.is_set():
            raise UserCancelled()
        return image if not image.isNull() else None
    finally:
        document.close()
        buffer.close()
