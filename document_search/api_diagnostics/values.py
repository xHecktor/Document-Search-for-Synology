"""Stored values of the API diagnosis: reports, NAS checks and settings hold them as data.

They are compared, never shown: the developer report shows its own texts (``reports.explain_result``).
"""

from ..config.legacy_names import DIAGNOSTIC_VALUES, REDACTION_MARKS, new_name

UNKNOWN_VERSION = "unknown"
CONFIRMED = "confirmed"
CONTRADICTORY = "contradicted"
NOT_VERIFIABLE = "not_verifiable"
NOT_CONFIRMED = "not_confirmed"
# Fields of a report that hold one of the values; ``lights`` and ``summary`` are tables with them.
FIELDS = frozenset({"status", "native_syntax", "dsm_version", "package_version", "lights"})


def current_values(value, field=""):
    """A stored or imported report with the current names; versions up to 0.47.0 wrote German ones."""
    if isinstance(value, dict):
        return {new_name(DIAGNOSTIC_VALUES, key) if field == "summary" else key:
                current_values(item, "lights" if field == "lights" else key) for key, item in value.items()}
    if isinstance(value, list):
        return [current_values(item, field) for item in value]
    if isinstance(value, str):
        return new_name(DIAGNOSTIC_VALUES, value) if field in FIELDS else new_name(REDACTION_MARKS, value)
    return value
