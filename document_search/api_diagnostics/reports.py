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
from .privacy import clean, schema

VERSION = 1
MAX_BYTES = 2 * 1024 * 1024
APPLICATIONS = {"universal_search", "synology_drive", "synology_photos", "audio_station"}
KINDS = {"filters", "reference_package", "recheck", "diagnostics", "browser_audit", "catalog_cases", "source_observation", "nas_check"}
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
from ..search.criteria import FIELDS as FILTER_FIELDS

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
VERSION_TEXT = re.compile(r"(?:unbekannt|\d[\d.\-+]{0,48}(?: (?:Update|update|Beta|beta|RC|rc) ?\d{0,4})?)\Z")


def safe_version(value):
    return value if isinstance(value, str) and VERSION_TEXT.fullmatch(value) else "unbekannt"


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
    return {key: val for key, val in value.items()
            if (key in SIDE_COUNTERS and type(val) in (int, float) and math.isfinite(val) and 0 <= val <= 10**15)
            or (key in SIDE_FLAGS and (type(val) is bool or val is None))
            or (key == "search_totals" and isinstance(val, list) and len(val) <= 20 and all(type(n) is int and 0 <= n <= 10**15 for n in val))
            or (key == "status" and val in {"passed", "failed", "incomplete", "not_tested"})
            or (key == "api_error" and type(val) is int and 0 <= val <= 999999)
            or (key == "reason" and isinstance(val, str) and val in RESULT_REASONS)}


def new_report(*, application_name="universal_search", check_type="catalog_cases", tool="nas-probe", scope=None):
    if application_name not in APPLICATIONS or check_type not in KINDS:
        raise ConfigurationError("Unbekannte Berichtsanwendung oder Prüfart.")
    return dict(diagnostic_schema_version=VERSION, id=uuid.uuid4().hex, timestamp=time.time(),
                application_version=__version__, tool=tool, tool_version=__version__ if tool == "developer-tools" else "1.0.0", application=application_name, check_type=check_type,
                dsm_version="unbekannt", package_version="unbekannt", status=NOT_TESTED, request_count=0,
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


def public_report(report):
    if ROOT_KEYS <= set(report) and not any(k in report for k in ("filter_validation", "tests", "cases")):
        value = {key: report[key] for key in ROOT_KEYS | OPTIONAL_ROOT_KEYS if key in report}
        for key in ("application_version", "dsm_version", "package_version", "tool_version"):
            value[key] = safe_version(value[key])
        return validate_report(value)
    scope = report.get("scope")
    scope = scope if isinstance(scope, str) and re.fullmatch(r"[a-f0-9]{64}", scope) else None
    tool = "native-browser-audit" if report.get("tool") == "native-browser-audit" else "developer-tools"
    output = new_report(application_name=application(report), check_type=kind(report), scope=scope, tool=tool)
    for key in ("id", "timestamp", "application_version", "dsm_version", "package_version"):
        if key in report:
            output[key] = report[key]
    if report.get("tool") == "native-browser-audit" and isinstance(report.get("tool_version"), str):
        output["tool_version"] = report["tool_version"]
    for key in ("application_version", "dsm_version", "package_version", "tool_version"):
        output[key] = safe_version(output[key])
    if not isinstance(output["id"], str) or not re.fullmatch(r"[a-f0-9]{32}", output["id"]):
        output["id"] = hashlib.sha256(str(output["id"]).encode()).hexdigest()[:32]
    output["limitations"] = ["bounded_samples", "legacy_scope"]
    if type(report.get("running")) is bool:
        output["running"] = report["running"]
    output["request_count"] = report.get("request_count", len(report.get("requests", [])))
    validation = report.get("filter_validation", {})
    output["elapsed_seconds"] = validation.get("duration_ms", report.get("elapsed_seconds", 0)*1000) / 1000
    reason = validation.get("stop_reason") or report.get("stop_reason")
    output["stop_reason"] = reason if reason in REASONS else "legacy_limitations"
    for row in validation.get("rows", []):
        positive, negative = ((row.get(side) or {}).get("passed") for side in ("positive", "negative"))
        evidence = {}
        for side in ("positive", "negative"):
            detail = row.get(side) or {}
            summary = side_evidence(detail)
            # Only fixed diagnostic reason codes; no server text or file metadata.
            reason = detail.get("reason")
            if isinstance(reason, str) and reason in RESULT_REASONS:
                summary["reason"] = reason
            if summary:
                evidence[side] = summary
        reason = row.get("reason")
        output["results"].append(dict(id=_technical_id(row["field"] + ":" + row["operator"]),
            field=row["field"], operator=row["operator"], positive=positive, negative=negative,
            selected=bool(row.get("selected")), attempted=bool(row.get("attempted")), reused=bool(row.get("reused_from")),
            status=(state(positive, negative) if row.get("selected") and (row.get("attempted") or row.get("positive") or row.get("negative")) else NOT_TESTED), duration_ms=row.get("duration_ms", 0),
            api_error=next((d.get("api_error") for d in (row.get("positive") or {}, row.get("negative") or {})
                            if type(d.get("api_error")) is int), None),
            native_syntax=row.get("native_syntax") == "Bestätigt",
            reason=reason if reason in RESULT_REASONS else "incomplete_pair",
            evidence=evidence,
            criteria=clean(row.get("criteria", {}))))
    if not output["results"]:
        for row in report.get("tests", []):
            output["results"].append(dict(id=_technical_id(row["id"]), status={"passed":"confirmed", "failed":"contradicted"}.get(row.get("status"), "incomplete")))
        seen = {r["id"] for r in output["results"]}
        output["results"].extend(dict(id=_technical_id(key), status=NOT_TESTED, reason=output["stop_reason"] or "not_executed") for key in report.get("selected_tests", []) if _technical_id(key) not in seen)
    if not output["results"]:
        for row in report.get("cases", []):
            output["results"].append(dict(id=_technical_id(row.get("id")), status=INCOMPLETE, native_syntax=row.get("syntax_comparison") == "matches" and row.get("status") == "native_request_observed"))
    auxiliary = list(report.get("or_group_validation", [])) + list(report.get("category_checks", []))
    photos = report.get("photo_probes", {})
    auxiliary += list(photos.get("order", [])) + list(photos.get("exposure_contains", [])) + list(report.get("not_variants", []))
    existing = {r["id"] for r in output["results"]}
    for index, row in enumerate(auxiliary):
        identifier = _technical_id(row.get("id", "auxiliary-" + str(index)))
        if identifier in existing:
            identifier = "auxiliary-" + str(index)
        existing.add(identifier)
        reason = row.get("reason")
        output["results"].append(dict(id=identifier, status={"Bestätigt":"confirmed", "Widersprüchlich":"contradicted"}.get(row.get("status"), "incomplete"),
            reason=reason if reason in RESULT_REASONS else "paired_metadata_identity" if row.get("status") == "Bestätigt" else "contradictory_metadata_identity" if row.get("status") == "Widersprüchlich" else "incomplete_pair",
            evidence={side:side_evidence(row[side]) for side in EVIDENCE_SIDES if isinstance(row.get(side),dict)} or {"positive":side_evidence(row)}))
    for name in ("pagination", "pagination_controls"):
        if name in report:
            output[name] = [pagination_evidence(r) for r in report[name]][:200]
    if "reference_package" in report:
        reference = report["reference_package"]
        output["reference_evidence"] = {k:reference[k] for k in ("matrix_files", "identified_files", "complete") if k in reference}
        output["reference_evidence"]["metadata_availability"] = {field:n for field,n in reference.get("metadata_availability",{}).items() if field in FILTER_FIELDS and type(n) is int and 0 <= n <= 100}
    output["error_codes"] = list(dict.fromkeys(r["dsm_code"] for r in report.get("requests", validation.get("requests", []))
                                             if type(r.get("dsm_code")) is int and 0 <= r["dsm_code"] <= 999999))[:1000]
    budgets = report.get("budget", {})
    run = {"maximum_requests": validation.get("maximum_requests", budgets.get("requests")),
           "maximum_seconds": validation.get("maximum_seconds", budgets.get("seconds")),
           "pagination_pages": budgets.get("pagination_pages")}
    run.update({k: validation[k] for k in RUN_COUNTERS if k in validation})
    for status in STATES:
        run[status] = sum(r["status"] == status and r.get("selected", True) for r in output["results"])
    output["run_evidence"] = {k:v for k,v in run.items() if _number(v, 10**9)}
    selected = [r for r in output["results"] if r.get("selected", True)]
    execution_complete = not output["stop_reason"] and not any(r["status"] == "not_tested" for r in selected)
    output["run_evidence"].update(execution_complete=execution_complete,
        evaluation_complete=bool(execution_complete and selected and all(r["status"] in {"confirmed", "contradicted"} for r in selected)),
        cancelled=output["stop_reason"] == "cancelled", paused=output["stop_reason"] == "paused_repeated_transient_errors")
    output["status"] = overall(output["results"], output["stop_reason"])
    for row in output["results"]:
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
            text = '<!doctype html><meta charset="utf-8"><title>Prüfbericht</title><pre>' + html.escape(text) + "</pre>"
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
    from .privacy import key_name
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
        raise ConfigurationError("Prüfbericht enthält ungültige Daten; kein Import.") from None


def _validate_report(value):
    """Reject unsupported fields; normalize all evidence with default-deny privacy."""
    from ..search.criteria import FIELDS, operators_for
    from .privacy import API_NAME
    if not isinstance(value, dict) or not ROOT_KEYS <= set(value) or set(value) - (ROOT_KEYS | OPTIONAL_ROOT_KEYS) or type(value["diagnostic_schema_version"]) is not int or value["diagnostic_schema_version"] != VERSION:
        raise ConfigurationError("Berichtsschema unbekannt oder Felder nicht zugelassen.")
    if value["application"] not in APPLICATIONS or value["check_type"] not in KINDS or value["status"] not in STATES or value["stop_reason"] not in REASONS:
        raise ConfigurationError("Berichtstyp oder Prüfstatus ungültig.")
    if not isinstance(value["id"], str) or not re.fullmatch(r"[a-f0-9]{32}", value["id"]):
        raise ConfigurationError("Berichtskennung ungültig.")
    for name in ("application_version", "dsm_version", "package_version", "tool_version"):
        if not isinstance(value[name], str) or not VERSION_TEXT.fullmatch(value[name]):
            raise ConfigurationError("Versionsangabe ungültig.")
    if not isinstance(value["tool"], str) or value["tool"] not in {"nas-probe", "developer-tools", "native-browser-audit", "drive-observer"}:
        raise ConfigurationError("Werkzeugkennung ungültig.")
    if value["scope"] is not None and (not isinstance(value["scope"], str) or not re.fullmatch(r"[a-f0-9]{64}", value["scope"])):
        raise ConfigurationError("Berichtsumfang ungültig.")
    if not _number(value["timestamp"], time.time()+86400) or type(value["request_count"]) is not int or not 0 <= value["request_count"] <= 100000 or not _number(value["elapsed_seconds"], 86400):
        raise ConfigurationError("Berichtszähler ungültig.")
    if not isinstance(value["limitations"], list) or any(v not in LIMITATIONS for v in value["limitations"]) or not isinstance(value["error_codes"], list) or len(value["error_codes"]) > 1000 or any(type(v) is not int or not 0 <= v <= 999999 for v in value["error_codes"]):
        raise ConfigurationError("Berichtsnachweise ungültig.")
    if not isinstance(value["results"], list) or len(value["results"]) > 2000:
        raise ConfigurationError("Zu viele Prüfergebnisse.")
    if "reference_evidence" in value:
        reference = value["reference_evidence"]
        if (not isinstance(reference,dict) or set(reference) - {"matrix_files", "identified_files", "complete", "metadata_availability"}
            or any(type(n) is not int or not 0 <= n <= 100 for k,n in reference.items() if k in {"matrix_files", "identified_files"})
            or ("complete" in reference and type(reference["complete"]) is not bool)
            or not isinstance(reference.get("metadata_availability",{}),dict)
            or any(field not in FIELDS or type(n) is not int or not 0 <= n <= 100 for field,n in reference.get("metadata_availability",{}).items())):
            raise ConfigurationError("Ungültige Referenzpaketnachweise.")
    if "running" in value and type(value["running"]) is not bool:
        raise ConfigurationError("Ungültiger Laufzustand.")
    for name in ("pagination", "pagination_controls"):
        if name in value and (not isinstance(value[name], list) or len(value[name]) > 200 or any(not isinstance(row, dict) or pagination_evidence(row) != row for row in value[name])):
            raise ConfigurationError("Ungültige Paginierungsnachweise.")
    if "run_evidence" in value and (not isinstance(value["run_evidence"], dict) or set(value["run_evidence"]) - (RUN_COUNTERS | RUN_FLAGS) or any(not (type(n) is bool if k in RUN_FLAGS else _number(n, 10**9)) for k,n in value["run_evidence"].items())):
        raise ConfigurationError("Ungültige Laufkennzahlen.")
    result = copy.deepcopy(value)
    seen = set()
    for row in result["results"]:
        if not isinstance(row, dict) or set(row) - RESULT_KEYS or not {"id", "status"} <= row.keys() or not isinstance(row["id"], str) or not IDENTIFIER.fullmatch(row["id"]) or row["id"] in seen or row["status"] not in STATES:
            raise ConfigurationError("Prüfergebnis ungültig oder doppelt.")
        seen.add(row["id"])
        if "field" in row and row["field"] not in FIELDS or "operator" in row and row["operator"] not in operators_for(row.get("field")):
            raise ConfigurationError("Unbekanntes Prüffeld oder Operator.")
        for side in ("positive", "negative", "native_syntax", "selected", "attempted", "reused"):
            if side in row and row[side] is not None and type(row[side]) is not bool:
                raise ConfigurationError("Gegenprobe ungültig.")
        if "duration_ms" in row and not _number(row["duration_ms"], 86400000) or "identity_count" in row and (type(row["identity_count"]) is not int or not 0 <= row["identity_count"] <= 100000):
            raise ConfigurationError("Ergebniszähler ungültig.")
        if row.get("api_error") is not None and (type(row["api_error"]) is not int or not 0 <= row["api_error"] <= 999999):
            raise ConfigurationError("API-Fehlercode ungültig.")
        if "api" in row and (not isinstance(row["api"], str) or not API_NAME.fullmatch(row["api"])) or "method" in row and (not isinstance(row["method"], str) or not re.fullmatch(r"[A-Za-z_]{1,40}", row["method"])):
            raise ConfigurationError("API-Bezeichnung ungültig.")
        for key in ("parameter_schema", "response_schema"):
            if key in row and not _schema_safe(row[key]):
                raise ConfigurationError("Antwortschema ungültig.")
        if "criteria" in row:
            row["criteria"] = clean(row["criteria"])
        if "reason" in row and row["reason"] not in RESULT_REASONS:
            raise ConfigurationError("Unbekannter Ergebnisgrund.")
        if "evidence" in row:
            if not isinstance(row["evidence"], dict) or set(row["evidence"]) - EVIDENCE_SIDES or any(not isinstance(val, dict) or side_evidence(val) != val for val in row["evidence"].values()):
                raise ConfigurationError("Nicht freigegebene Nachweisfelder.")
        if "explanation" in row and (not isinstance(row["explanation"], str) or row["explanation"] != explain_result(row)):
            raise ConfigurationError("Nicht freigegebener Erklärungstext.")
    if len(json.dumps(result, ensure_ascii=False).encode()) > MAX_BYTES:
        raise ConfigurationError("Bericht größer als 2 MiB.")
    return result


def load_report(path):
    try:
        with Path(path).open("rb") as stream:
            raw = stream.read(MAX_BYTES+1)
        if len(raw) > MAX_BYTES:
            raise ConfigurationError("Bericht größer als 2 MiB.")
        return validate_report(json.loads(raw.decode("utf-8-sig")))
    except (ValueError, UnicodeError, TypeError, KeyError, RecursionError):
        raise ConfigurationError("Bericht beschädigt oder ungültig; keine Daten importiert.") from None



def explain_result(row):
    """Human explanation from the same closed, value-free export evidence."""
    states = {"confirmed":"Bestätigt", "contradicted":"Widersprüchlich", "incomplete":"Nicht überprüfbar", "not_tested":"Nicht geprüft"}
    parts = [FILTER_REASONS.get(row.get("reason"), states.get(row.get("status"), "Nicht überprüfbar"))]
    for side, label in (("positive", "Positivprobe"), ("negative", "Gegenprobe")):
        evidence = row.get("evidence", {}).get(side, {})
        if not evidence:
            continue
        text = label + (" nicht vollständig" if evidence.get("response_complete") is False else "")
        values = []
        for key, title in (("hits", "Treffer geliefert"), ("total", "technische Gesamtzahl"), ("native_file_count", "natives Zählergebnis"), ("pages", "Seiten")):
            if key in evidence:
                values.append(f"{title}: {evidence[key]}")
        if values:
            text += ": " + ", ".join(values) + "."
        if evidence.get("observed_end") is False:
            text += " Das Ende der Trefferliste wurde nicht nachgewiesen."
        if evidence.get("totals_changed"):
            text += " Die technische Gesamtzahl hat sich zwischen den Seiten geändert."
        if evidence.get("reason"):
            text += " Grund: " + FILTER_REASONS.get(evidence["reason"], evidence["reason"]) + "."
        parts.append(text)
    return "\n".join(parts)


def pagination_evidence(row):
    numbers = {"size", "offset", "serial", "hits", "distinct_seen", "duplicates", "dsm_total", "unavailable", "overlap_first_page"}
    flags = {"has_error", "empty_before_reported_end", "total_changed", "same_first_page_set"}
    contexts = {"query_context": {"stable_per_size"}, "context": {"same_id_serial_reset", "new_query_id"}}
    return {k:v for k,v in row.items() if (k in numbers and type(v) is int and 0 <= v <= 10**15)
            or (k in flags and type(v) is bool)
            or (k in contexts and isinstance(v, str) and v in contexts[k])}
