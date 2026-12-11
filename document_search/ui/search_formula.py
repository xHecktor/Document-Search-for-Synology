"""Formula for the line "Gesucht wird" (Auftrag 44 O2, points 1 and 2).

Top-level conditions stand side by side with "·"; AND appears only inside a
function. Legacy operators (``a OR b``, ``-a``) are shown in function form.
Words and phrases come from ``word_item`` so they keep their menus; the
function names, brackets and separators are ``syntax`` pieces of ``kit.WordLine``.
"""

from ..search.expression import (DEFAULT_LANGUAGE, OPERATOR_LANGUAGES, Date, Function, Group, Phrase, Word)

TOP = '·'


def _unwrap(node):
    while isinstance(node, Group):
        node = node.child
    return node


def _top_level(nodes):
    """Top-level AND without a typed call (space, ``AND``, ``&&``) becomes a list of conditions."""
    for node in nodes:
        node = _unwrap(node)
        if isinstance(node, Function) and node.operator == 'AND' and node.form != 'call':
            yield from _top_level(node.arguments)
        elif isinstance(node, Function) and node.operator == 'REQUIRED':
            yield from _top_level(node.arguments)
        else:
            yield node


def formula_items(expression, word_item, *, language=DEFAULT_LANGUAGE):
    """Items for ``WordLine.set_words`` (separator ``None``) and the plain formula text."""
    names = OPERATOR_LANGUAGES[language].names
    separator = OPERATOR_LANGUAGES[language].separator
    items = []

    def syntax(text):
        items.append({'text': text, 'kind': 'syntax'})

    def visit(node):
        node = _unwrap(node)
        if isinstance(node, (Word, Phrase, Date)):
            items.append(word_item(node))
            return
        if node.operator == 'REQUIRED':
            visit(node.arguments[0])
            return
        # Auftrag 44 Nacharbeit (6): Funktionsname hervorgehoben (``kind='function'``), dann „(“.
        items.append({'text': names[node.operator], 'kind': 'function'})
        syntax('(')
        for index, argument in enumerate(node.arguments):
            if index:
                syntax(separator)
            visit(argument)
        syntax(')')

    for index, node in enumerate(_top_level(expression.conditions)):
        if index:
            syntax(TOP)
        visit(node)
    return items, formula_text(items, separator)


def formula_text(items, separator=OPERATOR_LANGUAGES[DEFAULT_LANGUAGE].separator):
    """The formula as one line, spaced like the line (tooltip of a shortened line)."""
    text, previous = '', None
    for item in items:
        part = item['text']
        tight = (text.endswith('(') or (item.get('kind') == 'syntax' and part in (',', ')', separator))
                 or (previous == 'function' and part == '('))
        text += part if not text or tight else ' ' + part
        previous = item.get('kind')
    return text


def completion_notices(expression):
    """Nacharbeit (4): „Klammer ergänzt“ und „Anführungszeichen ergänzt“ als ``notice`` hinter der Formel."""
    messages = dict.fromkeys(diagnostic.message for diagnostic in expression.diagnostics
                             if diagnostic.code in ('paren_completed', 'quote_completed'))
    return [{'text': message, 'kind': 'notice'} for message in messages]


def typed_words(matches):
    """Matches of a blocked input without hint placeholders; only operators left means nothing."""
    from ..search.expression import is_placeholder, word_operator

    kept = [match for match in matches if not is_placeholder(match[0].strip(';,'))]
    return kept if any(not word_operator(match[0]) for match in kept) else []


def side_by_side(items):
    """Items without a tree (empty or blocked input) stand side by side with "·"."""
    result = []
    for item in items:
        if result:
            result.append({'text': TOP, 'kind': 'syntax'})
        result.append(item)
    return result


def typed_items(text):
    """Line items without spelling data: the formula of ``text`` with plain words."""
    from ..search.expression import parse_expression
    import re

    def plain(start, end):
        return dict(text=text[start:end], key=f'w:{start}:{end}', kind='plain', tooltip=text[start:end])

    expression = parse_expression(text, dates=True)
    if expression.root is not None or expression.dates:
        return formula_items(expression, lambda node: plain(node.span.start, node.span.end))
    matches = typed_words(re.finditer(r'"[^"]*"|\S+', text))
    return side_by_side(plain(*match.span()) for match in matches), None
