"""In-process use/update leases for optional binaries, never a search-wide lock."""
from contextlib import contextmanager
import threading
from .errors import ConfigurationError
from PySide6.QtCore import QObject


class ToolUsageTexts(QObject):
    pass


_lock=threading.RLock()
_readers={}
_writers={}


@contextmanager
def using(*tools):
    owner=threading.get_ident()
    with _lock:
        if any(_writers.get(tool) not in (None,owner) for tool in tools):
            raise ConfigurationError(lambda: ToolUsageTexts.tr("The program is being updated. Try again afterwards."))
        for tool in tools:_readers[tool]=_readers.get(tool,0)+1
    try:yield
    finally:
        with _lock:
            for tool in tools:_readers[tool]-=1


@contextmanager
def updating(*tools):
    owner=threading.get_ident()
    with _lock:
        if any(_readers.get(tool,0) or _writers.get(tool) is not None for tool in tools):
            raise ConfigurationError(lambda: ToolUsageTexts.tr("An own processing job is still running. Request the update again afterwards."))
        for tool in tools:_writers[tool]=owner
    try:yield
    finally:
        with _lock:
            for tool in tools:_writers.pop(tool,None)
