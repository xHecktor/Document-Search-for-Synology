"""Local re-implementation of NAS filter semantics on already loaded metadata.

Used by the live filter validation (which checked it against the NAS: 69
combinations without contradiction on 16.10.2026) and by the UI's fast path
for narrowing a completely loaded result set. Works only on values in RAM;
never reads files and builds no index.
"""

from datetime import datetime
from decimal import Decimal, InvalidOperation
import re

from .criteria import FIELDS


def metadata(row, field):
    value = row.get(field)
    if value is None or type(value) is bool or value == "" or value == []:
        raise ValueError
    kind = FIELDS[field][1]
    if kind in ("text", "extensions") or (
        field == "SYNOMDAperture" and isinstance(value, str) and value.startswith("f/")
    ):
        values = value if isinstance(value, list) else [value]
        if not values or any(
            not isinstance(v, str) or not v.strip() or len(v) > 512 for v in values
        ):
            raise ValueError
        if kind == "extensions":
            values = [v.casefold().lstrip(".") for v in values]
            if any(not re.fullmatch(r"[\w+-]{1,40}", v) for v in values):
                raise ValueError
        return tuple(values)
    if isinstance(value, (dict, list)):
        raise ValueError
    try:
        number = Decimal(str(value).replace(",", "."))
    except InvalidOperation:
        raise ValueError from None
    if not number.is_finite() or not 0 <= number <= Decimal("1e18"):
        raise ValueError
    if kind == "identity" and (
        number != number.to_integral_value()
        or not str(value).isascii()
        or not str(value).isdigit()
    ):
        raise ValueError
    if kind == "date":
        # Only epoch seconds, never silently reinterpret milliseconds or strings.
        if number > Decimal("32503680000"):
            raise ValueError
        datetime.fromtimestamp(float(number))
    return number


def matches(clause, value, kind):
    expression = clause["value"]
    if expression.startswith("[") and clause["field"] in {
        "SYNOMDAperture",
        "SYNOMDExposureTimeString",
    }:
        low, high = expression[1:-1].split(" TO ")

        def photo_number(text):
            from fractions import Fraction

            text = text.strip('"').removesuffix(" sec.")
            return Fraction(text.removeprefix("f/"))

        return any(
            (low == "*" or photo_number(v) >= photo_number(low))
            and (high == "*" or photo_number(v) <= photo_number(high))
            for v in (value if isinstance(value, tuple) else ("f/" + str(value),))
        )
    if kind not in ("text", "extensions"):
        if not expression.startswith("["):
            return value == Decimal(expression.strip("()"))
        low, high = expression[1:-1].split(" TO ")
        return (low == "*" or value >= Decimal(low)) and (
            high == "*" or value <= Decimal(high)
        )
    if expression.startswith("(") and expression.endswith(")"):
        expression = expression[1:-1]
    if expression.startswith("* && !"):
        expression = expression[len("* && "):]
    excluded = expression.startswith("!")
    expression = expression[1:] if excluded else expression
    if expression.startswith('"') and expression.endswith('"'):
        expression = expression[1:-1]
    elif len(expression) > 1 and expression.startswith("*") and expression.endswith("*"):
        # "*wert*" for fields stored as one term (criteria.WILDCARD_CONTAINS).
        expression = expression[1:-1]
    expression = re.sub(r"\\(.)", r"\1", expression).casefold()
    found = any(
        (
            expression == v.casefold()
            if kind == "extensions"
            else expression in v.casefold()
        )
        for v in value
    )
    return not found if excluded else found


# ----- Fast path for the UI (brief 0.12.0, 3.6) -----------------------------

_BASE_FIELDS = {
    "SYNOMDExtension": "extension",
    "SYNOMDFSSize": "size",
    "SYNOMDContentModificationDate": "modified",
}


def _labels():
    from .models import META_FIELDS

    return {label: field for field, label in META_FIELDS.items()}


def evaluable_fields():
    """Fields the NAS returns with every hit (api.client.FIELDS)."""
    from .models import META_FIELDS

    return (set(_BASE_FIELDS) | set(META_FIELDS)) & set(FIELDS)


def hit_value(hit, field):
    """Value as ``metadata`` reads it, or ``None`` when the hit has none."""
    if field in _BASE_FIELDS:
        raw = getattr(hit, _BASE_FIELDS[field])
    else:
        label = next((l for l, f in _labels().items() if f == field), None)
        raw = next((v for l, v in hit.metadata if l == label), None)
    try:
        return metadata({field: raw}, field)
    except (ValueError, InvalidOperation, OverflowError, OSError, TypeError):
        return None


def _clause_matches(clause, value, kind):
    expression = clause["value"]
    # "ist eines von": the encoder joins single values with OR; each part is a
    # clause matches() already covers.
    if kind == "extensions" and " OR " in expression:
        return any(
            matches(dict(clause, value=part), value, kind)
            for part in expression.split(" OR ")
        )
    return matches(clause, value, kind)


def condition_predicate(condition, status_table=None):
    """Callable(hit) -> bool, or ``None`` when not exactly evaluable here."""
    from .criteria import encode
    from .operator_status import CONFIRMED, status

    if "group" in condition:
        if condition.get("negated"):
            return None  # Missing metadata and complements must be decided by DSM.
        members = [condition_predicate(dict(m), status_table) for m in condition["group"]]
        if any(member is None for member in members):
            return None
        return lambda hit: any(member(hit) for member in members)
    field = condition.get("field")
    if (
        field not in evaluable_fields()
        or status(field, condition.get("operator"), status_table) != CONFIRMED
    ):
        return None
    try:
        clause = encode(condition)
    except Exception:
        return None
    kind = FIELDS[field][1]
    if clause["field"] == "SYNOMDIsDir":
        directory = clause["value"] == "Y"
        return lambda hit: hit.is_dir == directory
    if clause["field"] != field or clause["value"].startswith(("!", "* && !")):
        # Exclusions: a hit without the value is undecidable locally.
        return None

    def predicate(hit):
        value = hit_value(hit, field)
        if value is None:
            return False
        try:
            return _clause_matches(clause, value, kind)
        except (ValueError, InvalidOperation, ZeroDivisionError, TypeError):
            return False

    return predicate


def _interval(condition):
    from .criteria import encode

    try:
        value = encode(condition)["value"]
    except Exception:
        return None
    match = re.fullmatch(r"\[(\S+) TO (\S+)\]", value)
    if not match:
        return None
    low, high = match.groups()
    try:
        return (
            Decimal("-1") if low == "*" else Decimal(low),
            Decimal("1e30") if high == "*" else Decimal(high),
        )
    except InvalidOperation:
        return None


def narrowing(old, new):
    """Conditions to apply locally when ``new`` only narrows ``old``, else None.

    Narrower means: the same words, mode and options; every old condition is
    still there or replaced by a range inside its old range on the same field;
    the hit type only goes from "all" to files or folders.
    """
    same = (
        "text",
        "mode",
        "syntax",
        "expand",
        "exact_terms",
        "content_all",
        "content_any",
        "content_none",
        "content_phrase",
        "extensions",
        "min_kb",
        "max_kb",
        "date_from",
        "date_to",
    )
    if any(getattr(old, key) != getattr(new, key) for key in same):
        return None
    delta = []
    if old.kind != new.kind:
        if old.kind != "all":
            return None
        delta.append(
            dict(
                field="SYNOMDExtension",
                operator="synology",
                value="dir" if new.kind == "directories" else "file",
                end="",
            )
        )
    remaining = [dict(item) for item in new.extra_criteria]
    for frozen in old.extra_criteria:
        condition = dict(frozen)
        if condition in remaining:
            remaining.remove(condition)
            continue
        if "group" in condition:
            return None  # a removed or changed OR group widens or regroups
        before = _interval(condition)
        replacement = next(
            (
                c
                for c in remaining
                if c.get("field") == condition["field"]
                and before
                and _interval(c)
                and before[0] <= _interval(c)[0]
                and _interval(c)[1] <= before[1]
            ),
            None,
        )
        if replacement is None:
            return None
        remaining.remove(replacement)
        delta.append(replacement)
    if any("group" in c for c in remaining):
        return None  # a new OR group: always ask the NAS (brief round 2, R2)
    return delta + remaining


def local_filter(conditions, status_table=None):
    """One predicate for all conditions, or None if any is not evaluable."""
    predicates = []
    for condition in conditions:
        predicate = condition_predicate(condition, status_table)
        if predicate is None:
            return None
        predicates.append(predicate)
    return lambda hit: all(p(hit) for p in predicates)
