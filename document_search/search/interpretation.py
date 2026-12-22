"""Project parsed expressions into the current search text and hint display."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
import re

from ..formatting import date_text
from .expression import parse_expression, word_operator
from .native_time import search_rewrite
from ..errors import ConfigurationError
from .query_warnings import slow_query_kinds, LEADING_QUESTION, FUZZY

TERM = "term"
PHRASE = "phrase"
OPERATOR = "operator"
GROUP = "group"
DATE = "date"
WARNING = "warning"
ERROR = "error"

WORDS = {"and": "und", "or": "oder", "not": "ohne", "required": ""}


# "E-Mail", "Rechnung-2024": a hyphen inside a word joins like a phrase.
HYPHENATED = re.compile(r"[^\W_]+(?:-[^\W_]+)+")
DATE_FIELDS_TEXT = "Änderung, Erstellung, Nutzung oder Dateiname"


@dataclass(frozen=True)
class Segment:
    kind: str
    text: str = ""
    start: int = 0
    end: int = 0
    meaning: str = ""
    detail: str = ""
    blocking: bool = False
    extra: dict = field(default_factory=dict, compare=False)


def has_operators(text):
    """Whether variants would interfere with operators, groups or wildcards."""
    return parse_expression(text or '').has_operators


def interpret(text, *, syntax="simple", now=None, legacy=False):
    """Return segments in text order, followed by warnings and errors."""
    if not isinstance(text, str):
        return []
    language = 'en' if legacy and syntax == 'simple' else 'de'
    expression = parse_expression(text, dates=True, now=now, language=language, legacy=legacy)
    segments = []
    for date in expression.dates:
        first, last = date_text(date.first), date_text(date.last)
        segments.append(Segment(
            DATE, date.value, date.span.start, date.span.end,
            meaning=f"Datumsfilter ({DATE_FIELDS_TEXT})",
            detail=(
                f"„{date.value}“ wird wie in Universal Search aus dem Suchtext "
                f"genommen und als eigene Bedingung gesendet: Änderungs-, Erstellungs- "
                f"oder Nutzungsdatum zwischen {first} und {last}, oder der Dateiname "
                f"enthält „{date.value}“."
            ),
            extra=dict(first=first, last=last, start_timestamp=date.first.timestamp(),
                       end_timestamp=date.last.timestamp(), quoted=False),
        ))
    for token in expression.tokens:
        meaning = ''
        if token.kind in {'AND', 'OR', 'NOT', 'REQUIRED'}:
            kind = OPERATOR
            meaning = 'required' if token.kind == 'REQUIRED' else token.kind.lower()
        elif token.kind in {'LP', 'RP'}:
            kind = GROUP
        elif token.kind == 'PHRASE':
            kind = PHRASE
        elif token.kind == 'WORD':
            kind = TERM
        else:
            continue
        segments.append(Segment(kind, token.raw, token.span.start, token.span.end, meaning))
    segments.sort(key=lambda segment: segment.start)
    problems = [Segment(ERROR if diagnostic.blocking else WARNING,
                        text[diagnostic.span.start:diagnostic.span.end],
                        diagnostic.span.start, diagnostic.span.end, meaning=diagnostic.message,
                        blocking=diagnostic.blocking, extra=dict(kind=diagnostic.code))
                for diagnostic in expression.diagnostics]
    return segments + problems + _hints(text, segments, syntax, now or datetime.now())


def _hints(text, segments, syntax, now):
    hints = []
    words = [s for s in segments if s.kind == TERM] if syntax != "boolean" else []
    for segment in words[1:-1]:
        if segment.text not in ("or", "not"):
            continue
        kind = "lowercase_operator"
        replacement = segment.text.upper()
        meaning = f"Als Verknüpfung {replacement} schreiben"
        detail = f"„{segment.text}“ wird als Wort gesucht. {meaning}."
        corrected = text[: segment.start] + replacement + text[segment.end :]
        hints.append(
            Segment(
                WARNING,
                segment.text,
                segment.start,
                segment.end,
                meaning=meaning,
                detail=detail,
                extra=dict(corrected=corrected, kind=kind, replacement=replacement),
            )
        )
    try:
        keyword = search_rewrite(text, now=now)[0]
    except ConfigurationError:
        keyword = text
    kinds = slow_query_kinds(keyword)
    if kinds:
        from .query_warnings import slow_query_warning

        hints.append(
            Segment(
                WARNING,
                meaning="Langsame Suche",
                detail=slow_query_warning(keyword),
                extra=dict(
                    kind="slow",
                    leading_question=LEADING_QUESTION in kinds,
                    fuzzy=FUZZY in kinds,
                ),
            )
        )
    return hints


def blocking_errors(segments):
    return [s for s in segments if s.kind == ERROR and s.blocking]


def describe(segments, *, words=WORDS, joined_term=None):
    """Parts ``(text, role)`` for the plain-language line, in text order.

    Roles: "term", "operator", "group", "date". An implicit AND (space) is shown
    as "und", as the NAS reads it.
    """
    parts = []
    previous_operand = False
    from_date = any(s.kind == DATE and s.extra.get("quoted") for s in segments)
    for segment in segments:
        if segment.kind in (WARNING, ERROR):
            continue
        if segment.kind == DATE:
            continue
        if from_date and segment.kind == PHRASE and segment.text == '""':
            continue  # left over from '"2024"'; the date part says it
        starts_operand = segment.kind in (TERM, PHRASE) or (
            segment.kind == GROUP and segment.text == "("
        ) or (segment.kind == OPERATOR and segment.meaning in ("not", "required"))
        # "ohne" already reads as a conjunction: "A ohne B", not "A und ohne B".
        if starts_operand and previous_operand and segment.meaning != "not":
            parts.append((words["and"], "operator"))
        if segment.kind == OPERATOR:
            word = words[segment.meaning]
            if word:
                parts.append((word, "operator"))
            previous_operand = False
            continue
        if segment.kind == GROUP:
            parts.append((segment.text, "group"))
            previous_operand = segment.text == ")"
            continue
        if segment.kind == TERM and HYPHENATED.fullmatch(segment.text):
            # Live: "E-Mail" gave the total of '"E-Mail"', not of "E Mail".
            caption = (joined_term(segment.text) if joined_term is not None
                       else segment.text + " (als zusammenhängender Begriff)")
            parts.append((caption, "term"))
        else:
            parts.append((segment.text, "term"))
        previous_operand = True
    for segment in segments:
        if segment.kind == DATE:
            parts.append((f"{segment.text} → {segment.meaning}", "date"))
    return parts


def plain_text(segments):
    text = ""
    for value, role in describe(segments):
        if role == "date":
            text += (" · " if text else "") + value
        elif value == ")" or text.endswith("("):
            text += value
        else:
            text += (" " if text else "") + value
    return text
