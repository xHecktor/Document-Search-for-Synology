"""Typed NAS metadata criteria using Finder's field/value request format."""

from datetime import datetime, time, timedelta, date
from decimal import Decimal, InvalidOperation
from .query import literal
from ..errors import ConfigurationError

# Field identifiers checked against Universal Search 1.9.0-0900.
from .synology import operators as native_operators, encode_native
from .negation import FIELDS as NEGATABLE_FIELDS, encode_not, complement

FIELDS = {
    "SYNOMDFSSize": ("Dateigröße", "size"),
    "SYNOMDExtension": ("Dateityp", "extensions"),
    "SYNOMDFSCreationDate": ("Erstellungsdatum", "date"),
    "SYNOMDContentModificationDate": ("Änderungsdatum", "date"),
    "SYNOMDLastUsedDate": ("Zuletzt verwendet", "date"),
    "SYNOMDOwnerUserID": ("Besitzer", "identity"),
    "SYNOMDOwnerGroupID": ("Gruppe", "identity"),
    "SYNOMDAuthors": ("Autor", "text"),
    "SYNOMDTitle": ("Titel", "text"),
    "SYNOMDAlbum": ("Album", "text"),
    "SYNOMDRecordingYear": ("Jahr der Veröffentlichung", "number"),
    "SYNOMDCreator": ("Programmname", "text"),
    "SYNOMDMusicalGenre": ("Genre", "text"),
    "SYNOMDComposer": ("Komponist", "text"),
    "SYNOMDDurationSecond": ("Dauer (Min.)", "duration"),
    "SYNOMDAudioBitRate": ("Audiobitrate", "number"),
    "SYNOMDAudioSampleRate": ("Audio-Abtastrate", "number"),
    "SYNOMDVideoBitRate": ("Videobitrate", "number"),
    "SYNOMDCodecs": ("Video-/Audiocodec", "text"),
    "SYNOMDDescription": ("Beschreibung", "text"),
    "SYNOMDStarRating": ("Bewertung", "number"),
    "SYNOMDISOSpeed": ("ISO", "number"),
    "SYNOMDAcquisitionMake": ("Kamera", "text"),
    "SYNOMDAcquisitionModel": ("Kameramodell", "text"),
    "SYNOMDExposureTimeString": ("Belichtungszeit", "text"),
    "SYNOMDAperture": ("Blende", "number"),
    "SYNOMDResolutionWidthDPI": ("Breite (px)", "number"),
    "SYNOMDResolutionHeightDPI": ("Höhe (px)", "number"),
}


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
        ("on", "am", "exact"),
        ("between", "zwischen", "range"),
        ("from", "ab", "atleast"),
        ("until", "bis", "atmost"),
        ("last_days", "in den letzten N Tagen", "range"),
    ),
    "approximate": (
        ("about", "ungefähr (±5 %)", "synology"),
        ("between", "zwischen", "range"),
        ("atleast", "mindestens", "atleast"),
        ("atmost", "höchstens", "atmost"),
    ),
    "integer": (
        ("exact", "genau", "exact"),
        ("between", "zwischen", "range"),
        ("atleast", "mindestens", "atleast"),
        ("atmost", "höchstens", "atmost"),
    ),
    # Aperture and exposure are text on the NAS ("f/2.8", "1/125"); live,
    # "kleiner" compared as text. Only "ist" is offered, the rest under "Erweitert".
    "choice": (("is", "ist", "synology"),),
    "text": (
        ("contains", "enthält", "contains"),
        ("is", "ist genau", "synology"),
        ("not", "enthält nicht", "not"),
    ),
    # Like the Synology UI: its categories first, own endings second (round 2, 3.5).
    "extensions": (
        ("category", "ist (Synology-Kategorie)", "synology"),
        ("one_of", "Bestimmte Endungen …", "exact"),
    ),
    "identity": (("is", "ist", "synology"),),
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


def presented_operators(field):
    entries = PRESENTED_OPERATORS[presentation(field)]
    if any(operator == "range" for _, _, operator in entries):
        entries = tuple(item for entry in entries for item in
                        ((entry, ("not_between", "nicht zwischen", "not_between"))
                         if entry[0] == "between" else (entry,)))
    return entries + (
        (("is_not", "ist nicht", "is_not"),) if field in NEGATABLE_FIELDS else ()
    )


def presented_key(condition):
    """Menu entry of a stored condition, or None when only "Erweitert" has it."""
    if condition.get("relative_days"):
        return "last_days"
    for key, label, operator in presented_operators(condition["field"]):
        if operator == condition["operator"] and key != "last_days":
            return key
    return None


# Groups of the "+ Filter" menu (3.3). Every field appears in exactly one group
# apart from "Häufig".
FIELD_GROUPS = (
    (
        "Häufig",
        (
            "SYNOMDContentModificationDate",
            "SYNOMDFSCreationDate",
            "SYNOMDExtension",
            "SYNOMDFSSize",
            "SYNOMDOwnerUserID",
        ),
    ),
    (
        "Datei",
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
        "Dokument",
        ("SYNOMDAuthors", "SYNOMDTitle", "SYNOMDCreator", "SYNOMDDescription"),
    ),
    (
        "Foto",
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
        "Audio/Video",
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
        raise ConfigurationError(f"Eine ODER-Gruppe braucht 2 bis {MAX_GROUP} Bedingungen und ein gültiges Ausschlussflag.")
    members = group_members(condition)
    if any("group" in item for item in members):
        raise ConfigurationError("ODER-Gruppen lassen sich nicht verschachteln.")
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
        raise ConfigurationError("Nach dem Auflösen ausgeschlossener ODER-Gruppen sind höchstens 66 Suchfilter möglich. Bitte Bedingungen entfernen.")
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
            raise ConfigurationError("Ausgeschlossene ODER-Gruppen mit dem Kriterienlisten-Compiler auflösen.")
        clauses = []
        for item in members:
            if "group" in item:
                raise ConfigurationError("ODER-Gruppen lassen sich nicht verschachteln.")
            clause = encode(item)
            if set(clause) == {"compound"}:
                clauses.extend(clause["compound"])
                continue
            if set(clause) != {"field", "value"}:
                raise ConfigurationError("Ungültige Bedingung in der ODER-Gruppe.")
            clauses.append(clause)
        if len(clauses) > MAX_GROUP:
            raise ConfigurationError("Nach dem Auflösen von „nicht zwischen“ sind höchstens acht Alternativen je ODER-Gruppe möglich.")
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
        raise ConfigurationError("Ungültige NAS-Metadatenbedingung.")
    field, operator, value, end = (
        condition[k] for k in ("field", "operator", "value", "end")
    )
    kind = FIELDS[field][1]
    if operator not in operators_for(field):
        raise ConfigurationError("Vergleich für dieses NAS-Feld nicht implementiert.")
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
            raise ConfigurationError("Ungültige historische Datumsgrenze.")
    for key in ("display_unit", "display_unit_end"):
        if key in condition and (
            kind != "size"
            or not isinstance(condition[key], str)
            or condition[key] not in {"1", "1024", "1048576", "1073741824"}
        ):
            raise ConfigurationError("Ungültige Anzeigeeinheit.")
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
            raise ConfigurationError("Ungültige Angabe „in den letzten N Tagen“.")
        value, end = relative_range(int(days))
    if operator == "is_not":
        return encode_not(field, value, end)
    if operator == "not_between":
        from .range_exclusion import encode_outside
        return encode_outside(field, value, end)
    if operator.startswith("synology"):
        if any(k in condition for k in ("legacy_lower", "legacy_upper")):
            raise ConfigurationError(
                "Historische Grenzen gehören nur zum gespeicherten Altvergleich."
            )
        return encode_native(field, operator, value, end)
    if not value.strip() and not end.strip():
        raise ConfigurationError(
            "Mindestens einen Wert für die Suchfilter eingeben."
        )
    if kind == "extensions":
        import re

        values = [
            v.strip().lstrip(".").casefold()
            for v in re.split(r"[,;\s]+", value)
            if v.strip()
        ]
        if not values or len(values) > 50 or operator != "exact" or end:
            raise ConfigurationError(
                "Dateiendungen als kommagetrennte Mehrfachauswahl eingeben."
            )
        encoded = " OR ".join(literal(v) for v in values)
    elif kind == "text":
        if operator not in {"contains", "exact", "not"} or end or not value.strip():
            raise ConfigurationError("Textbedingungen benötigen einen Suchwert.")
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
            raise ConfigurationError(
                "Zahlen und Datum benötigen einen Wert oder einen Bereich."
            )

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
                raise ConfigurationError(
                    "Zahl oder Datum ungültig; Datum als JJJJ-MM-TT eingeben."
                ) from None

        if kind == "identity" and (
            operator != "exact" or not value.isascii() or not value.isdigit()
        ):
            raise ConfigurationError(
                "Besitzer oder Gruppe aus der DSM-Liste auswählen."
            )
        low = "*" if operator == "atmost" else bound(value)
        high = (
            bound(end, True)
            if operator == "range"
            else "*" if operator == "atleast" else bound(value, kind == "date")
        )
        low = condition.get("legacy_lower", low)
        high = condition.get("legacy_upper", high)
        if low != "*" and high != "*" and Decimal(low) > Decimal(high):
            raise ConfigurationError("Der Anfangswert liegt über dem Endwert.")
        encoded = f"[{low} TO {high}]"
    return {"field": field, "value": encoded}
