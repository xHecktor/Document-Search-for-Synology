"""Observe native window input without seeing child paint/layout events."""
from PySide6.QtCore import QObject, QEvent
from PySide6.QtGui import QWindow
from PySide6.QtWidgets import QApplication
from shiboken6 import isValid, getCppPointer


def application_filters(app=None):
    """Track public installs/removals; Qt has no filter enumeration API."""
    app = app or QApplication.instance()
    if '_input_application_filters' not in app.__dict__:
        from weakref import WeakSet
        installed = app._input_application_filters = WeakSet()
        install, remove = app.installEventFilter, app.removeEventFilter
        def add(observer):
            install(observer); installed.add(observer)
        def discard(observer):
            remove(observer); installed.discard(observer)
        app.installEventFilter, app.removeEventFilter = add, discard
    return tuple(observer for observer in app._input_application_filters if isValid(observer))


class WindowInput(QObject):
    def __init__(self, parent, callback, window=None):
        super().__init__(parent)
        self.callback = callback
        self.window = window
        self.handles = set()
        self.stopped = False
        self.app = QApplication.instance()
        application_filters(self.app)
        self.app.focusWindowChanged.connect(self.attach_windows)
        if window is not None:
            window.installEventFilter(self)
        self.attach_windows()

    def attach_windows(self, *_):
        if self.stopped:return
        widgets = QApplication.topLevelWidgets()
        for widget in widgets:
            if not isValid(widget): continue
            if self.window is not None and widget is not self.window and not self.window.isAncestorOf(widget):continue
            handle = widget.windowHandle()
            identity = getCppPointer(handle)[0] if handle is not None else None
            if handle is not None and identity not in self.handles:
                self.handles.add(identity)
                handle.installEventFilter(self)
                # Qt owns the native handle. Retaining its Python wrapper here
                # extends it into QApplication teardown and can reenter deletion.
                handle.destroyed.connect(lambda _=None, key=identity: self.handles.discard(key))

    def eventFilter(self, watched, event):
        if watched is self.window:
            if event.type() in (QEvent.Type.Show, QEvent.Type.WinIdChange): self.attach_windows()
            return False
        if not isinstance(watched, QWindow): return False
        if event.type() not in (QEvent.Type.MouseButtonPress, QEvent.Type.KeyPress,
                                QEvent.Type.Wheel, QEvent.Type.TouchBegin): return False
        if hasattr(event, 'globalPosition'):
            target = QApplication.widgetAt(event.globalPosition().toPoint())
        else:
            target = QApplication.focusWidget()
        return bool(self.callback(target, event))

    def stop(self):
        if self.stopped:return
        self.stopped=True
        self.app.focusWindowChanged.disconnect(self.attach_windows)
        if self.window is not None and isValid(self.window): self.window.removeEventFilter(self)
        for handle in self.app.allWindows():
            if isValid(handle): handle.removeEventFilter(self)
        self.handles.clear()
