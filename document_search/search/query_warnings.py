"""Warnings for search text that the NAS index answers very slowly or not at all."""

import re
from PySide6.QtCore import QObject


class QueryWarningTexts(QObject):
    pass

# Measured live (browser audit 1.5.2-1.6.3): "?rlaub" and "Urlaub~" were not
# answered within 90 s, while "Urla*" and "Urlau?" took well under a second.
LEADING_QUESTION = "leading_question"
FUZZY = "fuzzy"

_PHRASE = re.compile(r'"(?:\\.|[^"\\])*"')
_SPLIT = re.compile(r"\s+|&&|\|\||[()]")


def slow_query_kinds(keyword):
    """Kinds of slow syntax in the keyword exactly as it is sent to the NAS."""
    if not isinstance(keyword, str):
        return []
    found = []
    # Inside phrases "?" and "~" are not operators.
    text = _PHRASE.sub(" ", keyword)
    for token in _SPLIT.split(text):
        token = token.lstrip("+-!")
        if not token:
            continue
        if token.startswith("?") and LEADING_QUESTION not in found:
            found.append(LEADING_QUESTION)
        unescaped = re.sub(r"\\.", "", token)
        if "~" in unescaped and FUZZY not in found:
            found.append(FUZZY)
    return found


def slow_query_warning(keyword):
    kinds = slow_query_kinds(keyword)
    if not kinds:
        return ""
    parts = []
    if LEADING_QUESTION in kinds:
        parts.append(QueryWarningTexts.tr("“?” at the start of a word"))
    if FUZZY in kinds:
        parts.append(QueryWarningTexts.tr("“~” (fuzzy search)"))
    separator = QueryWarningTexts.tr(" and ")
    warning = QueryWarningTexts.tr(
        "Slow search: %1 forces the NAS to search the entire index; test requests received no answer after 90 seconds. Wildcards at the end of a word, such as “Urla*” or “Urlau?”, are fast."
    )
    return warning.replace("%1", separator.join(parts))
