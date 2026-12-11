"""A Windows timer-queue watchdog whose callback needs no Python thread."""
import ctypes
from ctypes import wintypes


def process_api():
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.GetCurrentProcess.argtypes = ()
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.TerminateProcess.argtypes = (wintypes.HANDLE, wintypes.UINT)
    kernel.TerminateProcess.restype = wintypes.BOOL
    return kernel


class WindowsExitTimer:
    def __init__(self):
        if ctypes.sizeof(ctypes.c_void_p) != 8:
            raise OSError('Der native Schließwächter benötigt 64 Bit.')
        kernel = self.kernel = process_api()
        kernel.CreateTimerQueueTimer.argtypes = (
            ctypes.POINTER(wintypes.HANDLE), wintypes.HANDLE, ctypes.c_void_p, ctypes.c_void_p,
            wintypes.DWORD, wintypes.DWORD, wintypes.ULONG)
        kernel.CreateTimerQueueTimer.restype = wintypes.BOOL
        kernel.DeleteTimerQueueTimer.argtypes = (wintypes.HANDLE, wintypes.HANDLE, wintypes.HANDLE)
        kernel.DeleteTimerQueueTimer.restype = wintypes.BOOL
        self.timer = wintypes.HANDLE()
        # On Win64 both signatures take two integer-class arguments. The
        # pseudo-handle fits the first. BOOLEAN occupies the low byte of
        # TerminateProcess's UINT exit code. The callback caller ignores the return.
        callback = ctypes.cast(kernel.TerminateProcess, ctypes.c_void_p)
        if not kernel.CreateTimerQueueTimer(
                ctypes.byref(self.timer), None, callback, kernel.GetCurrentProcess(),
                14_000, 0, 0x8):  # WT_EXECUTEONLYONCE
            raise ctypes.WinError(ctypes.get_last_error())

    def cancel(self):
        if self.timer is None:
            return
        # INVALID_HANDLE_VALUE makes deletion wait until any callback has returned.
        if not self.kernel.DeleteTimerQueueTimer(None, self.timer, wintypes.HANDLE(-1)):
            raise ctypes.WinError(ctypes.get_last_error())
        self.timer = None
