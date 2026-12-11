"""Optional in-process scenario instrumentation. No persistent log or file names."""
import threading

_lock = threading.RLock()
_sink = None


def set_sink(sink):
    global _sink
    with _lock:
        _sink = sink


def active():
    return _sink is not None


def count(kind, identity=''):
    with _lock:
        if _sink is not None:
            _sink(kind, identity)
