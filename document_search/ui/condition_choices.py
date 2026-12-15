"""Comparisons offered per field and their labels in the interface language.

Split from ``condition_row`` (task 43 D1) so the row module stays within its size limit.
"""

from PySide6.QtCore import QObject

from ..search import operator_status
from ..search.criteria import FIELDS, operators_for, presented_operators
from ..search.synology import label as native_label


FREQUENT = (
    "SYNOMDContentModificationDate",
    "SYNOMDFSCreationDate",
    "SYNOMDExtension",
    "SYNOMDFSSize",
    "SYNOMDOwnerUserID",
)
LAST_DAYS = "last_days"


class ConditionChoiceTexts(QObject):
    pass


def timed_label():
    """Comparison of a stored date range with time of day."""
    return ConditionChoiceTexts.tr("between (with time)")


RANGES = {"range", "synology_range", "not_between"}
# Labels of the application's own comparisons per value kind; called when shown.
OWN_LABELS = {
    "text": {
        "contains": lambda: ConditionChoiceTexts.tr("Contains"),
        "exact": lambda: ConditionChoiceTexts.tr("Phrase (no field equality)"),
        "not": lambda: ConditionChoiceTexts.tr("Does not contain"),
    },
    "extensions": {"exact": lambda: ConditionChoiceTexts.tr("Is one of")},
    "identity": {"exact": lambda: ConditionChoiceTexts.tr("Is (own encoding)")},
}
# Separator entry of operator_choices(); a combo shows it as a line.
SEPARATOR = (None, None, None)


def own_label(kind, operator):
    if operator == "is_not":
        return ConditionChoiceTexts.tr("Is not")
    if kind in OWN_LABELS:
        label = OWN_LABELS[kind].get(operator)
        return label() if label else operator
    if kind == "date":
        return {
            "exact": lambda: ConditionChoiceTexts.tr("On this day"),
            "range": lambda: ConditionChoiceTexts.tr("Period"),
            "not_between": lambda: ConditionChoiceTexts.tr("Not between"),
            #: Date comparison: on or after the date.
            "atleast": lambda: ConditionChoiceTexts.tr("From", "date"),
            #: Date comparison: on or before the date.
            "atmost": lambda: ConditionChoiceTexts.tr("Until", "date"),
        }[operator]()
    return {
        "exact": lambda: ConditionChoiceTexts.tr("Is"),
        "range": lambda: ConditionChoiceTexts.tr("Range"),
        "not_between": lambda: ConditionChoiceTexts.tr("Not between"),
        "atleast": lambda: ConditionChoiceTexts.tr("At least"),
        "atmost": lambda: ConditionChoiceTexts.tr("At most"),
    }[operator]()


def default_condition(field=FREQUENT[0], operator="atleast"):
    return dict(field=field, operator=operator, value="", end="")


def operator_choices(field, current=None, keep=(), technical=False):
    """(label, data, status) in menu order.

    First the meanings of the field. After a ``SEPARATOR`` only what a stored
    condition already uses ("Stored: …"), or with ``technical`` every
    variant that is not refuted (diagnosis and tests; no visible switch).
    ``data`` is the encoder operator, or LAST_DAYS for "in the last N days".
    Date ranges with time are reached through "with time" under "between".
    """
    kind = FIELDS[field][1]
    choices, extra, seen = [], [], set()
    for key, label, operator in presented_operators(field):
        data = LAST_DAYS if key == LAST_DAYS else operator
        choices.append((label, data))
        seen.add(data)
    for operator in operators_for(field):
        stored = operator == current or operator in keep
        if kind == "date" and operator == "synology_range":
            if operator == current:
                choices.append((timed_label(), operator))
                seen.add(operator)
            continue
        if operator in seen or not (technical or stored):
            continue
        if not stored and operator_status.status(field, operator) == operator_status.REFUTED:
            continue
        label = (
            native_label(field, operator)
            if operator.startswith("synology")
            else own_label(kind, operator)
        )
        prefix = (
            #: Comparison that only a stored search uses; %1 is its name.
            ConditionChoiceTexts.tr("Stored: %1") if stored
            #: Comparison offered for diagnosis only; %1 is its name.
            else ConditionChoiceTexts.tr("Technical: %1")
        )
        extra.append((prefix.replace("%1", label), operator))
        seen.add(operator)
    result = [
        (label, data, operator_status.status(field, "range" if data == LAST_DAYS else data))
        for label, data in choices
    ]
    if extra:
        result.append(SEPARATOR)
        result += [(label, data, operator_status.status(field, data)) for label, data in extra]
    return result
