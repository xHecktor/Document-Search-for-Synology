""""Check NAS": one user-facing run over existing checks.

Nothing new is measured here. The existing read-only checks run in order:
connection (DSM, catalog, versions, session), native count (Indicate),
deep pagination to the end, then the filter combinations still open for this
NAS plus the OR group check. Budget and cancellation are those of the
DiagnosticRunner. The result is one traffic light per area and an updated
operator status for this NAS, stored locally with date, DSM and package
version. A combination counts as confirmed only with positive and negative
probe, as in the filter validation.
"""

from datetime import date

from ..search import operator_status
from .runner import DiagnosticRunner
from .values import CONFIRMED, CONTRADICTORY, UNKNOWN_VERSION

GREEN, YELLOW, RED, GREY = "green", "yellow", "red", "grey"
# Key, internal name (the window shows a translated name per key) and tests.
AREAS = (
    ("connection", "Connection", ("dns", "catalog", "versions", "session")),
    ("count", "Result count", ("indicate",)),
    ("pagination", "Pagination to the end", ("pagination_deep",)),
    ("filters", "Open filter combinations", ()),
)


def light(statuses):
    if not statuses:
        return GREY
    if "failed" in statuses:
        return RED
    if all(status == "passed" for status in statuses):
        return GREEN
    return YELLOW


def filter_light(report):
    validation = report.get("filter_validation") or {}
    rows = [r for r in validation.get("rows", []) if r.get("selected")]
    groups = report.get("or_group_validation", [])
    statuses = [r.get("status") for r in rows] + [g.get("status") for g in groups]
    if not statuses:
        return GREY
    if CONTRADICTORY in statuses:
        return RED
    if validation.get("stop_reason") or report.get("cancelled"):
        return YELLOW
    if all(status == CONFIRMED for status in statuses):
        return GREEN
    return YELLOW


def run_check(service, cancelled, *, keyword, requests=300, seconds=900, progress=None):
    """Return ``(report, lights, table)``; never logs in or changes anything."""
    runner = DiagnosticRunner(
        service,
        cancelled,
        keyword=keyword,
        request_budget=requests,
        seconds=seconds,
        progress=progress,
    )
    lights = {}
    for key, label, tests in AREAS[:3]:
        if cancelled.is_set():
            break
        before = len(runner.report.get("tests", []))
        runner.run(tests)
        statuses = [t["status"] for t in runner.report.get("tests", [])[before:]
                    if t["id"] in tests]
        lights[key] = light(statuses)
    table = dict(operator_status.active_table() or operator_status.STATUS)
    if not cancelled.is_set() and lights.get("connection") != RED:
        report = runner.validate_filters(
            combinations=operator_status.open_combinations(table), or_groups=True
        )
        lights["filters"] = filter_light(report)
        table = operator_status.from_report(
            report.get("filter_validation", {}).get("rows", []), table
        )
    for key, label, tests in AREAS:
        lights.setdefault(key, GREY)
    runner.report["nas_check"] = dict(
        lights=lights,
        open_before=len(operator_status.open_combinations()),
        open_after=len(operator_status.open_combinations(table)),
    )
    return runner.report, lights, table


def store_result(path, url, report, table):
    """Persist the status for this NAS; returns the stored entry."""
    key = operator_status.nas_key(url)
    operator_status.save_local(
        path,
        key,
        table,
        date=date.today().isoformat(),
        dsm_version=report.get("dsm_version", UNKNOWN_VERSION),
        package_version=report.get("package_version", UNKNOWN_VERSION),
    )
    return operator_status.load_local(path, key, report.get("package_version"))
