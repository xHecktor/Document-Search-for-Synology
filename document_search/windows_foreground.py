"""Classify foreground windows without exporting titles, paths or handles."""
import ntpath
import os


BROWSERS = frozenset({'msedge.exe', 'chrome.exe', 'firefox.exe', 'brave.exe', 'opera.exe'})


def window_kind(class_name, process_name='', *, own_process=False):
    process_name = ntpath.basename(process_name).casefold()
    if (class_name in {'Chrome_WidgetWin_1', 'MozillaWindowClass'}
            and process_name in BROWSERS):
        return 'browser'
    if class_name in {'CabinetWClass', 'ExploreWClass'} and process_name == 'explorer.exe':
        return 'explorer'
    if own_process and class_name.startswith('Qt') and 'QWindow' in class_name:
        return 'app'
    return 'other'


def _window_api():
    import ctypes
    from ctypes import wintypes
    user = ctypes.WinDLL('user32', use_last_error=True)
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    user.GetForegroundWindow.restype = wintypes.HWND
    user.GetClassNameW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
    user.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
    user.SetForegroundWindow.argtypes = (wintypes.HWND,)
    user.IsWindowVisible.argtypes = (wintypes.HWND,)
    kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.QueryFullProcessImageNameW.argtypes = (wintypes.HANDLE, wintypes.DWORD,
                                                wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD))
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)

    def classify(handle):
        name = ctypes.create_unicode_buffer(256)
        if not handle or not user.GetClassNameW(handle, name, len(name)):
            return 'unknown'
        process_id = wintypes.DWORD()
        user.GetWindowThreadProcessId(handle, ctypes.byref(process_id))
        own = process_id.value == os.getpid()
        process = kernel.OpenProcess(0x1000, False, process_id.value)
        if not process:
            return window_kind(name.value, own_process=own)
        try:
            executable = ctypes.create_unicode_buffer(32768)
            length = wintypes.DWORD(len(executable))
            if not kernel.QueryFullProcessImageNameW(process, 0, executable, ctypes.byref(length)):
                return window_kind(name.value, own_process=own)
            return window_kind(name.value, executable.value, own_process=own)
        finally:
            kernel.CloseHandle(process)
    return user, classify


def foreground_kind():
    if os.name != 'nt':
        return 'unsupported'
    user, classify = _window_api()
    return classify(user.GetForegroundWindow())


def focus_kind(expected):
    if os.name != 'nt':
        return False
    import ctypes
    from ctypes import wintypes
    user, classify = _window_api()
    callback = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    found = []

    def inspect(handle, parameter):
        if user.IsWindowVisible(handle) and classify(handle) == expected:
            found.append(handle)
            return False
        return True

    user.EnumWindows.argtypes = (callback, wintypes.LPARAM)
    user.EnumWindows(callback(inspect), 0)
    return bool(found and user.SetForegroundWindow(found[0]))
