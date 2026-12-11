"""Field-specific equality complements measured on DSM 90080, 22 Oct 2026.

This is deliberately not a general Lucene NOT wrapper. In particular exposure
time needs a quoted phrase, whereas aperture needs its original text interval.
The workshop knowledge notes record the measured values and limits of that evidence.
"""

import re
from decimal import Decimal

from ..errors import ConfigurationError
from .synology import escape, encode_native
from .synology_data import CHOICES

FIELDS = frozenset({
    "SYNOMDExtension", "SYNOMDOwnerUserID", "SYNOMDOwnerGroupID",
    "SYNOMDCodecs", "SYNOMDAperture", "SYNOMDExposureTimeString", "SYNOMDStarRating",
})


def extensions(value):
    values = re.split(r"[,;\s]+", value.strip())
    values = list(dict.fromkeys(v.removeprefix(".").casefold() for v in values))
    if not 1 <= len(values) <= 50 or any(
        not re.fullmatch(r"[a-z0-9][a-z0-9_+\-]{0,39}", v) or v in {"or", "and", "not"}
        for v in values
    ):
        raise ConfigurationError("Gültige Dateiendungen angeben, zum Beispiel pdf, docx.")
    return values


def exposure(value):
    """A literal duration, with optional historical outer quotes, never syntax."""
    value = value.strip()
    if value.startswith('"') and value.endswith('"'):
        value = value[1:-1]
    match = re.fullmatch(r"([0-9]+(?:\.[0-9]+)?)(?:/([0-9]+))? sec\.", value)
    if not match or Decimal(match[1]) <= 0 or (match[2] and int(match[2]) == 0):
        raise ConfigurationError('Belichtungszeit als Wert eingeben, zum Beispiel 1/17 sec..')
    return value


def positive_value(field, value):
    """Validate literal input and build its positive equality expression."""
    if not isinstance(value, str) or not 1 <= len(value) <= 512 or any(
        ord(c) < 32 or ord(c) == 127 for c in value
    ):
        raise ConfigurationError("Einen gültigen Wert für „ist nicht“ eingeben.")
    if field == "SYNOMDExtension":
        return " OR ".join(escape(v) for v in extensions(value))
    if field in {"SYNOMDOwnerUserID", "SYNOMDOwnerGroupID"}:
        if not re.fullmatch(r"[0-9]{1,10}", value) or int(value) > 4294967295:
            raise ConfigurationError("Besitzer oder Gruppe aus der DSM-Liste auswählen.")
        return encode_native(field, "synology", value, "")["value"]
    if field == "SYNOMDCodecs":
        value = value.strip()
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.+\-]*(?: [a-zA-Z0-9][a-zA-Z0-9_.+\-]*)*", value) or any(
            token.upper() in {"OR", "AND", "NOT"} for token in value.split()
        ):
            raise ConfigurationError("Einen Codec-Wert wählen; Suchausdrücke sind hier nicht erlaubt.")
        if " " in value:
            # Live confirmed only for single codecs (mp3); an escaped space in
            # the complement is untested.
            raise ConfigurationError("„Ist nicht“ beim Codec nur für einen einzelnen Codec, zum Beispiel aac_lc.")
        return encode_native(field, "synology", value, "")["value"]
    if field == "SYNOMDExposureTimeString":
        # Slash is literal inside a quoted Lucene phrase. Never negate [x TO x].
        return '"' + exposure(value) + '"'
    if field in {"SYNOMDAperture", "SYNOMDStarRating"}:
        if value not in CHOICES[field]:
            raise ConfigurationError("Einen gültigen Synology-Blenden- oder Bewertungswert wählen.")
        return encode_native(field, "synology", value, "")["value"]
    raise ConfigurationError("„Ist nicht“ ist für dieses NAS-Feld nicht belegt.")


def encode_not(field, value, end=""):
    if end:
        raise ConfigurationError("„Ist nicht“ benötigt genau einen Wert, keinen Bereich.")
    expression = positive_value(field, value)
    if field in {"SYNOMDOwnerUserID", "SYNOMDOwnerGroupID", "SYNOMDAperture"}:
        return dict(field=field, value="* && !" + expression)
    if field in {"SYNOMDCodecs", "SYNOMDStarRating"}:
        return dict(field=field, value="* && !" + expression)
    return dict(field=field, value="* && !(" + expression + ")")


def complement(condition):
    """Persistable complement of a verified equality; reject other semantics."""
    from .criteria import encode

    encode(condition)  # includes schema, operator and compatibility marker checks
    field, operator, value = (condition[k] for k in ("field", "operator", "value"))
    if field not in FIELDS or condition.get("end"):
        raise ConfigurationError("Gruppenausschluss ist nur für belegte „ist“-Bedingungen möglich.")
    if operator == "is_not":
        positive_value(field, value)
        if field == "SYNOMDExtension":
            target, value = "exact", ", ".join(extensions(value))
        else:
            target = "synology"
            if field == "SYNOMDExposureTimeString":
                value = '"' + exposure(value) + '"'
    else:
        allowed = {"synology"}
        if field == "SYNOMDExtension":
            allowed.add("exact")
            if operator == "synology" and value.startswith("type:"):
                value = value[5:]
            elif operator == "synology":
                raise ConfigurationError("Für den Gruppenausschluss einzelne Dateiendungen statt Kategorien wählen.")
        if field == "SYNOMDStarRating":
            allowed.add("exact")
        if operator not in allowed:
            raise ConfigurationError("Gruppenausschluss benötigt „ist“ oder „ist nicht“; dieser Vergleich ist nicht belegt.")
        positive_value(field, value)
        target = "is_not"
    return dict(field=field, operator=target, value=value, end="")
