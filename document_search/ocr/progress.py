"""Thread-local page progress, without document contents or paths."""
from contextlib import contextmanager
from contextvars import ContextVar

from PySide6.QtCore import QObject


class OcrProgressTexts(QObject):
    pass


_observer=ContextVar('ocr_progress',default=None)

@contextmanager
def observe(callback):
    token=_observer.set(callback)
    try:yield
    finally:_observer.reset(token)

def notify(text):
    callback=_observer.get()
    if callback is not None:callback(text)


def file_progress(position, total, detail=''):
    message = OcrProgressTexts.tr("File %1 of %2").replace('%2', str(total)).replace('%1', str(position))
    return OcrProgressTexts.tr("%1 · %2").replace('%2', detail).replace('%1', message) if detail else message


def page_progress(page, total, done):
    """``page`` counts started pages (rising with several cores), not the
    page number, because pages finish out of order (seen on Windows with 0.42.0)."""
    if total:
        text = (OcrProgressTexts.tr("Text recognition: page %1 of %2 recognized") if done
                else OcrProgressTexts.tr("Text recognition: page %1 of %2 in progress")).replace('%2', str(total))
    else:
        text = (OcrProgressTexts.tr("Text recognition: page %1 recognized") if done
                else OcrProgressTexts.tr("Text recognition: page %1 in progress"))
    return text.replace('%1', str(page))
