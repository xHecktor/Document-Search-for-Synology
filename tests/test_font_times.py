"""Temporary for task 50: which font request blocks for a long time on Windows."""
import subprocess
import sys
import unittest

CODE = '''
import sys, time
from PySide6.QtCore import qInstallMessageHandler
from PySide6.QtGui import QFont, QFontMetrics
from PySide6.QtWidgets import QApplication, QLabel
messages = []
qInstallMessageHandler(lambda kind, context, text: messages.append(text[:160]))
app = QApplication([])
times = []
def step(name, call):
    started = time.perf_counter(); call(); times.append((name, round((time.perf_counter() - started) * 1000)))
def mono():
    font = QFont(app.font()); font.setFamilies(['Cascadia Mono', 'Consolas', 'DejaVu Sans Mono', 'monospace'])
    QFontMetrics(font).horizontalAdvance('abc')
steps = dict(plain=lambda: QLabel('abc').sizeHint(), heavy_arrow=lambda: QLabel(chr(0x2794)).sizeHint(),
             arrow=lambda: QLabel(chr(0x2192)).sizeHint(), mono=mono,
             rich=lambda: QLabel('<b>abc</b>').sizeHint())
for name in sys.argv[1].split(','):
    step(name, steps[name])
print(times, messages)
'''


class FontTimes(unittest.TestCase):
    def test_times(self):
        for order in ('plain,rich,arrow,heavy_arrow,mono', 'plain,mono,heavy_arrow', 'plain,rich,arrow,heavy_arrow,mono'):
            done = subprocess.run([sys.executable, '-c', CODE, order], capture_output=True, text=True)
            print('\nMEASURE fonts', done.stdout.strip(), done.stderr[-300:], flush=True)


if __name__ == '__main__':
    unittest.main()
