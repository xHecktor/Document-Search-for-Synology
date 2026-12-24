"""Contain Qt presentation errors without logging document names or values."""
from PySide6.QtCore import QObject
import sys
import threading
import traceback
from pathlib import Path
from .. import diagnostics


class ExceptionTexts(QObject):
    pass


def report(exception,*,column=-1):
    frames=';'.join(f'{Path(frame.filename).name}:{frame.name}:{frame.lineno}' for frame in traceback.extract_tb(exception.__traceback__)[-6:])
    # Exception arguments often contain hit paths. Keep a content-free message.
    message={ValueError:'Ungültiger Wert bei der Darstellung',TypeError:'Unpassender Datentyp bei der Darstellung',KeyError:'Erwarteter Wert fehlt',IndexError:'Ungültiger Zellindex',OSError:'Dateizugriff fehlgeschlagen'}.get(type(exception),'Unerwarteter Fehler in der Oberfläche')
    diagnostics.event('ui_exception',exception=type(exception).__name__,reason=message,frames=frames,field=str(column))


def install():
    if getattr(sys.excepthook,'_sds_ui_hook',False):return
    original=sys.excepthook
    def hook(kind,value,tb):
        report(value)
        if kind is KeyboardInterrupt:original(kind,value,tb)
    hook._sds_ui_hook=True;sys.excepthook=hook
    def thread_hook(args):report(args.exc_value)
    threading.excepthook=thread_hook


class PaintWarnings:
    """Count Qt backing-store warnings while the drawing probe runs."""

    def __enter__(self):
        from PySide6.QtCore import qInstallMessageHandler

        self.count = 0
        self.previous = qInstallMessageHandler(self.handle)
        return self

    def handle(self, kind, context, message):
        if 'QBackingStore::endPaint' in message and 'active painter' in message:
            self.count += 1
        if self.previous is not None:
            self.previous(kind, context, message)
        elif sys.stderr is not None:
            from PySide6.QtCore import qFormatLogMessage

            print(qFormatLogMessage(kind, context, message), file=sys.stderr)

    def __exit__(self, *_):
        from PySide6.QtCore import qInstallMessageHandler

        qInstallMessageHandler(self.previous)


class SafePainting:
    """Mixin for kit delegates; a failing column is reported once per delegate."""
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._drag_pixmaps = {}
        self._paint_for_frame = type(self).paint_cell
        model = self.view.model()
        if model is not None:
            for signal in (model.dataChanged, model.modelReset, model.rowsInserted, model.rowsRemoved, model.layoutChanged):
                signal.connect(self.invalidate_paint_cache)

    def invalidate_paint_cache(self, *args):
        self._drag_pixmaps.clear()

    def begin_drag_frame(self):
        self._drag_style = (self.view.palette().cacheKey(), self.view.font().key(), self.view.devicePixelRatioF())
        self._paint_for_frame = type(self).paint_drag_cell

    def end_drag_frame(self):
        self._paint_for_frame = type(self).paint_cell

    def paint(self, painter, option, index):
        # The view owns this painter and ends it after its paint event.
        self._paint_for_frame(self, painter, option, index)

    def paint_drag_cell(self, painter, option, index):
        from PySide6.QtCore import Qt, QRect
        from PySide6.QtGui import QPixmap, QPainter
        from PySide6.QtWidgets import QStyleOptionViewItem

        width, height = option.rect.width(), option.rect.height()
        key = (index.row(), index.column(), width, height, option.state.value, self._drag_style)
        pixmap = self._drag_pixmaps.get(key)
        if pixmap is None:
            dpr = self._drag_style[2]
            pixmap = QPixmap(round(width * dpr), round(height * dpr))
            pixmap.setDevicePixelRatio(dpr)
            pixmap.fill(Qt.GlobalColor.transparent)
            local = QStyleOptionViewItem(option)
            local.rect = QRect(0, 0, width, height)
            with QPainter(pixmap) as cell:
                cell.setFont(painter.font())
                cell.setRenderHints(painter.renderHints())
                self.paint_cell(cell, local, index)
            if len(self._drag_pixmaps) >= 2000:
                self._drag_pixmaps.clear()
            self._drag_pixmaps[key] = pixmap
        painter.drawPixmap(option.rect.topLeft(), pixmap)

    def paint_cell(self, painter, option, index):
        painter.save()
        try:
            try:
                super().paint(painter, option, index)
            finally:
                painter.restore()
        except Exception as error:
            columns = getattr(self, '_failed_columns', set())
            if index.column() not in columns:
                report(error, column=index.column())
            columns.add(index.column())
            self._failed_columns = columns
            from .kit import tokens

            painter.fillRect(option.rect, tokens.palette(self.view).color('card'))

    def helpEvent(self,event,view,option,index):
        if index.column() in getattr(self,'_failed_columns',()):
            from PySide6.QtWidgets import QToolTip
            QToolTip.showText(event.globalPos(),ExceptionTexts.tr("This column could not be shown. Details are in the diagnostic log."),view)
            return True
        return super().helpEvent(event,view,option,index)
