"""Stop application event filters before Qt destroys its widget tree."""
import atexit
import time
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QApplication
from shiboken6 import isValid, delete


def finish_widgets():
    app = QApplication.instance()
    if app is None or not isValid(app):
        return
    for name in ('_reason_visibility', '_sds_wheel_routing'):
        observer = getattr(app, name, None)
        if observer is not None and isValid(observer):
            stop = getattr(observer, 'shutdown', getattr(observer, 'stop', None))
            if stop is not None:
                stop()
    # A script can request the asynchronous close without entering app.exec().
    # Finish that close before Python releases the widget override functions;
    # QApplication's later native hide otherwise calls into finalized Python.
    closing=[widget for widget in QApplication.topLevelWidgets()
             if widget.__dict__.get('_close_coordinator') is not None]
    deadline=time.monotonic()+8.25
    while any(isValid(widget) and widget.isVisible() for widget in closing) and time.monotonic()<deadline:
        app.processEvents()
        time.sleep(.001)
    for widget in closing:
        if isValid(widget) and not widget.isVisible():delete(widget)
    QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)


def install(app):
    if not getattr(app, '_sds_shutdown_installed', False):
        app._sds_shutdown_installed = True
        atexit.register(finish_widgets)
