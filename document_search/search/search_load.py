"""Abnahme S-e, Punkt 15: Ereignis ``suchlast`` je Suchstart, ohne Qt.

``begin()`` (GUI-Thread, je Suchstart aus ``RelatedFlow.prepare``) beginnt einen Bericht und schließt den
vorigen. Jede Anfrage läuft an ihrer Aufrufstelle in ``request(Art)`` (oder ``bound`` für Aufträge, die im
GUI-Thread entstehen): Zahl und Summe der Dauer je Art, höchste Zahl gleichzeitiger Anfragen, abgebrochen.
Wartezeit auf Plätze: ``waited`` (Tor von S-d und S-e) und ``nas_slot_wait`` des Transports, wenn der
wartende Thread in einer erfassten Anfrage steckt.

Der Eintrag geht ins Protokoll, sobald alle Anfragen des Suchstarts fertig oder abgebrochen sind: nach
``QUIET_S`` ohne laufende Anfrage oder, wenn eine neue Suche beginnt, sobald die letzte alte Anfrage endet.
Später nachgeladene Seiten desselben Suchstarts ergeben einen weiteren Eintrag mit ``nachtrag``. Nur Zahlen,
keine Suchwörter, keine Pfade.
"""
from __future__ import annotations

from contextlib import contextmanager, nullcontext
from contextvars import ContextVar
import threading
from time import perf_counter

QUIET_S = 1.0
# Art → Kürzel der Felder (``seite_anzahl``, ``seite_ms`` …).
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
    """Art und Abbruchsignal der Anfrage im aktuellen Thread."""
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
        self.pending = False  # Anfragen seit dem letzten Eintrag

    # Anfragen --------------------------------------------------------------------------------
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

    # Ende ------------------------------------------------------------------------------------
    def close(self):
        """Neue Suche: der Eintrag geht hinaus, sobald die letzte Anfrage dieses Suchstarts endet."""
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
        """Aktuelle Werte für den Testlauf, auch vor der Ausgabe ins Protokoll."""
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
    """``nas_slot_wait`` des Transports dem Bericht der wartenden Anfrage zurechnen."""
    if record.get('event') != 'nas_slot_wait':
        return
    load = _ACTIVE.get()
    if load is not None:
        load.waited(record.get('elapsed_ms') or 0)


def begin(emit=None, quiet_s=QUIET_S):
    """Neuer Suchstart (GUI-Thread): neuen Bericht beginnen, den vorigen schließen."""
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
    """Eine Anfrage der Art ``kind`` im Bericht ``load`` (sonst dem des laufenden Suchstarts)."""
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
    """Bericht beim Anlegen festhalten. Bei ``kind=None`` erfasst der Auftrag seine Anfragen selbst."""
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
