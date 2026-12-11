"""Rückmeldungen an die Lebensdauer eines Widgets binden (Runde L2).

Eine Funktion (Lambda, Closure), die an ein langlebiges Signal gehängt wird (Hauptfenster,
Hintergrundaufgaben), bleibt verbunden, wenn das Fenster, dessen Widgets sie anfasst, schon gelöscht
ist; der nächste Aufruf endet mit ``RuntimeError``. ``connect_for`` verbindet stattdessen mit dem Slot
eines kleinen Relais, das ein Kind von ``widget`` ist: Qt löscht es mit dem Widget und trennt dabei
die Verbindung.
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
    """``signal`` (ohne Argumente) ruft ``callback`` nur, solange ``widget`` besteht."""
    relay = _Relay(widget, callback)
    signal.connect(relay.call)
    return relay
