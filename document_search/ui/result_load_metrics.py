"""Aggregated measurements while a Testlauf action loads the result table."""
from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps
from time import perf_counter

PARTS = (
    'modell_einfuegen', 'modell_reset', 'proxy_einfuegen', 'proxy_reset',
    'proxy_filter', 'proxy_sortieren', 'proxy_projektion',
    'kopf_mindestbreiten', 'spalten_layout', 'spalten_inhaltsbreite', 'size_hint_for_column',
    'ansicht_layout', 'ansicht_geometrie', 'size_hint_for_row',
    'abschnitte', 'abschnitt_spannen', 'zeichnen', 'facetten', 'facetten_photos', 'facetten_orte',
)
_active = ContextVar('result_load_timings', default=None)


@contextmanager
def observe_load():
    # Keep unrounded durations until the report is assembled.
    samples = {part: [0, 0.0, 0.0] for part in PARTS}
    token = _active.set(samples)
    try:
        yield samples
    finally:
        _active.reset(token)


def load_report(samples):
    return {part: dict(aufrufe=count, summe_ms=round(total, 3), max_ms=round(maximum, 3))
            for part, (count, total, maximum) in samples.items()}


def measuring_load():
    return _active.get() is not None


def measure_load(part):
    def decorate(function):
        @wraps(function)
        def timed(*args, **kwargs):
            samples = _active.get()
            if samples is None:
                return function(*args, **kwargs)
            started = perf_counter()
            try:
                return function(*args, **kwargs)
            finally:
                elapsed = (perf_counter() - started) * 1000
                sample = samples[part]
                sample[0] += 1
                sample[1] += elapsed
                sample[2] = max(sample[2], elapsed)
        return timed
    return decorate
