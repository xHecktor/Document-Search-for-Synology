"""Explicit synchronous Qt request/reply ports for GUI-thread interactions."""
from dataclasses import dataclass,field
from typing import Any

UNRESOLVED=object()

@dataclass
class Request:
    args: tuple
    kwargs: dict
    result: Any = field(default_factory=lambda:UNRESOLVED)
    error: Exception | None = None
    def resolve(self,value):self.result=value

    def evaluate(self,operation):
        # Qt catches exceptions raised by slots. Carry the original exception
        # back to invoke(), where the requesting controller can handle it.
        try:self.resolve(operation())
        except Exception as error:self.error=error


def invoke(signal,*args,**kwargs):
    request=Request(args,kwargs);signal.emit(request)
    if request.error is not None:raise request.error
    if request.result is UNRESOLVED:raise RuntimeError('Unverbundener Signalweg eines Hauptfensterteils')
    return request.result
