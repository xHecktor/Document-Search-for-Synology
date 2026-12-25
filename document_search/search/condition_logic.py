"""Hints for NAS filters that cannot match or change nothing.

Pure functions, no Qt. Only fields with interval meaning are judged (dates,
size, duration, numbers) and only the operators exact, range, atleast and
atmost, plus "in the last N days". Groups with mixed fields, text and
identity fields are never judged: rather no hint than a wrong one.
"""

from datetime import date
from decimal import Decimal, InvalidOperation

from PySide6.QtCore import QObject

from .condition_text import date_name, describe
from .criteria import FIELDS, field_name, relative_range


class ConditionLogicTexts(QObject):
    pass

INTERVAL_KINDS = {"date", "size", "duration", "number"}
OPERATORS = {"exact", "range", "atleast", "atmost"}


def interval(condition, today=None):
    """(low, high) with None for an open end, or None when not judged."""
    if "group" in condition:
        return None
    field, operator = condition.get("field"), condition.get("operator")
    if field not in FIELDS or FIELDS[field][1] not in INTERVAL_KINDS or operator not in OPERATORS:
        return None
    if condition.get("relative_days"):
        try:
            low, high = relative_range(int(condition["relative_days"]), today)
        except (TypeError, ValueError):
            return None
        return low, high
    kind = FIELDS[field][1]
    try:
        value, end = _bound(condition.get("value"), kind), _bound(condition.get("end"), kind)
    except ValueError:
        return None
    spans = {"exact": (value, value), "atleast": (value, None), "atmost": (None, value), "range": (value, end)}
    span = spans[operator]
    return None if span == (None, None) else span


def _bound(text, kind):
    """A limit as a comparable value, ``None`` if empty; ``ValueError`` if it cannot be read."""
    text = str(text or "").strip()
    if not text:
        return None
    if kind == "date":
        return date.fromisoformat(text[:10]).isoformat()
    try:
        return Decimal(text)
    except InvalidOperation:
        raise ValueError from None


def _short(condition, directory=None):
    """ "from 18.10.2026" from "Modified from 18.10.2026"."""
    text = describe(condition, directory)
    field = condition["field"]
    for name in (date_name(field), field_name(field)):
        if name and text.startswith(name + " "):
            return text[len(name) + 1 :]
    return text


def _intersect(a, b):
    low = a[0] if b[0] is None else b[0] if a[0] is None else max(a[0], b[0])
    high = a[1] if b[1] is None else b[1] if a[1] is None else min(a[1], b[1])
    return low, high


def _empty(span):
    return span[0] is not None and span[1] is not None and span[0] > span[1]


def _covers(outer, inner):
    low_ok = outer[0] is None or (inner[0] is not None and outer[0] <= inner[0])
    high_ok = outer[1] is None or (inner[1] is not None and inner[1] <= outer[1])
    return low_ok and high_ok


def redundancy(conditions, today=None, directory=None):
    """Sentences for contradictions and groups without effect, in the interface language."""
    today = today or date.today()
    top = {}  # field -> (intersection, [conditions])
    for condition in conditions:
        span = interval(condition, today)
        if span is None:
            continue
        field = condition["field"]
        if field in top:
            joined, members = top[field]
            top[field] = (_intersect(joined, span), members + [condition])
        else:
            top[field] = (span, [condition])
    hints = [_contradiction(field, members, today, directory)
             for field, (span, members) in top.items() if _empty(span)]
    for condition in conditions:
        if "group" not in condition or condition.get("negated"):
            continue
        plain = _makes_group_useless(condition["group"], top, today)
        if plain:
            reason = (" " + ConditionLogicTexts.tr("and") + " ").join(_short(m, directory) for m in plain)
            hints.append(
                #: %1 lists the conditions that already fulfil the OR group.
                ConditionLogicTexts.tr("The OR group changes nothing: %1 already fulfills it.").replace("%1", reason)
            )
    return hints


def _contradiction(field, members, today, directory):
    spans = [(interval(member, today), member) for member in members]
    low = max((pair for pair in spans if pair[0][0] is not None), key=lambda pair: pair[0][0])[1]
    high = min((pair for pair in spans if pair[0][1] is not None), key=lambda pair: pair[0][1])[1]
    return (
        #: %1 is a field, %2 and %3 are its two conditions.
        ConditionLogicTexts.tr("%1: %2 and %3 exclude each other. The search returns no results.")
        .replace("%1", field_name(field))
        .replace("%2", _short(low, directory))
        .replace("%3", _short(high, directory))
    )


def _makes_group_useless(group, top, today):
    """The plain conditions that already fulfil every member of an OR group of one field, or ``()``."""
    members = [dict(member) for member in group]
    fields = {member.get("field") for member in members}
    if len(fields) != 1:
        return ()
    field = fields.pop()
    spans = [interval(member, today) for member in members]
    if field not in top or any(span is None for span in spans):
        return ()
    outer, plain = top[field]
    if _empty(outer) or not all(_covers(span, outer) for span in spans):
        return ()
    return plain
