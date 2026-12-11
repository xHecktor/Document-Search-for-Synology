"""Bounded technical UI trace: opaque hit hashes, no text, names or paths."""
from collections import deque
import hashlib
import time
from functools import wraps
from PySide6.QtCore import QObject,Signal,QEvent,Qt
from PySide6.QtWidgets import QWidget,QApplication
from shiboken6 import isValid
from ..diagnostics import event


def row_key(hit):
    if hit is None:return ''
    from .selection_keeper import hit_identity
    return hashlib.sha256('\0'.join(hit_identity(hit)).encode()).hexdigest()[:20]


class UiActivity(QObject):
    recorded=Signal(object)
    def __init__(self,window):
        super().__init__(window)
        self.records=deque(maxlen=512)
        self.last_input=None
        self.last_input_at=0.0
        self.sequence=0
        self.timings={}
        self.window=window
        from .window_input import WindowInput
        self.input = WindowInput(self, self.eventFilter, window)

    def stop(self):
        self.input.stop()

    def record(self,kind,**values):
        allowed={'row_key','source','request','state','widget','origin','count','reason','elapsed_ms'}
        safe={k:v for k,v in values.items() if k in allowed and type(v) in (str,int,float,bool)}
        self.sequence+=1
        record=dict(nummer=self.sequence,kind=kind,**safe)
        self.records.append(record);self.recorded.emit(record)
        event('ui_activity',**record)

    def eventFilter(self,obj,ev):
        if ev.type() in (QEvent.Type.MouseButtonPress,QEvent.Type.KeyPress,QEvent.Type.Wheel,QEvent.Type.TouchBegin):
            self.last_input_at=time.monotonic()
        if ev.type() not in (QEvent.Type.MouseButtonPress,QEvent.Type.KeyPress):return False
        if not isValid(self.window) or not isValid(obj):return False
        if isinstance(obj,QWidget) and (obj is self.window or self.window.isAncestorOf(obj)):
            key=ev.key() if ev.type()==QEvent.Type.KeyPress else None
            self.last_input=dict(event='key' if key is not None else 'mouse',
                key='navigation' if key in (Qt.Key.Key_Return,Qt.Key.Key_Enter,Qt.Key.Key_Space,Qt.Key.Key_Escape) else 'other',
                widget=type(obj).__name__)
        return False


def timed_ui(function):
    """Wall duration of a UI callback, distinct from concurrent HTTP durations."""
    @wraps(function)
    def measured(self,*args,**kwargs):
        started=time.monotonic()
        try:
            return function(self,*args,**kwargs)
        finally:
            activity=getattr(self,'activity',None) or getattr(getattr(self,'window',None),'activity',None)
            if activity is not None:
                elapsed=(time.monotonic()-started)*1000
                key=function.__qualname__
                row=activity.timings.setdefault(key,dict(aufrufe=0,summe_ms=0))
                row['aufrufe']+=1;row['summe_ms']+=elapsed
                activity.record('ui_callback',origin=key,elapsed_ms=round(elapsed,3))
    return measured
