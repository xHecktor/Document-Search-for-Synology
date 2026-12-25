"""Application heartbeat and opt-in Qt event timing."""
from dataclasses import dataclass
from os import environ
import sys
from time import perf_counter

from PySide6.QtCore import QAbstractEventDispatcher, QEvent, QObject, Slot
from PySide6.QtGui import QWindow
from PySide6.QtWidgets import QApplication, QWidget
from shiboken6 import isValid

from .. import diagnostics
from .latency import StallWatchdog, window_for
from .splitter_drag_metrics import watch_splitters  # noqa: F401 (used by other modules)


class MeasuredApplication(QApplication):
    # The normal application keeps Qt's native notify.
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.ui_watchdog = StallWatchdog(self)


class QtEventApplication(MeasuredApplication):
    """Optional widget-level diagnostics for the main thread."""

    event_metrics = None
    event_timing = None

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if environ.get('SDS_QT_EVENTS') == '1':
            from .window_input import application_filters

            application_filters(self)
            self.event_timing = QtEventTiming(self)
            self.installEventFilter(self.event_timing)


class QtDispatchTiming(QObject):
    """Measure gaps between dispatcher signals, including any native wait."""

    def __init__(self, app):
        super().__init__(app)
        self.previous = None
        dispatcher = QAbstractEventDispatcher.instance(app.thread())
        if dispatcher is not None:
            dispatcher.aboutToBlock.connect(self.about_to_block)
            dispatcher.awake.connect(self.awake)

    @Slot()
    def about_to_block(self):
        self.mark('aboutToBlock')

    @Slot()
    def awake(self):
        self.mark('awake')

    def mark(self, signal):
        now = perf_counter()
        previous, self.previous = self.previous, (signal, now)
        if previous is not None and previous[0] != signal:
            elapsed = (now - previous[1]) * 1000
            if elapsed >= 100:
                diagnostics.event('qt_dispatch_cycle', dispatch_from=previous[0], dispatch_to=signal,
                                  elapsed_ms=round(elapsed, 2))


def frame_position(frame):
    return id(frame), frame.f_code, frame.f_lasti


@dataclass
class PendingQtEvent:
    boundary: tuple
    kind: str
    started: float
    identity: dict
    sidebar: dict | None
    excluded: bool = False


class QtEventTiming(QObject):
    """Approximate widget event durations from successive dispatch boundaries.

    Only used for debugging: the conversion to a Python wrapper happens before
    the filter runs. Keep only scalar frame positions and receiver metadata.
    """

    IGNORED = (QEvent.Type.ChildAdded, QEvent.Type.ChildPolished, QEvent.Type.Create,
               QEvent.Type.Polish, QEvent.Type.PolishRequest)

    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.open = []
        dispatcher = QAbstractEventDispatcher.instance(app.thread())
        if dispatcher is not None:
            dispatcher.aboutToBlock.connect(self.idle)
            dispatcher.awake.connect(self.idle)

    def eventFilter(self, receiver, event):
        now = perf_counter()
        caller = sys._getframe().f_back
        self.settle(now, caller)
        event_type = event.type()
        if caller is None or event_type in self.IGNORED:
            return False
        metrics = self.app.event_metrics
        sidebar = metrics.sidebar_region(receiver, event, event_type) if metrics is not None else None
        self.open.append(PendingQtEvent(frame_position(caller), event_type.name, now,
                                        event_identity(receiver), sidebar))
        return False

    @Slot()
    def idle(self):
        self.settle(perf_counter(), sys._getframe().f_back)

    def settle(self, now, caller):
        if not self.open:
            return
        current = frame_position(caller) if caller is not None else None
        chain = set()
        frame = caller
        while frame is not None:
            chain.add(frame_position(frame))
            frame = frame.f_back
        kept = []
        for entry in self.open:
            if entry.boundary not in chain:
                break  # Python continued outside this delivery; its end is unknown.
            if entry.boundary == current:
                self.finish(entry, now)
                break
            kept.append(entry)  # A nested delivery is still running.
        self.open = kept

    def exclude_current(self):
        """Exclude the test runner's tick while still measuring nested app events."""
        caller = sys._getframe(1).f_back
        if caller is not None and self.open and self.open[-1].boundary == frame_position(caller):
            self.open[-1].excluded = True

    def finish(self, entry, now):
        if entry.excluded:
            return
        elapsed = (now - entry.started) * 1000
        if entry.sidebar is not None and elapsed >= 12:
            diagnostics.event('qt_sidebar_event', elapsed_ms=round(elapsed, 2), **entry.sidebar)
        if elapsed >= 50:
            diagnostics.event('qt_ui_event', kind=entry.kind, elapsed_ms=round(elapsed, 2),
                              **entry.identity)


def event_identity(receiver):
    name = type(receiver).__name__
    if not isValid(receiver):
        return dict(widget=name, object_name='', window='')
    owner = receiver
    while owner is not None and not isinstance(owner, (QWidget, QWindow)):
        owner = QObject.parent(owner)
    if isinstance(owner, QWindow):
        native = owner
        owner = next((widget for widget in QApplication.topLevelWidgets()
                      if widget.windowHandle() is native), native)
    if isinstance(owner, QWidget):
        window = window_for(owner)
        title = window.property('diagnosticWindowTitle') or window.windowTitle()
    else:
        title = owner.title() if isinstance(owner, QWindow) else ''
    return dict(widget=name, object_name=receiver.objectName(), window=title)


class TestRunApplication(QtEventApplication):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.dispatch_timing = QtDispatchTiming(self)

    def watch_window(self, window):
        metrics = TestRunEventMetrics(window)
        self.event_metrics = metrics
        window.destroyed.connect(lambda: self.clear_window_metrics(metrics))

    def clear_window_metrics(self, metrics):
        if self.event_metrics is metrics:
            self.event_metrics = None


class TestRunEventMetrics:
    TIMED_EVENTS = (QEvent.Type.LayoutRequest, QEvent.Type.Resize,
                    QEvent.Type.Paint, QEvent.Type.UpdateRequest)

    def __init__(self, window):
        self.viewport = window.table.viewport()
        self.sidebar = window.filter_scroll

    def sidebar_region(self, receiver, event, event_type):
        """Area of the sidebar for ``qt_sidebar_event``; read when delivery begins."""
        if (event_type not in self.TIMED_EVENTS or not isinstance(receiver, QWidget)
                or not isValid(receiver) or not isValid(self.sidebar)):
            return None
        if receiver is not self.sidebar and not self.sidebar.isAncestorOf(receiver):
            return None
        entry = receiver
        while entry is not None:
            region = entry.property('sidebarRegion')
            if region:
                bounds = event.rect() if event_type == QEvent.Type.Paint else receiver.rect()
                return dict(name=region, kind=event_type.name, widget=type(receiver).__name__,
                            size=bounds.width() * bounds.height())
            entry = entry.parentWidget()
        return None
