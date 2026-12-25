"""Waiting in the test run without slowing down background threads.

``QTest.qWait`` hardly releases the GIL: with a computing background thread it reached 161,000 passes/s, with
``QEventLoop`` and a timer 790,000, with ``time.sleep`` 888,000 (PySide 6.10.3). Loading the results (``route`` per
result in the background) was therefore slow only in test runs. ``wait_ms`` processes events like ``qWait`` but waits
in its own event loop.
"""
from PySide6.QtCore import QCoreApplication, QEventLoop, QTimer
from .ui.latency import run_event_loop


def wait_ms(ms):
    """Wait ``ms`` milliseconds while processing events (replacement for ``QTest.qWait``)."""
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
