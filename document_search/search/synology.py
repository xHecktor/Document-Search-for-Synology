"""Explicit 1.9.0-0900 chooser semantics; legacy operators are unchanged.

Values use API units (bytes / seconds). Display unit conversion belongs to the
editor. Static source evidence does not establish live NAS filter effectiveness.
"""

from datetime import datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import math
from PySide6.QtCore import QObject

from .synology_data import SELECTORS, CHOICES, CATEGORIES, SOURCE_SHA256
from ..errors import ConfigurationError


class SynologyTexts(QObject):
    pass

ORIGINAL = "Original-Synology-Syntax nachgewiesen"
EXTENSION = "Eigene Ähnliche Begriffe, NAS-Wirkung getestet"
UNVERIFIED = "Noch nicht verifiziert"


def operators(field):
    selector = SELECTORS[field]
    if selector == "twindate":
        return ("synology_range",)
    if selector in ("sizefield", "timefield", "twincombo"):
        return ("synology", "synology_greater", "synology_less")
    return ("synology",)


def escape(value):
    # Finder.escapeLucene escapes literal spaces and wildcards as well.
    reserved = '\\+-!():^[]"{}~*?|& '
    return "".join(("\\" if c in reserved else "") + c for c in value)


def numeric(value):
    try:
        number = Decimal(value.replace(",", "."))
        if not number.is_finite() or not 0 <= number <= Decimal("1e18"):
            raise ValueError
        return format(number.normalize(), "f")
    except (InvalidOperation, ValueError):
        raise ConfigurationError(lambda: SynologyTexts.tr("Invalid non-negative Synology number.")) from None


def parse_datetime(value):
    # Python 3.10 fromisoformat does not yet accept the ISO UTC suffix Z.
    return datetime.fromisoformat(
        value[:-1] + "+00:00" if value.endswith("Z") else value
    )


def epoch(value):
    try:
        # An explicit offset makes saved native times independent of the PC's
        # timezone. Naive input is interpreted in the OS local timezone, as Date.
        instant = parse_datetime(value)
        seconds = Decimal(str(instant.timestamp()))
        return str(int(seconds.to_integral_value(rounding=ROUND_HALF_UP)))
    except (ValueError, OverflowError, OSError):
        raise ConfigurationError(
            lambda: SynologyTexts.tr("Enter the Synology point in time as an ISO date with optional time and time zone.")
        ) from None


def encode_native(field, operator, value, end):
    if operator not in operators(field):
        raise ConfigurationError(lambda: SynologyTexts.tr("Original comparison not available for this field."))
    if not value and not end:
        raise ConfigurationError(lambda: SynologyTexts.tr("Enter at least one Synology limit."))
    selector = SELECTORS[field]
    if selector == "twindate":
        low, high = epoch(value) if value else "0", epoch(end) if end else "2147483647"
        if int(low) > int(high):
            raise ConfigurationError(lambda: SynologyTexts.tr("The start is after the end of the period."))
        return dict(field=field, value=f"[{low} TO {high}]")
    if end or not value:
        raise ConfigurationError(lambda: SynologyTexts.tr("This Synology comparison needs exactly one value."))
    if selector == "textfield":
        expression = escape(value)
    elif selector == "combobox":
        if not value.isascii() or not value.isdigit():
            raise ConfigurationError(lambda: SynologyTexts.tr("Choose a numeric DSM user or group ID."))
        expression = value
    elif field == "SYNOMDExtension":
        if value in ("dir", "file"):
            return dict(field="SYNOMDIsDir", value="Y" if value == "dir" else "N")
        if value in CATEGORIES:
            expression = " OR ".join(CATEGORIES[value])
        elif value.startswith("type:") and value[5:]:
            expression = escape(value[5:])
        else:
            raise ConfigurationError(lambda: SynologyTexts.tr("Choose a Synology category or type:extension."))
    elif selector == "combofield":
        if field == "SYNOMDISOSpeed":
            number = numeric(value)
            expression = f"[{number} TO {number}]"
        else:
            if field == "SYNOMDStarRating" and value not in CHOICES[field]:
                raise ConfigurationError(lambda: SynologyTexts.tr("Choose a Synology rating between 1 and 5."))
            expression = "(" + escape(value) + ")"
    elif selector == "twincombo":
        if value not in CHOICES[field]:
            if field == "SYNOMDExposureTimeString" and operator == "synology":
                # Also accept a validated observed duration such as 1/17 sec.
                # Historical choices retain exactly their original wire form.
                from .negation import exposure
                value = '"' + exposure(value) + '"'
            else:
                raise ConfigurationError(lambda: SynologyTexts.tr("Choose a known Synology aperture or exposure value."))
        low = "*" if operator == "synology_less" else value
        high = "*" if operator == "synology_greater" else value
        expression = f"[{low} TO {high}]"
    else:
        number = numeric(value)
        if selector == "numberfield":
            expression = f"[{number} TO {number}]"
        elif operator == "synology":
            # JS computes t/20 first, then floor/ceil. Its fallback of 1 applies
            # ONLY at zero; it is not max(1, t/20).
            t = float(number)
            delta = t / 20 if t > 0 else 1
            expression = (
                f"[{math.floor(t-delta if t > delta else 0)} TO {math.ceil(t+delta)}]"
            )
        elif operator == "synology_greater":
            expression = f"[{number} TO *]"
        else:
            expression = f"[0 TO {number}]"
    return dict(field=field, value=expression)


def input_kind(field, operator, legacy_kind):
    if operator == "is_not" and field in {"SYNOMDAperture", "SYNOMDExposureTimeString", "SYNOMDStarRating", "SYNOMDCodecs"}:
        return "text"
    if not operator.startswith("synology"):
        return legacy_kind
    if SELECTORS[field] == "twindate":
        return "datetime"
    if field == "SYNOMDExtension":
        return "category"
    if field in CHOICES:
        return "text"
    return legacy_kind


def label(field, operator):
    selector = SELECTORS[field]
    if operator == "synology_range":
        return SynologyTexts.tr("Synology: period (points in time)")
    if operator == "synology_greater":
        return SynologyTexts.tr("Synology: greater (limit included)")
    if operator == "synology_less":
        return SynologyTexts.tr("Synology: less (limit included)")
    if selector in ("sizefield", "timefield"):
        return SynologyTexts.tr("Synology: equal (±5 %, rounded)")
    if selector == "textfield":
        return SynologyTexts.tr("Synology: text (escaped literally)")
    return SynologyTexts.tr("Synology: is")


def evidence(operator, effect_confirmed=False, *, field=None):
    same_original = bool(field) and (
        operator == "exact"
        and (SELECTORS[field] == "numberfield" or field == "SYNOMDISOSpeed")
        or operator == "atleast"
        and SELECTORS[field] in {"sizefield", "timefield"}
    )
    return (
        ORIGINAL
        if operator.startswith("synology") or same_original
        else EXTENSION if effect_confirmed else UNVERIFIED
    )
