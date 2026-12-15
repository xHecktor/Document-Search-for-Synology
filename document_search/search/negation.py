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
from PySide6.QtCore import QObject


class NegationTexts(QObject):
    pass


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
        raise ConfigurationError(lambda: NegationTexts.tr("Enter valid file extensions, for example pdf, docx."))
    return values


def exposure(value):
    """A literal duration, with optional historical outer quotes, never syntax."""
    value = value.strip()
    if value.startswith('"') and value.endswith('"'):
        value = value[1:-1]
    match = re.fullmatch(r"([0-9]+(?:\.[0-9]+)?)(?:/([0-9]+))? sec\.", value)
    if not match or Decimal(match[1]) <= 0 or (match[2] and int(match[2]) == 0):
        raise ConfigurationError(lambda: NegationTexts.tr("Enter the exposure time as a value, for example 1/17 sec.."))
    return value


def positive_value(field, value):
    """Validate literal input and build its positive equality expression."""
    if not isinstance(value, str) or not 1 <= len(value) <= 512 or any(
        ord(c) < 32 or ord(c) == 127 for c in value
    ):
        raise ConfigurationError(lambda: NegationTexts.tr("Enter a valid value for “is not”."))
    if field == "SYNOMDExtension":
        return " OR ".join(escape(v) for v in extensions(value))
    if field in {"SYNOMDOwnerUserID", "SYNOMDOwnerGroupID"}:
        if not re.fullmatch(r"[0-9]{1,10}", value) or int(value) > 4294967295:
            raise ConfigurationError(lambda: NegationTexts.tr("Choose an owner or group from the DSM list."))
        return encode_native(field, "synology", value, "")["value"]
    if field == "SYNOMDCodecs":
        value = value.strip()
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.+\-]*(?: [a-zA-Z0-9][a-zA-Z0-9_.+\-]*)*", value) or any(
            token.upper() in {"OR", "AND", "NOT"} for token in value.split()
        ):
            raise ConfigurationError(lambda: NegationTexts.tr("Choose a codec value; search expressions are not allowed here."))
        if " " in value:
            # Live confirmed only for single codecs (mp3); an escaped space in
            # the complement is untested.
            raise ConfigurationError(lambda: NegationTexts.tr("“Is not” for the codec only works with a single codec, for example aac_lc."))
        return encode_native(field, "synology", value, "")["value"]
    if field == "SYNOMDExposureTimeString":
        # Slash is literal inside a quoted Lucene phrase. Never negate [x TO x].
        return '"' + exposure(value) + '"'
    if field in {"SYNOMDAperture", "SYNOMDStarRating"}:
        if value not in CHOICES[field]:
            raise ConfigurationError(lambda: NegationTexts.tr("Choose a valid Synology aperture or rating value."))
        return encode_native(field, "synology", value, "")["value"]
    raise ConfigurationError(lambda: NegationTexts.tr("“Is not” is not confirmed for this NAS field."))


def encode_not(field, value, end=""):
    if end:
        raise ConfigurationError(lambda: NegationTexts.tr("“Is not” needs exactly one value, no range."))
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
        raise ConfigurationError(lambda: NegationTexts.tr("Excluding a group is only possible for confirmed “is” conditions."))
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
                raise ConfigurationError(lambda: NegationTexts.tr("To exclude a group, choose single file extensions instead of categories."))
        if field == "SYNOMDStarRating":
            allowed.add("exact")
        if operator not in allowed:
            raise ConfigurationError(lambda: NegationTexts.tr("Excluding a group needs “is” or “is not”; this comparison is not confirmed."))
        positive_value(field, value)
        target = "is_not"
    return dict(field=field, operator=target, value=value, end="")
