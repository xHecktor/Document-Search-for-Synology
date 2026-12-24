"""Event ``suchlast`` per search start, without Qt.

``begin()`` (GUI thread, once per search start from ``RelatedFlow.prepare``) starts a report and closes the
previous one. Every request runs at its call site inside ``request(kind)`` (or ``bound`` for jobs created in
the GUI thread): number and total duration per kind, highest number of simultaneous requests, canceled.
Waiting time for slots: ``waited`` (gate of the searches for spellings in filename and content) and
``nas_slot_wait`` of the transport if the waiting thread is inside a recorded request.

The entry goes to the log as soon as all requests of the search start are finished or canceled: after
``QUIET_S`` without a running request or, if a new search begins, when the last old request ends.
Pages of the same search start that load later give another entry with ``nachtrag``. Only numbers,
no search words, no paths.
"""
from __future__ import annotations

from contextlib import contextmanager, nullcontext
from contextvars import ContextVar
import threading
from time import perf_counter

QUIET_S = 1.0
# Kind → short name in the fields (``seite_anzahl``, ``seite_ms`` …).
KINDS = {'Seite': 'seite', 'Zählung': 'zaehlung', 'Begriff': 'begriff', 'Probe S-c': 'probe_sc', 'S-d': 'sd',
         'S-e A': 'se_a', 'S-e B': 'se_b', 'Fundstelle': 'fundstelle'}
COUNT_START = 'zaehlung_start_nach_erster_seite_ms'
KINDS_FIELDS = frozenset(f'{short}_{part}' for short in KINDS.values() for part in ('anzahl', 'ms', 'wartezeit_ms'))
FIELDS = KINDS_FIELDS | {'wartezeit_ms', 'gleichzeitig_hoechstens', 'abgebrochen', 'nachtrag', COUNT_START}
_ACTIVE = ContextVar('search_load_active', default=None)
_REQUEST = ContextVar('search_load_request', default=(None, None))
_LOCK = threading.Lock()
_CURRENT = None


def request_context():
    """Kind and cancel signal of the request in the current thread."""
    return _REQUEST.get()


class SearchLoad:
    def __init__(self, emit=None, quiet_s=QUIET_S):
        self.emit = emit
        self.quiet_s = quiet_s
        self.lock = threading.Lock()
        self.timer = None
        self.closed = False
        self.reports = 0
        self.first_page_at = None
        self.count_expected = False
        self.count_start_ms = None
        self.last_report = {}
        self._reset()

    def _reset(self):
        self.kinds = {}
        self.active = 0
        self.peak = 0
        self.waited_ms = 0.0
        self.waited_by_kind = {}
        self.aborted = False
        self.pending = False  # requests since the last entry

    # Requests --------------------------------------------------------------------------------
    @contextmanager
    def request(self, kind, *, cancelled=None):
        started = perf_counter()
        with self.lock:
            self._stop_timer()
            self.active += 1
            self.peak = max(self.peak, self.active)
            self.pending = True
            if kind == 'Zählung' and self.first_page_at is not None:
                self.count_start_ms = round((started - self.first_page_at) * 1000, 1)
                self.count_expected = False
        token = _ACTIVE.set(self)
        request_token = _REQUEST.set((kind, cancelled))
        try:
            yield
        except BaseException as error:
            from ..errors import UserCancelled

            if isinstance(error, UserCancelled):
                with self.lock:
                    self.aborted = True
            raise
        finally:
            _REQUEST.reset(request_token)
            _ACTIVE.reset(token)
            elapsed = (perf_counter() - started) * 1000
            with self.lock:
                count, total = self.kinds.get(kind, (0, 0.0))
                self.kinds[kind] = (count + 1, total + elapsed)
                self.active -= 1
                self._settle()

    def waited(self, milliseconds):
        duration = float(milliseconds or 0)
        kind, _ = request_context()
        if not duration:
            return
        with self.lock:
            self.waited_ms += duration
            if kind in KINDS:
                self.waited_by_kind[kind] = self.waited_by_kind.get(kind, 0) + duration

    def expect_count(self, first_page_at):
        with self.lock:
            self.first_page_at = first_page_at
            self.count_expected = True
            self._stop_timer()

    def cancel_count(self):
        with self.lock:
            if self.count_expected:
                self.count_expected = False
                self.aborted = True
                self._settle()

    # End -------------------------------------------------------------------------------------
    def close(self):
        """New search: the entry is written as soon as the last request of this search start ends."""
        with self.lock:
            self.closed = True
            if self.active or self.count_expected:
                self.aborted = True
            self.count_expected = False
            self._stop_timer()
            self._settle()

    def _stop_timer(self):
        if self.timer is not None:
            self.timer.cancel()
            self.timer = None

    def _settle(self):
        if self.active or self.count_expected or not self.pending:
            return
        if self.closed or self.quiet_s <= 0:
            self._report()
            return
        self._stop_timer()
        self.timer = threading.Timer(self.quiet_s, self._quiet)
        self.timer.daemon = True
        self.timer.start()

    def _quiet(self):
        with self.lock:
            if self.timer is not threading.current_thread():
                return
            self.timer = None
            if not self.active and not self.count_expected and self.pending:
                self._report()

    def values(self):
        result = dict(wartezeit_ms=round(self.waited_ms, 1), gleichzeitig_hoechstens=self.peak,
                      abgebrochen=self.aborted, nachtrag=self.reports > 0)
        for kind, short in KINDS.items():
            count, total = self.kinds.get(kind, (0, 0.0))
            result[f'{short}_anzahl'] = count
            result[f'{short}_ms'] = round(total, 1)
            result[f'{short}_wartezeit_ms'] = round(self.waited_by_kind.get(kind, 0), 1)
        if self.count_start_ms is not None:
            result[COUNT_START] = self.count_start_ms
        return result

    def report_values(self):
        """Current values for the test run, also before the output to the log."""
        with self.lock:
            return self.values() if self.pending else dict(self.last_report)

    def _report(self):
        values = self.values()
        self.last_report = values
        self.reports += 1
        self._reset()
        emit = self.emit
        if emit is None:
            from ..diagnostics import event as emit
        emit('suchlast', **values)


def _listen(record):
    """Add ``nas_slot_wait`` of the transport to the report of the waiting request."""
    if record.get('event') != 'nas_slot_wait':
        return
    load = _ACTIVE.get()
    if load is not None:
        load.waited(record.get('elapsed_ms') or 0)


def begin(emit=None, quiet_s=QUIET_S):
    """New search start (GUI thread): begin a new report and close the previous one."""
    global _CURRENT
    from .. import diagnostics

    diagnostics.add_listener(_listen)
    with _LOCK:
        previous, _CURRENT = _CURRENT, SearchLoad(emit, quiet_s)
        current_load = _CURRENT
    if previous is not None:
        previous.close()
    return current_load


def current():
    return _CURRENT


@contextmanager
def request(kind, load=None, *, cancelled=None):
    """A request of the kind ``kind`` in the report ``load`` (otherwise that of the current search start)."""
    load = load or _ACTIVE.get() or current()
    if load is not None:
        with load.request(kind, cancelled=cancelled):
            yield
        return
    token = _REQUEST.set((kind, cancelled))
    try:
        yield
    finally:
        _REQUEST.reset(token)


def bound(kind, function):
    """Bind the report when the job is created. With ``kind=None`` the job records its requests itself."""
    load = current()

    def run(cancelled):
        token = _ACTIVE.set(load)
        try:
            scope = request(kind, load, cancelled=cancelled) if kind is not None else nullcontext()
            with scope:
                return function(cancelled)
        finally:
            _ACTIVE.reset(token)

    return run


def waited(milliseconds):
    load = _ACTIVE.get() or current()
    if load is not None:
        load.waited(milliseconds)
