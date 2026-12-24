"""Bounded route evidence per operation, isolated across worker threads."""
from collections import Counter
from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps
import json
from time import perf_counter

from ..diagnostics import event

DETAIL_LIMIT = 20
PROBLEM_STATES = frozenset({'unknown', 'unavailable'})
_current = ContextVar('storage_route_summary', default=None)
_probe = ContextVar('route_probe', default=None)


class RouteProbe:
    """Duration of a route per result, state, reason and sub-calls (without a path).

    Sub-calls: ``laufwerkstyp`` (GetDriveTypeW), ``drive_client`` (state of the local file,
    cloud files), ``pfadpruefung`` (canonicalize the path, also network paths), ``download_store``
    (downloaded copy), ``classification`` (storage state for icon and filter).
    """

    def __init__(self):
        self.started = perf_counter()
        self.elapsed = 0.0
        self.state = ''
        self.reason = ''
        self.parts = Counter()

    def slowest_part(self):
        return max(self.parts.items(), key=lambda item: item[1], default=('', 0.0))


@contextmanager
def measure_route():
    probe = RouteProbe()
    token = _probe.set(probe)
    try:
        yield probe
    finally:
        probe.elapsed = perf_counter() - probe.started
        _probe.reset(token)


@contextmanager
def part(name):
    """Add the time of a sub-call to the current route; does nothing without a measurement."""
    probe = _probe.get()
    if probe is None:
        yield
        return
    started = perf_counter()
    try:
        yield
    finally:
        probe.parts[name] += perf_counter() - started


class RouteSummary:
    def __init__(self):
        self.counts = Counter()
        self.details = 0


def summarized_routes(function):
    @wraps(function)
    def run(*args, **kwargs):
        if _current.get() is not None:
            return function(*args, **kwargs)
        summary = RouteSummary()
        token = _current.set(summary)
        try:
            return function(*args, **kwargs)
        finally:
            _current.reset(token)
            if summary.counts:
                routes = [dict(state=state, reason=reason, count=count)
                          for (state, reason), count in sorted(summary.counts.items())]
                event('storage_route_summary', count=sum(summary.counts.values()),
                      route_details=summary.details, routes=json.dumps(routes, separators=(',', ':')))
    return run


def record(source, state, reason):
    probe = _probe.get()
    if probe is not None:
        probe.state, probe.reason = state, reason
    summary = _current.get()
    if summary is None:
        return
    summary.counts[state, reason] += 1
    if state in PROBLEM_STATES and summary.details < DETAIL_LIMIT:
        summary.details += 1
        event('storage_route', source=source, state=state, reason=reason)
