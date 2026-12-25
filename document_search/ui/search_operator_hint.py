"""Function signatures for the argument at the search field's cursor."""

from html import escape

from ..search.expression import interface_operators


def operator_hint_at(tokens, cursor):
    """``(html, anchor)`` for the innermost open call at ``cursor``; ``anchor`` is the start of its name.

    Without a call at the cursor: ``('', None)``.
    """
    groups = []
    previous = None
    for token in tokens:
        if token.span.end > cursor:
            break
        if token.kind == 'LP':
            groups.append((previous, 0) if previous and previous.kind == 'CALL' else None)
        elif token.kind == 'RP' and groups:
            groups.pop()
        elif token.kind == 'SEP' and groups and groups[-1] is not None:
            name, argument = groups[-1]
            groups[-1] = name, argument + 1
        previous = token
    current = next((group for group in reversed(groups) if group is not None), None)
    if current is None:
        return '', None
    name, argument = current
    # The search field recognizes the same placeholders (``expression.PLACEHOLDER``).
    language = interface_operators()
    arguments = [f'{language.hint_word}1']
    if name.value != 'NOT':
        arguments.extend((f'[{language.hint_word}2]', '…'))
    active = min(argument, len(arguments) - 1)
    arguments[active] = f'<b>{arguments[active]}</b>'
    separator = language.separator
    return f'{escape(name.raw)}({(separator + " ").join(arguments)})', name.span.start


def operator_hint(tokens, cursor):
    return operator_hint_at(tokens, cursor)[0]


def function_names():
    """Function names of the app language in menu order (``ODER``, ``UND``, ``NICHT``)."""
    return tuple(interface_operators().names.values())


def completion_at(text, cursor, tokens):
    """``(names, start, end)`` for the word being typed at ``cursor``.

    Only a started name (uppercase letters outside quotation marks) gets a list; a complete name
    or a word already followed by ``(`` gets none. Lowercase words never.
    """
    # Never a cursor behind the text (crash in 0480/2, text and cursor from different states).
    cursor = max(0, min(cursor, len(text)))
    start = cursor
    while start and text[start - 1].isalpha():
        start -= 1
    end = cursor
    while end < len(text) and text[end].isalpha():
        end += 1
    word = text[start:end]
    if not word or cursor == start or not word.isupper() or text[end:end + 1] == '(':
        return (), start, end
    if start and (text[start - 1].isalnum() or text[start - 1] in '_\\'):
        return (), start, end
    if any(token.kind == 'PHRASE' and token.span.start < cursor and (cursor < token.span.end or not token.closed)
           for token in tokens):
        return (), start, end
    # A name that is already complete gets no list; Enter then searches.
    names = function_names()
    if word in names:
        return (), start, end
    return tuple(name for name in names if name.startswith(word)), start, end
