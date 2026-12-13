"""Job options validated against OCRmyPDF 17.13, never silently applied to ABBYY."""
from PySide6.QtCore import QObject

from ..errors import ConfigurationError


class OcrOptionTexts(QObject):
    pass


def command_options(config,tools,mode):
    flags=[];notes=[]
    if tools.engine=='abbyy':return (),(OcrOptionTexts.tr("Image processing is set by the Hot Folder task."),)
    if config.ocr_rotate_pages:
        if tools.orientation_ready:flags.append('--rotate-pages')
        else:notes.append(OcrOptionTexts.tr("The orientation model is missing; processing without automatic rotation."))
    if config.ocr_deskew:
        if mode=='redo':notes.append(OcrOptionTexts.tr("Deskewing is not applied in the mode “Renew OCR text layer”."))
        else:flags.append('--deskew')
    if config.ocr_pdfa and not tools.ghostscript_ready:
        raise ConfigurationError(OcrOptionTexts.tr("PDF/A needs a function-checked Ghostscript. Check it under Programs or deselect PDF/A."))
    return (*flags,'--output-type','pdfa' if config.ocr_pdfa else 'pdf'),tuple(notes)


def summary(config,engine=None):
    if (engine or config.ocr_engine)=='abbyy':return OcrOptionTexts.tr("Image processing is set by the Hot Folder task")
    return ' · '.join((
        OcrOptionTexts.tr("Orientation on") if config.ocr_rotate_pages else OcrOptionTexts.tr("Orientation off"),
        OcrOptionTexts.tr("Deskew on") if config.ocr_deskew else OcrOptionTexts.tr("Deskew off"),
        OcrOptionTexts.tr("PDF/A on") if config.ocr_pdfa else OcrOptionTexts.tr("PDF/A off")))


def mode_help(mode):
    texts={
        'auto':lambda:OcrOptionTexts.tr("Add to marked pages: recognize only marked image pages without usable text. Existing digital text is kept. Fully searchable files are skipped."),
        'missing':lambda:OcrOptionTexts.tr("Add a missing text layer. For partly searchable files choose “Suitable per file” or “Add missing text”."),
        'mixed':lambda:OcrOptionTexts.tr("Add only missing text on image pages. Existing digital text is kept."),
        'redo':lambda:OcrOptionTexts.tr("The gentle redo mode renews existing OCR. Digital text and vectors are not rasterized on purpose. Check the result; when replacing the original, an unchanged backup is created."),
    }
    return texts[mode]() if mode in texts else ''
