"""Delay progressive Office text without extending the PDF path or stale requests."""
import math,time
from PySide6.QtCore import QTimer

def begin(widget):
    widget._office_wait_started=time.monotonic()

def defer(widget,present,valid):
    started=getattr(widget,'_office_wait_started',time.monotonic())
    remaining=max(0,math.ceil((started+1.2-time.monotonic())*1000))
    QTimer.singleShot(remaining,widget,lambda:present() if valid() else None)
