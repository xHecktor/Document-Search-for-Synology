"""Thread-local page progress, without document contents or paths."""
from contextlib import contextmanager
from contextvars import ContextVar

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
    message = f'Datei {position} von {total}'
    return f'{message} · {detail}' if detail else message


def page_progress(page, total, done):
    """``page`` zählt begonnene Seiten (bei mehreren Kernen steigend, nicht die
    Seitennummer, die durcheinander fertig wird; Windows-Prüfung 0.42.0)."""
    position = f'{page} von {total}' if total else str(page)
    state = 'erkannt' if done else 'in Arbeit'
    return f'Texterkennung: Seite {position} {state}'
