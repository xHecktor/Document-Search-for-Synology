"""Translate search expressions to documented Synology operators."""

import re

from PySide6.QtCore import QObject

from .expression import MAX_REQUEST, Diagnostic, ExpressionError, Group, Phrase, Word, parse_expression


class QueryTexts(QObject):
    pass


def literal(value, *, phrase=False):
    if phrase:
        return '"' + value.replace('\\', '\\\\').replace('"', '\\"') + '"'
    return re.sub(r'([\\+\-!():^\[\]"{}~|&\s])', r'\\\1', value)


def compile_word(node):
    # Preserve explicitly escaped characters and wildcard operators.
    pieces = re.findall(r'\\.|.', node.raw, re.DOTALL)
    return ''.join(piece if piece.startswith('\\') else literal(piece) for piece in pieces)


def _compile(node, preserve_groups):
    if isinstance(node, Word):
        return compile_word(node)
    if isinstance(node, Phrase):
        return literal(node.value, phrase=True)
    if isinstance(node, Group):
        value = _compile(node.child, preserve_groups)
        return '(' + value + ')' if preserve_groups else value
    if node.operator == 'NOT':
        return '!' + _compile(node.arguments[0], preserve_groups)
    if node.operator == 'REQUIRED':
        return _compile(node.arguments[0], preserve_groups)
    parts = [_compile(argument, preserve_groups) for argument in node.arguments]
    if len(parts) == 1:
        return parts[0]
    connector = ' && ' if node.operator == 'AND' else ' || '
    return '(' + connector.join(parts) + ')'


def compile_expression(expression, *, preserve_groups=False):
    root = expression.require_valid().root
    result = _compile(root, preserve_groups) if root is not None else ''
    if len(result) > MAX_REQUEST:
        raise ExpressionError(Diagnostic('request_limit', lambda: QueryTexts.tr("The search condition is too extensive"), root.span))
    return result


def compile_query(text, *, preserve_groups=False, legacy=False):
    expression = parse_expression(text, legacy=legacy)
    if legacy and expression.diagnostics:
        raise ExpressionError(expression.diagnostics[0])
    return compile_expression(expression, preserve_groups=preserve_groups)


def native_keyword(text):
    """Keep the native keyword construction for free text and translate expressions."""
    expression = parse_expression(text)
    return compile_expression(expression) if expression.requires_translation else text


def positive_terms(text, *, limit=20, native=False):
    """Terms for visual highlighting, excluding negated terms."""
    expression = parse_expression(text, dates=True, native=native)
    terms = dict.fromkeys(node.value.strip('*?') for node, excluded in expression.terms()
                          if not excluded and node.value.strip('*?'))
    return list(terms)[:limit]
