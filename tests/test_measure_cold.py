"""Temporary for task 50: which widget takes long the first time its size is asked for."""
import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CODE = '''
import sys, time, os
sys.path.insert(0, "scripts")
import measure_ui
from document_search.ui.kit import layout
from PySide6.QtWidgets import QWidget, QLabel, QAbstractButton
active = [False]
original = layout.Section.sizeHint
seen = set()

def probe(section):
    if active[0]:
        for widget in reversed(section.findChildren(QWidget)):
            if id(widget) in seen:
                continue
            seen.add(id(widget))
            start = time.perf_counter()
            widget.ensurePolished()
            middle = time.perf_counter()
            QWidget.sizeHint(widget) if not isinstance(widget, (QLabel, QAbstractButton)) else widget.sizeHint()
            used = time.perf_counter() - start
            if used > .015:
                text = widget.text() if hasattr(widget, "text") and callable(widget.text) else ""
                font = widget.font()
                print("COLD", round(used * 1000), "ms, first part", round((middle - start) * 1000), type(widget).__name__,
                      font.family(), font.pointSizeF(), font.pixelSize(), int(font.weight()), font.italic(),
                      [hex(ord(sign)) for sign in text if ord(sign) > 127], len(text), flush=True)
    start = time.perf_counter()
    result = original(section)
    if active[0] and time.perf_counter() - start > .03:
        print("COLD rest", round((time.perf_counter() - start) * 1000), "ms", flush=True)
    return result

layout.Section.sizeHint = probe
run = measure_ui.Loop.run
steps = []

def counted(self, action, **values):
    steps.append(1)
    active[0] = len(steps) == 3
    result = run(self, action, **values)
    if len(steps) == 3:
        print("COLD step", result, flush=True)
        os._exit(0)
    return result

measure_ui.Loop.run = counted
measure_ui.measure()
'''


class Cold(unittest.TestCase):
    def test_sizes(self):
        environment = dict(os.environ, QT_QPA_PLATFORM='windows' if sys.platform == 'win32' else 'offscreen')
        environment.pop('QT_QPA_FONTDIR', None)
        for turn in range(3):
            done = subprocess.run([sys.executable, '-c', CODE], cwd=ROOT, env=environment, capture_output=True,
                                  text=True, encoding='utf-8', errors='replace', timeout=300)
            print(flush=True)
            for line in done.stdout.splitlines():
                print('MEASURE', turn, line, flush=True)
            self.assertEqual(done.returncode, 0, done.stderr[-1500:])


if __name__ == '__main__':
    unittest.main()
