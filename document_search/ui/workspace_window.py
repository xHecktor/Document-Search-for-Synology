"""Modeless workspaces remain owned for cleanup and appear in Windows taskbar previews."""
import os
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QApplication
from .kit import tokens


class WorkspaceDialog(QDialog):
    def __init__(self, parent=None, *, key=None):
        super().__init__(parent)
        self.setWindowModality(Qt.WindowModality.NonModal)
        self.setWindowFlags(
            Qt.WindowType.Window | Qt.WindowType.WindowTitleHint
            | Qt.WindowType.WindowSystemMenuHint | Qt.WindowType.WindowCloseButtonHint
            | Qt.WindowType.WindowMinimizeButtonHint | Qt.WindowType.WindowMaximizeButtonHint
        )
        from .window_state import track_window
        track_window(self, key)

    def create_layout(self):
        from PySide6.QtWidgets import QVBoxLayout
        layout=QVBoxLayout(self);layout.setContentsMargins(*([tokens.SPACE_XL]*4));layout.setSpacing(tokens.SPACE_L)
        layout.setProperty('marginMode','kit');layout.setProperty('spacingMode','inherited')
        return layout

    def showEvent(self, event):
        super().showEvent(event)
        if os.name == "nt" and QApplication.platformName() == "windows":
            import ctypes
            from ctypes import wintypes
            user = ctypes.WinDLL("user32", use_last_error=True)
            user.GetWindowLongW.argtypes = (wintypes.HWND, ctypes.c_int)
            user.GetWindowLongW.restype = wintypes.LONG
            user.SetWindowLongW.argtypes = (wintypes.HWND, ctypes.c_int, wintypes.LONG)
            user.SetWindowLongW.restype = wintypes.LONG
            # Owned dialogs normally disappear from taskbar thumbnails. An app
            # window stays switchable while its Qt parent still owns its lifetime.
            handle = int(self.winId())
            style = user.GetWindowLongW(handle, -20)
            user.SetWindowLongW(handle, -20, (style | 0x40000) & ~0x80)
            set_parent = user.SetWindowLongPtrW if ctypes.sizeof(ctypes.c_void_p) == 8 else user.SetWindowLongW
            set_parent.argtypes = (wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t)
            set_parent.restype = ctypes.c_ssize_t
            set_parent(handle, -8, 0)  # GWLP_HWNDPARENT, native owner only.
            user.SetWindowPos.argtypes = (wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT)
            user.SetWindowPos.restype = wintypes.BOOL
            user.SetWindowPos(handle, None, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0004 | 0x0010 | 0x0020)
