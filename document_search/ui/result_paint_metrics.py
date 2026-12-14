"""Timers scoped to an individual result viewport paint in the Testlauf."""
from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps
from time import perf_counter

from .. import diagnostics
from .result_load_metrics import measure_load, measuring_load


active_paint = ContextVar('result_paint', default=None)
_enabled = False


def enable_measurement():
    """Enable timing before importing the result model and delegates."""
    global _enabled
    _enabled = True


@contextmanager
def unmeasured_views():
    """Keep auxiliary snapshot windows out of result paint measurements."""
    global _enabled
    previous = _enabled
    _enabled = False
    try:
        yield
    finally:
        _enabled = previous


def measure(key):
    def decorate(function):
        if not _enabled:
            return function
        @wraps(function)
        def timed(*args, **kwargs):
            sample = active_paint.get()
            if sample is None:
                return function(*args, **kwargs)
            started = perf_counter()
            nested_before = sample.get('proxy_ms', 0) if key == 'kit_ms' else 0
            try:
                return function(*args, **kwargs)
            finally:
                sample[key] = sample.get(key, 0) + (perf_counter() - started) * 1000
                if key == 'kit_ms':
                    sample['kit_proxy_ms'] = sample.get('kit_proxy_ms', 0) + sample.get('proxy_ms', 0) - nested_before
        return timed
    return decorate


def measured_view(cls, *, loading=False):
    """Runde A: Zeichenzeit der Trefferliste über ``paintEvent`` der Ansicht (früher die ``notify``-Hülle).

    Nur mit eingeschalteter Messung (Testlauf) entsteht eine Unterklasse; sonst bleibt ``cls`` unverändert.
    Gemessen wird, solange ``TestlaufEventMetrics`` diese Ansicht beobachtet (``watch_window``)."""
    if not (_enabled or loading):
        return cls

    @measure_load('zeichnen')
    def paintEvent(self, event):
        # The base view owns the viewport painter. Only time its native paint call.
        from PySide6.QtWidgets import QApplication

        metrics = getattr(QApplication.instance(), 'event_metrics', None)
        if not (loading and measuring_load() or metrics is not None and metrics.viewport is self.viewport()):
            return cls.paintEvent(self, event)
        sample = {}
        token = active_paint.set(sample)
        started = perf_counter()
        try:
            return cls.paintEvent(self, event)
        finally:
            elapsed = (perf_counter() - started) * 1000
            active_paint.reset(token)
            record_result_paint(sample, elapsed)

    methods = {
        'doItemsLayout': 'ansicht_layout', 'updateGeometries': 'ansicht_geometrie',
        'sizeHintForColumn': 'size_hint_for_column', 'sizeHintForRow': 'size_hint_for_row',
        'update_group_spans': 'abschnitt_spannen', 'add_group_spans': 'abschnitt_spannen',
    }
    overrides = {name: measure_load(part)(getattr(cls, name)) for name, part in methods.items()}
    return type(f'Measured{cls.__name__}', (cls,), dict(overrides, paintEvent=paintEvent, __module__=__name__))


def record_result_paint(sample, elapsed):
    proxy = sample.get('proxy_ms', 0)
    cell = sample.get('cell_ms', 0)
    kit = sample.get('kit_ms', 0)
    delegate = sample.get('delegate_ms', 0)
    kit_proxy = sample.get('kit_proxy_ms', 0)
    diagnostics.event('result_table_paint', elapsed_ms=round(elapsed, 2),
                      proxy_ms=round(max(0, proxy - cell), 2), cell_ms=round(cell, 2),
                      kit_ms=round(max(0, kit - kit_proxy), 2),
                      delegate_ms=round(max(0, delegate - kit - (proxy - kit_proxy)), 2))
