"""One boundary for opening URLs, files and the Windows Shell.

The scenario recorder is installed for the entire run, including worker threads.
It authorizes real external effects only for an explicitly opted-in action step.
"""
from document_search import console_process

import os
import threading
from contextvars import ContextVar

_lock = threading.RLock()
_recorder = None
_executing = threading.local()
permission = ContextVar('external_permission', default=None)
_permission_source = None


def install(recorder, permission_source=None):
    global _recorder, _permission_source
    with _lock:
        if _recorder is not None:
            raise RuntimeError('Ein Öffnungsrekorder ist bereits aktiv.')
        _recorder = recorder
        _permission_source = permission_source


def uninstall(recorder):
    global _recorder, _permission_source
    with _lock:
        if _recorder is recorder:
            _recorder = None
            _permission_source = None


def capture_permission():
    captured = permission.get()
    if captured is not None:
        return captured
    with _lock:
        return _permission_source() if _permission_source else None


def recording():
    with _lock:
        return _recorder is not None


def dispatch(kind, target, operation):
    if getattr(_executing, 'active', False):
        return operation()
    with _lock:
        recorder = _recorder
    if recorder is not None and not recorder(kind, target):
        return True
    _executing.active = True
    try:
        return operation()
    finally:
        _executing.active = False


def open_url(url):
    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QDesktopServices
    value = url if isinstance(url, QUrl) else QUrl(str(url))
    return dispatch('browser', value.toString(QUrl.ComponentFormattingOption.FullyEncoded),
                    lambda: QDesktopServices.openUrl(value))


def open_file(path, opener=None):
    def execute():
        if os.name == 'nt' and os.path.isdir(path):
            from .explorer_window import activate_folder
            if activate_folder(path): return True
        return (opener or os.startfile)(str(path))
    return dispatch('datei', str(path), execute)


def reveal(paths, opener=None):
    from .drive.explorer import reveal_files
    paths = tuple(map(str, paths))
    return dispatch('explorer', paths, lambda: (opener or reveal_files)(paths))


def open_program(path):
    """Explicit manual program launch, no document arguments or shell expansion."""
    import subprocess
    return dispatch('programm',str(path),lambda:console_process.popen([str(path)],stdin=subprocess.DEVNULL, purpose='manual_program', gui=True))
