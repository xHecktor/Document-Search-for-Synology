"""Remove tracked insertion placeholders from the request and its formula."""

from ..search.expression import parse_expression


def _placeholder_span(tokens, start, end):
    """Include the quotes or wildcard that the help adds around a placeholder."""
    for token in tokens:
        if token.kind == 'PHRASE' and (token.span.start, token.span.end) == (start - 1, end + 1):
            return token.span.start, token.span.end
        if token.kind == 'WORD' and token.span.end == end + 1 and token.raw.endswith(('*', '?')):
            return start, end + 1
    return start, end


def mask(text, spans):
    """Same-length search text with tracked spans replaced by parser placeholders."""
    tokens = parse_expression(text).tokens
    for start, end in spans:
        start, end = _placeholder_span(tokens, start, end)
        size = end - start
        marker = '[' + 'x' * (size - 2) + ']' if size >= 3 else '…'.ljust(size)
        text = text[:start] + marker + text[end:]
    return text


def _neighbours(tokens, start, end):
    before = next((token for token in reversed(tokens) if token.span.end <= start), None)
    after = next((token for token in tokens if token.span.start >= end), None)
    return before, after


def without(text, spans):
    """Remove inserted placeholders, including empty calls and surplus separators."""
    for start, end in sorted(spans, reverse=True):
        tokens = parse_expression(text).tokens
        start, end = _placeholder_span(tokens, start, end)
        before, after = _neighbours(tokens, start, end)
        while before and after and before.kind == 'LP' and after.kind == 'RP':
            name, _ = _neighbours(tokens, before.span.start, after.span.end)
            if name is None or name.kind != 'CALL':
                break
            start, end = name.span.start, after.span.end
            before, after = _neighbours(tokens, start, end)
        if before and before.kind == 'SEP':
            start = before.span.start
        elif after and after.kind == 'SEP':
            _, following = _neighbours(tokens, start, after.span.end)
            end = following.span.start if following else after.span.end
        text = text[:start] + text[end:]
    return text
