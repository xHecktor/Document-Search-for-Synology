"""Hints for NAS filters that cannot match or change nothing (round 3, phase 6).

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
    kind = FIELDS[field][1]
    if condition.get("relative_days"):
        try:
            low, high = relative_range(int(condition["relative_days"]), today)
        except (TypeError, ValueError):
            return None
        return low, high

    def bound(text):
        text = str(text or "").strip()
        if not text:
            return None
        if kind == "date":
            try:
                return date.fromisoformat(text[:10]).isoformat()
            except ValueError:
                raise ValueError from None
        try:
            return Decimal(text)
        except InvalidOperation:
            raise ValueError from None

    try:
        value, end = bound(condition.get("value")), bound(condition.get("end"))
    except ValueError:
        return None
    if operator == "exact":
        return (value, value) if value is not None else None
    if operator == "atleast":
        return (value, None) if value is not None else None
    if operator == "atmost":
        return (None, value) if value is not None else None
    if value is None and end is None:
        return None
    return value, end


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
    hints = []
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
    for field, (span, members) in top.items():
        if _empty(span):
            low = max(
                (m for m in members if interval(m, today)[0] is not None),
                key=lambda m: interval(m, today)[0],
            )
            high = min(
                (m for m in members if interval(m, today)[1] is not None),
                key=lambda m: interval(m, today)[1],
            )
            hints.append(
                #: %1 is a field, %2 and %3 are its two conditions.
                ConditionLogicTexts.tr("%1: %2 and %3 exclude each other. The search returns no results.")
                .replace("%1", field_name(field))
                .replace("%2", _short(low, directory))
                .replace("%3", _short(high, directory))
            )
    for condition in conditions:
        if "group" not in condition or condition.get("negated"):
            continue
        members = [dict(m) for m in condition["group"]]
        fields = {m.get("field") for m in members}
        if len(fields) != 1:
            continue
        field = fields.pop()
        spans = [interval(m, today) for m in members]
        if field not in top or any(s is None for s in spans) or _empty(top[field][0]):
            continue
        outer, plain = top[field]
        if all(_covers(s, outer) for s in spans):
            reason = (" " + ConditionLogicTexts.tr("and") + " ").join(_short(m, directory) for m in plain)
            hints.append(
                #: %1 lists the conditions that already fulfil the OR group.
                ConditionLogicTexts.tr("The OR group changes nothing: %1 already fulfills it.").replace("%1", reason)
            )
    return hints
