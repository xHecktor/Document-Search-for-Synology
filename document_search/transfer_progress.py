"""Worker-local transfer observations, independent of API instances and Qt."""
from contextlib import contextmanager
from contextvars import ContextVar

_observer = ContextVar('transfer_observer', default=None)


@contextmanager
def observe(callback):
    previous = _observer.get()
    token = _observer.set(callback)
    try:
        yield previous or _ignore
    finally:
        _observer.reset(token)


def report(phase, transferred=0, total=None):
    callback = _observer.get()
    if callback is not None:
        callback(phase, transferred, total)


def _ignore(phase, transferred, total):
    pass
