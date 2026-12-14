"""Plain-language labels for NAS conditions; one source for chips and summary."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation

from .criteria import FIELDS, presented_key, presented_operators
from .synology import label as native_label

DATE_NAMES = {
    "SYNOMDContentModificationDate": "Geändert",
    "SYNOMDFSCreationDate": "Erstellt",
    "SYNOMDLastUsedDate": "Zuletzt verwendet",
}
UNITS = ((1024**3, "GiB"), (1024**2, "MiB"), (1024, "KiB"), (1, "Bytes"))
OWN_LABELS = {
    "exact": "genau",
    "range": "zwischen",
    "not_between": "nicht zwischen",
    "atleast": "mindestens",
    "atmost": "höchstens",
    "contains": "enthält",
    "not": "enthält nicht",
}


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
    number = _number(text)
    if number is None:
        return text
    power, name = next(
        (
            (p, n)
            for p, n in UNITS
            if (unit and p == int(unit)) or (not unit and number >= p)
        ),
        (1, "Bytes"),
    )
    value = (number / power).normalize()
    return format(value, "f").replace(".", ",") + " " + name


def _value(condition, text, unit_key):
    field, operator = condition["field"], condition["operator"]
    kind = FIELDS[field][1]
    if not text:
        return ""
    if kind == "date" and operator != "synology_range" and "T" not in text:
        try:
            return date.fromisoformat(text).strftime("%d.%m.%Y")
        except ValueError:
            return text
    if operator == "synology_range" or kind == "date" and "T" in text:
        from .synology import parse_datetime

        try:
            return parse_datetime(text).strftime("%d.%m.%Y %H:%M")
        except ValueError:
            return text
    if kind == "size":
        return _size(text, condition.get(unit_key))
    if kind == "duration":
        number = _number(text)
        return text if number is None else format((number / 60).normalize(), "f") + " min"
    return text


def category_text(value):
    """ "Dateityp: Dokument (Synology, 670 Endungen)" for Synology's own categories."""
    from .facets import SYNOLOGY_NAMES
    from .synology_data import CATEGORIES

    if value in CATEGORIES:
        return (
            f"Dateityp: {SYNOLOGY_NAMES.get(value, value)} "
            f"(Synology, {len(CATEGORIES[value])} Endungen)"
        )
    if value in ("dir", "file"):
        return "Nur Ordner (Synology)" if value == "dir" else "Nur Dateien (Synology)"
    if value.startswith("type:"):
        return f"Endung: {value[5:]} (Synology)"
    return f"Dateityp: {value}"


def category_tooltip(value, limit=30):
    from .synology_data import CATEGORIES
    from .facets import synology_gaps, SYNOLOGY_NAMES

    endings = CATEGORIES.get(value)
    if not endings:
        return ""
    shown = ", ".join(endings[:limit]) + (" … weitere" if len(endings) > limit else "")
    text = f"Synologys Liste ({len(endings)} Endungen): {shown}"
    gaps = synology_gaps(value)
    if gaps:
        text += (
            f"\n{_join(list(gaps))} zählen bei Synology nicht als "
            f"{SYNOLOGY_NAMES.get(value, value)}."
        )
    return text


def condition_tooltip(condition):
    members = condition.get("group") or [condition]
    tips = [
        category_tooltip(m["value"])
        for m in members
        if m.get("field") == "SYNOMDExtension" and m.get("operator") == "synology"
    ]
    return "\n".join(t for t in tips if t)


def describe(condition, directory=None):
    if "group" in condition:
        members = [describe(dict(m), directory) for m in condition["group"]]
        return ("ODER-Gruppe ausschließen: " if condition.get("negated") else "eines von: ") + " · ".join(members)
    field, operator = condition["field"], condition["operator"]
    kind = FIELDS[field][1]
    name = DATE_NAMES.get(field, FIELDS[field][0])
    value = _value(condition, condition["value"], "display_unit")
    end = _value(condition, condition["end"], "display_unit_end")
    if kind == "identity":
        entries = (directory or {}).get(
            "users" if field == "SYNOMDOwnerUserID" else "groups", ()
        )
        value = next(
            (n for n, identifier in entries if str(identifier) == condition["value"]),
            "gespeicherte ID " + condition["value"],
        )
    if kind == "extensions" and operator == "exact":
        values = [v.strip().lstrip(".") for v in condition["value"].replace(";", ",").split(",")]
        # Own list, never named like a Synology category (round 2, 3.5).
        return "Endung: " + ", ".join(v for v in values if v)
    if kind == "extensions" and operator == "synology":
        return category_text(condition["value"])
    key = presented_key(condition)
    if key == "last_days":
        return f"{name} in den letzten {condition['relative_days']} Tagen"
    label = next(
        (lab for k, lab, op in presented_operators(field) if k == key), None
    )
    legacy = condition.get("legacy_lower") or condition.get("legacy_upper")
    if operator in ("range", "synology_range", "not_between"):
        if value and end:
            text = f"{FIELDS[field][0] if operator == 'not_between' else name} {'nicht zwischen' if operator == 'not_between' else 'zwischen'} {value} und {end}"
        elif value:
            text = f"{name} ab {value}" if kind == "date" else f"{name} mindestens {value}"
        else:
            text = f"{name} bis {end}" if kind == "date" else f"{name} höchstens {end}"
        if operator == "synology_range":
            text += " (Zeitpunkte)"
        return text + (" (Altbestand)" if legacy else "")
    if label is None:
        # Only reachable under "Erweitert" or from older saved searches.
        label = (
            native_label(field, operator)
            if operator.startswith("synology")
            else "Phrase" if operator == "exact" and kind == "text"
            else OWN_LABELS.get(operator, operator)
        )
        return f"{name}: {label} {value}"
    # "ungefähr (±5 %)" in menus, "ungefähr" on the chip; the tooltip explains it.
    return f"{name} {label.split(' (')[0]} {value}"


# ----- One sentence for text and filters (round 2, 3.2) ----------------------

MODE_WORDS = {
    "all": "in Name oder Inhalt",
    "name": "im Dateinamen",
    "content": "im Inhalt",
}
KIND_WORDS = {"all": "Dateien und Ordner", "files": "Dateien", "directories": "Ordner"}


def _join(parts, last="und"):
    parts = [p for p in parts if p]
    if len(parts) <= 1:
        return "".join(parts)
    return ", ".join(parts[:-1]) + f" {last} " + parts[-1]


def condition_sentence(condition, directory=None):
    """One condition as a sentence part; an OR group reads "(A oder B)"."""
    if "group" in condition:
        members = [_plain(describe(dict(m), directory)) for m in condition["group"]]
        return ("NICHT " if condition.get("negated") else "") + "(" + " oder ".join(members) + ")"
    return _plain(describe(condition, directory))


def _plain(text):
    # Chips write "Endung: pdf"; a sentence reads "Endung pdf".
    return text.replace(": ", " ", 1)


def describe_conditions(conditions, directory=None):
    """Filters only, AND-joined: "A, B und (C oder D)"."""
    return _join([condition_sentence(dict(c), directory) for c in conditions])


def describe_text(segments):
    """Search words as quoted terms with "und", "oder", "ohne"; dates separately."""
    from .interpretation import describe as reading

    words, dates = [], []
    for value, role in reading(segments):
        if role == "term":
            words.append(value if value.startswith('"') else f"„{value}“")
        elif role == "date":
            dates.append(value.split(" → ")[0])
        else:
            words.append(value)
    text = " ".join(words).replace("( ", "(").replace(" )", ")")
    return text, dates


def describe_query(query, segments=None, directory=None):
    """"Gesucht wird: …" for search text and every NAS filter in their real logic.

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
            # Teil S-b: Schlüssel sind kleingeschrieben, im Satz steht das Wort wie im Feld („Rechnung“).
            import re
            text = re.sub(f"„({re.escape(word)})“", lambda found: f"„{found[1]}“ (oder {', '.join(extra)})",
                          text, count=1, flags=re.IGNORECASE)
    sentence = KIND_WORDS.get(query.kind, KIND_WORDS["all"])
    if text:
        sentence += f" mit {text} {MODE_WORDS.get(query.mode, MODE_WORDS['all'])}"
    parts = []
    for date in dates:
        parts.append(f"{date} als Datumsfilter (Änderung, Erstellung, Nutzung oder Dateiname)")
    for item in query.summary_items(directory):
        if item.key == "kind":
            continue
        if item.key == "criterion":
            parts.append(condition_sentence(thaw(query.extra_criteria[item.index]), directory))
        else:
            parts.append(item.text)
    if parts:
        sentence += ", " + _join(parts) if text else " mit " + _join(parts)
    return "Gesucht wird: " + sentence + "."
