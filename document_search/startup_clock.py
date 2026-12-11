"""Startzeitpunkt des Prozesses für Startmessungen (Teil Q).

``main.py`` setzt ``STARTED_AT`` auf seinen ersten Zeitstempel; ohne ``main.py``
(Tests) gilt der Zeitpunkt des ersten Imports.

Startmessung (Auftrag 42 Q-c, Punkt 5): höchstens zwei Ereignisse je Start,
``app_ready`` direkt nach ``window.show()`` und ``search_ready``, sobald die
Anmeldung bestätigt ist.
"""
import os
from time import perf_counter

STARTED_AT = perf_counter()
ENV_BOOTSTRAP_MS = 'SDS_BOOTSTRAP_MS'


def elapsed_ms():
    return round((perf_counter() - STARTED_AT) * 1000, 1)


def app_ready(*, imports_finished_at, window_started_at, startbild=None):
    """``app_ready`` mit Importen, Aufbau des Fensters, Start bis sichtbar und Bootstrap."""
    from . import diagnostics
    now = perf_counter()
    values = dict(imports_ms=round((imports_finished_at - STARTED_AT) * 1000, 1),
                  aufbau_ms=round((now - window_started_at) * 1000, 1),
                  elapsed_ms=round((now - STARTED_AT) * 1000, 1))
    bootstrap = os.environ.pop(ENV_BOOTSTRAP_MS, '')
    if bootstrap.isdigit():
        values['bootstrap_ms'] = int(bootstrap)
    if startbild is not None:
        values['startbild'] = bool(startbild)
    diagnostics.event('app_ready', **values)
    return values


def watch_search_ready(signal):
    """``search_ready`` einmal, wenn ``signal`` (Anmeldung bestätigt) zum ersten Mal kommt."""
    state = {'done': False}

    def ready(*_):
        if state['done']:
            return
        state['done'] = True
        try:
            signal.disconnect(ready)
        except (RuntimeError, TypeError):
            pass
        from . import diagnostics
        diagnostics.event('search_ready', elapsed_ms=elapsed_ms())

    signal.connect(ready)
    return ready
