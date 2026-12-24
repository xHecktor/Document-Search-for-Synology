"""Bounded transfers which outlive result lists, never application sessions.

No GUI access or search generation here. Each operation retains its service and
immutable hit. Only two futures are submitted at once; waiting work stays in a
bounded deque. Snapshots are polled by Qt, so network blocks never flood signals.
"""
from collections import deque
from contextlib import contextmanager
from contextvars import ContextVar
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
import threading
import time

from .errors import ConfigurationError, SearchError, SessionExpired, UserCancelled
from .transfer_progress import observe
from PySide6.QtCore import QObject
from .errors import deferred


class TransfersErrorTexts(QObject):
    pass


_current_manager = ContextVar('current_transfer_manager', default=None)


@contextmanager
def measure_speed(manager, route):
    if manager is None or route is None:
        yield
        return
    started = manager.clock()
    transferred = 0

    def progress(phase, count, total):
        nonlocal started, transferred
        if count == 0:
            started = manager.clock()
        transferred = count
        previous(phase, count, total)

    with observe(progress) as previous:
        yield
    elapsed = manager.clock() - started
    if transferred and elapsed > 0:
        manager.record_speed(route, transferred / elapsed)


def duration_label(seconds):
    if seconds < 60:
        return TransfersErrorTexts.tr("approx. %1 s").replace("%1", str(max(1, round(seconds))))
    minutes, remainder = divmod(round(seconds), 60)
    text = TransfersErrorTexts.tr("approx. %1 min %2 s") if remainder else TransfersErrorTexts.tr("approx. %1 min")
    return text.replace("%2", str(remainder)).replace("%1", str(minutes))


class TransferCancelled(UserCancelled):
    def __init__(self):
        SearchError.__init__(self, lambda: TransfersErrorTexts.tr("File transfer canceled. No partial file was opened."))


TERMINAL = frozenset({'completed', 'failed', 'cancelled'})


@dataclass(frozen=True)
class Transfer:
    identifier: int
    group: int
    key: tuple
    name: str
    source: str
    state: str = 'waiting'
    transferred: int = 0
    total: int | None = None
    network_bytes: int = 0
    speed: float = 0
    error: str = ''
    result: object = None
    access: str = "downloads"

    @property
    def percent(self):
        if self.state == 'completed':
            return 100
        if self.state not in {'downloading', 'copying'} or not self.total:
            return None
        return min(99, int(100 * self.transferred / self.total))

    @property
    def remaining_seconds(self):
        if self.total is None or self.speed <= 0 or self.transferred > self.total:
            return None
        return (self.total - self.transferred) / self.speed


class TransferManager:
    def __init__(self, *, maximum=128, clock=time.monotonic):
        self.maximum, self.clock = maximum, clock
        self.lock = threading.RLock()
        self.pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix='sds-transfer')
        self.rows, self.pending, self.running = {}, deque(), {}
        self.cancelled, self.operations = {}, {}
        self.counter = 0
        self.waiters, self.session_errors = {}, set()
        self.closed = False
        self.speeds = {}

    def record_speed(self, route, bytes_per_second):
        with self.lock:
            self.speeds[route] = bytes_per_second

    def estimate(self, route, size):
        with self.lock:
            speed = self.speeds.get(route)
        return size / speed if speed and size is not None else None

    def snapshots(self):
        with self.lock:
            return tuple(self.rows.values())

    @property
    def busy(self):
        with self.lock:
            return bool(self.pending or self.running)

    def add(self, entries, *, group):
        """Atomically enqueue (key, name, source, operation) entries, deduplicated."""
        with self.lock:
            if self.closed:
                raise ConfigurationError(lambda: TransfersErrorTexts.tr("The download manager is closing."))
            existing = {r.key: r.identifier for r in self.rows.values() if r.state not in TERMINAL}
            unique = {}
            for entry in entries:
                unique.setdefault(entry[0], entry)
            new = [entry for key, entry in unique.items() if key not in existing]
            if len(new) + len(self.pending) + len(self.running) > self.maximum:
                #: %1: self.maximum
                raise ConfigurationError(deferred(lambda: TransfersErrorTexts.tr("Order at most %1 files at the same time."), self.maximum))
            excess = len(self.rows) + len(new) - self.maximum
            if excess > 0:
                retired = [row.identifier for row in self.rows.values()
                           if row.state in TERMINAL and row.identifier not in self.running
                           and row.identifier not in self.waiters]
                self.forget(retired[:excess])
                if len(self.rows) + len(new) > self.maximum:
                    raise ConfigurationError(lambda: TransfersErrorTexts.tr("The download list is still in use. Wait a moment and try again."))
            identifiers = []
            for entry in new:
                key, name, source, operation = entry[:4]
                total = entry[4] if len(entry) > 4 else None
                access = entry[5] if len(entry) > 5 else "downloads"
                self.counter += 1
                identifier = self.counter
                self.rows[identifier] = Transfer(identifier, group, key, name, source, total=total, access=access)
                self.cancelled[identifier] = threading.Event()
                self.operations[identifier] = operation
                self.pending.append(identifier)
                existing[key] = identifier
            identifiers.extend(existing[key] for key in unique)
            self._pump()
            return tuple(identifiers)

    def _pump(self):
        while self.pending and len(self.running) < 2 and not self.closed:
            identifier = self.pending.popleft()
            event = self.cancelled[identifier]
            operation = self.operations[identifier]
            self.rows[identifier] = replace(self.rows[identifier], state='checking')
            # The future can finish immediately. Retain the slot before submission.
            self.running[identifier] = None
            future = self.pool.submit(self._run, identifier, event, operation)
            self.running[identifier] = future
            future.add_done_callback(lambda _, i=identifier: self._finished(i))

    def _run(self, identifier, event, operation):
        phase_started, previous = self.clock(), None

        def progress(phase, count, total):
            nonlocal phase_started, previous
            now = self.clock()
            with self.lock:
                row = self.rows[identifier]
                if phase != previous or count < row.transferred:
                    phase_started = now
                speed = count / (now - phase_started) if now > phase_started else 0
                previous = phase
                self.rows[identifier] = replace(row, state=phase, transferred=count,
                    total=total, speed=speed,
                    network_bytes=count if phase == 'downloading' else row.network_bytes)
        try:
            if event.is_set():
                raise UserCancelled()
            context = _current_manager.set(self)
            try:
                with observe(progress):
                    result = operation(event)
            finally:
                _current_manager.reset(context)
            # An atomically published result survives cancellation at the boundary.
            with self.lock:
                self.rows[identifier] = replace(self.rows[identifier], state='completed', result=result, speed=0)
                self.operations.pop(identifier, None)
        except UserCancelled:
            with self.lock:
                self.rows[identifier] = replace(self.rows[identifier], state='cancelled', speed=0)
                self.operations.pop(identifier, None)
        except Exception as error:
            text = str(error) if isinstance(error, SearchError) else TransfersErrorTexts.tr("The file could not be transferred. Check disk space and access.")
            with self.lock:
                self.rows[identifier] = replace(self.rows[identifier], state='failed', error=text, speed=0)
                if isinstance(error, SessionExpired):
                    self.session_errors.add(identifier)
                    self.cancel()

    def _finished(self, identifier):
        with self.lock:
            self.running.pop(identifier, None)
            self.cancelled.pop(identifier, None)
            self._pump()

    def cancel(self, identifier=None, *, group=None, waiting_only=False):
        with self.lock:
            for key, event in tuple(self.cancelled.items()):
                row = self.rows[key]
                if identifier is not None and key != identifier or group is not None and row.group != group:
                    continue
                if waiting_only and key in self.running:
                    continue
                event.set()
                if key in self.pending:
                    self.pending.remove(key)
                    self.operations.pop(key, None)
                    self.cancelled.pop(key, None)
                    self.rows[key] = replace(row, state='cancelled', speed=0)

    def retry(self, identifier):
        with self.lock:
            row = self.rows.get(identifier)
            if (self.closed or row is None or row.state != 'failed' or identifier in self.running
                    or identifier in self.waiters or identifier not in self.operations):
                return False
            if any(other.key == row.key and other.state not in TERMINAL for other in self.rows.values()):
                return False
            self.rows[identifier] = replace(row, state='waiting', transferred=0, network_bytes=0,
                                            speed=0, error='', result=None)
            self.session_errors.discard(identifier)
            self.cancelled[identifier] = threading.Event()
            self.pending.append(identifier)
            self._pump()
            return True

    def forget(self, identifiers=None, *, states=None):
        """Discard terminal history entries only; never cancel or erase files."""
        requested = None if identifiers is None else set(identifiers)
        permitted = TERMINAL if states is None else TERMINAL.intersection(states)
        with self.lock:
            removed = []
            for identifier, row in tuple(self.rows.items()):
                if row.state not in permitted or (requested is not None and identifier not in requested):
                    continue
                # A finished worker may still have a future callback pending.
                # Removing its row is safe only after the running slot has gone.
                if identifier in self.running or identifier in self.pending or identifier in self.waiters:
                    continue
                self.rows.pop(identifier)
                self.session_errors.discard(identifier)
                self.operations.pop(identifier, None)
                self.cancelled.pop(identifier, None)
                removed.append(identifier)
            return tuple(removed)

    def acquire(self, entry, cancelled, *, registered=None):
        """Share an app-owned acquisition and wait from an existing I/O worker.

        A manual transfer already occupies one of our workers and retains its
        own destination/progress row. Execute that acquisition inside the row;
        DownloadStore's entry lock shares the physical fetch with other callers.
        Cancelling a waiter cancels the app transfer only when no consumer remains.
        """
        if _current_manager.get() is self:
            return entry[3](cancelled)
        with self.lock:
            identifier = self.add((entry,), group=-(self.counter + 1))[0]
            self.waiters[identifier] = self.waiters.get(identifier, 0) + 1
            if registered is not None:
                registered()
        try:
            while True:
                if cancelled.is_set():
                    raise UserCancelled()
                with self.lock:
                    row = self.rows.get(identifier)
                    if row is None:
                        raise ConfigurationError(lambda: TransfersErrorTexts.tr("The transfer job is no longer available."))
                    if row.state == 'completed':
                        return row.result
                    if row.state == 'cancelled':
                        raise TransferCancelled()
                    if row.state == 'failed':
                        if identifier in self.session_errors:
                            raise SessionExpired()
                        raise ConfigurationError(row.error)
                cancelled.wait(.025)
        finally:
            with self.lock:
                remaining = self.waiters[identifier] - 1
                if remaining:
                    self.waiters[identifier] = remaining
                else:
                    self.waiters.pop(identifier, None)
                    if cancelled.is_set():
                        self.cancel(identifier)

    def close(self):
        with self.lock:
            self.closed = True
            self.cancel()
        self.pool.shutdown(wait=False, cancel_futures=True)
