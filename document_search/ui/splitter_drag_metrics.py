"""Paint instrumentation exists only while a splitter handle is being dragged."""
import time
from PySide6.QtCore import QObject, QCoreApplication, QEvent, QTimer, Qt, QAbstractItemModel
from PySide6.QtWidgets import QApplication, QSplitterHandle, QWidget, QAbstractScrollArea
from shiboken6 import isValid
from .. import diagnostics
from .latency import window_for


class DragPaintFilter(QObject):
    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.pending = None
        self.forwarded = set()

    def start(self, handle):
        if self.pending: self.report(self.pending)
        window = window_for(handle)
        self.pending = dict(window=window, handle=handle, dispatch=[], paint=[], areas={}, delegates=set())
        for model in self.models(window):
            begin = getattr(model, 'begin_splitter_cache', None)
            if begin: begin()
        # Restrict delivery to the widgets in the measured window, even during a drag.
        # Native QWindows (including the map WebView host) keep Qt's normal dispatch.
        self.pending['widgets'] = tuple(widget for widget in (window, *window.findChildren(QWidget))
                                        if widget is not handle)
        for widget in self.pending['widgets']:
            widget.installEventFilter(self)

    @staticmethod
    def models(window):
        return {*window.findChildren(QAbstractItemModel), getattr(window, 'proxy', None)}

    def deliver(self, receiver, event):
        identity = id(event)
        self.forwarded.add(identity)
        try: QCoreApplication.sendEvent(receiver, event)
        finally: self.forwarded.discard(identity)

    def eventFilter(self, receiver, event):
        pending = self.pending
        if not pending or id(event) in self.forwarded: return False
        window = pending['window']
        if not isinstance(receiver, QWidget) or window_for(receiver) is not window: return False
        kind = event.type()
        if kind == QEvent.Type.UpdateRequest and receiver is window:
            self.deliver(receiver, event)
            if 'started' in pending: pending['paint'].append((time.perf_counter()-pending.pop('started'))*1000)
            return True
        if kind != QEvent.Type.Paint: return False
        started = time.perf_counter()
        delegates = self.result_delegates(receiver)
        pending['delegates'].update(delegates)
        for delegate in delegates:
            delegate.begin_drag_frame()
        try:
            self.deliver(receiver, event)
        finally:
            for delegate in delegates:
                delegate.end_drag_frame()
        preview = getattr(window, 'preview', None)
        def inside(widget):
            return widget is not None and (receiver is widget or widget.isAncestorOf(receiver))
        area = ('details_ms' if inside(getattr(preview, 'details', None)) else
                'toolbar_ms' if inside(getattr(preview, 'toolbar', None)) else
                'preview_ms' if inside(preview) else 'list_ms' if inside(getattr(window, 'table', None)) else 'headers_ms')
        pending['areas'][area] = pending['areas'].get(area, 0)+(time.perf_counter()-started)*1000
        return True

    @staticmethod
    def result_delegates(viewport):
        if not vars(viewport).get('_uses_result_delegates'):
            return ()
        from .exceptions import SafePainting

        view = viewport.parentWidget()
        return {delegate for delegate in (view.itemDelegate(), view.itemDelegateForColumn(0))
                if isinstance(delegate, SafePainting)}

    def report(self, pending):
        if self.pending is not pending: return
        for widget in pending['widgets']:
            if isValid(widget):
                widget.removeEventFilter(self)
        self.pending = None
        for delegate in pending['delegates']:
            delegate.invalidate_paint_cache()
        window, handle = pending['window'], pending['handle']
        values, paints = pending['dispatch'], pending['paint']
        key = getattr(handle.splitter(), 'key', '') if isValid(handle) else ''
        diagnostics.event('splitter_drag', **{key: round(value/max(1,len(paints)),2) for key,value in pending['areas'].items()},
            movements=len(values), mean_ms=round(sum(values)/max(1,len(values)),2), max_ms=round(max(values,default=0),2),
            paint_frames=len(paints), paint_mean_ms=round(sum(paints)/max(1,len(paints)),2), paint_max_ms=round(max(paints,default=0),2),
            window=type(window).__name__, splitter=key or '')
        if not isValid(window): return
        for model in self.models(window):
            end = getattr(model, 'end_splitter_cache', None)
            if end: end()
        for area in window.findChildren(QAbstractScrollArea): area.viewport().update()


class HandleFilter(QObject):
    def __init__(self, handle, paint):
        super().__init__(handle)
        self.paint = paint
        self.handle = handle
        self.forwarding = False
        handle.installEventFilter(self)
        handle.destroyed.connect(self.cancel)

    def cancel(self):
        if isValid(self.paint) and self.paint.pending and self.paint.pending['handle'] is self.handle: self.paint.report(self.paint.pending)

    def eventFilter(self, handle, event):
        if self.forwarding: return False
        kind = event.type()
        if kind == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
            self.paint.start(handle)
            return False
        pending = self.paint.pending
        if not pending or pending['handle'] is not handle: return False
        if kind not in (QEvent.Type.MouseMove, QEvent.Type.MouseButtonRelease): return False
        started = time.perf_counter()
        if kind == QEvent.Type.MouseMove: pending.setdefault('started', started)
        self.forwarding = True
        try: QCoreApplication.sendEvent(handle, event)
        finally: self.forwarding = False
        if kind == QEvent.Type.MouseMove: pending['dispatch'].append((time.perf_counter()-started)*1000)
        elif event.button() == Qt.MouseButton.LeftButton:
            QTimer.singleShot(0, self.paint, lambda: self.paint.report(pending))
        return True


def watch_splitters(widget):
    """Register completed window/page handles, with no application-wide idle filter."""
    app = QApplication.instance()
    if app is None: return
    if not hasattr(app, '_drag_paint_filter'): app._drag_paint_filter = DragPaintFilter(app)
    for handle in widget.findChildren(QSplitterHandle):
        if '_drag_metrics_filter' not in handle.__dict__:
            handle._drag_metrics_filter = HandleFilter(handle, app._drag_paint_filter)
