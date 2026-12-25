"""Local long-running controlled session observations; no inferred keep-alive."""

import time
from ..errors import SearchError, SessionExpired, UserCancelled
from .values import UNKNOWN_VERSION


def trial(
    service,
    cancelled,
    *,
    minutes,
    periodic,
    configured_timeout_minutes,
    dsm_version,
    progress=None,
    monotonic=time.monotonic,
    wait=None,
):
    if minutes not in (15, 30, 60) or not 1 <= configured_timeout_minutes <= 240:
        raise ValueError("Invalid session experiment duration")
    manager = service.sessions()
    session = service.vault().session()
    if session is None:
        raise SessionExpired()
    client = service.client(session)
    client.renew_session = None
    # Baseline harmless read, no login and no trusted-device registration.
    client.probe_session()
    generation = manager.auth_generation
    expected = manager.traffic_count
    begin = monotonic()
    next_probe = begin + (300 if periodic else minutes * 60)
    stop = begin + minutes * 60
    probe_count = 0
    contaminated = False
    result = {
        "mode": "periodic" if periodic else "idle",
        "duration_minutes": minutes,
        "configured_timeout_minutes": configured_timeout_minutes,
        "dsm_version": dsm_version,
        "process_id": manager.process_id,
        "auth_generation": generation,
        "timestamp": time.time(),
        "outcome": "unknown",
        "uncontaminated": False,
        "probes": 0,
    }
    wait = wait or cancelled.wait
    while True:
        if cancelled.is_set():
            raise UserCancelled()
        if manager.traffic_count != expected or manager.auth_generation != generation:
            contaminated = True
        now = monotonic()
        if progress:
            progress(min(minutes * 60, int(now - begin)), minutes * 60)
        if now >= next_probe:
            try:
                before = manager.traffic_count
                client.probe_session()
                expected = manager.traffic_count
                # locations issues API.Info and one authenticated list read.
                if expected != before + 1:
                    contaminated = True
                probe_count += 1
                result["outcome"] = "valid"
            except SessionExpired as error:
                result["dsm_code"] = error.code
                result["outcome"] = (
                    "expired" if error.code == 106 else "interrupted_or_invalid"
                )
                break
            except SearchError:
                result["outcome"] = "network_or_permission_unknown"
                break
            next_probe += 300
            if not periodic:
                break
        if monotonic() >= stop:
            break
        if wait(min(1, max(0, stop - monotonic()))):
            raise UserCancelled()
    result.update(
        uncontaminated=not contaminated,
        probes=probe_count,
        elapsed_seconds=round(monotonic() - begin),
    )
    return result


def _completed(trial, now):
    """Uncontaminated, run for its whole duration and at most 30 days old."""
    return bool(
        trial.get("uncontaminated")
        and trial.get("elapsed_seconds", 0) >= trial.get("duration_minutes", 0) * 60 - 2
        and 0 <= now - trial.get("timestamp", 0) <= 30 * 86400
    )


def _comparable(idle, active):
    """The same process, version and timeout, but another sign-in and not a longer trial."""
    return (
        idle.get("process_id") == active.get("process_id")
        and idle.get("auth_generation") != active.get("auth_generation")
        and idle.get("dsm_version") == active.get("dsm_version")
        and idle.get("dsm_version") not in (None, UNKNOWN_VERSION)
        and idle.get("configured_timeout_minutes") == active.get("configured_timeout_minutes")
        and idle.get("duration_minutes", 0) <= active.get("duration_minutes", 0)
    )


def evidence(reports, scope, *, now=None):
    """The latest periodic trial that survived while a comparable idle session expired."""
    now = time.time() if now is None else now
    trials = [
        r["session_trial"]
        for r in reports
        if r.get("scope") == scope and "session_trial" in r
    ]
    survived = [
        t for t in trials
        if t.get("mode") == "periodic" and t.get("outcome") == "valid" and t.get("probes", 0) >= 3 and _completed(t, now)
    ]
    expired = [
        t for t in trials
        if t.get("mode") == "idle" and t.get("outcome") == "expired" and t.get("dsm_code") == 106 and _completed(t, now)
    ]
    for active in reversed(survived):
        if any(_comparable(idle, active) for idle in expired):
            return {**active, "idle_expired": True, "periodic_survived": True}
    return None
