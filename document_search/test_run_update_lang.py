"""Test run ``splash``, case ``update_lang``: real bootstrap, staged update.

Called only from the test run: ``python -m document_search.test_run_update_lang <seconds> --update <app arguments>``.
The update step calls no git but waits ``<seconds>`` and reports "aktuell": no network, no change to the checkout.
Everything else is the real bootstrap. If the virtual environment is missing (development, Linux tests), the running
Python counts as the environment.

The splash screen gets an answer pipe; a thread asks for ``state`` every 250 ms and passes the answers on to its
own standard output, where ``main.py --measure-start`` also writes. Standard library only.
"""
import importlib.util
import json
import os
from pathlib import Path
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
POLL_S = 0.25


def _print_line(values):
    try:
        os.write(1, (json.dumps(values, ensure_ascii=False) + '\n').encode('utf-8'))
    except OSError:
        pass


def _pass_on(stream):
    try:
        for raw in stream:
            os.write(1, raw if raw.endswith(b'\n') else raw + b'\n')
    except OSError:
        pass


def _poll(channel):
    while channel.is_open and channel.send('state\n'):
        time.sleep(POLL_S)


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
    environment = 'real'
    if not bootstrap.environment_python(bootstrap.ROOT).exists():
        python = Path(sys.executable)
        environment = 'simulated'
        bootstrap.environment_ready = lambda root: True
        bootstrap.environment_python = lambda root: python
        bootstrap.prepare_environment = lambda root, updated=False: python

    original = bootstrap.splash.start_splash

    def start_splash(folder=None, *, executable=None, answers=False):
        channel = original(folder, executable=executable, answers=True)
        if channel is not None:
            threading.Thread(target=_pass_on, args=(channel.process.stdout,), daemon=True).start()
            threading.Thread(target=_poll, args=(channel,), daemon=True).start()
        return channel

    bootstrap.splash.start_splash = start_splash
    _print_line({'position': {'environment': environment, 'update_s': seconds}})
    code = bootstrap.main(argv[1:])
    # Python on Windows turns SystemExit values from 2**31 on into exit code -1 (32-bit long, gh-125842); the test
    # run therefore also gets the value of main.py as a line.
    _print_line({'bootstrap_end': {'exitcode': code}})
    return code


if __name__ == '__main__':
    raise SystemExit(run(sys.argv[1:]))
