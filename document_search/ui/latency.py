"""Opening latency and a privacy-safe watchdog for the GUI event loop."""
from collections import Counter
from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps
from pathlib import Path
import sys
import threading
import time

from PySide6.QtCore import QObject, QEvent, QTimer, Slot
from .. import diagnostics

_opening = ContextVar('ui_opening', default=None)


#: Latest event an existing event filter saw: time, type, class and ``kit`` property of its receiver.
_last_event = None
TIMER_KINDS = 20
TEARDOWN = frozenset((QEvent.Type.Destroy, QEvent.Type.ChildRemoved, QEvent.Type.DeferredDelete))


def note_event(watched, event):
    """Called by the filters the app has anyway, for each of their events; keeps no Qt object."""
    global _last_event
    kind = event.type()
    if kind not in TEARDOWN:  # a half-destroyed receiver must not be asked anything
        _last_event = time.monotonic(), kind, type(watched), watched.property('kit')


def event_values(noted, started):
    """What Qt was doing when a stall without Python code began; class names and numbers only."""
    if noted is None:
        return {}
    at, kind, receiver, kit = noted
    return dict(last_event=getattr(kind, 'name', '') or str(int(kind)), receiver=receiver.__name__,
                receiver_kit=kit if isinstance(kit, str) else '', event_age_ms=round((started - at) * 1000, 2))


def active_timers(elapsed_ms):
    """Running timers as ``owner class:interval``; ``*`` marks a repeating one that was due during the stall."""
    from PySide6.QtWidgets import QApplication

    app, kinds = QApplication.instance(), Counter()
    for root in (app, *(widget for widget in app.topLevelWidgets() if widget.parent() is None)):
        for timer in root.findChildren(QTimer):
            if timer.isActive():
                owner, interval = timer.parent(), timer.interval()
                due = not timer.isSingleShot() and interval - timer.remainingTime() <= elapsed_ms
                kinds[f"{type(owner).__name__}:{interval}{'*' if due else ''}"] += 1
    return ' '.join(name if count == 1 else f'{name}x{count}' for name, count in kinds.most_common(TIMER_KINDS))


def frame_locations(frame, limit):
    rows = []
    while frame is not None and len(rows) < limit:
        rows.append(f'{Path(frame.f_code.co_filename).name}:{frame.f_code.co_name}:{frame.f_lineno}')
        frame = frame.f_back
    return ';'.join(rows)


def stack_locations(thread_id):
    return frame_locations(sys._current_frames().get(thread_id), 12)


def startup_stacks(main_thread, *, skip=()):
    frames = sys._current_frames()
    return frame_locations(frames.get(main_thread), 12), other_frame_locations(frames, main_thread, *skip)


def other_frame_locations(frames, *skip):
    return '\n'.join(f'{identity:x}: {frame_locations(frame, 3)}'
                     for identity, frame in frames.items() if identity not in skip)


def run_event_loop(loop):
    """Mark the Python boundary of a native Qt event loop for the sampler."""
    return loop.exec()


# From this duration on (the same as ``ui_stall`` itself) the stacks of the other threads are kept too.
OTHER_THREADS_AFTER = 0.2
WATCH_INTERVAL = 0.1
GIL_WAIT_THRESHOLD = 0.1


class StallWatchdog(QObject):
    """The sampling thread never touches Qt objects or captures frame values.

    The earlier native output through ``faulthandler.dump_traceback_later`` is gone. It read the
    stacks of all threads without a lock while they were running, and that ended the program (the
    output broke off in the middle of a line). There is no safe way to do this; instead, this
    thread reads the stacks with ``sys._current_frames`` under the GIL.
    """
    def __init__(self, app):
        super().__init__(app)
        self.thread_id = threading.get_ident()
        self.stall_limit_ms = 200
        self.last = None
        self.startup_until = 0
        self.pause_depth = 0
        self.stall = None
        self.reported_stall = None
        self.noted = None  # latest event when the stall was noticed; later ones are not its cause
        self.other_threads = None  # (start of the stall, stacks of the other threads) from 200 ms
        # Last late round of the watchdog; only this proves that a thread held the GIL.
        self.watch_late_at = None
        self.watch_expected_at = None
        self.lock = threading.Lock()
        self.stopped = threading.Event()
        self.timer = QTimer(self)
        self.timer.setInterval(50)
        self.timer.timeout.connect(self.beat)
        self.timer.start()
        self.thread = threading.Thread(target=self.watch, name='ui-watchdog', daemon=True)
        self.thread.start()
        app.aboutToQuit.connect(self.stop)

    def beat(self):
        now = time.monotonic()
        with self.lock:
            if self.pause_depth:
                return
            sample = self.stall
            if (sample is None and self.last is not None
                    and now - self.last > self.stall_threshold()):
                # If a Python extension held the GIL, the sampler couldn't run. Only when the watchdog
                # itself was late in this time; earlier every missed stall counted as ``gil``
                # (0460/0470/0520: "GIL 203 ms" without a holder, main thread blocked while the GIL was free).
                expected = self.watch_expected_at
                late = self.watch_late_at is not None and self.watch_late_at > self.last
                overdue = expected is not None and self.last <= expected and now - expected > GIL_WAIT_THRESHOLD
                sample = self.sample_stall(self.last, delayed=late or overdue)
            captured = self.other_threads
            noted = self.noted or _last_event
            self.stall = None
            self.other_threads = None
            self.noted = None
            self.last = now
        if sample is not None:
            started, frames, other_threads, kind = sample
            elapsed = round((now - started) * 1000, 2)
            values = dict(kind=kind, elapsed_ms=elapsed, frames=frames, end_frames=stack_locations(self.thread_id))
            if kind == 'qt':
                from PySide6.QtWidgets import QApplication
                values.update(event_values(noted, started), timers=active_timers(elapsed),
                              window_active=QApplication.activeWindow() is not None)
            if started < self.startup_until and elapsed > 100:
                diagnostics.event('ui_startup_stall', thread_frames=other_threads, **values)
            if elapsed > self.stall_limit_ms:
                if elapsed >= OTHER_THREADS_AFTER * 1000:
                    # Read during the stall (watchdog thread); if an extension held the GIL, read now.
                    others = (captured[1] if captured and captured[0] == started
                              else startup_stacks(self.thread_id, skip=(self.thread.ident,))[1])
                    values['thread_frames'] = others or other_threads
                diagnostics.event('ui_stall', **values)

    def watch_interval(self):
        interval = WATCH_INTERVAL if self.stall_limit_ms >= 200 else self.stall_limit_ms / 4000
        with self.lock:
            due = (None if self.pause_depth or self.last is None or self.stall is not None
                   else self.last + self.stall_threshold())
        if due is not None:
            # Wake up shortly after the limit; otherwise a stall just above it (about 203 ms)
            # stays hidden from the watchdog and only ``beat`` sees it, without stacks.
            interval = min(interval, max(.005, due - time.monotonic() + .003))
        return interval

    def check_stall(self, expected, late):
        """Notice a stall and collect its stacks; returns what to report once it lasts 5 seconds."""
        pending = None
        with self.lock:
            if (not self.pause_depth and self.last is not None and self.stall is None
                    and time.monotonic() - self.last > self.stall_threshold()):
                # The overdue watcher can regain the GIL before the GUI timer does.
                delayed = late > GIL_WAIT_THRESHOLD and self.last <= expected
                self.stall = self.sample_stall(self.last, delayed=delayed)
            if self.stall is not None and not self.pause_depth:
                started = self.stall[0]
                elapsed = time.monotonic() - started
                if elapsed >= OTHER_THREADS_AFTER and (self.other_threads is None or self.other_threads[0] != started):
                    # Stacks of the other threads during the stall (without this one).
                    self.other_threads = (started, startup_stacks(self.thread_id, skip=(threading.get_ident(),))[1])
                if elapsed >= 5 and self.reported_stall != started:
                    self.reported_stall = started
                    others = startup_stacks(self.thread_id, skip=(threading.get_ident(),))
                    pending = (elapsed, others[0] or stack_locations(self.thread_id), others[1])
        return pending

    def watch(self):
        last_gil_wait = float('-inf')
        while True:
            interval = self.watch_interval()
            expected = time.monotonic() + interval
            # The GUI can regain the GIL before this worker records its late wake.
            self.watch_expected_at = expected
            if self.stopped.wait(interval):
                return
            now = time.monotonic()
            late = now - expected
            gil_wait = None
            if late > GIL_WAIT_THRESHOLD:
                self.watch_late_at = now
            self.watch_expected_at = None
            if (late > GIL_WAIT_THRESHOLD and now - last_gil_wait >= 1
                    and not self.pause_depth):
                # Sample as soon as the thread can run again, before acquiring the watchdog lock.
                gil_wait = other_frame_locations(sys._current_frames(), self.thread_id, threading.get_ident())
                last_gil_wait = now
            pending = self.check_stall(expected, late)
            if gil_wait is not None:
                diagnostics.event('gil_wait', elapsed_ms=round(late * 1000, 2), thread_frames=gil_wait)
            if pending is not None:
                elapsed, frames, others = pending
                diagnostics.event('ui_stall_ongoing', elapsed_ms=round(elapsed * 1000, 2), frames=frames,
                                  thread_frames=others)

    def sample_stall(self, started, *, delayed=False):
        frames = sys._current_frames()
        main = frames.get(self.thread_id)
        self.noted = _last_event
        if delayed:
            kind = 'gil'
        # A missed GUI heartbeat distinguishes a stall from ordinary idle in exec().
        elif main is None or main.f_code is run_event_loop.__code__:
            kind = 'qt'
        else:
            kind = 'python'
        others = ''
        if started < self.startup_until:
            others = other_frame_locations(frames, self.thread_id, self.thread.ident, threading.get_ident())
        return started, frame_locations(main, 12), others, kind

    def stall_threshold(self):
        limit = self.stall_limit_ms / 1000
        return min(.1, limit) if self.last < self.startup_until else limit

    def observe_startup(self):
        self.beat()
        with self.lock:
            self.startup_until = time.monotonic() + 10

    def pause(self):
        # Finish any app stall before excluding the test runner's own work.
        if not self.pause_depth:self.beat()
        with self.lock:
            self.pause_depth += 1
            self.last = None

    def resume(self):
        with self.lock:
            self.pause_depth -= 1
            if not self.pause_depth:
                self.last = time.monotonic()

    def stop(self):
        self.timer.stop()
        self.stopped.set()
        self.thread.join(timeout=.2)


def record_first_paint(widget):
    if 'first_paint_at' in widget.__dict__:
        return
    from PySide6.QtWidgets import QApplication

    watchdog = getattr(QApplication.instance(), 'ui_watchdog', None)
    if watchdog is not None:
        watchdog.observe_startup()
    widget.first_paint_at = time.perf_counter()
    return True


class OpenMeasurement(QObject):
    """One opening, from constructor/page request to paint and pending checks."""
    def __init__(self, widget, name, started):
        super().__init__(widget)
        previous=widget.__dict__.get('_open_measurement')
        if previous:
            widget.removeEventFilter(previous)
            previous.deleteLater()
        self.widget, self.name, self.started = widget, name, started
        self.values = {}
        self.pending = set()
        self.painted = False
        self.reported = False
        self.sizes = []
        self.last_size = None
        widget.installEventFilter(self)
        widget._open_measurement = self

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.Resize and self.painted and self.last_size is not None:
            size = (event.size().width(), event.size().height())
            if size != self.last_size:
                self.sizes.append(dict(width=size[0], height=size[1]))
                self.last_size = size
        if event.type() == QEvent.Type.Show and 'build_ms' not in self.values:
            self.last_size = (watched.width(), watched.height())
            self.initial_size = self.last_size
            self.values['build_ms'] = self.elapsed()
        elif event.type() == QEvent.Type.Paint and not self.painted:
            self.painted = True
            self.last_size=(watched.width(),watched.height());self.initial_size=self.last_size
            self.sizes.clear()
            self.values.setdefault('build_ms', self.elapsed())
            self.values['first_picture_ms'] = self.elapsed()
            if watched.__dict__.get('_build_complete') is False:self.pending.add('contents')
            if watched.__dict__.get('_defer_build'):
                key=watched.tabs.stack.currentWidget().property('pageKey')
                if key not in watched._built_pages:self.pending.add('page:'+key)
            QTimer.singleShot(0, self, self.finish)
        return False

    def elapsed(self):
        return round((time.perf_counter()-self.started)*1000, 2)

    def track(self, task):
        identity = task.identifier
        self.pending.add(identity)
        task.signals.finished.connect(self.done)
        finished=getattr(task,'finished_event',None)
        if finished is not None and finished.is_set():self.done(identity)

    @Slot(int)
    def done(self, identity):
        self.pending.discard(identity)
        self.finish()

    def finish(self):
        if self.painted and not self.pending and not self.reported:
            self.reported = True
            self.values['loading_ms'] = self.elapsed()
            diagnostics.event('ui_open', name=self.name, **self.values)


def track_widget_task(widget, task):
    """Associate checks started after construction with their opening windows."""
    while widget is not None:
        measurement=widget.__dict__.get('_open_measurement')
        if measurement and not measurement.reported:measurement.track(task)
        widget=getattr(widget,'parentWidget',lambda:None)()


def measured_open(name):
    """Wrap an existing constructor without changing its public signature."""
    def decorate(init):
        @wraps(init)
        def construct(self, *args, **kwargs):
            started = time.perf_counter()
            tasks = []
            token = _opening.set(tasks)
            try:
                init(self, *args, **kwargs)
            finally:
                _opening.reset(token)
            measurement = OpenMeasurement(self, name, started)
            for task in tasks:
                measurement.track(task)
        return construct
    return decorate


def track_task(task):
    tasks = _opening.get()
    if tasks is not None:
        tasks.append(task)


def opening_values(widget):
    measurement = getattr(widget, '_open_measurement', None)
    return dict(measurement.values) if measurement else {}


@contextmanager
def test_run_work():
    """Exclude synchronous evidence/report work, never the app work it measures."""
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    watch = getattr(app, 'ui_watchdog', None)
    if watch is None or threading.get_ident() != watch.thread_id:
        yield
        return
    watch.pause()
    try: yield
    finally: watch.resume()


def window_for(widget):
    """Find the native window even when an existing widget has a `window` field."""
    while widget.parentWidget() is not None and not widget.isWindow():widget=widget.parentWidget()
    return widget
