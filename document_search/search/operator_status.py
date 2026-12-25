"""Live test status of every NAS field/operator combination.

Source: Spyder filter test 1.0.3 on 16.10.2026, search word "Urlaub",
restricted user, DSM 90080, Universal Search 1.9.0-0900, budget 300 requests.
Published totals: 69 confirmed, 37 open (budget),
19 open (no metadata in the sample), 7 open (counter-check), 0 contradictory.

The full per-row report (Synology-Spyder-Filter.json) is not in the repository.
The assignment below is reconstructed from the published groups and the
validator's fixed test order (all Synology operators first, then the own
operators round robin by position). It reproduces every published total;
tests/test_operator_status.py checks that. ``from_report`` replaces it with the
rows of an actual report, for example from "Check NAS" on this NAS.

Status values: "confirmed" (positive and negative probe passed), "open" (not
yet decided), "suspicious" (the positive probe did not return the anchor;
not refuted) and "refuted" (a dedicated live check proved the operator does
not do what its name says). Until 0.46.1 the stored per-NAS file used the German
words; ``load_local`` still reads them. Stored conditions always stay loadable; the UI
offers refuted operators only to conditions that already use them.
"""

from PySide6.QtCore import QObject

from ..config.legacy_names import OPERATOR_STATUSES, OPERATOR_UNKNOWN_VERSION, new_name
from .criteria import FIELDS, operators_for

CONFIRMED = "confirmed"
OPEN = "open"
SUSPICIOUS = "suspicious"
REFUTED = "refuted"
STATUSES = (CONFIRMED, OPEN, SUSPICIOUS, REFUTED)
UNKNOWN_VERSION = "unknown"


class OperatorStatusTexts(QObject):
    pass


def source():
    """The checks behind the built-in status table, in the interface language."""
    return OperatorStatusTexts.tr("Filter test 16 to 18.10.2026 (1.0.3 to 1.3.0), Universal Search 1.9.0-0900, DSM 90080")

# Not indexed in the "Urlaub" sample.
NO_METADATA_FIELDS = (
    "SYNOMDAcquisitionMake",
    "SYNOMDAcquisitionModel",
    "SYNOMDExposureTimeString",
    "SYNOMDAperture",
    "SYNOMDStarRating",
)
# Positive side confirmed, negative side not completely retrievable.
COUNTER_CHECK = (
    ("SYNOMDFSSize", "synology_greater"),
    ("SYNOMDResolutionWidthDPI", "synology_greater"),
    ("SYNOMDResolutionHeightDPI", "synology_greater"),
    ("SYNOMDFSSize", "atleast"),
    ("SYNOMDOwnerUserID", "exact"),
)
# Positive probe did not return the anchor file (Album: 0 hits).
SUSPECT = (
    ("SYNOMDAlbum", "contains"),
    ("SYNOMDDescription", "contains"),
)
# Third and fourth own operator ("not", "from", "until") were not reached within
# the budget, except these two at the very start of that round.
REACHED_LATE = (
    ("SYNOMDFSSize", "atleast"),
    ("SYNOMDFSCreationDate", "atleast"),
)


def _reconstructed():
    status = {}
    for field in FIELDS:
        historical = tuple(op for op in operators_for(field) if op not in {"is_not", "not_between"})
        own = [op for op in historical if not op.startswith("synology")]
        for operator in historical:
            key = (field, operator)
            late = operator in own[2:] and key not in REACHED_LATE
            if key in SUSPECT:
                status[key] = SUSPICIOUS
            elif late or key in COUNTER_CHECK or field in NO_METADATA_FIELDS:
                status[key] = OPEN
            else:
                status[key] = CONFIRMED
    return status


# Live results 17.10.2026 (filter test 1.1.0, same NAS and versions): a run with
# search word "Urlaub" and a run with the reference package (28 files). Both
# reports checked by hand; confirmed means positive and negative probe passed.
LIVE_CONFIRMED_2026_10_17 = (
    ("SYNOMDAcquisitionMake", "exact"),
    ("SYNOMDAcquisitionMake", "synology"),
    ("SYNOMDAcquisitionModel", "contains"),
    ("SYNOMDAcquisitionModel", "exact"),
    ("SYNOMDAcquisitionModel", "synology"),
    ("SYNOMDAudioBitRate", "atleast"),
    ("SYNOMDAudioBitRate", "atmost"),
    ("SYNOMDAudioSampleRate", "atleast"),
    ("SYNOMDAudioSampleRate", "atmost"),
    ("SYNOMDContentModificationDate", "atleast"),
    ("SYNOMDContentModificationDate", "atmost"),
    ("SYNOMDDurationSecond", "atleast"),
    ("SYNOMDDurationSecond", "atmost"),
    ("SYNOMDFSCreationDate", "atmost"),
    ("SYNOMDFSSize", "atleast"),
    ("SYNOMDFSSize", "atmost"),
    ("SYNOMDFSSize", "synology_greater"),
    ("SYNOMDISOSpeed", "atleast"),
    ("SYNOMDLastUsedDate", "atleast"),
    ("SYNOMDLastUsedDate", "atmost"),
    ("SYNOMDOwnerUserID", "exact"),
    ("SYNOMDRecordingYear", "atleast"),
    ("SYNOMDRecordingYear", "atmost"),
    ("SYNOMDResolutionHeightDPI", "atleast"),
    ("SYNOMDResolutionHeightDPI", "atmost"),
    ("SYNOMDResolutionHeightDPI", "synology_greater"),
    ("SYNOMDResolutionWidthDPI", "atleast"),
    ("SYNOMDResolutionWidthDPI", "atmost"),
    ("SYNOMDResolutionWidthDPI", "synology_greater"),
    ("SYNOMDVideoBitRate", "atleast"),
    ("SYNOMDVideoBitRate", "atmost"),
)
# Third live run 17.10.2026 (filter test 1.2.0, extended package, 35 files).
LIVE_CONFIRMED_2026_10_17_PACKAGE = (
    ("SYNOMDExposureTimeString", "synology"),
    ("SYNOMDExposureTimeString", "synology_greater"),
    ("SYNOMDExposureTimeString", "exact"),
    ("SYNOMDAperture", "synology"),
    ("SYNOMDAperture", "synology_greater"),
    ("SYNOMDStarRating", "synology"),
    ("SYNOMDStarRating", "exact"),
    ("SYNOMDStarRating", "range"),
    ("SYNOMDStarRating", "atleast"),
    ("SYNOMDStarRating", "atmost"),
    ("SYNOMDISOSpeed", "atmost"),
    ("SYNOMDAlbum", "contains"),
    ("SYNOMDDescription", "contains"),
    ("SYNOMDAcquisitionMake", "contains"),
    # "does not contain" in the new form "* && !value", measured on the author field.
    ("SYNOMDAuthors", "not"),
)
# Fourth live run 18.10.2026 (filter test 1.2.0, 35 files): "does not contain" in
# the form "* && !value". For every text field the matching file was returned and
# the excluded one was not, in complete answers. Files without any value in the
# field are returned as well, which is the meaning of "does not contain".
LIVE_CONFIRMED_2026_10_18 = tuple(
    (field, "not")
    for field, (label, kind) in FIELDS.items()
    if kind == "text" and field != "SYNOMDAuthors"
)
# Fifth live run 18.10.2026 (filter test 1.3.0, 35 files). Exposure time is one
# index term per value ("1/125 sec."): a word or the bare fraction finds
# nothing, "*125*" and "1\/125*" find exactly the matching files. Since then
# "contains" sends "*value*" for this field; the form "*word*" passed both probes.
LIVE_CONFIRMED_2026_10_18_PHOTO = (("SYNOMDExposureTimeString", "contains"),)
# Same run: order check at public Synology choice bounds. Every bound that
# separates number from text order returned the text order (f/11.0 before
# f/2.8, "1/30 sec." before "1/60 sec."), complete answers, both directions.
def _TEXT_COMPARISON():
    return OperatorStatusTexts.tr('refuted: the NAS compares this value as text, not as a number (f/11 before f/2.8). Proven live on 18.10.2026')

# Own number comparisons send "2.8" against the stored text "f/2.8": "exactly"
# and "between" returned nothing, "at least" also returned smaller apertures.
def _APERTURE_NUMBER():
    return OperatorStatusTexts.tr('refuted: the aperture is text on the NAS (“f/2.8”); number comparisons do not match it. Proven live on 18.10.2026')

# Reasons of refuted combinations; called when shown.
REFUTED_REASONS = {
    ("SYNOMDExposureTimeString", "synology_less"): _TEXT_COMPARISON,
    ("SYNOMDExposureTimeString", "synology_greater"): _TEXT_COMPARISON,
    ("SYNOMDAperture", "synology_less"): _TEXT_COMPARISON,
    ("SYNOMDAperture", "synology_greater"): _TEXT_COMPARISON,
    ("SYNOMDAperture", "exact"): _APERTURE_NUMBER,
    ("SYNOMDAperture", "range"): _APERTURE_NUMBER,
    ("SYNOMDAperture", "atleast"): _APERTURE_NUMBER,
    ("SYNOMDAperture", "atmost"): _APERTURE_NUMBER,
}
# Findings with a specific reason (callables, like REFUTED_REASONS); shown as hint, never hidden. Empty since
# the 1.3.0 run decided the last suspicious combinations.
SUSPICIOUS_REASONS = {}
# "does not contain" was sent as "!value" until 0.12.0 and returned no hits at all
# (two runs, every text field). Since then "* && !value", confirmed live for all
# text fields on 17./18.10.2026. Kept empty as a hook for future re-encodings.
NOT_REENCODED = ()


def _with_live(status):
    status = dict(status)
    for key in (
        LIVE_CONFIRMED_2026_10_17
        + LIVE_CONFIRMED_2026_10_17_PACKAGE
        + LIVE_CONFIRMED_2026_10_18
        + LIVE_CONFIRMED_2026_10_18_PHOTO
    ):
        status[key] = CONFIRMED
    for key in NOT_REENCODED:
        status[key] = OPEN
    for key in SUSPICIOUS_REASONS:
        status[key] = SUSPICIOUS
    for key in REFUTED_REASONS:
        status[key] = REFUTED
    return status


RECONSTRUCTED_2026_10_16 = _reconstructed()
STATUS = _with_live(RECONSTRUCTED_2026_10_16)


def status(field, operator, table=None):
    # Keep the historical 132-row matrix and its 124/8 findings unchanged.
    # The independent 22 Oct syntax/identity evidence covers these new meanings.
    from .negation import FIELDS as NEGATABLE_FIELDS
    if operator == "is_not" and field in NEGATABLE_FIELDS:
        return CONFIRMED
    if operator == "not_between" and operator in operators_for(field):
        return CONFIRMED
    return (table or _ACTIVE["table"] or STATUS).get((field, operator), OPEN)


def open_combinations(table=None):
    """Combinations not yet decided (open or suspicious), in validator order.

    Refuted combinations are decided and not checked again.

    For the 16.10.2026 state these are 63: 37 budget cases, 7 counter-checks and
    19 photo combinations without metadata in the sample. With two requests per
    combination plus the baseline they fit into the budget of 300.
    """
    table = table or _ACTIVE["table"] or STATUS
    return tuple(key for key, value in table.items() if value in (OPEN, SUSPICIOUS))


def hint(field, operator, table=None):
    if operator == "not_between":
        return OperatorStatusTexts.tr("Composed of confirmed range comparisons, no new NAS operator. Both limits are excluded; date: whole days or seconds, size: bytes, numbers: whole units.")
    if operator == "is_not":
        return OperatorStatusTexts.tr(
            'Syntax checked with reference values on 22.10.2026, DSM 90080 / Universal Search 1.9.0-0900. No promise of effect for all values or combinations. Missing owner/group IDs are untested.'
        )
    value = status(field, operator, table)
    if value == CONFIRMED:
        return ""
    if value == REFUTED:
        reason = REFUTED_REASONS.get((field, operator))
        return reason() if reason else OperatorStatusTexts.tr("refuted: does not deliver live what the comparison promises")
    if value == SUSPICIOUS:
        reason = SUSPICIOUS_REASONS.get((field, operator))
        return reason() if reason else OperatorStatusTexts.tr("suspicious: positive probe without anchor result, not refuted")
    if (field, operator) in NOT_REENCODED:
        return OperatorStatusTexts.tr("new notation since 0.12.0, not yet checked on your NAS for this field")
    return OperatorStatusTexts.tr("not yet checked on your NAS")


def from_report(rows, base=None):
    """Merge rows of a filter validation report; never downgrade on missing data.

    A confirmed row sets "confirmed", a contradictory row "suspicious". Rows that
    stayed undecided keep the previous status.
    """
    from ..api_diagnostics.values import CONFIRMED as ROW_CONFIRMED, CONTRADICTORY

    table = dict(base or STATUS)
    for row in rows:
        key = (row.get("field"), row.get("operator"))
        if key not in table or not row.get("selected", True):
            continue
        if row.get("status") == ROW_CONFIRMED:
            table[key] = CONFIRMED
        elif row.get("status") == CONTRADICTORY and table[key] != REFUTED:
            table[key] = SUSPICIOUS
    return table


# ----- Per-NAS status from "Check NAS" ---------------------------------------
# Stored locally next to the settings: date, DSM and package version and the
# status table. Never URL, user name or search words; the key is a hash.

_ACTIVE = {"table": None, "entry": None}


def nas_key(url):
    import hashlib

    return hashlib.sha256(str(url).strip().rstrip("/").casefold().encode()).hexdigest()[:24]


def _version(value):
    """A DSM or package version; an unknown one has one value in all files."""
    return UNKNOWN_VERSION if value in (None, "", UNKNOWN_VERSION, OPERATOR_UNKNOWN_VERSION) else value


def _version_text(value):
    return OperatorStatusTexts.tr("unknown") if value == UNKNOWN_VERSION else str(value)


def load_local(path, key, package_version=None):
    """Stored entry for this NAS, with ``stale`` when the package changed."""
    import json
    from pathlib import Path

    try:
        values = json.loads(Path(path).read_text(encoding="utf-8"))
        entry = dict(values[key])
        table = {
            tuple(name.split("|", 1)): new_name(OPERATOR_STATUSES, value)
            for name, value in entry["status"].items()
            if new_name(OPERATOR_STATUSES, value) in STATUSES and tuple(name.split("|", 1)) in STATUS
        }
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None
    for name in ("dsm_version", "package_version"):
        if name in entry:
            entry[name] = _version(entry[name])
    entry["table"] = {**STATUS, **table}
    entry["stale"] = bool(
        _version(package_version) != UNKNOWN_VERSION
        and entry.get("package_version") != package_version
    )
    return entry


def save_local(path, key, table, *, date, dsm_version, package_version):
    import json
    import os
    import tempfile
    from pathlib import Path

    path = Path(path)
    try:
        values = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(values, dict):
            values = {}
    except (OSError, ValueError):
        values = {}
    values[key] = dict(
        date=date,
        dsm_version=_version(dsm_version),
        package_version=_version(package_version),
        status={f"{field}|{operator}": value for (field, operator), value in table.items()},
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix="operator-status-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as output:
            json.dump(values, output, ensure_ascii=False, indent=1)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def activate(entry):
    """Use a per-NAS entry for markings; a stale entry falls back to the defaults."""
    _ACTIVE["entry"] = entry
    _ACTIVE["table"] = entry["table"] if entry and not entry.get("stale") else None


def active_table():
    return _ACTIVE["table"]


def active_note():
    entry = _ACTIVE["entry"]
    if not entry:
        #: %1 names the checks behind the built-in status table.
        return OperatorStatusTexts.tr("Check status: %1").replace("%1", source())
    if entry.get("stale"):
        #: %1 date of the stored check, %2 the package version at that time.
        return OperatorStatusTexts.tr(
            'Check status of %1 outdated: Universal Search was updated (previously %2). Please run “Check NAS” again.'
        ).replace("%1", str(entry.get('date'))).replace("%2", _version_text(entry.get('package_version')))
    #: %1 date of the check, %2 DSM version, %3 Universal Search version.
    return OperatorStatusTexts.tr("Check status of this NAS from %1, DSM %2, Universal Search %3").replace(
        "%1", str(entry.get('date'))).replace("%2", _version_text(entry.get('dsm_version'))).replace(
        "%3", _version_text(entry.get('package_version')))
