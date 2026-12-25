"""Temporary for task 50: first use of a sign that the font of the interface does not have."""
import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CODE = '''
import sys, time, hashlib
named = sys.argv[1]
from PySide6.QtWidgets import QApplication
from document_search.ui.theme import apply_application_style
from document_search.ui.kit import Hint
app = QApplication([])
apply_application_style(app)
start = time.perf_counter()
Hint("Folder").sizeHint()
print("plain text", round((time.perf_counter() - start) * 1000), "ms")
families = sys.argv[1] == 'steps'
if families:
    from document_search.ui.font_steps import read_font_families, warm_font_files
    begin = time.perf_counter(); warm_font_files(); print('files', round((time.perf_counter() - begin) * 1000), 'ms')
    times, last = [], time.perf_counter()
    for _ in read_font_families():
        times.append(round((time.perf_counter() - last) * 1000)); last = time.perf_counter()
    print("families", len(times), "sum", sum(times), "ms, longest", sorted(times)[-12:])
print('MARK', file=sys.stderr, flush=True)
start = time.perf_counter()
sign = Hint(chr(0x2794))
font = sign.font()
font.setPixelSize(20)
if False:
    font.setFamilies([font.family(), named])
sign.setFont(font)
size = sign.sizeHint()
used = time.perf_counter() - start
sign.resize(size)
picture = sign.grab().toImage()
drawn = time.perf_counter() - start
print("sign", repr(named), round(used * 1000), "ms, drawn", round(drawn * 1000), "ms", size.toTuple(),
      hashlib.sha256(bytes(picture.constBits())).hexdigest()[:12], sign.font().families())
'''


class Cold(unittest.TestCase):
    def test_sign(self):
        environment = dict(os.environ, QT_QPA_PLATFORM='windows' if sys.platform == 'win32' else 'offscreen')
        environment.pop('QT_QPA_FONTDIR', None)
        for named in ('steps', '', 'steps'):
            done = subprocess.run([sys.executable, '-c', CODE, named], cwd=ROOT, env=environment, capture_output=True,
                                  text=True, encoding='utf-8', errors='replace', timeout=300)
            print(flush=True)
            for line in done.stdout.splitlines():
                print('MEASURE', line, flush=True)
            self.assertEqual(done.returncode, 0, done.stderr[-1500:])


if __name__ == '__main__':
    unittest.main()
