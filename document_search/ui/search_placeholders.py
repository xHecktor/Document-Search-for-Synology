"""Inserted placeholders of the search field (Auftrag 44 Nacharbeit, point 5; Entwurf 0500d, Bild 14, 15).

"Alternative hinzufügen" inserts ``ODER(Wort; Begriff)``. As long as "Begriff" stands
unchanged where it was inserted, it is a placeholder: it is not searched. Ranges count
Python characters of the field text.
"""

from ..search.expression import parse_expression


def mask(text, spans):
    """Same length, every span replaced by a hint placeholder (``[xx…]``) that the parser leaves out."""
    for start, end in spans:
        size = end - start
        text = text[:start] + ('[' + 'x' * (size - 2) + ']' if size >= 3 else '…' * size) + text[end:]
    return text


def _neighbours(tokens, start, end):
    before = [token for token in tokens if token.span.end <= start]
    after = [token for token in tokens if token.span.start >= end]
    return (before[-1] if before else None), (after[0] if after else None)


def without(text, spans):
    """``text`` without the placeholders and their argument separator, for the search request.

    ``ODER(Rechnung; Begriff)`` becomes ``ODER(Rechnung)``; a call left without argument goes away.
    """
    for start, end in sorted(spans, reverse=True):
        tokens = parse_expression(text).tokens
        before, after = _neighbours(tokens, start, end)
        if before is not None and before.kind == 'SEP':
            start = before.span.start
        elif after is not None and after.kind == 'SEP':
            following = [token for token in tokens if token.span.start >= after.span.end]
            end = following[0].span.start if following else after.span.end
        text = text[:start] + text[end:]
        tokens = parse_expression(text).tokens
        before, after = _neighbours(tokens, start, start)
        if before is not None and after is not None and before.kind == 'LP' and after.kind == 'RP':
            call = [token for token in tokens if token.span.end <= before.span.start]
            if call and call[-1].kind == 'CALL':
                text = text[:call[-1].span.start] + text[after.span.end:]
    return text
