"""Private temporary PDF storage, including a protected Windows DACL."""
from contextlib import contextmanager
import atexit
import os
from pathlib import Path
import tempfile
import time
from .. import diagnostics
from ..errors import ConfigurationError

from PySide6.QtCore import QObject


class OcrTempTexts(QObject):
    pass


@contextmanager
def private_directory(*, prefix):
    temporary=tempfile.TemporaryDirectory(prefix=prefix)
    try:
        protect_directory(temporary.name)
        yield temporary.name
    finally:
        cleanup_directory(temporary)


def cleanup_directory(temporary, *, at_exit=False):
    """Retry transient Windows locks after users of the directory have returned.

    Cleanup must never replace a published result or the original exception.
    A persistent lock is recorded separately and retried once at shutdown.
    TemporaryDirectory retains its normal read-only-file and symlink handling.
    """
    started=time.monotonic()
    for attempt in range(1,6):
        try:
            temporary.cleanup()
        except OSError as error:
            if isinstance(error,PermissionError) and attempt<5:
                time.sleep(.05*attempt)
                continue
            diagnostics.event('private_temp_cleanup',code='locked' if isinstance(error,PermissionError) else 'failed',
                attempt=attempt,elapsed_ms=round((time.monotonic()-started)*1000),exception=type(error).__name__)
            if not at_exit:atexit.register(cleanup_directory,temporary,at_exit=True)
            return False
        if attempt>1:
            diagnostics.event('private_temp_cleanup',code='recovered',attempt=attempt,
                elapsed_ms=round((time.monotonic()-started)*1000))
        return True


def protect_directory(name):
    """Apply the same owner-only policy to persistent application storage."""
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        security = ctypes.WinDLL("advapi32", use_last_error=True)
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        descriptor = ctypes.c_void_p()
        security.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p]
        security.SetFileSecurityW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_void_p]
        kernel.LocalFree.argtypes = [ctypes.c_void_p]
        # Owner Rights and SYSTEM; no inherited grants to other accounts.
        if not security.ConvertStringSecurityDescriptorToSecurityDescriptorW(
                "D:P(A;OICI;FA;;;OW)(A;OICI;FA;;;SY)", 1, ctypes.byref(descriptor), None):
            raise ConfigurationError(OcrTempTexts.tr("Temporary PDF protection could not be set up."))
        try:
            if not security.SetFileSecurityW(str(name), 0x80000004, descriptor):
                raise ConfigurationError(OcrTempTexts.tr("Temporary PDF protection could not be set up."))
        finally:
            kernel.LocalFree(descriptor)
    else:
        Path(name).chmod(0o700)
