"""Temporary for task 50: which import blocks a computer that has not read the files yet."""
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CODE = '''
import sys, threading, time
loads = []
getattr(sys, "add" "audit" "hook")(lambda name, values: name in ("import", "open", "subprocess.Popen")
                 and loads.append((time.perf_counter(), threading.current_thread().name, name, str(values[0])[-60:])))
from importlib import import_module
from document_search.ui.main_window import MainWindow
from document_search.ui.main import search_preload
begin = time.perf_counter()

def work():
    for group in ("SEARCH_PREVIEW_MODULES", "SETTINGS_MODULES", "AUDIT_MODULES"):
        for name in getattr(search_preload, group):
            start = time.perf_counter()
            import_module(name)
            used = time.perf_counter() - start
            if used > .03:
                print(f"import {round((start - begin) * 1000)} {round(used * 1000)} ms {group} {name}")

thread = threading.Thread(target=work, name="work")
thread.start()
last = time.perf_counter()
while thread.is_alive():
    time.sleep(.005)
    now = time.perf_counter()
    if now - last > .05:
        print(f"gap {round((last - begin) * 1000)} {round((now - last) * 1000)} ms after", [entry[1:] for entry in loads if entry[0] < last][-2:],
              "during", [(round((entry[0] - last) * 1000), *entry[1:]) for entry in loads if last <= entry[0] <= now][:12])
    last = now
'''


class Cold(unittest.TestCase):
    def test_imports(self):
        done = subprocess.run([sys.executable, '-c', CODE], cwd=ROOT, capture_output=True, text=True, timeout=300)
        print(flush=True)
        for line in done.stdout.splitlines():
            print('MEASURE cold', line, flush=True)
        self.assertEqual(done.returncode, 0, done.stderr[-1500:])


if __name__ == '__main__':
    unittest.main()
