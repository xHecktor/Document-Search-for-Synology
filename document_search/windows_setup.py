"""Elevate foreign installers, wait in their worker and retain Windows errors."""
import ctypes
from ctypes import wintypes
from contextvars import ContextVar
from pathlib import Path
import subprocess
import time

from .errors import ConfigurationError, UserCancelled
from PySide6.QtCore import QObject


class WindowsSetupTexts(QObject):
    pass


owner_hwnd = ContextVar('setup_owner_hwnd', default=0)


class ShellExecuteInfo(ctypes.Structure):
    _fields_ = [('cbSize', wintypes.DWORD), ('fMask', wintypes.ULONG),
                ('hwnd', wintypes.HWND), ('lpVerb', wintypes.LPCWSTR),
                ('lpFile', wintypes.LPCWSTR), ('lpParameters', wintypes.LPCWSTR),
                ('lpDirectory', wintypes.LPCWSTR), ('nShow', ctypes.c_int),
                ('hInstApp', wintypes.HINSTANCE), ('lpIDList', ctypes.c_void_p),
                ('lpClass', wintypes.LPCWSTR), ('hkeyClass', wintypes.HKEY),
                ('dwHotKey', wintypes.DWORD), ('hIcon', wintypes.HANDLE),
                ('hProcess', wintypes.HANDLE)]


def start_failure(error, *, ghostscript=False):
    from . import diagnostics
    code = getattr(error, 'winerror', None) or getattr(error, 'errno', None) or -1
    declined = (WindowsSetupTexts.tr("Administrator rights were declined, Ghostscript was not installed.") if ghostscript else
                WindowsSetupTexts.tr("Administrator rights were declined, the program was not installed."))
    text = (declined if code == 1223 else WindowsSetupTexts.tr("The program could not be started (Windows error %1).").replace("%1", str(code)))
    failure = ConfigurationError(text)
    failure.code = failure.winerror = code
    failure.diagnostic_reason = text
    diagnostics.event('process_failed', kind='Programme', code=code, reason=text)
    return failure


class WindowsSetupApi:
    def __init__(self):
        self.shell = ctypes.WinDLL('shell32', use_last_error=True)
        self.kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        self.shell.ShellExecuteExW.argtypes = [ctypes.POINTER(ShellExecuteInfo)]
        self.shell.ShellExecuteExW.restype = wintypes.BOOL
        self.kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        self.kernel.WaitForSingleObject.restype = wintypes.DWORD
        self.kernel.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        self.kernel.GetExitCodeProcess.restype = wintypes.BOOL
        self.kernel.CloseHandle.argtypes = [wintypes.HANDLE]

    def launch(self, info):
        if not self.shell.ShellExecuteExW(ctypes.byref(info)):
            raise ctypes.WinError(ctypes.get_last_error())
        return info.hProcess

    def wait(self, handle):
        result = self.kernel.WaitForSingleObject(handle, 100)
        if result == 0xFFFFFFFF: raise ctypes.WinError(ctypes.get_last_error())
        return result == 0

    def exit_code(self, handle):
        value = wintypes.DWORD()
        if not self.kernel.GetExitCodeProcess(handle, ctypes.byref(value)):
            raise ctypes.WinError(ctypes.get_last_error())
        return value.value

    def close(self, handle): self.kernel.CloseHandle(handle)


def run_elevated(command, event, *, timeout=600, api=None):
    if event.is_set(): raise UserCancelled()
    api = api or WindowsSetupApi()
    info = ShellExecuteInfo()
    info.cbSize = ctypes.sizeof(info)
    info.fMask = 0x40  # SEE_MASK_NOCLOSEPROCESS
    info.hwnd = owner_hwnd.get()
    info.lpVerb = 'runas'
    info.lpFile = str(command[0])
    info.lpParameters = subprocess.list2cmdline(list(map(str, command[1:])))
    info.lpDirectory = str(Path(command[0]).parent)
    info.nShow = 1  # SW_SHOWNORMAL
    try:
        handle = api.launch(info)
        if not handle: raise OSError("No process handle from the Windows setup.")
    except OSError as error:
        raise start_failure(error, ghostscript='ghostscript' in str(command[0]).casefold()) from None
    try:
        deadline = time.monotonic() + (timeout or 600)
        while not api.wait(handle):
            # The foreign installer owns its cancellation; never terminate it.
            if event.is_set(): raise UserCancelled()
            if time.monotonic() >= deadline:
                raise ConfigurationError(lambda: WindowsSetupTexts.tr("Installation: time limit reached; end the Windows setup in its window if needed."))
        code = api.exit_code(handle)
        if event.is_set(): raise UserCancelled()
        return code, ''
    except OSError as error:
        raise start_failure(error, ghostscript='ghostscript' in str(command[0]).casefold()) from None
    finally:
        api.close(handle)
