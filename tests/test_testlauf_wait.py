"""Auftrag 42, Runde nach 0461b (7): Testlauf wartet ohne Hintergrund-Threads zu bremsen."""
import re
import threading
import time
import unittest
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from document_search.testlauf_wait import wait_ms

ROOT = Path(__file__).resolve().parents[1]


def background_rate(wait, seconds=.6):
    """Durchläufe/s eines rechnenden Hintergrund-Threads, während der Hauptthread mit ``wait`` wartet."""
    stop = threading.Event()
    count = [0]

    def work():
        total = 0
        while not stop.is_set():
            total += 1
        count[0] = total

    worker = threading.Thread(target=work, name='synthetic-rechnen')
    started = time.perf_counter()
    worker.start()
    while time.perf_counter() - started < seconds:
        wait(20)
    stop.set()
    worker.join()
    return count[0] / (time.perf_counter() - started)


class WaitTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_no_qwait_in_document_search(self):
        """Wächter: kein ``qWait(`` mehr im Programmcode (Testlauf und App)."""
        calls = [f'{path.relative_to(ROOT)}:{number}'
                 for path in sorted((ROOT / 'document_search').rglob('*.py'))
                 for number, line in enumerate(path.read_text(encoding='utf-8').splitlines(), 1)
                 if re.search(r'\bqWait\s*\(', line)]
        self.assertEqual(calls, [], 'testlauf_wait.wait_ms statt QTest.qWait verwenden')

    def test_background_thread_keeps_at_least_half_the_sleep_throughput(self):
        sleeping = background_rate(lambda ms: time.sleep(ms / 1000))
        waiting = background_rate(wait_ms)
        self.assertGreaterEqual(waiting, sleeping / 2, f'wait_ms {waiting:.0f}/s, time.sleep {sleeping:.0f}/s')

    def test_wait_processes_events_and_lasts_about_as_long_as_asked(self):
        fired = []
        QTimer.singleShot(10, lambda: fired.append(True))
        started = time.perf_counter()
        wait_ms(60)
        elapsed = time.perf_counter() - started
        self.assertEqual(fired, [True])
        self.assertGreaterEqual(elapsed, .05)
        self.assertLess(elapsed, 1.0)


if __name__ == '__main__':
    unittest.main()
