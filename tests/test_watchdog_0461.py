"""Auftrag 42, Runde nach 0461 (c, d): Wächter ohne native Ausgabe, Stapel aller Threads bei Hängern."""
import json
import os
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path

from PySide6.QtWidgets import QApplication

from document_search import diagnostics
from document_search.ui.latency import StallWatchdog

ROOT = Path(__file__).resolve().parents[1]

# Künstlicher Hänger über 8 s im Hauptthread, während ein anderer Thread arbeitet; ein Aufruf von
# faulthandler.dump_traceback_later wird nur gezählt.
HANG = r'''
import faulthandler, json, sys, threading, time
sys.path.insert(0, sys.argv[1])
armed = []
faulthandler.dump_traceback_later = lambda *args, **kwargs: armed.append(args)
from PySide6.QtWidgets import QApplication
app = QApplication([])
from document_search import diagnostics
from document_search.ui.latency import StallWatchdog
records = []
diagnostics.add_listener(records.append)
watch = StallWatchdog(app)
stop = threading.Event()
def synthetic_busy_worker():
    total = 0
    while not stop.is_set():
        total += 1
worker = threading.Thread(target=synthetic_busy_worker, name='synthetic-busy')
worker.start()
watch.beat()
time.sleep(8.5)
watch.beat()
stop.set(); worker.join(); watch.stop()
stall = next(r for r in records if r['event'] == 'ui_stall')
ongoing = [r for r in records if r['event'] == 'ui_stall_ongoing']
print(json.dumps(dict(armed=len(armed), ms=stall['elapsed_ms'], ongoing=len(ongoing),
                      busy='synthetic_busy_worker' in stall.get('thread_frames', ''),
                      busy_ongoing=any('synthetic_busy_worker' in r.get('thread_frames', '') for r in ongoing))))
'''


class WatchdogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_hang_over_eight_seconds_does_not_end_the_process(self):
        environment = dict(os.environ, QT_QPA_PLATFORM='offscreen')
        result = subprocess.run([sys.executable, '-c', HANG, str(ROOT)], capture_output=True, text=True,
                                timeout=60, env=environment)
        self.assertEqual(result.returncode, 0, result.stderr[-2000:])
        values = json.loads(result.stdout.strip().splitlines()[-1])
        self.assertEqual(values['armed'], 0)
        self.assertGreaterEqual(values['ms'], 8000)
        self.assertEqual(values['ongoing'], 1)
        self.assertTrue(values['busy'] and values['busy_ongoing'], values)
        self.assertNotIn('Thread 0x', result.stderr)  # keine faulthandler-Ausgabe

    def test_stall_from_one_second_lists_other_threads(self):
        watch = StallWatchdog(self.app)
        self.addCleanup(watch.stop)
        release = threading.Event()

        def synthetic_background_worker():
            release.wait()

        worker = threading.Thread(target=synthetic_background_worker, name='synthetic-background')
        worker.start()
        records = []
        diagnostics.add_listener(records.append)
        try:
            watch.beat()
            with watch.lock:
                watch.last = time.monotonic() - 1.3
            # Ohne Ereignisschleife warten: der Qt-Takt (beat) beendete sonst den Hänger.
            deadline = time.monotonic() + 2
            while watch.other_threads is None and time.monotonic() < deadline:
                time.sleep(.02)
            watch.beat()
        finally:
            diagnostics.remove_listener(records.append)
            release.set()
            worker.join()
        stall = next(record for record in records if record['event'] == 'ui_stall')
        self.assertGreaterEqual(stall['elapsed_ms'], 1000)
        stacks = dict(line.split(': ', 1) for line in stall['thread_frames'].splitlines())
        self.assertIn(f'{worker.ident:x}', stacks)
        self.assertIn('synthetic_background_worker', stacks[f'{worker.ident:x}'])
        self.assertNotIn(f'{watch.thread.ident:x}', stacks)  # der Wächter selbst nicht
        self.assertTrue(all(len(stack.split(';')) <= 3 and all(len(frame.split(':')) == 3 for frame in stack.split(';'))
                            for stack in stacks.values()))

if __name__ == '__main__':
    unittest.main()
