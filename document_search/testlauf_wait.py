"""Warten im Testlauf, ohne Hintergrund-Threads zu bremsen (Auftrag 42, Runde nach 0461b, Punkt 7).

``QTest.qWait`` gibt die GIL kaum frei: Mit einem rechnenden Hintergrund-Thread kamen dort 161.000
Durchläufe/s an, mit ``QEventLoop`` und Timer 790.000, mit ``time.sleep`` 888.000 (PySide 6.10.3).
Das Laden der Treffer (``route`` je Treffer im Hintergrund) war deshalb nur in Testläufen langsam.
``wait_ms`` verarbeitet wie ``qWait`` Ereignisse, wartet aber in einer eigenen Ereignisschleife.
"""
from PySide6.QtCore import QCoreApplication, QEventLoop, QTimer
from .ui.latency import run_event_loop


def wait_ms(ms):
    """``ms`` Millisekunden warten und dabei Ereignisse verarbeiten (Ersatz für ``QTest.qWait``)."""
    ms = max(0, int(ms))
    if QCoreApplication.instance() is None:
        import time
        time.sleep(ms / 1000)
        return
    if not ms:
        QCoreApplication.processEvents()
        return
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    run_event_loop(loop)
