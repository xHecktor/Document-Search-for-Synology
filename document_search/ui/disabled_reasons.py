"""Track visibility of registered controls; never mutate Qt-owned layouts."""
import weakref
from PySide6.QtCore import QObject,QEvent,QTimer
from PySide6.QtWidgets import QApplication
from shiboken6 import isValid


class Visibility(QObject):
    def __init__(self,app):
        super().__init__(app);self.controls=weakref.WeakSet();self.watched=weakref.WeakSet();self.pending=False;self.stopped=False
        app.aboutToQuit.connect(self.shutdown)
        # Test runners need no app.exec(). Remove Python filters before Qt's
        # interpreter-exit cleanup starts destroying the widget tree.
        from .application_shutdown import install
        install(app)

    def shutdown(self):
        if self.stopped:return
        self.stopped=True
        if isValid(self):
            for widget in tuple(self.watched):
                if isValid(widget):widget.removeEventFilter(self)
        self.watched.clear();self.controls.clear()

    def register(self,widget):
        if widget in self.controls:return
        self.controls.add(widget);self.watch_parents(widget)

    def watch_parents(self,widget):
        while widget is not None:
            if widget not in self.watched:widget.installEventFilter(self);self.watched.add(widget)
            widget=widget.parentWidget()

    def queue(self):
        if not self.stopped and not self.pending:self.pending=True;QTimer.singleShot(0,self,self.refresh)

    def eventFilter(self,watched,event):
        if self.stopped:return False
        if event.type()==QEvent.Type.ParentChange and watched in self.controls:
            watched._reason_group=None;self.watch_parents(watched)
        if event.type() in (QEvent.Type.Show,QEvent.Type.Hide,QEvent.Type.ParentChange):self.queue()
        return False

    def refresh(self):
        from .theme import show_reason
        self.pending=False;seen=set()
        if self.stopped:return
        for widget in tuple(self.controls):
            if not isValid(widget) or not widget.window().isVisible():continue
            group=getattr(widget,'_reason_group',None)
            if group is not None:
                if id(group) in seen:continue
                seen.add(id(group))
            show_reason(widget)


def observe(widget):
    app=QApplication.instance()
    if app is None:return
    if not hasattr(app,'_reason_visibility'):app._reason_visibility=Visibility(app)
    app._reason_visibility.register(widget)
