"""Known Folder and browser executable lookup, without command-shell parsing."""
from document_search import console_process

from document_search import external
import ctypes
import os
from pathlib import Path
import subprocess
from ..errors import ConfigurationError
from PySide6.QtCore import QObject


class WindowsFilesTexts(QObject):
    pass



def downloads_directory():
    if os.name != 'nt':
        return Path.home()/'Downloads'
    from ctypes import wintypes
    import uuid
    folder = (ctypes.c_ubyte*16).from_buffer_copy(uuid.UUID('374de290-123f-4565-9164-39c4925e467b').bytes_le)
    shell = ctypes.WinDLL('shell32',use_last_error=True)
    ole = ctypes.WinDLL('ole32')
    shell.SHGetKnownFolderPath.argtypes = (ctypes.c_void_p,wintypes.DWORD,wintypes.HANDLE,ctypes.POINTER(ctypes.c_void_p))
    shell.SHGetKnownFolderPath.restype = ctypes.c_long
    ole.CoTaskMemFree.argtypes = (ctypes.c_void_p,)
    pointer = ctypes.c_void_p()
    if shell.SHGetKnownFolderPath(ctypes.byref(folder),0,None,ctypes.byref(pointer)) < 0:
        raise ConfigurationError(lambda: WindowsFilesTexts.tr("The Windows download folder could not be determined."))
    try:
        return Path(ctypes.wstring_at(pointer))
    finally:
        ole.CoTaskMemFree(pointer)


def browser_executable():
    if os.name != 'nt':
        raise ConfigurationError(lambda: WindowsFilesTexts.tr("Opening in the browser is only available on Windows."))
    from ctypes import wintypes
    shlwapi = ctypes.WinDLL('shlwapi')
    query = shlwapi.AssocQueryStringW
    query.argtypes = (wintypes.DWORD,ctypes.c_int,wintypes.LPCWSTR,wintypes.LPCWSTR,wintypes.LPWSTR,ctypes.POINTER(wintypes.DWORD))
    query.restype = ctypes.c_long
    length = wintypes.DWORD(32768)
    buffer = ctypes.create_unicode_buffer(length.value)
    if query(0,2,'http','open',buffer,ctypes.byref(length)) < 0 or not buffer.value:
        raise ConfigurationError(lambda: WindowsFilesTexts.tr("The default browser for HTTP could not be determined."))
    return buffer.value


def open_in_browser(path):
    external.dispatch('browser',Path(path).absolute().as_uri(),lambda:console_process.popen([browser_executable(),Path(path).absolute().as_uri()],shell=False, purpose='browser', gui=True))
