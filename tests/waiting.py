"""Completion waits for Qt and worker tests."""

from time import monotonic

from document_search.testlauf_wait import wait_ms


COMPLETION_TIMEOUT = 30


def wait_for(predicate, timeout=COMPLETION_TIMEOUT, *, state=None):
    """Keep processing events until the condition is true or the watchdog expires."""
    deadline = monotonic() + timeout
    while not predicate():
        if monotonic() >= deadline:
            details = f": {state()}" if state is not None else ""
            raise AssertionError(f"Operation did not complete within {timeout:g} s{details}")
        wait_ms(5)


def wait_for_stable(snapshot, *, ready=lambda: True):
    """Return a layout snapshot after consecutive event-loop ticks agree."""
    previous = object()

    def settled():
        nonlocal previous
        if not ready():
            previous = object()
            return False
        current = snapshot()
        same = current == previous
        previous = current
        return same

    wait_for(settled, state=lambda: f"geometry={snapshot()}" if ready() else "layout has not finished")
    return previous
