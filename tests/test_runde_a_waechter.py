"""Runde A, Punkt 7a: Hänger knapp über 200 ms gelten nur mit Beleg als ``gil``."""
import threading
import time
import unittest

from PySide6.QtCore import QThread, QTimer
from PySide6.QtWidgets import QApplication

from document_search import diagnostics
from document_search.testlauf_wait import wait_ms
from document_search.ui.latency import StallWatchdog


def block_main_thread(ms):
    QThread.msleep(ms)  # gibt die GIL frei; der Hauptthread steht, kein anderer Thread hält sie


class StallKindTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.watch = StallWatchdog(self.app)
        self.addCleanup(self.watch.stop)
        self.records = []
        diagnostics.add_listener(self.records.append)
        self.addCleanup(diagnostics.remove_listener, self.records.append)
        wait_ms(120)

    def test_short_stall_without_gil_holder_is_not_gil(self):
        # Früher bekam etwa jeder zweite dieser Hänger ``art: gil`` (Wächter weckte nur alle 100 ms).
        for ms in (205, 210, 215, 225):
            QTimer.singleShot(0, lambda ms=ms: block_main_thread(ms))
            wait_ms(350)
        stalls = [record for record in self.records if record['event'] == 'ui_stall']
        self.assertEqual(len(stalls), 4, stalls)
        self.assertEqual({record['art'] for record in stalls}, {'python'})
        self.assertTrue(all('block_main_thread' in record['frames'] for record in stalls), stalls)
        self.assertFalse([record for record in self.records if record['event'] == 'gil_wait'])

    def test_late_watcher_still_marks_gil(self):
        with self.watch.lock:
            self.watch.last = time.monotonic() - .3
        self.watch.watch_late_at = time.monotonic()
        self.watch.beat()
        stalls = [record for record in self.records if record['event'] == 'ui_stall']
        self.assertEqual([record['art'] for record in stalls], ['gil'])

    def test_gui_can_recover_before_the_watchdog_records_its_late_wake(self):
        self.watch.stop()
        now = time.monotonic()
        self.watch.last = now - .3
        self.watch.watch_expected_at = now - .15
        self.watch.beat()
        stalls = [record for record in self.records if record['event'] == 'ui_stall']
        self.assertEqual([record['art'] for record in stalls], ['gil'])

    def test_watcher_wakes_shortly_after_the_limit(self):
        woke = []
        original = self.watch.stopped.wait

        def wait(timeout):
            woke.append(timeout)
            return original(timeout)

        self.watch.stopped.wait = wait
        wait_ms(150)
        QTimer.singleShot(0, lambda: block_main_thread(230))
        wait_ms(300)
        self.assertTrue(any(timeout < .1 for timeout in woke), woke)
        self.assertTrue(all(timeout >= .005 for timeout in woke), woke)


if __name__ == '__main__':
    unittest.main()
