"""Start time of the process for start measurements.

``main.py`` sets ``STARTED_AT`` to its first timestamp; without ``main.py``
(tests) the time of the first import counts.

Start measurement: at most two events per start, ``app_ready`` directly
after ``window.show()`` and ``search_ready`` as soon as the sign-in is
confirmed.
"""
import os
from time import perf_counter

STARTED_AT = perf_counter()
ENV_BOOTSTRAP_MS = 'SDS_BOOTSTRAP_MS'


def elapsed_ms():
    return round((perf_counter() - STARTED_AT) * 1000, 1)


def app_ready(*, imports_finished_at, window_started_at, startbild=None):
    """``app_ready`` with imports, building the window, start until visible, and bootstrap."""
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
    """``search_ready`` once, when ``signal`` (sign-in confirmed) arrives for the first time."""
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
