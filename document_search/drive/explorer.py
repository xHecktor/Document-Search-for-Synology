"""Select local/SMB/cache files through the Windows Shell, with HRESULT fallback."""
from document_search import console_process

import ctypes
import ntpath
import os
import subprocess
from ..errors import ConfigurationError
from PySide6.QtCore import QObject


class ExplorerTexts(QObject):
    pass



class ShellSelectionError(ConfigurationError):
    pass


def absolute_path(path):
    # os.path on Windows is ntpath. Use the same normalization in portable tests.
    return ntpath.normpath(ntpath.abspath(path))


def reveal_files(paths):
    from .. import external
    paths = tuple(paths)
    return external.dispatch('explorer', paths, lambda: _reveal_files(paths))


def _reveal_files(paths):
    if os.name != 'nt':
        raise ConfigurationError(lambda: ExplorerTexts.tr("Files can only be selected on Windows."))
    groups={}
    for path in dict.fromkeys(absolute_path(path) for path in paths):
        groups.setdefault(ntpath.normcase(ntpath.dirname(path)),[]).append(path)
    for members in groups.values():
        try:
            select_in_folder(tuple(members))
        except ShellSelectionError:
            # Only a failed native HRESULT permits the legacy single-file path.
            for path in members:
                console_process.popen(f'explorer.exe /select,"{path}"',shell=False, purpose='explorer', gui=True)


def select_in_folder(paths):
    from .. import external
    paths = tuple(paths)
    return external.dispatch('explorer', paths, lambda: _select_in_folder(paths))


def _select_in_folder(paths):
    """Retain absolute parent/file PIDLs and pass their child IDs to the Shell."""
    paths=tuple(absolute_path(path) for path in paths)
    if not paths:
        return
    from ctypes import wintypes as w
    shell=ctypes.WinDLL('shell32',use_last_error=True)
    ole=ctypes.WinDLL('ole32',use_last_error=True)
    pointer=ctypes.c_void_p
    shell.SHParseDisplayName.argtypes=(w.LPCWSTR,pointer,ctypes.POINTER(pointer),w.DWORD,pointer)
    shell.SHParseDisplayName.restype=ctypes.c_long
    shell.ILFindLastID.argtypes=(pointer,)
    shell.ILFindLastID.restype=pointer
    shell.SHOpenFolderAndSelectItems.argtypes=(pointer,w.UINT,ctypes.POINTER(pointer),w.DWORD)
    shell.SHOpenFolderAndSelectItems.restype=ctypes.c_long
    ole.CoInitializeEx.argtypes=(pointer,w.DWORD)
    ole.CoInitializeEx.restype=ctypes.c_long
    ole.CoTaskMemFree.argtypes=(pointer,)
    ole.CoUninitialize.argtypes=()
    initialized=ole.CoInitializeEx(None,2)
    allocated=[]
    try:
        if initialized < 0 and initialized != -2147417850:  # Existing COM apartment is usable.
            raise ShellSelectionError(lambda: ExplorerTexts.tr("Windows could not start the Explorer selection."))
        def parse(path):
            value=pointer()
            if shell.SHParseDisplayName(path,None,ctypes.byref(value),0,None)<0:
                if value:
                    ole.CoTaskMemFree(value)
                raise ShellSelectionError(lambda: ExplorerTexts.tr("Windows could not select the chosen path."))
            allocated.append(value)
            return value
        parent=parse(ntpath.dirname(paths[0]))
        children=[shell.ILFindLastID(parse(path)) for path in paths]
        array=(pointer*len(children))(*children)
        if shell.SHOpenFolderAndSelectItems(parent,len(children),array,0)<0:
            raise ShellSelectionError(lambda: ExplorerTexts.tr("Windows could not select the chosen files."))
    finally:
        for value in allocated:
            ole.CoTaskMemFree(value)
        if initialized>=0:
            ole.CoUninitialize()
