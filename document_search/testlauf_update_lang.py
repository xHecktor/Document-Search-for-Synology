"""Testlauf ``startbild`` Fall ``update_lang`` (Runde Q-c1, 3): echter Bootstrap, gestelltes Update.

Aufruf nur aus dem Testlauf:
``python -m document_search.testlauf_update_lang <sekunden> --update <App-Argumente>``.
Der Update-Schritt ruft kein git auf, sondern wartet ``<sekunden>`` und meldet „aktuell“:
ohne Netz, ohne Änderung am Checkout. Alles andere ist der echte Bootstrap. Fehlt die
virtuelle Umgebung (Entwicklung, Linux-Tests), gilt das laufende Python als Umgebung.

Das Startbild bekommt eine Antwortleitung; ein Thread fragt alle 250 ms ``zustand`` ab
und reicht die Antworten an die eigene Standardausgabe weiter, wo auch ``main.py
--startmessung`` schreibt. Nur Standardbibliothek.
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
        time.sleep(seconds)  # gestellter git-Aufruf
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
    # Runde Q-c3 (3): Python unter Windows macht aus SystemExit-Werten ab 2**31 den Exitcode -1
    # (32-Bit-long, gh-125842); der Testlauf bekommt den Wert von main.py daher auch als Zeile.
    _ausgeben({'bootstrap_ende': {'exitcode': code}})
    return code


if __name__ == '__main__':
    raise SystemExit(run(sys.argv[1:]))
