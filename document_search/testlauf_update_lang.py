"""Test run ``startbild``, case ``update_lang``: real bootstrap, staged update.

Called only from the test run: ``python -m document_search.testlauf_update_lang <seconds> --update <app arguments>``.
The update step calls no git but waits ``<seconds>`` and reports "aktuell": no network, no change to the checkout.
Everything else is the real bootstrap. If the virtual environment is missing (development, Linux tests), the running
Python counts as the environment.

The splash screen gets an answer pipe; a thread asks for ``zustand`` every 250 ms and passes the answers on to its
own standard output, where ``main.py --startmessung`` also writes. Standard library only.
"""
import importlib.util
import json
import os
from pathlib import Path
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
ABFRAGE_S = 0.25


def _ausgeben(values):
    try:
        os.write(1, (json.dumps(values, ensure_ascii=False) + '\n').encode('utf-8'))
    except OSError:
        pass


def _weiterreichen(stream):
    try:
        for raw in stream:
            os.write(1, raw if raw.endswith(b'\n') else raw + b'\n')
    except OSError:
        pass


def _abfragen(kanal):
    while kanal.offen and kanal.senden('zustand\n'):
        time.sleep(ABFRAGE_S)


def run(argv):
    seconds = float(argv[0])
    spec = importlib.util.spec_from_file_location('bootstrap_update_lang', ROOT / 'scripts' / 'bootstrap.py')
    bootstrap = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bootstrap)

    def update_checkout(root):
        time.sleep(seconds)  # staged git call
        print('Die Version ist aktuell.', flush=True)
        return 'current'

    bootstrap.update_checkout = update_checkout
    environment = 'echt'
    if not bootstrap.environment_python(bootstrap.ROOT).exists():
        python = Path(sys.executable)
        environment = 'gestellt'
        bootstrap.environment_ready = lambda root: True
        bootstrap.environment_python = lambda root: python
        bootstrap.prepare_environment = lambda root, updated=False: python

    original = bootstrap.startbild.starten

    def starten(ordner=None, *, executable=None, antworten=False):
        kanal = original(ordner, executable=executable, antworten=True)
        if kanal is not None:
            threading.Thread(target=_weiterreichen, args=(kanal.prozess.stdout,), daemon=True).start()
            threading.Thread(target=_abfragen, args=(kanal,), daemon=True).start()
        return kanal

    bootstrap.startbild.starten = starten
    _ausgeben({'stellung': {'umgebung': environment, 'update_s': seconds}})
    code = bootstrap.main(argv[1:])
    # Python on Windows turns SystemExit values from 2**31 on into exit code -1 (32-bit long, gh-125842); the test
    # run therefore also gets the value of main.py as a line.
    _ausgeben({'bootstrap_ende': {'exitcode': code}})
    return code


if __name__ == '__main__':
    raise SystemExit(run(sys.argv[1:]))
