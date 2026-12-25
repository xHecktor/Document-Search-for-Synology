"""Plain-language labels for NAS conditions; one source for chips and summary."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation

from PySide6.QtCore import QObject

from ..formatting import date_text, datetime_text, number
from .criteria import FIELDS, field_name, presented_key, presented_operators
from .synology import label as native_label


class ConditionTexts(QObject):
    pass


# Short names of the date fields in sentences ("Modified from …"); called when shown.
DATE_NAMES = {
    "SYNOMDContentModificationDate": lambda: ConditionTexts.tr("Modified"),
    "SYNOMDFSCreationDate": lambda: ConditionTexts.tr("Created"),
    "SYNOMDLastUsedDate": lambda: ConditionTexts.tr("Last used"),
}
UNITS = ((1024**3, "GiB"), (1024**2, "MiB"), (1024, "KiB"), (1, "Bytes"))
# Labels of comparisons that only older saved searches or "Technical" use; called when shown.
OWN_LABELS = {
    "exact": lambda: ConditionTexts.tr("exactly"),
    "range": lambda: ConditionTexts.tr("between"),
    "not_between": lambda: ConditionTexts.tr("not between"),
    "atleast": lambda: ConditionTexts.tr("at least"),
    "atmost": lambda: ConditionTexts.tr("at most"),
    "contains": lambda: ConditionTexts.tr("contains"),
    "not": lambda: ConditionTexts.tr("does not contain"),
}
# Synology's own file type categories; called when shown.
SYNOLOGY_NAMES = {
    "document": lambda: ConditionTexts.tr("Document"),
    "image": lambda: ConditionTexts.tr("Image"),
    "audio": lambda: ConditionTexts.tr("Audio"),
    "video": lambda: ConditionTexts.tr("Video"),
}


def date_name(field):
    """Short name of a field in sentences: "Modified" for the modification date."""
    name = DATE_NAMES.get(field)
    return name() if name else field_name(field)


def synology_name(category):
    name = SYNOLOGY_NAMES.get(category)
    return name() if name else category


@dataclass(frozen=True)
class SummaryItem:
    """One active NAS condition. ``key`` names its place in ``NasQuery``."""

    key: str
    text: str
    index: int = -1
    editable: bool = True
    tooltip: str = ""
    # An OR group of conditions; it can be ungrouped but not joined into another group.
    group: bool = False


def _number(text):
    try:
        return Decimal(text)
    except (InvalidOperation, TypeError):
        return None


def _size(text, unit=None):
    amount = _number(text)
    if amount is None:
        return text
    power, name = next(
        (
            (p, n)
            for p, n in UNITS
            if (unit and p == int(unit)) or (not unit and amount >= p)
        ),
        (1, "Bytes"),
    )
    value = amount / power
    #: Unit of a file size; the other units are GiB, MiB and KiB in every language.
    name = ConditionTexts.tr("Bytes") if name == "Bytes" else name
    return f"{number(value, None, grouping=False, trim=True)} {name}"


def _value(condition, text, unit_key):
    field, operator = condition["field"], condition["operator"]
    kind = FIELDS[field][1]
    if not text:
        return ""
    if kind == "date" and operator != "synology_range" and "T" not in text:
        try:
            return date_text(date.fromisoformat(text))
        except ValueError:
            return text
    if operator == "synology_range" or kind == "date" and "T" in text:
        from .synology import parse_datetime

        try:
            moment = parse_datetime(text)
        except ValueError:
            return text
        return datetime_text(moment)
    if kind == "size":
        return _size(text, condition.get(unit_key))
    if kind in {"number", "duration"}:
        amount = _number(text)
        if amount is None:
            return text
        if kind == "duration":
            return f"{number(amount / 60, None, grouping=False, trim=True)} min"
        return number(amount, None, grouping=False, trim=True)
    return text


def category_name(value):
    """ "Document (Synology, 670 extensions)" for Synology's own categories, without the field."""
    from .synology_data import CATEGORIES

    if value in CATEGORIES:
        return ConditionTexts.tr("%1 (Synology, %n extension(s))", "", len(CATEGORIES[value])).replace(
            "%1", synology_name(value))
    if value in ("dir", "file"):
        return ConditionTexts.tr("Folders only (Synology)") if value == "dir" else ConditionTexts.tr("Files only (Synology)")
    if value.startswith("type:"):
        return ConditionTexts.tr("Extension: %1 (Synology)").replace("%1", value[5:])
    return value


def category_text(value):
    """ "File type: Document (Synology, 670 extensions)" for Synology's own categories."""
    from .synology_data import CATEGORIES

    if value in CATEGORIES or not (value in ("dir", "file") or value.startswith("type:")):
        return ConditionTexts.tr("File type: %1").replace("%1", category_name(value))
    return category_name(value)


def category_tooltip(value, limit=30):
    from .synology_data import CATEGORIES
    from .facets import synology_gaps

    endings = CATEGORIES.get(value)
    if not endings:
        return ""
    shown = ", ".join(endings[:limit])
    if len(endings) > limit:
        shown = ConditionTexts.tr("%1 … more").replace("%1", shown)
    text = ConditionTexts.tr("Synology's list (%n extension(s)): %1", "", len(endings)).replace("%1", shown)
    gaps = synology_gaps(value)
    if gaps:
        text += "\n" + gap_sentence(gaps, value)
    return text


def gap_sentence(gaps, category):
    """ "heic, svg and webp do not count as Image at Synology." """
    return ConditionTexts.tr("%1 do not count as %2 at Synology.").replace(
        "%2", synology_name(category)).replace("%1", _join(list(gaps)))


def condition_tooltip(condition):
    members = condition.get("group") or [condition]
    tips = [
        category_tooltip(m["value"])
        for m in members
        if m.get("field") == "SYNOMDExtension" and m.get("operator") == "synology"
    ]
    return "\n".join(t for t in tips if t)


def _identity_name(field, identifier, directory):
    entries = (directory or {}).get("users" if field == "SYNOMDOwnerUserID" else "groups", ())
    name = next((name for name, known in entries if str(known) == identifier), None)
    return ConditionTexts.tr("stored ID %1").replace("%1", identifier) if name is None else name


def _range_text(field, operator, value, end):
    name = date_name(field)
    is_date = FIELDS[field][1] == "date"
    if value and end:
        if operator == "not_between":
            text = ConditionTexts.tr("%1 not between %2 and %3").replace("%1", field_name(field))
        else:
            text = ConditionTexts.tr("%1 between %2 and %3").replace("%1", name)
        text = text.replace("%3", end).replace("%2", value)
    elif value:
        text = (ConditionTexts.tr("%1 from %2", "date") if is_date
                else ConditionTexts.tr("%1 at least %2")).replace("%2", value).replace("%1", name)
    else:
        text = (ConditionTexts.tr("%1 until %2") if is_date
                else ConditionTexts.tr("%1 at most %2")).replace("%2", end).replace("%1", name)
    if operator == "synology_range":
        text = ConditionTexts.tr("%1 (points in time)").replace("%1", text)
    return text


def _unlisted_label(field, operator):
    if operator.startswith("synology"):
        return native_label(field, operator)
    if operator == "exact" and FIELDS[field][1] == "text":
        #: Comparison of older saved searches: the words as one phrase.
        return ConditionTexts.tr("Phrase")
    return OWN_LABELS[operator]() if operator in OWN_LABELS else operator


def describe(condition, directory=None):
    if "group" in condition:
        members = " · ".join(describe(dict(m), directory) for m in condition["group"])
        return (ConditionTexts.tr("Exclude OR group: %1") if condition.get("negated")
                else ConditionTexts.tr("one of: %1")).replace("%1", members)
    field, operator = condition["field"], condition["operator"]
    kind = FIELDS[field][1]
    name = date_name(field)
    value = _value(condition, condition["value"], "display_unit")
    end = _value(condition, condition["end"], "display_unit_end")
    if kind == "identity":
        value = _identity_name(field, condition["value"], directory)
    if kind == "extensions" and operator == "exact":
        values = [v.strip().lstrip(".") for v in condition["value"].replace(";", ",").split(",")]
        # Own list, never named like a Synology category.
        return ConditionTexts.tr("Extension: %1").replace("%1", ", ".join(v for v in values if v))
    if kind == "extensions" and operator == "synology":
        return category_text(condition["value"])
    key = presented_key(condition)
    if key == "last_days":
        return ConditionTexts.tr("%1 in the last %Ln day(s)", "", int(condition["relative_days"])).replace("%1", name)
    if operator in ("range", "synology_range", "not_between"):
        text = _range_text(field, operator, value, end)
        legacy = condition.get("legacy_lower") or condition.get("legacy_upper")
        return ConditionTexts.tr("%1 (legacy)").replace("%1", text) if legacy else text
    label = next((label for presented, label, _ in presented_operators(field) if presented == key), None)
    if label is None:
        # Only reachable under "Advanced" or from older saved searches.
        label = _unlisted_label(field, operator)
        return ConditionTexts.tr("%1: %2 %3").replace("%3", value).replace("%2", label).replace("%1", name)
    # "about (±5 %)" in menus, "about" on the chip; the tooltip explains it.
    return ConditionTexts.tr("%1 %2 %3", "field, comparison, value").replace("%3", value).replace(
        "%2", label.split(" (")[0]).replace("%1", name)


# ----- One sentence for text and filters ------------------------------------

def mode_words():
    return {
        "all": ConditionTexts.tr("in name or content"),
        "name": ConditionTexts.tr("in the filename"),
        "content": ConditionTexts.tr("in the content"),
    }


def kind_words():
    return {"all": ConditionTexts.tr("files and folders"), "files": ConditionTexts.tr("files"),
            "directories": ConditionTexts.tr("folders")}


def _join(parts, last=None):
    """ "A, B and C"; ``last`` replaces the final conjunction."""
    parts = [p for p in parts if p]
    if len(parts) <= 1:
        return "".join(parts)
    if last is None:
        return ConditionTexts.tr("%1 and %2", "list").replace("%2", parts[-1]).replace("%1", ", ".join(parts[:-1]))
    return ", ".join(parts[:-1]) + f" {last} " + parts[-1]


def condition_sentence(condition, directory=None):
    """One condition as a sentence part; an OR group reads "(A or B)"."""
    if "group" in condition:
        members = [_plain(describe(dict(m), directory)) for m in condition["group"]]
        text = "(" + (" " + ConditionTexts.tr("or") + " ").join(members) + ")"
        return ConditionTexts.tr("NOT %1").replace("%1", text) if condition.get("negated") else text
    return _plain(describe(condition, directory))


def _plain(text):
    # Chips write "Extension: pdf"; a sentence reads "Extension pdf".
    return text.replace(": ", " ", 1)


def describe_conditions(conditions, directory=None):
    """Filters only, AND-joined: "A, B and (C or D)"."""
    return _join([condition_sentence(dict(c), directory) for c in conditions])


def reading_words():
    return {"and": ConditionTexts.tr("and"), "or": ConditionTexts.tr("or"),
            "not": ConditionTexts.tr("without"), "required": ""}


def describe_text(segments):
    """Search words as quoted terms with "and", "or", "without"; dates separately."""
    from .interpretation import describe as reading

    joined = lambda term: ConditionTexts.tr("%1 (as one term)").replace("%1", term)
    parts, dates = [], []
    for value, role in reading(segments, joined_term=joined):
        if role == "term":
            parts.append(value if value.startswith('"') else ConditionTexts.tr("“%1”").replace("%1", value))
        elif role == "date":
            dates.append(value.split(" → ")[0])
        else:
            parts.append(value)
    text = " ".join(parts).replace("( ", "(").replace(" )", ")")
    return text, dates


def describe_query(query, segments=None, directory=None):
    """"Searching for: …" for search text and every NAS filter in their real logic.

    ``segments`` come from ``interpretation.interpret(query.text)``; the filter
    parts from ``query.summary_items()``. The chips stay the controls, this
    sentence is the check. It is never shortened.
    """
    from .interpretation import interpret
    from .nas_query import thaw

    if segments is None:
        segments = interpret(query.text, syntax=query.syntax)
    text, dates = describe_text(segments)
    for word, _terms in getattr(query, 'word_terms', ()):
        extra = query.word_additions(word)
        if extra:
            # The keys are in lower case; the sentence shows the word as in the field ("Rechnung").
            import re
            quoted = re.escape(ConditionTexts.tr("“%1”")).replace(re.escape("%1"), f"({re.escape(word)})")
            addition = ConditionTexts.tr("%1 (or %2)").replace("%2", ", ".join(extra))
            text = re.sub(quoted, lambda found: addition.replace("%1", ConditionTexts.tr("“%1”").replace("%1", found[1])),
                          text, count=1, flags=re.IGNORECASE)
    kinds = kind_words()
    sentence = kinds.get(query.kind, kinds["all"])
    if text:
        modes = mode_words()
        sentence = ConditionTexts.tr("%1 with %2 %3").replace("%3", modes.get(query.mode, modes["all"])).replace(
            "%2", text).replace("%1", sentence)
    parts = []
    for date in dates:
        parts.append(ConditionTexts.tr("%1 as a date filter (modification, creation, use or filename)").replace("%1", date))
    for item in query.summary_items(directory):
        if item.key == "kind":
            continue
        if item.key == "criterion":
            parts.append(condition_sentence(thaw(query.extra_criteria[item.index]), directory))
        else:
            parts.append(item.text)
    if parts:
        joined = _join(parts)
        sentence = (sentence + ", " + joined if text
                    else ConditionTexts.tr("%1 with %2").replace("%2", joined).replace("%1", sentence))
    return ConditionTexts.tr("Searching for: %1.").replace("%1", sentence)
