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
    case["allOf"] = [{"if": {"properties": {"field": {"const": field}}}, "then": {"properties": {side: {"properties": {"operator": {"enum": list(TEST_MATRIX[field])}}} for side in ("positive", "negative")}}} for field in FIELDS]
    result = closed({"schema_version": {"const": 1}, "application": {"const": "universal_search"},
                     "capability": {"const": CAPABILITY}, "budget": closed({"requests": {"type": "integer", "minimum": 1, "maximum": 1000}, "seconds": {"type": "integer", "minimum": 1, "maximum": 1800}}),
                     "cases": {"type": "array", "minItems": 1, "maxItems": MAX_CASES, "items": case}})
    result["$schema"] = "https://json-schema.org/draft/2020-12/schema"
    result["$comment"] = "Dateigröße, doppelte Schlüssel/IDs und feldabhängige Werte werden zusätzlich vom Python-Validator geprüft."
    return result


def _keys(value, required):
    if not isinstance(value, dict) or set(value) != set(required):
        raise ConfigurationError("Prüfkatalog enthält fehlende oder unbekannte Felder.")


def validate_catalog(value):
    _keys(value, {"schema_version", "application", "capability", "budget", "cases"})
    if type(value["schema_version"]) is not int or value["schema_version"] != 1:
        raise ConfigurationError("Prüfkatalog-Version nicht unterstützt.")
    if value["application"] != "universal_search" or value["capability"] != CAPABILITY:
        raise ConfigurationError("Diese Anwendung oder API-Fähigkeit ist nicht freigegeben.")
    _keys(value["budget"], {"requests", "seconds"})
    for key, maximum in (("requests", 1000), ("seconds", 1800)):
        if type(value["budget"][key]) is not int or not 1 <= value["budget"][key] <= maximum:
            raise ConfigurationError("Prüfkatalog-Budget außerhalb der zulässigen Grenzen.")
    cases = value["cases"]
    if not isinstance(cases, list) or not 1 <= len(cases) <= MAX_CASES:
        raise ConfigurationError("Ein Prüfkatalog benötigt 1 bis 100 Prüffälle.")
    ids = set()
    for case in cases:
        _keys(case, {"id", "description", "test_type", "field", "positive", "negative", "expected", "reference", "estimated_requests", "experimental"})
        if not isinstance(case["id"], str) or not IDENTIFIER.fullmatch(case["id"]) or case["id"] in ids:
            raise ConfigurationError("Prüf-ID ungültig oder doppelt.")
        ids.add(case["id"])
        if not isinstance(case["description"], str) or not 1 <= len(case["description"]) <= 240 or any(ord(c) < 32 for c in case["description"]):
            raise ConfigurationError("Prüfbeschreibung ungültig.")
        if case["test_type"] != "metadata_pair" or case["reference"] != "known_returned_metadata":
            raise ConfigurationError("Prüftyp oder Referenztyp nicht unterstützt.")
        if not isinstance(case["field"], str) or case["field"] not in FIELDS:
            raise ConfigurationError("NAS-Feld nicht freigegeben.")
        if type(case["experimental"]) is not bool or type(case["estimated_requests"]) is not int or case["estimated_requests"] != 4:
            raise ConfigurationError("Experimentkennzeichnung oder Anfrageabschätzung ungültig.")
        if case["expected"] != {"positive": "includes_known_witness", "negative": "excludes_known_witness"}:
            raise ConfigurationError("Erwartete Wirkung nicht unterstützt.")
        for side in ("positive", "negative"):
            condition = case[side]
            _keys(condition, {"operator", "value", "end"})
            if not isinstance(condition["operator"], str) or condition["operator"] not in TEST_MATRIX[case["field"]]:
                raise ConfigurationError("Operator für dieses Feld nicht unterstützt.")
            encode(dict(condition, field=case["field"]))
    return copy.deepcopy(value)


def load_catalog(path):
    try:
        with Path(path).open("rb") as stream:
            raw = stream.read(MAX_BYTES+1)
        if len(raw) > MAX_BYTES:
            raise ConfigurationError("Prüfkatalog größer als 256 KiB.")
        # Duplicate object keys must not shadow an earlier security declaration.
        def unique(pairs):
            result = {}
            for key, val in pairs:
                if key in result:
                    raise ConfigurationError("Doppeltes JSON-Feld im Prüfkatalog.")
                result[key] = val
            return result
        return validate_catalog(json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique))
    except (ValueError, UnicodeError, TypeError, RecursionError):
        raise ConfigurationError("Prüfkatalog ungültig; keine Ausführung.") from None


def summary(catalog):
    catalog = validate_catalog(catalog)
    fields = len({case["field"] for case in catalog["cases"]})
    experimental = sum(case["experimental"] for case in catalog["cases"])
    text = f"Universal Search · {fields} Felder · {len(catalog['cases'])} Metadaten-Positiv-/Gegenproben ({experimental} experimentell) · geschätzt höchstens {min(catalog['budget']['requests'], 5 + 6*len(catalog['cases']))} Anfragen einschließlich begrenzter Endnachprüfungen · maximal {catalog['budget']['seconds']} Sekunden · ausschließlich vorhandene Sitzung und freigegebene Such-API."
    details = [f"{case['id']}: {case['field']} / {case['positive']['operator']} gegen {case['negative']['operator']}" for case in catalog["cases"][:5]]
    return text + "\n" + "\n".join(details) + (f"\n… und {len(catalog['cases'])-5} weitere Fälle." if len(catalog['cases']) > 5 else "")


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
            field = case["field"]
            clauses = [encode(dict(case[side], field=field)) for side in ("positive", "negative")]
            witness = None
            for hit in anchors:
                try:
                    actual = metadata(hit, field)
                    if matches(clauses[0], actual, FIELDS[field][1]) and not matches(clauses[1], actual, FIELDS[field][1]):
                        witness = hit
                        break
                except (ValueError, ArithmeticError, OSError, TypeError):
                    continue
            row = dict(id=case["id"], field=field, operator=case["positive"]["operator"],
                       positive=None, negative=None, status=INCOMPLETE, duration_ms=0,
                       api_error=None, native_syntax=False, reason="no_suitable_known_metadata", criteria=clean(dict(zip(("positive", "negative"), clauses))))
            result["results"].append(row)
            if witness is not None:
                row["reason"] = "incomplete_pair"
                started = time.monotonic()
                for side, clause in zip(("positive", "negative"), clauses):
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
        # Every selected case remains visible, including those not reached.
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
    return validate_report(result)
