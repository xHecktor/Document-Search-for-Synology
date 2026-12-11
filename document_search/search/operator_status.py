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
rows of an actual report, for example from "NAS prüfen" on this NAS.

Status values: "bestätigt" (positive and negative probe passed), "offen" (not
yet decided), "verdächtig" (the positive probe did not return the anchor;
not refuted) and "widerlegt" (a dedicated live check proved the operator does
not do what its name says). Stored conditions always stay loadable; the UI
offers refuted operators only to conditions that already use them.
"""

from .criteria import FIELDS, operators_for

CONFIRMED = "bestätigt"
OPEN = "offen"
SUSPICIOUS = "verdächtig"
REFUTED = "widerlegt"
STATUSES = (CONFIRMED, OPEN, SUSPICIOUS, REFUTED)
SOURCE = "Filtertest 16. bis 18.10.2026 (1.0.3 bis 1.3.0), Universal Search 1.9.0-0900, DSM 90080"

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
# Third and fourth own operator ("nicht", "ab", "bis") were not reached within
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
    # "enthält nicht" in the new form "* && !wert", measured on the author field.
    ("SYNOMDAuthors", "not"),
)
# Fourth live run 18.10.2026 (filter test 1.2.0, 35 files): "enthält nicht" in
# the form "* && !wert". For every text field the matching file was returned and
# the excluded one was not, in complete answers. Files without any value in the
# field are returned as well, which is the meaning of "enthält nicht".
LIVE_CONFIRMED_2026_10_18 = tuple(
    (field, "not")
    for field, (label, kind) in FIELDS.items()
    if kind == "text" and field != "SYNOMDAuthors"
)
# Fifth live run 18.10.2026 (filter test 1.3.0, 35 files). Exposure time is one
# index term per value ("1/125 sec."): a word or the bare fraction finds
# nothing, "*125*" and "1\/125*" find exactly the matching files. Since then
# "enthält" sends "*wert*" for this field; the form "*wort*" passed both probes.
LIVE_CONFIRMED_2026_10_18_PHOTO = (("SYNOMDExposureTimeString", "contains"),)
# Same run: order check at public Synology choice bounds. Every bound that
# separates number from text order returned the text order (f/11.0 before
# f/2.8, "1/30 sec." before "1/60 sec."), complete answers, both directions.
_TEXT_COMPARISON = (
    "widerlegt: die NAS vergleicht diesen Wert als Text, nicht als Zahl "
    "(f/11 vor f/2.8). Live nachgewiesen am 18.10.2026"
)
# Own number comparisons send "2.8" against the stored text "f/2.8": "genau"
# and "zwischen" returned nothing, "mindestens" also returned smaller apertures.
_APERTURE_NUMBER = (
    "widerlegt: die Blende ist auf der NAS Text („f/2.8“); Zahlenvergleiche "
    "treffen ihn nicht. Live nachgewiesen am 18.10.2026"
)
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
# Findings with a specific reason; shown as hint, never hidden. Empty since
# the 1.3.0 run decided the last suspicious combinations.
SUSPICIOUS_REASONS = {}
# "enthält nicht" was sent as "!wert" until 0.12.0 and returned no hits at all
# (two runs, every text field). Since then "* && !wert", confirmed live for all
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
        return "Aus bestätigten Bereichsvergleichen zusammengesetzt, kein neuer NAS-Operator. Beide Grenzen werden ausgeschlossen; Datum: ganze Tage oder Sekunden, Größe: Bytes, Zahlen: ganze Einheiten."
    if operator == "is_not":
        return (
            "Syntax mit Referenzwerten am 22.10.2026 geprüft, DSM 90080 / Universal Search 1.9.0-0900. "
            "Keine Wirkungszusage für alle Werte oder Kombinationen. Fehlende Besitzer-/Gruppen-IDs sind ungetestet."
        )
    value = status(field, operator, table)
    if value == CONFIRMED:
        return ""
    if value == REFUTED:
        return REFUTED_REASONS.get(
            (field, operator), "widerlegt: liefert live nicht, was der Vergleich verspricht"
        )
    if value == SUSPICIOUS:
        return SUSPICIOUS_REASONS.get(
            (field, operator), "verdächtig: Positivprobe ohne Ankertreffer, nicht widerlegt"
        )
    if (field, operator) in NOT_REENCODED:
        return "neue Schreibweise seit 0.12.0, für dieses Feld noch nicht auf deiner NAS geprüft"
    return "noch nicht auf deiner NAS geprüft"


def from_report(rows, base=None):
    """Merge rows of a filter validation report; never downgrade on missing data.

    A confirmed row sets "bestätigt", a contradictory row "verdächtig". Rows that
    stayed undecided keep the previous status.
    """
    table = dict(base or STATUS)
    for row in rows:
        key = (row.get("field"), row.get("operator"))
        if key not in table or not row.get("selected", True):
            continue
        if row.get("status") == "Bestätigt":
            table[key] = CONFIRMED
        elif row.get("status") == "Widersprüchlich" and table[key] != REFUTED:
            table[key] = SUSPICIOUS
    return table


# ----- Per-NAS status from "NAS prüfen" (brief 0.12.0, 3.9) ------------------
# Stored locally next to the settings: date, DSM and package version and the
# status table. Never URL, user name or search words; the key is a hash.

_ACTIVE = {"table": None, "entry": None}


def nas_key(url):
    import hashlib

    return hashlib.sha256(str(url).strip().rstrip("/").casefold().encode()).hexdigest()[:24]


def load_local(path, key, package_version=None):
    """Stored entry for this NAS, with ``stale`` when the package changed."""
    import json
    from pathlib import Path

    try:
        values = json.loads(Path(path).read_text(encoding="utf-8"))
        entry = dict(values[key])
        table = {
            tuple(name.split("|", 1)): value
            for name, value in entry["status"].items()
            if value in STATUSES and tuple(name.split("|", 1)) in STATUS
        }
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None
    entry["table"] = {**STATUS, **table}
    entry["stale"] = bool(
        package_version
        and package_version != "unbekannt"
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
        dsm_version=dsm_version,
        package_version=package_version,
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
        return "Prüfstand: " + SOURCE
    if entry.get("stale"):
        return (
            f"Prüfstand vom {entry.get('date')} veraltet: Universal Search wurde "
            f"aktualisiert (vorher {entry.get('package_version')}). Bitte „NAS prüfen“ erneut ausführen."
        )
    return (
        f"Prüfstand dieser NAS vom {entry.get('date')}, DSM {entry.get('dsm_version')}, "
        f"Universal Search {entry.get('package_version')}"
    )
