"""Ranges for the search field highlights (Auftrag 44 O2, point 5).

``pair_at`` finds the bracket or quotation mark pair touching the cursor;
``legacy_operators`` lists operators in the earlier notation (``OR``, ``&&``,
``-Wort``). All ranges count Python characters of the field text.
"""

LEGACY = {'AND', 'OR', 'NOT', 'REQUIRED'}


def legacy_operators(tokens):
    return [(token.span.start, token.span.end) for token in tokens if token.kind in LEGACY]


def _touches(span, cursor):
    return span.start <= cursor <= span.end


def pair_at(tokens, cursor):
    """Both characters of the pair at the cursor; the innermost pair wins, an open one is not shown."""
    pairs, stack = [], []
    for token in tokens:
        if token.kind == 'LP':
            stack.append(token.span)
        elif token.kind == 'RP' and stack:
            pairs.append((stack.pop(), token.span))
        elif token.kind == 'PHRASE' and token.closed:
            span = token.span
            pairs.append((type(span)(span.start, span.start + 1), type(span)(span.end - 1, span.end)))
    touching = [(opening, closing) for opening, closing in pairs
                if _touches(opening, cursor) or _touches(closing, cursor)]
    if not touching:
        return []
    opening, closing = min(touching, key=lambda pair: pair[1].end - pair[0].start)
    return [(opening.start, opening.end), (closing.start, closing.end)]
