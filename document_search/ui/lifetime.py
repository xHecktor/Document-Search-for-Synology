"""Bind replies to the lifetime of a widget.

A function (lambda, closure) connected to a long-lived signal (main window, background tasks) stays
connected when the window whose widgets it touches has already been deleted; the next call ends with
``RuntimeError``. ``connect_for`` connects to the slot of a small relay instead, which is a child of
``widget``: Qt deletes it together with the widget and disconnects it at that point.
"""
from PySide6.QtCore import QObject, Slot


class _Relay(QObject):
    def __init__(self, widget, callback):
        super().__init__(widget)
        self._callback = callback

    @Slot()
    def call(self):
        self._callback()


def connect_for(widget, signal, callback):
    """``signal`` (without arguments) calls ``callback`` only as long as ``widget`` exists."""
    relay = _Relay(widget, callback)
    signal.connect(relay.call)
    return relay
