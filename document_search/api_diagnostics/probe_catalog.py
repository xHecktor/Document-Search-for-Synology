"""Small data-only extension surface over the existing paired filter validator."""

import copy
import json
import time
from pathlib import Path

from ..errors import ConfigurationError, SearchError, SessionExpired, UserCancelled
from ..search.criteria import FIELDS, encode
from .filter_validation import FilterValidator, StopValidation, metadata, matches, TEST_MATRIX
from .privacy import clean
from .reports import INCOMPLETE, NOT_TESTED, new_report, validate_report, overall, state, IDENTIFIER, REASONS, side_evidence, safe_version

MAX_BYTES = 256 * 1024
MAX_CASES = 100
CAPABILITY = "finder_metadata_search"
SIDES = ("positive", "negative")


def json_schema():
    """Editor contract; the runtime additionally validates values with encode()."""
    def closed(properties):
        return {"type": "object", "additionalProperties": False, "required": list(properties), "properties": properties}
    condition = closed({"operator": {"type": "string"}, "value": {"type": "string", "maxLength": 512}, "end": {"type": "string", "maxLength": 512}})
    case = closed({
        "id": {"type": "string", "pattern": "^[A-Za-z][A-Za-z0-9_:-]{0,119}$"},
        "description": {"type": "string", "minLength": 1, "maxLength": 240},
        "test_type": {"const": "metadata_pair"}, "field": {"enum": list(FIELDS)},
        "positive": condition, "negative": condition,
        "expected": {"const": {"positive": "includes_known_witness", "negative": "excludes_known_witness"}},
        "reference": {"const": "known_returned_metadata"}, "estimated_requests": {"const": 4},
        "experimental": {"type": "boolean"},
    })
    case["allOf"] = [{"if": {"properties": {"field": {"const": field}}}, "then": {"properties": {side: {"properties": {"operator": {"enum": list(TEST_MATRIX[field])}}} for side in SIDES}}} for field in FIELDS]
    result = closed({"schema_version": {"const": 1}, "application": {"const": "universal_search"},
                     "capability": {"const": CAPABILITY}, "budget": closed({"requests": {"type": "integer", "minimum": 1, "maximum": 1000}, "seconds": {"type": "integer", "minimum": 1, "maximum": 1800}}),
                     "cases": {"type": "array", "minItems": 1, "maxItems": MAX_CASES, "items": case}})
    result["$schema"] = "https://json-schema.org/draft/2020-12/schema"
    result["$comment"] = "The Python validator also checks file size, duplicate keys/IDs and field-dependent values."
    return result


def _keys(value, required):
    if not isinstance(value, dict) or set(value) != set(required):
        raise ConfigurationError("Probe catalog contains missing or unknown fields.")


def _check_case(case, ids):
    """Refuse a probe case outside the schema; ``ids`` collects the ids in use."""
    _keys(case, {"id", "description", "test_type", "field", "positive", "negative", "expected", "reference", "estimated_requests", "experimental"})
    if not isinstance(case["id"], str) or not IDENTIFIER.fullmatch(case["id"]) or case["id"] in ids:
        raise ConfigurationError("Probe ID invalid or duplicate.")
    ids.add(case["id"])
    if not isinstance(case["description"], str) or not 1 <= len(case["description"]) <= 240 or any(ord(c) < 32 for c in case["description"]):
        raise ConfigurationError("Probe description invalid.")
    if case["test_type"] != "metadata_pair" or case["reference"] != "known_returned_metadata":
        raise ConfigurationError("Probe type or reference type not supported.")
    if not isinstance(case["field"], str) or case["field"] not in FIELDS:
        raise ConfigurationError("NAS field not allowed.")
    if type(case["experimental"]) is not bool or type(case["estimated_requests"]) is not int or case["estimated_requests"] != 4:
        raise ConfigurationError("Experiment marker or request estimate invalid.")
    if case["expected"] != {"positive": "includes_known_witness", "negative": "excludes_known_witness"}:
        raise ConfigurationError("Expected effect not supported.")
    for side in SIDES:
        condition = case[side]
        _keys(condition, {"operator", "value", "end"})
        if not isinstance(condition["operator"], str) or condition["operator"] not in TEST_MATRIX[case["field"]]:
            raise ConfigurationError("Operator not supported for this field.")
        encode(dict(condition, field=case["field"]))


def validate_catalog(value):
    _keys(value, {"schema_version", "application", "capability", "budget", "cases"})
    if type(value["schema_version"]) is not int or value["schema_version"] != 1:
        raise ConfigurationError("Probe catalog version not supported.")
    if value["application"] != "universal_search" or value["capability"] != CAPABILITY:
        raise ConfigurationError("This application or API capability is not allowed.")
    _keys(value["budget"], {"requests", "seconds"})
    for key, maximum in (("requests", 1000), ("seconds", 1800)):
        if type(value["budget"][key]) is not int or not 1 <= value["budget"][key] <= maximum:
            raise ConfigurationError("Probe catalog budget outside the allowed limits.")
    cases = value["cases"]
    if not isinstance(cases, list) or not 1 <= len(cases) <= MAX_CASES:
        raise ConfigurationError("A probe catalog needs 1 to 100 probe cases.")
    ids = set()
    for case in cases:
        _check_case(case, ids)
    return copy.deepcopy(value)


def load_catalog(path):
    try:
        with Path(path).open("rb") as stream:
            raw = stream.read(MAX_BYTES+1)
        if len(raw) > MAX_BYTES:
            raise ConfigurationError("Probe catalog larger than 256 KiB.")
        # Duplicate object keys must not shadow an earlier security declaration.
        def unique(pairs):
            result = {}
            for key, val in pairs:
                if key in result:
                    raise ConfigurationError("Duplicate JSON field in the probe catalog.")
                result[key] = val
            return result
        return validate_catalog(json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique))
    except (ValueError, UnicodeError, TypeError, RecursionError):
        raise ConfigurationError("Probe catalog invalid; nothing run.") from None


def summary(catalog):
    catalog = validate_catalog(catalog)
    fields = len({case["field"] for case in catalog["cases"]})
    experimental = sum(case["experimental"] for case in catalog["cases"])
    text = f"Universal Search · {fields} fields · {len(catalog['cases'])} positive and negative metadata probes ({experimental} experimental) · estimated at most {min(catalog['budget']['requests'], 5 + 6*len(catalog['cases']))} requests including limited checks of the end · at most {catalog['budget']['seconds']} seconds · only the existing session and the approved search API."
    details = [f"{case['id']}: {case['field']} / {case['positive']['operator']} against {case['negative']['operator']}" for case in catalog["cases"][:5]]
    return text + "\n" + "\n".join(details) + (f"\n… and {len(catalog['cases'])-5} more cases." if len(catalog['cases']) > 5 else "")


def _witness(anchors, field, clauses):
    """The first known file that only the positive condition matches."""
    kind = FIELDS[field][1]
    for hit in anchors:
        try:
            actual = metadata(hit, field)
            if matches(clauses[0], actual, kind) and not matches(clauses[1], actual, kind):
                return hit
        except (ValueError, ArithmeticError, OSError, TypeError):
            continue
    return None


def _run_case(validator, case, anchors, results):
    """Run both sides of a case; its row is in ``results`` before the first request."""
    field = case["field"]
    clauses = [encode(dict(case[side], field=field)) for side in SIDES]
    witness = _witness(anchors, field, clauses)
    row = dict(id=case["id"], field=field, operator=case["positive"]["operator"],
               positive=None, negative=None, status=INCOMPLETE, duration_ms=0,
               api_error=None, native_syntax=False, reason="no_suitable_known_metadata", criteria=clean(dict(zip(SIDES, clauses))))
    results.append(row)
    if witness is None:
        return row
    row["reason"] = "incomplete_pair"
    started = time.monotonic()
    for side, clause in zip(SIDES, clauses):
        evidence = validator.side(field, clause, witness, positive=side == "positive")
        row[side] = evidence["passed"]
        row.setdefault("evidence", {})[side] = side_evidence(evidence)
        if evidence.get("api_error") is not None:
            row["api_error"] = evidence["api_error"]
        row["status"] = state(row["positive"], row["negative"])
        if validator.stop_reason:
            raise StopValidation(validator.stop_reason)
    row["duration_ms"] = round((time.monotonic()-started)*1000)
    row["reason"] = {"confirmed": "paired_metadata_identity", "contradicted": "contradictory_metadata_identity"}.get(row["status"], "incomplete_pair")
    return row


def _complete_report(result, runner, catalog, began):
    """Add versions, counters and the cases that were not reached."""
    seen = {row["id"] for row in result["results"]}
    result["results"].extend(dict(id=c["id"], field=c["field"], operator=c["positive"]["operator"], status=NOT_TESTED) for c in catalog["cases"] if c["id"] not in seen)
    for key in ("dsm_version", "package_version"):
        result[key] = safe_version(runner.report[key])
    result["request_count"] = len(runner.wire.records)
    result["elapsed_seconds"] = round(time.monotonic()-began, 3)
    result["error_codes"] = list(dict.fromkeys(r["dsm_code"] for r in runner.wire.records if r.get("dsm_code") is not None))
    if result["stop_reason"] not in REASONS:
        result["stop_reason"] = "api_or_protocol_error"
    result["run_evidence"] = dict(maximum_requests=runner.wire.maximum,
        maximum_seconds=min(runner.report["budget"]["seconds"], catalog["budget"]["seconds"]),
        selected_combinations=len(catalog["cases"]),
        attempted_combinations=sum(r["status"] != "not_tested" for r in result["results"]),
        completed_combinations=sum(r.get("reason") != "incomplete_pair" and r["status"] != "not_tested" for r in result["results"]),
        execution_complete=not bool(result["stop_reason"]),
        evaluation_complete=bool(not result["stop_reason"] and all(r["status"] in {"confirmed", "contradicted"} for r in result["results"])),
        cancelled=result["stop_reason"] == "cancelled", paused=result["stop_reason"] == "paused_repeated_transient_errors")
    result["status"] = overall(result["results"], result["stop_reason"])


def run_catalog(runner, catalog):
    """No Qt, new authentication, request injection or arbitrary module loading."""
    catalog = validate_catalog(catalog)
    began = time.monotonic()
    # Respect both the caller's and the catalog's limits, including discovery.
    runner.wire.maximum = min(runner.wire.maximum, catalog["budget"]["requests"])
    runner.wire.deadline = min(runner.wire.deadline, began + catalog["budget"]["seconds"])
    result = new_report(scope=runner.report["scope"])
    result["limitations"].append("native_syntax_not_confirmed")
    validator = FilterValidator(runner, fields=tuple(dict.fromkeys(c["field"] for c in catalog["cases"])), combinations=())
    try:
        validator.gate()
        if not runner.client.session:
            raise StopValidation("no_existing_session")
        runner.run(("catalog", "versions"))
        validator.gate()
        if not runner.catalog:
            raise StopValidation("catalog_unavailable")
        anchors = validator.baseline_witnesses()
        for index, case in enumerate(catalog["cases"]):
            validator.gate()
            row = _run_case(validator, case, anchors, result["results"])
            runner.progress(index+1, len(catalog["cases"]), case["id"], row["status"])
    except StopValidation as error:
        result["stop_reason"] = error.reason
    except (UserCancelled, KeyboardInterrupt):
        runner.cancelled.set()
        result["stop_reason"] = "cancelled"
    except SessionExpired:
        result["stop_reason"] = "session_expired"
    except SearchError:
        result["stop_reason"] = "api_or_protocol_error"
    finally:
        _complete_report(result, runner, catalog, began)
    return validate_report(result)
