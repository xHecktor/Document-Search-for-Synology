"""Application-aware public reports. Imports are data, never executable code.

Legacy records stay intact in SQLite; their public view is projected onto this
small schema. New standalone tools use exactly the same schema.
"""

import copy
import hashlib
import json
import math
import re
import time
import uuid
from pathlib import Path

from .. import __version__
from ..errors import ConfigurationError
from .privacy import API_NAME, clean, key_name
from .values import CONFIRMED, CONTRADICTORY, UNKNOWN_VERSION, current_values

VERSION = 1
MAX_BYTES = 2 * 1024 * 1024
APPLICATIONS = {"universal_search", "synology_drive", "synology_photos", "audio_station"}
KINDS = {"filters", "reference_package", "recheck", "diagnostics", "browser_audit", "catalog_cases", "source_observation", "nas_check"}
TOOLS = {"nas-probe", "developer-tools", "native-browser-audit", "drive-observer"}
STATES = {"confirmed", "contradicted", "incomplete", "not_tested"}
REASONS = {None, "cancelled", "request_budget", "time_budget", "session_expired", "no_existing_session",
           "baseline_unavailable", "catalog_unavailable", "paused_repeated_transient_errors",
           "no_suitable_known_metadata", "api_or_protocol_error", "observation_only", "legacy_limitations",
           "baseline_timeout", "baseline_partial", "no_selected_fields", "not_executed",
           "reference_identification_error", "no_reference_files_identified"}
ROOT_KEYS = {"diagnostic_schema_version", "id", "timestamp", "application_version", "tool", "tool_version", "application",
             "check_type", "dsm_version", "package_version", "status", "request_count", "elapsed_seconds",
             "stop_reason", "error_codes", "limitations", "results", "scope"}
OPTIONAL_ROOT_KEYS = {"running", "reference_evidence", "run_evidence", "pagination", "pagination_controls"}
RESULT_KEYS = {"explanation", "selected", "attempted", "reused", "id", "status", "field", "operator", "positive", "negative", "duration_ms", "api_error",
               "native_syntax", "criteria", "identity_count", "api", "method", "parameter_schema", "response_schema", "evidence", "reason"}
from .filter_validation import REASONS as FILTER_REASONS
from ..search.criteria import FIELDS as FILTER_FIELDS, operators_for

RESULT_REASONS = set(FILTER_REASONS) | REASONS | {"paired_metadata_identity", "contradictory_metadata_identity", "incomplete_pair", "unknown_method", "observed_read",
    "see_side_evidence", "paired_metadata_identity_evidence", "not_started", "interrupted_pair",
    "not_in_open_list", "group_deselected", "no_suitable_known_metadata", "matching_anchor_returned",
    "matching_anchor_missing_complete_response", "anchor_not_in_bounded_page",
    "known_anchor_excluded_complete_page", "negative_page_not_proven_complete",
    "metadata_or_identity_counterexample", "missing_metadata_or_partial_response",
    "transient_error"}
LIMITATIONS = {"bounded_samples", "native_syntax_not_confirmed", "no_live_nas_test", "legacy_scope",
               "unknown_methods_blocked", "response_not_observed", "identity_tokens_per_run", "schema_truncated"}
IDENTIFIER = re.compile(r"[A-Za-z][A-Za-z0-9_:-]{0,119}\Z")
VERSION_TEXT = re.compile(r"(?:" + UNKNOWN_VERSION + r"|\d[\d.\-+]{0,48}(?: (?:Update|update|Beta|beta|RC|rc) ?\d{0,4})?)\Z")


def safe_version(value):
    return value if isinstance(value, str) and VERSION_TEXT.fullmatch(value) else UNKNOWN_VERSION


def application(report):
    return report.get("application", "universal_search")


def kind(report):
    if report.get("check_type"):
        return report["check_type"]
    if report.get("tool") == "native-browser-audit":
        return "browser_audit"
    if "nas_check" in report:
        return "nas_check"
    if "recheck" in report:
        return "recheck"
    if "filter_validation" in report:
        return "reference_package" if "reference_package" in report else "filters"
    return "diagnostics"


def compatible(first, second):
    context = first.get("scope")
    return (isinstance(context,str) and re.fullmatch(r"[a-f0-9]{64}",context) is not None
            and context == second.get("scope")
            and (application(first),kind(first)) == (application(second),kind(second)))


# Result state keys of the exported report.
CONFIRMED_RESULT, CONTRADICTED, INCOMPLETE, NOT_TESTED = "confirmed", "contradicted", "incomplete", "not_tested"


def state(positive, negative):
    if positive is False or negative is False:
        return "contradicted"
    return "confirmed" if positive is True and negative is True else "incomplete"


RUN_FLAGS = {"execution_complete", "evaluation_complete", "cancelled", "paused"}
RUN_COUNTERS = {"maximum_requests", "maximum_seconds", "pagination_pages", "selected_combinations", "attempted_combinations", "completed_combinations", "confirmed", "contradicted", "incomplete", "not_tested"}
EVIDENCE_SIDES = {"positive", "negative", "a_alone", "b_alone", "or", "and"}
SIDE_COUNTERS = {"anchors_returned", "native_file_count", "request_count", "hits", "total", "checked_values", "missing_values", "absent_values", "duration_ms", "unique_hits", "pages"}
SIDE_FLAGS = {"a_returned", "b_returned", "own_anchor_returned", "inside_returned", "outside_returned", "partial", "totals_changed", "identities_valid", "anchor_returned", "anchor_unchanged", "response_complete", "observed_end", "native_count_agrees", "duplicate_page"}


def _side_value_safe(key, value):
    if key in SIDE_COUNTERS:
        return _number(value, 10**15)
    if key in SIDE_FLAGS:
        return type(value) is bool or value is None
    if key == "search_totals":
        return isinstance(value, list) and len(value) <= 20 and all(_count(n, 10**15) for n in value)
    if key == "status":
        return value in {"passed", "failed", "incomplete", "not_tested"}
    if key == "api_error":
        return _count(value, 999999)
    return key == "reason" and isinstance(value, str) and value in RESULT_REASONS


def side_evidence(value):
    value = dict(value)
    counts = value.pop("count_evidence", {}) or {}
    for key in SIDE_COUNTERS | SIDE_FLAGS | {"search_totals"}:
        if key in counts:
            value[key] = counts[key]
    if type(value.get("complete")) is bool:
        value["response_complete"] = value["complete"]
    native = counts.get("indicate")
    if isinstance(native, dict):
        value["native_file_count"] = native.get("file")
    if "passed" in value:
        value["status"] = "passed" if value["passed"] is True else "failed" if value["passed"] is False else "incomplete"
    return {key: val for key, val in value.items() if _side_value_safe(key, val)}


def new_report(*, application_name="universal_search", check_type="catalog_cases", tool="nas-probe", scope=None):
    if application_name not in APPLICATIONS or check_type not in KINDS:
        raise ConfigurationError("Unknown report application or check type.")
    return dict(diagnostic_schema_version=VERSION, id=uuid.uuid4().hex, timestamp=time.time(),
                application_version=__version__, tool=tool, tool_version=__version__ if tool == "developer-tools" else "1.0.0", application=application_name, check_type=check_type,
                dsm_version=UNKNOWN_VERSION, package_version=UNKNOWN_VERSION, status=NOT_TESTED, request_count=0,
                elapsed_seconds=0, stop_reason=None, error_codes=[], limitations=["bounded_samples"], results=[], scope=scope)


def annotate(report, *, check_type=None):
    """Add common metadata without changing trusted legacy evidence or retention."""
    if check_type:
        report["check_type"] = check_type
    public = public_report(report)
    for key in ("scope", "tool", "id"):
        if key in report and report[key] != public[key]:
            report["legacy_" + key] = report[key]
    for key, val in public.items():
        if key in {"dsm_version", "package_version", "application_version"} and key in report:
            continue  # session evidence keeps its original trusted version value
        report[key] = val
    return report


def _technical_id(value):
    text = str(value)
    return text if IDENTIFIER.fullmatch(text) else "case-" + hashlib.sha256(text.encode()).hexdigest()[:16]


def _public_header(report):
    """A new public report with the origin, versions and counters of a local one."""
    scope = report.get("scope")
    browser_audit = report.get("tool") == "native-browser-audit"
    output = new_report(application_name=application(report), check_type=kind(report), scope=scope if _matches(scope, r"[a-f0-9]{64}") else None,
                        tool="native-browser-audit" if browser_audit else "developer-tools")
    for key in ("id", "timestamp", "application_version", "dsm_version", "package_version"):
        if key in report:
            output[key] = report[key]
    if browser_audit and isinstance(report.get("tool_version"), str):
        output["tool_version"] = report["tool_version"]
    for key in ("application_version", "dsm_version", "package_version", "tool_version"):
        output[key] = safe_version(output[key])
    if not _matches(output["id"], r"[a-f0-9]{32}"):
        output["id"] = hashlib.sha256(str(output["id"]).encode()).hexdigest()[:32]
    output["limitations"] = ["bounded_samples", "legacy_scope"]
    if type(report.get("running")) is bool:
        output["running"] = report["running"]
    output["request_count"] = report.get("request_count", len(report.get("requests", [])))
    validation = report.get("filter_validation", {})
    output["elapsed_seconds"] = validation.get("duration_ms", report.get("elapsed_seconds", 0)*1000) / 1000
    reason = validation.get("stop_reason") or report.get("stop_reason")
    output["stop_reason"] = reason if reason in REASONS else "legacy_limitations"
    return output


def _filter_result(row):
    """Public result of one field and operator."""
    sides = {side: row.get(side) or {} for side in ("positive", "negative")}
    positive, negative = (detail.get("passed") for detail in sides.values())
    # Only fixed diagnostic reason codes; no server text or file metadata.
    evidence = {side: summary for side, detail in sides.items() if (summary := side_evidence(detail))}
    executed = row.get("selected") and (row.get("attempted") or row.get("positive") or row.get("negative"))
    reason = row.get("reason")
    return dict(id=_technical_id(row["field"] + ":" + row["operator"]),
                field=row["field"], operator=row["operator"], positive=positive, negative=negative,
                selected=bool(row.get("selected")), attempted=bool(row.get("attempted")), reused=bool(row.get("reused_from")),
                status=state(positive, negative) if executed else NOT_TESTED, duration_ms=row.get("duration_ms", 0),
                api_error=next((d.get("api_error") for d in sides.values() if type(d.get("api_error")) is int), None),
                native_syntax=row.get("native_syntax") == CONFIRMED,
                reason=reason if reason in RESULT_REASONS else "incomplete_pair",
                evidence=evidence,
                criteria=clean(row.get("criteria", {})))


def _test_results(report, stop_reason):
    """Public results of single checks; selected ones that did not run stay visible."""
    states = {"passed": CONFIRMED_RESULT, "failed": CONTRADICTED}
    results = [dict(id=_technical_id(row["id"]), status=states.get(row.get("status"), INCOMPLETE)) for row in report.get("tests", [])]
    seen = {r["id"] for r in results}
    return results + [dict(id=_technical_id(key), status=NOT_TESTED, reason=stop_reason or "not_executed")
                      for key in report.get("selected_tests", []) if _technical_id(key) not in seen]


def _case_results(report):
    return [dict(id=_technical_id(row.get("id")), status=INCOMPLETE,
                 native_syntax=row.get("syntax_comparison") == "matches" and row.get("status") == "native_request_observed")
            for row in report.get("cases", [])]


def _auxiliary_results(report, existing):
    """Checks outside the field and operator matrix; ``existing`` holds the ids in use."""
    photos = report.get("photo_probes", {})
    rows = [*report.get("or_group_validation", []), *report.get("category_checks", []), *photos.get("order", []),
            *photos.get("exposure_contains", []), *report.get("not_variants", [])]
    states = {CONFIRMED: (CONFIRMED_RESULT, "paired_metadata_identity"), CONTRADICTORY: (CONTRADICTED, "contradictory_metadata_identity")}
    results = []
    for index, row in enumerate(rows):
        identifier = _technical_id(row.get("id", "auxiliary-" + str(index)))
        if identifier in existing:
            identifier = "auxiliary-" + str(index)
        existing.add(identifier)
        status, default_reason = states.get(row.get("status"), (INCOMPLETE, "incomplete_pair"))
        reason = row.get("reason")
        results.append(dict(id=identifier, status=status, reason=reason if reason in RESULT_REASONS else default_reason,
            evidence={side:side_evidence(row[side]) for side in EVIDENCE_SIDES if isinstance(row.get(side),dict)} or {"positive":side_evidence(row)}))
    return results


def _reference_evidence(reference):
    evidence = {k:reference[k] for k in ("matrix_files", "identified_files", "complete") if k in reference}
    evidence["metadata_availability"] = {field:n for field,n in reference.get("metadata_availability",{}).items() if field in FILTER_FIELDS and _count(n, 100)}
    return evidence


def _run_evidence(report, results, stop_reason):
    """Budgets, number of results per state and whether the run is complete."""
    validation, budgets = report.get("filter_validation", {}), report.get("budget", {})
    run = {"maximum_requests": validation.get("maximum_requests", budgets.get("requests")),
           "maximum_seconds": validation.get("maximum_seconds", budgets.get("seconds")),
           "pagination_pages": budgets.get("pagination_pages")}
    run.update({k: validation[k] for k in RUN_COUNTERS if k in validation})
    selected = [r for r in results if r.get("selected", True)]
    for status in STATES:
        run[status] = sum(r["status"] == status for r in selected)
    execution_complete = not stop_reason and not any(r["status"] == NOT_TESTED for r in selected)
    evidence = {k:v for k,v in run.items() if _number(v, 10**9)}
    evidence.update(execution_complete=execution_complete,
        evaluation_complete=bool(execution_complete and selected and all(r["status"] in {CONFIRMED_RESULT, CONTRADICTED} for r in selected)),
        cancelled=stop_reason == "cancelled", paused=stop_reason == "paused_repeated_transient_errors")
    return evidence


def public_report(report):
    if ROOT_KEYS <= set(report) and not any(k in report for k in ("filter_validation", "tests", "cases")):
        value = {key: report[key] for key in ROOT_KEYS | OPTIONAL_ROOT_KEYS if key in report}
        for key in ("application_version", "dsm_version", "package_version", "tool_version"):
            value[key] = safe_version(value[key])
        return validate_report(value)
    output = _public_header(report)
    stop_reason = output["stop_reason"]
    validation = report.get("filter_validation", {})
    results = [_filter_result(row) for row in validation.get("rows", [])] or _test_results(report, stop_reason) or _case_results(report)
    results += _auxiliary_results(report, {r["id"] for r in results})
    output["results"] = results
    for name in ("pagination", "pagination_controls"):
        if name in report:
            output[name] = [pagination_evidence(r) for r in report[name]][:200]
    if "reference_package" in report:
        output["reference_evidence"] = _reference_evidence(report["reference_package"])
    output["error_codes"] = list(dict.fromkeys(r["dsm_code"] for r in report.get("requests", validation.get("requests", []))
                                             if _count(r.get("dsm_code"), 999999)))[:1000]
    output["run_evidence"] = _run_evidence(report, results, stop_reason)
    output["status"] = overall(results, stop_reason)
    for row in results:
        row["explanation"] = explain_result(row)
    return validate_report(output)


def write_report(report, path, kind="json"):
    """Export the importable safe view; legacy evidence remains in local history."""
    import csv
    import html
    value = copy.deepcopy(public_report(report))
    for row in value["results"]:
        row["explanation"] = explain_result(row)
    value = validate_report(value)
    value["scope"] = None  # no stable hash of endpoint/account leaves local history
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if kind == "csv":
        columns = ("id", "field", "operator", "status", "positive", "negative", "duration_ms", "api_error", "native_syntax", "reason", "criteria", "evidence")
        with path.open("w", encoding="utf-8-sig", newline="") as output:
            writer = csv.DictWriter(output, fieldnames=columns)
            writer.writeheader()
            for row in value["results"]:
                writer.writerow({k: row.get(k, "") for k in columns})
    else:
        text = json.dumps(value, ensure_ascii=False, indent=2)
        if kind == "html":
            text = '<!doctype html><meta charset="utf-8"><title>Check report</title><pre>' + html.escape(text) + "</pre>"
        temporary = path.with_name(path.name + ".tmp")
        temporary.write_text(text, encoding="utf-8")
        temporary.replace(path)


def overall(results, stopped=None):
    results = [r for r in results if r.get("selected", True)]
    if any(r["status"] == "contradicted" for r in results):
        return "contradicted"
    if stopped or any(r["status"] == "incomplete" for r in results) or (any(r["status"] == "not_tested" for r in results) and any(r["status"] == "confirmed" for r in results)):
        return "incomplete"
    return "confirmed" if results and all(r["status"] == "confirmed" for r in results) else "not_tested"


def _number(value, maximum):
    return type(value) in (int, float) and math.isfinite(value) and 0 <= value <= maximum


def _schema_safe(value, depth=0):
    if depth > 12 or not isinstance(value, dict) or set(value) - {"type", "keys", "items"}:
        return False
    if value.get("type") not in {"object", "array", "string", "integer", "number", "boolean", "null", "depth-limit"}:
        return False
    keys = value.get("keys", {})
    if not isinstance(keys, dict) or len(keys) > 2000:
        return False
    if any(not isinstance(k, str) or not (key_name(k) == k or re.fullmatch(r"unknown-key:[0-9a-f]{12}", k)) or not _schema_safe(v, depth+1) for k,v in keys.items()):
        return False
    items = value.get("items", [])
    return isinstance(items, list) and len(items) <= 50 and all(_schema_safe(v, depth+1) for v in items)


def validate_report(value):
    try:
        return _validate_report(value)
    except (TypeError, KeyError, ValueError, OverflowError, RecursionError):
        raise ConfigurationError("Check report contains invalid data; no import.") from None


def _count(value, maximum):
    return type(value) is int and 0 <= value <= maximum


def _matches(value, pattern):
    return isinstance(value, str) and re.fullmatch(pattern, value) is not None


def _check_header(value):
    if (not isinstance(value, dict) or not ROOT_KEYS <= set(value) or set(value) - (ROOT_KEYS | OPTIONAL_ROOT_KEYS)
            or type(value["diagnostic_schema_version"]) is not int or value["diagnostic_schema_version"] != VERSION):
        raise ConfigurationError("Report schema unknown or fields not allowed.")
    if value["application"] not in APPLICATIONS or value["check_type"] not in KINDS or value["status"] not in STATES or value["stop_reason"] not in REASONS:
        raise ConfigurationError("Report type or check status invalid.")
    if not _matches(value["id"], r"[a-f0-9]{32}"):
        raise ConfigurationError("Report ID invalid.")
    if not all(_matches(value[name], VERSION_TEXT) for name in ("application_version", "dsm_version", "package_version", "tool_version")):
        raise ConfigurationError("Version invalid.")
    if not isinstance(value["tool"], str) or value["tool"] not in TOOLS:
        raise ConfigurationError("Tool ID invalid.")
    if value["scope"] is not None and not _matches(value["scope"], r"[a-f0-9]{64}"):
        raise ConfigurationError("Report scope invalid.")


def _check_totals(value):
    if not _number(value["timestamp"], time.time()+86400) or not _count(value["request_count"], 100000) or not _number(value["elapsed_seconds"], 86400):
        raise ConfigurationError("Report counters invalid.")
    limitations, codes = value["limitations"], value["error_codes"]
    if (not isinstance(limitations, list) or any(v not in LIMITATIONS for v in limitations)
            or not isinstance(codes, list) or len(codes) > 1000 or not all(_count(v, 999999) for v in codes)):
        raise ConfigurationError("Report evidence invalid.")
    if not isinstance(value["results"], list) or len(value["results"]) > 2000:
        raise ConfigurationError("Too many check results.")


def _reference_safe(reference):
    if not isinstance(reference, dict) or set(reference) - {"matrix_files", "identified_files", "complete", "metadata_availability"}:
        return False
    fields = reference.get("metadata_availability", {})
    return (all(_count(reference[key], 100) for key in ("matrix_files", "identified_files") if key in reference)
            and type(reference.get("complete", False)) is bool
            and isinstance(fields, dict) and all(field in FILTER_FIELDS and _count(n, 100) for field, n in fields.items()))


def _pagination_safe(rows):
    return isinstance(rows, list) and len(rows) <= 200 and all(isinstance(row, dict) and pagination_evidence(row) == row for row in rows)


def _run_figures_safe(figures):
    return (isinstance(figures, dict) and not set(figures) - (RUN_COUNTERS | RUN_FLAGS)
            and all(type(n) is bool if k in RUN_FLAGS else _number(n, 10**9) for k, n in figures.items()))


def _check_optional_parts(value):
    if "reference_evidence" in value and not _reference_safe(value["reference_evidence"]):
        raise ConfigurationError("Invalid reference package evidence.")
    if "running" in value and type(value["running"]) is not bool:
        raise ConfigurationError("Invalid run state.")
    if not all(_pagination_safe(value[name]) for name in ("pagination", "pagination_controls") if name in value):
        raise ConfigurationError("Invalid pagination evidence.")
    if "run_evidence" in value and not _run_figures_safe(value["run_evidence"]):
        raise ConfigurationError("Invalid run figures.")


def _evidence_safe(evidence):
    return (isinstance(evidence, dict) and not set(evidence) - EVIDENCE_SIDES
            and all(isinstance(side, dict) and side_evidence(side) == side for side in evidence.values()))


def _check_identity(row, seen):
    if (not isinstance(row, dict) or set(row) - RESULT_KEYS or not {"id", "status"} <= row.keys()
            or not _matches(row["id"], IDENTIFIER) or row["id"] in seen or row["status"] not in STATES):
        raise ConfigurationError("Check result invalid or duplicate.")
    if "field" in row and row["field"] not in FILTER_FIELDS or "operator" in row and row["operator"] not in operators_for(row.get("field")):
        raise ConfigurationError("Unknown check field or operator.")


def _check_measurements(row):
    for side in ("positive", "negative", "native_syntax", "selected", "attempted", "reused"):
        if row.get(side) is not None and type(row[side]) is not bool:
            raise ConfigurationError("Counter-check invalid.")
    if "duration_ms" in row and not _number(row["duration_ms"], 86400000) or "identity_count" in row and not _count(row["identity_count"], 100000):
        raise ConfigurationError("Result counter invalid.")
    if row.get("api_error") is not None and not _count(row["api_error"], 999999):
        raise ConfigurationError("API error code invalid.")


def _clean_result(row, seen):
    """Check one result and normalize its criteria in place."""
    _check_identity(row, seen)
    seen.add(row["id"])
    _check_measurements(row)
    if "api" in row and not _matches(row["api"], API_NAME) or "method" in row and not _matches(row["method"], r"[A-Za-z_]{1,40}"):
        raise ConfigurationError("API name invalid.")
    if not all(_schema_safe(row[key]) for key in ("parameter_schema", "response_schema") if key in row):
        raise ConfigurationError("Response schema invalid.")
    if "criteria" in row:
        row["criteria"] = clean(row["criteria"])
    if "reason" in row and row["reason"] not in RESULT_REASONS:
        raise ConfigurationError("Unknown result reason.")
    if "evidence" in row and not _evidence_safe(row["evidence"]):
        raise ConfigurationError("Evidence fields not allowed.")
    if "explanation" in row and (not isinstance(row["explanation"], str) or row["explanation"] != explain_result(row)):
        raise ConfigurationError("Explanation text not allowed.")


def _validate_report(value):
    """Reject unsupported fields; normalize all evidence with default-deny privacy."""
    _check_header(value)
    _check_totals(value)
    _check_optional_parts(value)
    result = copy.deepcopy(value)
    seen = set()
    for row in result["results"]:
        _clean_result(row, seen)
    if len(json.dumps(result, ensure_ascii=False).encode()) > MAX_BYTES:
        raise ConfigurationError("Report larger than 2 MiB.")
    return result


def load_report(path):
    try:
        with Path(path).open("rb") as stream:
            raw = stream.read(MAX_BYTES+1)
        if len(raw) > MAX_BYTES:
            raise ConfigurationError("Report larger than 2 MiB.")
        return validate_report(current_values(json.loads(raw.decode("utf-8-sig"))))
    except (ValueError, UnicodeError, TypeError, KeyError, RecursionError):
        raise ConfigurationError("Report damaged or invalid; no data imported.") from None



def explain_result(row):
    """Human explanation from the same closed, value-free export evidence."""
    states = {"confirmed":"Confirmed", "contradicted":"Contradictory", "incomplete":"Not verifiable", "not_tested":"Not tested"}
    parts = [FILTER_REASONS.get(row.get("reason"), states.get(row.get("status"), "Not verifiable"))]
    for side, label in (("positive", "Positive check"), ("negative", "Counter-check")):
        evidence = row.get("evidence", {}).get(side, {})
        if not evidence:
            continue
        text = label + (" not complete" if evidence.get("response_complete") is False else "")
        values = []
        for key, title in (("hits", "hits returned"), ("total", "technical total"), ("native_file_count", "native count result"), ("pages", "pages")):
            if key in evidence:
                values.append(f"{title}: {evidence[key]}")
        if values:
            text += ": " + ", ".join(values) + "."
        if evidence.get("observed_end") is False:
            text += " The end of the hit list was not proven."
        if evidence.get("totals_changed"):
            text += " The technical total changed between pages."
        if evidence.get("reason"):
            text += " Reason: " + FILTER_REASONS.get(evidence["reason"], evidence["reason"]) + "."
        parts.append(text)
    return "\n".join(parts)


def pagination_evidence(row):
    numbers = {"size", "offset", "serial", "hits", "distinct_seen", "duplicates", "dsm_total", "unavailable", "overlap_first_page"}
    flags = {"has_error", "empty_before_reported_end", "total_changed", "same_first_page_set"}
    contexts = {"query_context": {"stable_per_size"}, "context": {"same_id_serial_reset", "new_query_id"}}
    return {k:v for k,v in row.items() if (k in numbers and type(v) is int and 0 <= v <= 10**15)
            or (k in flags and type(v) is bool)
            or (k in contexts and isinstance(v, str) and v in contexts[k])}
