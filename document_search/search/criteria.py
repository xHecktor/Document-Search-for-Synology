"""Typed NAS metadata criteria using Finder's field/value request format."""

from datetime import datetime, time, timedelta, date
from decimal import Decimal, InvalidOperation
from PySide6.QtCore import QObject

from .query import literal
from ..errors import ConfigurationError

# Field identifiers checked against Universal Search 1.9.0-0900.
from .synology import operators as native_operators, encode_native
from .negation import FIELDS as NEGATABLE_FIELDS, encode_not, complement


class CriteriaTexts(QObject):
    pass


# Field key: (visible name, called when shown; kind). Stored values keep the key.
FIELDS = {
    "SYNOMDFSSize": (lambda: CriteriaTexts.tr("File size"), "size"),
    "SYNOMDExtension": (lambda: CriteriaTexts.tr("File type"), "extensions"),
    "SYNOMDFSCreationDate": (lambda: CriteriaTexts.tr("Creation date"), "date"),
    "SYNOMDContentModificationDate": (lambda: CriteriaTexts.tr("Modification date"), "date"),
    "SYNOMDLastUsedDate": (lambda: CriteriaTexts.tr("Last used"), "date"),
    "SYNOMDOwnerUserID": (lambda: CriteriaTexts.tr("Owner"), "identity"),
    #: User group that owns a file on the NAS.
    "SYNOMDOwnerGroupID": (lambda: CriteriaTexts.tr("Group", "owner group"), "identity"),
    "SYNOMDAuthors": (lambda: CriteriaTexts.tr("Author"), "text"),
    "SYNOMDTitle": (lambda: CriteriaTexts.tr("Title"), "text"),
    "SYNOMDAlbum": (lambda: CriteriaTexts.tr("Album"), "text"),
    "SYNOMDRecordingYear": (lambda: CriteriaTexts.tr("Release year"), "number"),
    "SYNOMDCreator": (lambda: CriteriaTexts.tr("Program name"), "text"),
    "SYNOMDMusicalGenre": (lambda: CriteriaTexts.tr("Genre"), "text"),
    "SYNOMDComposer": (lambda: CriteriaTexts.tr("Composer"), "text"),
    "SYNOMDDurationSecond": (lambda: CriteriaTexts.tr("Duration (min)"), "duration"),
    "SYNOMDAudioBitRate": (lambda: CriteriaTexts.tr("Audio bit rate"), "number"),
    "SYNOMDAudioSampleRate": (lambda: CriteriaTexts.tr("Audio sample rate"), "number"),
    "SYNOMDVideoBitRate": (lambda: CriteriaTexts.tr("Video bit rate"), "number"),
    "SYNOMDCodecs": (lambda: CriteriaTexts.tr("Video/audio codec"), "text"),
    "SYNOMDDescription": (lambda: CriteriaTexts.tr("Description"), "text"),
    "SYNOMDStarRating": (lambda: CriteriaTexts.tr("Rating"), "number"),
    "SYNOMDISOSpeed": (lambda: CriteriaTexts.tr("ISO"), "number"),
    "SYNOMDAcquisitionMake": (lambda: CriteriaTexts.tr("Camera"), "text"),
    "SYNOMDAcquisitionModel": (lambda: CriteriaTexts.tr("Camera model"), "text"),
    "SYNOMDExposureTimeString": (lambda: CriteriaTexts.tr("Exposure time"), "text"),
    "SYNOMDAperture": (lambda: CriteriaTexts.tr("Aperture"), "number"),
    "SYNOMDResolutionWidthDPI": (lambda: CriteriaTexts.tr("Width (px)"), "number"),
    "SYNOMDResolutionHeightDPI": (lambda: CriteriaTexts.tr("Height (px)"), "number"),
}


def field_name(field):
    """Visible name of a field in the current language."""
    return FIELDS[field][0]()



NOT_PREFIX = "* && "
# Fields indexed as one term per value: "enthält" needs wildcards (live
# 18.10.2026, filter test 1.3.0: "125" found nothing, "*125*" the right files).
# "/" is escaped; unescaped it may start a regular expression in Lucene.
WILDCARD_CONTAINS = frozenset({"SYNOMDExposureTimeString"})

# Shared contract for the editor, encoder and live validation matrix.
OPERATORS_BY_KIND = {
    "text": ("exact", "contains", "not"),
    "extensions": ("exact",),
    "identity": ("exact",),
    **{
        kind: ("exact", "range", "atleast", "atmost")
        for kind in ("date", "number", "size", "duration")
    },
}


def operators_for(field):
    return OPERATORS_BY_KIND[FIELDS[field][1]] + native_operators(field) + (
        ("is_not",) if field in NEGATABLE_FIELDS else ()
    ) + (
        ("not_between",) if FIELDS[field][1] in {"date", "number", "size", "duration"}
        and field != "SYNOMDAperture" else ()
    )


# Meanings offered in menus (brief 0.12.0, 3.4): users choose a meaning, the
# encoder operator stays an implementation detail. Each entry:
# (key, label, encoder operator). "last_days" is a range relative to today,
# computed when the search is sent.
PRESENTED_OPERATORS = {
    "date": (
        ("on", lambda: CriteriaTexts.tr("on"), "exact"),
        ("between", lambda: CriteriaTexts.tr("between"), "range"),
        ("from", lambda: CriteriaTexts.tr("from", "date"), "atleast"),
        ("until", lambda: CriteriaTexts.tr("until"), "atmost"),
        ("last_days", lambda: CriteriaTexts.tr("in the last N days"), "range"),
    ),
    "approximate": (
        ("about", lambda: CriteriaTexts.tr("about (±5 %)"), "synology"),
        ("between", lambda: CriteriaTexts.tr("between"), "range"),
        ("atleast", lambda: CriteriaTexts.tr("at least"), "atleast"),
        ("atmost", lambda: CriteriaTexts.tr("at most"), "atmost"),
    ),
    "integer": (
        ("exact", lambda: CriteriaTexts.tr("exactly"), "exact"),
        ("between", lambda: CriteriaTexts.tr("between"), "range"),
        ("atleast", lambda: CriteriaTexts.tr("at least"), "atleast"),
        ("atmost", lambda: CriteriaTexts.tr("at most"), "atmost"),
    ),
    # Aperture and exposure are text on the NAS ("f/2.8", "1/125"); live,
    # "kleiner" compared as text. Only "ist" is offered, the rest under "Erweitert".
    "choice": (("is", lambda: CriteriaTexts.tr("is"), "synology"),),
    "text": (
        ("contains", lambda: CriteriaTexts.tr("contains"), "contains"),
        ("is", lambda: CriteriaTexts.tr("is exactly"), "synology"),
        ("not", lambda: CriteriaTexts.tr("does not contain"), "not"),
    ),
    # Like the Synology UI: its categories first, own endings second (round 2, 3.5).
    "extensions": (
        ("category", lambda: CriteriaTexts.tr("is (Synology category)"), "synology"),
        ("one_of", lambda: CriteriaTexts.tr("Specific extensions …"), "exact"),
    ),
    "identity": (("is", lambda: CriteriaTexts.tr("is"), "synology"),),
}
# Size, duration and DPI use Synology's rounded ±5 % comparison as "ungefähr".
_APPROXIMATE = {"SYNOMDFSSize", "SYNOMDDurationSecond"} | {
    "SYNOMDResolutionWidthDPI",
    "SYNOMDResolutionHeightDPI",
}


def presentation(field):
    kind = FIELDS[field][1]
    if field == "SYNOMDExposureTimeString":
        return "choice"
    if kind in ("date", "text", "extensions", "identity"):
        return kind
    if field in _APPROXIMATE:
        return "approximate"
    if field in ("SYNOMDAperture", "SYNOMDExposureTimeString"):
        return "choice"
    return "integer"


def _presented_entries(field):
    entries = PRESENTED_OPERATORS[presentation(field)]
    if any(operator == "range" for _, _, operator in entries):
        entries = tuple(item for entry in entries for item in
                        ((entry, ("not_between", lambda: CriteriaTexts.tr("not between"), "not_between"))
                         if entry[0] == "between" else (entry,)))
    return entries + ((("is_not", lambda: CriteriaTexts.tr("is not"), "is_not"),) if field in NEGATABLE_FIELDS else ())


def presented_operators(field):
    """(key, visible label, encoder operator) in menu order; labels in the current language."""
    return tuple((key, label(), operator) for key, label, operator in _presented_entries(field))


def presented_key(condition):
    """Menu entry of a stored condition, or None when only "Erweitert" has it."""
    if condition.get("relative_days"):
        return "last_days"
    for key, _label, operator in _presented_entries(condition["field"]):
        if operator == condition["operator"] and key != "last_days":
            return key
    return None


# Groups of the "+ Filter" menu (3.3), by key. Every field appears in exactly one
# group apart from "frequent".
FIELD_GROUPS = (
    (
        "frequent",
        (
            "SYNOMDContentModificationDate",
            "SYNOMDFSCreationDate",
            "SYNOMDExtension",
            "SYNOMDFSSize",
            "SYNOMDOwnerUserID",
        ),
    ),
    (
        "file",
        (
            "SYNOMDContentModificationDate",
            "SYNOMDFSCreationDate",
            "SYNOMDLastUsedDate",
            "SYNOMDExtension",
            "SYNOMDFSSize",
            "SYNOMDOwnerUserID",
            "SYNOMDOwnerGroupID",
        ),
    ),
    (
        "document",
        ("SYNOMDAuthors", "SYNOMDTitle", "SYNOMDCreator", "SYNOMDDescription"),
    ),
    (
        "photo",
        (
            "SYNOMDAcquisitionMake",
            "SYNOMDAcquisitionModel",
            "SYNOMDExposureTimeString",
            "SYNOMDAperture",
            "SYNOMDISOSpeed",
            "SYNOMDStarRating",
            "SYNOMDResolutionWidthDPI",
            "SYNOMDResolutionHeightDPI",
        ),
    ),
    (
        "audio_video",
        (
            "SYNOMDAlbum",
            "SYNOMDRecordingYear",
            "SYNOMDMusicalGenre",
            "SYNOMDComposer",
            "SYNOMDDurationSecond",
            "SYNOMDAudioBitRate",
            "SYNOMDAudioSampleRate",
            "SYNOMDVideoBitRate",
            "SYNOMDCodecs",
        ),
    ),
)


def relative_range(days, today=None):
    """Inclusive calendar days: today and the N-1 days before it."""
    today = today or date.today()
    return (today - timedelta(days=days - 1)).isoformat(), today.isoformat()


# OR group across fields (brief 0.12.0, 3.7): native compound with 1 to 8
# plain clauses, confirmed live on 17.10.2026 for date/text, size/extension
# and text/text. Groups hold plain conditions only; no nesting.
MAX_GROUP = 8


def group_members(condition):
    """Plain member conditions of a group entry (accepts frozen pair tuples)."""
    return [dict(item) for item in condition["group"]]


def validate_group(condition):
    items = condition["group"]
    if (
        set(condition) - {"group", "negated"}
        or type(condition.get("negated", False)) is not bool
        or not isinstance(items, (list, tuple))
        or not 2 <= len(items) <= MAX_GROUP
    ):
        raise ConfigurationError(lambda: CriteriaTexts.tr("An OR group needs 2 to %1 conditions and a valid exclusion flag.").replace("%1", str(MAX_GROUP)))
    members = group_members(condition)
    if any("group" in item for item in members):
        raise ConfigurationError(lambda: CriteriaTexts.tr("OR groups cannot be nested."))
    return members


def compile_criteria(conditions, *, prefix=()):
    """Compile a whole AND list; a negated OR expands to top-level AND leaves.

    encode() keeps its single-dict contract and rejects an excluded group. The
    66-clause API limit applies to the expanded list including legacy clauses.
    """
    clauses = list(prefix)
    cost = len(clauses)
    for condition in conditions:
        if isinstance(condition, dict) and "group" in condition and condition.get("negated"):
            expanded = [encode(complement(item)) for item in validate_group(condition)]
            clauses.extend(expanded)
            cost += len(expanded)
        else:
            clauses.append(encode(condition))
            cost += 1 + (sum(dict(member).get("operator") == "not_between" for member in condition["group"])
                         if "group" in condition else condition.get("operator") == "not_between")
    if cost > 66:
        raise ConfigurationError(lambda: CriteriaTexts.tr("After excluded OR groups are expanded, at most 66 search filters are possible. Remove conditions."))
    return clauses


def group_exclusion_reason(condition):
    """An empty string means the complete group's complement is encodable."""
    try:
        for member in validate_group(condition):
            complement(member)
    except (ConfigurationError, ValueError, TypeError, KeyError) as error:
        return str(error)
    return ""


def encode(condition):
    if isinstance(condition, dict) and "group" in condition:
        members = validate_group(condition)
        if condition.get("negated"):
            raise ConfigurationError(lambda: CriteriaTexts.tr("Expand excluded OR groups with the criteria list compiler."))
        clauses = []
        for item in members:
            if "group" in item:
                raise ConfigurationError(lambda: CriteriaTexts.tr("OR groups cannot be nested."))
            clause = encode(item)
            if set(clause) == {"compound"}:
                clauses.extend(clause["compound"])
                continue
            if set(clause) != {"field", "value"}:
                raise ConfigurationError(lambda: CriteriaTexts.tr("Invalid condition in the OR group."))
            clauses.append(clause)
        if len(clauses) > MAX_GROUP:
            raise ConfigurationError(lambda: CriteriaTexts.tr("After “not between” is expanded, at most eight alternatives per OR group are possible."))
        return {"compound": clauses}
    if (
        not isinstance(condition, dict)
        or not {"field", "operator", "value", "end"} <= set(condition)
        or set(condition)
        - {
            "field",
            "operator",
            "value",
            "end",
            "legacy_lower",
            "legacy_upper",
            "display_unit",
            "display_unit_end",
            "relative_days",
        }
        or not isinstance(condition["field"], str)
        or not isinstance(condition["operator"], str)
        or condition["field"] not in FIELDS
        or condition["operator"]
        not in {
            "contains",
            "exact",
            "range",
            "atleast",
            "atmost",
            "not",
            "is_not",
            "not_between",
            "synology",
            "synology_range",
            "synology_greater",
            "synology_less",
        }
        or any(
            not isinstance(condition[k], str) or len(condition[k]) > 512
            for k in ("value", "end")
        )
    ):
        raise ConfigurationError(lambda: CriteriaTexts.tr("Invalid NAS metadata condition."))
    field, operator, value, end = (
        condition[k] for k in ("field", "operator", "value", "end")
    )
    kind = FIELDS[field][1]
    if operator not in operators_for(field):
        raise ConfigurationError(lambda: CriteriaTexts.tr("Comparison not implemented for this NAS field."))
    for key, expected, endpoint in (
        ("legacy_lower", "0", value),
        ("legacy_upper", "2147483647", end),
    ):
        if key in condition and (
            kind != "date"
            or operator != "range"
            or endpoint
            or condition[key] != expected
        ):
            raise ConfigurationError(lambda: CriteriaTexts.tr("Invalid historical date limit."))
    for key in ("display_unit", "display_unit_end"):
        if key in condition and (
            kind != "size"
            or not isinstance(condition[key], str)
            or condition[key] not in {"1", "1024", "1048576", "1073741824"}
        ):
            raise ConfigurationError(lambda: CriteriaTexts.tr("Invalid display unit."))
    if "relative_days" in condition:
        days = condition["relative_days"]
        if (
            kind != "date"
            or operator != "range"
            or value
            or end
            or not isinstance(days, str)
            or not days.isascii()
            or not days.isdigit()
            or not 1 <= int(days) <= 36500
            or any(k in condition for k in ("legacy_lower", "legacy_upper"))
        ):
            raise ConfigurationError(lambda: CriteriaTexts.tr("Invalid “in the last N days” value."))
        value, end = relative_range(int(days))
    if operator == "is_not":
        return encode_not(field, value, end)
    if operator == "not_between":
        from .range_exclusion import encode_outside
        return encode_outside(field, value, end)
    if operator.startswith("synology"):
        if any(k in condition for k in ("legacy_lower", "legacy_upper")):
            raise ConfigurationError(lambda: CriteriaTexts.tr("Historical limits belong only to the stored legacy comparison."))
        return encode_native(field, operator, value, end)
    if not value.strip() and not end.strip():
        raise ConfigurationError(lambda: CriteriaTexts.tr("Enter at least one value for the search filters."))
    if kind == "extensions":
        import re

        values = [
            v.strip().lstrip(".").casefold()
            for v in re.split(r"[,;\s]+", value)
            if v.strip()
        ]
        if not values or len(values) > 50 or operator != "exact" or end:
            raise ConfigurationError(lambda: CriteriaTexts.tr("Enter file extensions as a comma-separated list."))
        encoded = " OR ".join(literal(v) for v in values)
    elif kind == "text":
        if operator not in {"contains", "exact", "not"} or end or not value.strip():
            raise ConfigurationError(lambda: CriteriaTexts.tr("Text conditions need a search value."))
        encoded = literal(value.strip(), phrase=operator == "exact")
        if operator == "contains" and field in WILDCARD_CONTAINS:
            encoded = "*" + encoded.replace("/", "\\/").strip("*") + "*"
        if operator == "not":
            # Live 17.10.2026: a clause with only "!wert" returned no hits at all
            # (Lucene answers purely negative queries empty). "* && !wert" was
            # confirmed with positive and negative probe. Saved searches keep
            # their condition; only this sent form changes.
            encoded = NOT_PREFIX + "!" + encoded
    else:
        if (
            operator not in {"exact", "range", "atleast", "atmost"}
            or operator == "exact"
            and (end or not value.strip())
        ):
            raise ConfigurationError(lambda: CriteriaTexts.tr("Numbers and dates need a value or a range."))

        def bound(text, upper=False):
            if not text.strip():
                return "*"
            try:
                if kind == "date":
                    day = date.fromisoformat(text.strip())
                    return str(
                        int(
                            datetime.combine(
                                day + timedelta(days=1) if upper else day, time.min
                            ).timestamp()
                        )
                        - (1 if upper else 0)
                    )
                number = Decimal(text.strip().replace(",", "."))
                if not number.is_finite() or number < 0 or number > Decimal("1e18"):
                    raise ValueError
                return format(number, "f")
            except (ValueError, InvalidOperation, OverflowError, OSError):
                raise ConfigurationError(lambda: CriteriaTexts.tr("Invalid number or date; enter dates as YYYY-MM-DD.")) from None

        if kind == "identity" and (
            operator != "exact" or not value.isascii() or not value.isdigit()
        ):
            raise ConfigurationError(lambda: CriteriaTexts.tr("Choose the owner or group from the DSM list."))
        low = "*" if operator == "atmost" else bound(value)
        high = (
            bound(end, True)
            if operator == "range"
            else "*" if operator == "atleast" else bound(value, kind == "date")
        )
        low = condition.get("legacy_lower", low)
        high = condition.get("legacy_upper", high)
        if low != "*" and high != "*" and Decimal(low) > Decimal(high):
            raise ConfigurationError(lambda: CriteriaTexts.tr("The start value is greater than the end value."))
        encoded = f"[{low} TO {high}]"
    return {"field": field, "value": encoded}
