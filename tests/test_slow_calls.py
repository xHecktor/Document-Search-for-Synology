"""Temporary for task 50: single Qt calls that block for a long time on Windows."""
import os
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
CODE = '''
import os, sys, time, threading
from scripts import measure_ui
LIMIT = float(os.environ.get('SLOW_CALL_MS', '60')) / 1000
stack, found = [], []
def places(frame):
    names = []
    while frame is not None and len(names) < 5:
        names.append(os.path.basename(frame.f_code.co_filename) + ':' + str(frame.f_lineno))
        frame = frame.f_back
    return '<'.join(names)
def hook(frame, event, arg):
    if event == 'c_call':
        stack.append((arg, time.perf_counter()))
    elif event in ('c_return', 'c_exception'):
        while stack:
            call, started = stack.pop()
            if call is arg:
                break
        else:
            return
        elapsed = time.perf_counter() - started
        if elapsed > LIMIT and 'processEvents' not in repr(call):
            owner = getattr(call, '__self__', None)
            found.append((round(elapsed * 1000), getattr(call, '__name__', ''), type(owner).__name__, places(frame)))
run = measure_ui.Loop.run
def watched(self, action, **options):
    found.clear(); stack.clear()
    sys.setprofile(hook)
    try:
        return run(self, action, **options)
    finally:
        sys.setprofile(None)
        for item in found[:12]:
            print('SLOW', getattr(action, '__name__', '?'), *item, flush=True)
measure_ui.Loop.run = watched
measure_ui.measure()
'''


class SlowCalls(unittest.TestCase):
    def test_calls(self):
        environment = dict(os.environ, PYTHONPATH=str(ROOT), PYTHONIOENCODING='utf-8',
                           QT_QPA_PLATFORM='windows' if sys.platform == 'win32' else 'offscreen')
        for _ in range(2):
            done = subprocess.run([sys.executable, '-c', CODE], cwd=ROOT, env=environment, capture_output=True,
                                  text=True, encoding='utf-8', errors='replace', timeout=200)
            for line in done.stdout.splitlines():
                if line.startswith('SLOW'):
                    print('\nMEASURE', line, flush=True)
            print('\nMEASURE slow calls ended', done.returncode, done.stderr[-200:], flush=True)


if __name__ == '__main__':
    unittest.main()
