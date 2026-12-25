"""Parse function calls and legacy search operators into a source-positioned tree."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime
import re
from typing import Callable, Union

from PySide6.QtCore import QObject

from ..errors import ConfigurationError, deferred

class ExpressionTexts(QObject):
    pass


MAX_TEXT = 1024
MAX_REQUEST = 8192
MAX_DEPTH = 24


@dataclass(frozen=True)
class OperatorLanguage:
    names: dict[str, str]
    separator: str
    hint_word: str

    def call(self, operator, arguments):
        joined = (self.separator + ' ').join(arguments)
        return f'{self.names[operator]}({joined})'


ARGUMENT_SEPARATOR = ';'
OPERATOR_LANGUAGES = {
    'de': OperatorLanguage({'OR': 'ODER', 'AND': 'UND', 'NOT': 'NICHT'}, ARGUMENT_SEPARATOR, 'Wort'),
    'en': OperatorLanguage({'OR': 'OR', 'AND': 'AND', 'NOT': 'NOT'}, ARGUMENT_SEPARATOR, 'Word'),
}
SYMBOLS = {'&&': 'AND', '||': 'OR', '!': 'NOT', '-': 'NOT', '+': 'REQUIRED'}
QUOTES = {'"': '"', '„': '“', '“': '”'}
ESCAPED = re.compile(r'\\(.)', re.DOTALL)
# Placeholders from the operator hint (`Wort1`, `[Wort2]`, `…`) are never searched.
PLACEHOLDER = re.compile(r'\[[^\[\]\s]+\]|…|(?:Wort|Word)\d+')


def is_placeholder(raw):
    return bool(PLACEHOLDER.fullmatch(raw))


def interface_operators():
    """Names and separator to display and insert in the current interface language."""
    from ..i18n import interface_language

    return OPERATOR_LANGUAGES.get(interface_language(), OPERATOR_LANGUAGES['en'])


def operator_names():
    return {name: meaning for language in OPERATOR_LANGUAGES.values()
            for meaning, name in language.names.items()}


def word_operator(text):
    """The operator words require exact uppercase spelling in every language."""
    return operator_names().get(text)


@dataclass(frozen=True)
class Span:
    start: int
    end: int


@dataclass(frozen=True)
class Word:
    span: Span
    value: str
    raw: str


@dataclass(frozen=True)
class Phrase:
    span: Span
    value: str
    opening: Span
    closing: Span | None


@dataclass(frozen=True)
class Function:
    span: Span
    operator: str
    arguments: tuple[Node, ...]
    form: str
    operators: tuple[Span, ...] = ()
    opening: Span | None = None
    closing: Span | None = None
    separators: tuple[Span, ...] = ()


@dataclass(frozen=True)
class Group:
    span: Span
    child: Node
    opening: Span
    closing: Span | None


Node = Union[Word, Phrase, Function, Group]


@dataclass(frozen=True)
class Date:
    span: Span
    value: str
    first: datetime
    last: datetime


@dataclass(frozen=True)
class Diagnostic:
    code: str
    text: Callable[[], str]
    span: Span
    blocking: bool = True

    @property
    def message(self):
        return self.text()


class ExpressionError(ConfigurationError):
    def __init__(self, diagnostic):
        super().__init__(diagnostic.text)
        self.diagnostic = diagnostic


@dataclass(frozen=True)
class Token:
    kind: str
    span: Span
    raw: str
    value: str = ''
    closed: bool = True


@dataclass(frozen=True)
class Expression:
    root: Node | None
    tokens: tuple[Token, ...]
    diagnostics: tuple[Diagnostic, ...]
    dates: tuple[Date, ...] = ()

    @property
    def conditions(self):
        """Top-level conditions in source order, including extracted dates."""
        root = self.root
        if isinstance(root, Function) and root.operator == 'AND' and root.form == 'implicit':
            nodes = root.arguments
        else:
            nodes = (root,) if root is not None else ()
        return tuple(sorted((*nodes, *self.dates), key=lambda node: node.span.start))

    @property
    def requires_translation(self):
        return bool(self.diagnostics or self.placeholders) or any(
            token.kind == 'CALL'
            or token.kind in {'AND', 'OR', 'NOT'} and token.raw.isalpha() and token.raw != token.kind
            or token.kind == 'PHRASE' and token.raw[0] != '"'
            for token in self.tokens
        )

    @property
    def placeholders(self):
        """Spans of hint placeholders typed as words; the tree leaves them out."""
        return tuple(token.span for token in self.tokens if token.kind == 'WORD' and is_placeholder(token.raw))

    @property
    def has_operators(self):
        return any(token.kind in {'CALL', 'AND', 'OR', 'NOT', 'REQUIRED', 'LP', 'RP'}
                   or any(char in token.raw for char in '()*?+!|&') for token in self.tokens)

    def require_valid(self):
        for diagnostic in self.diagnostics:
            if diagnostic.blocking:
                raise ExpressionError(diagnostic)
        return self

    def terms(self):
        """Yield the word and phrase nodes in source order with their negation state."""
        def visit(node, excluded):
            if isinstance(node, (Word, Phrase)):
                yield node, excluded
            elif isinstance(node, Group):
                yield from visit(node.child, excluded)
            elif isinstance(node, Function):
                for argument in node.arguments:
                    yield from visit(argument, excluded ^ (node.operator == 'NOT'))

        yield from visit(self.root, False)

    def groups(self):
        """Outermost parenthesized regions, whether typed as calls or groups."""
        depth = 0
        for index, token in enumerate(self.tokens):
            if token.kind == 'LP':
                if depth == 0:
                    previous = self.tokens[index - 1] if index else None
                    start = previous.span.start if previous and previous.kind == 'CALL' else token.span.start
                depth += 1
            elif token.kind == 'RP' and depth:
                depth -= 1
                if depth == 0:
                    yield Span(start, token.span.end)
        if depth:
            yield Span(start, self.tokens[-1].span.end)

    def boolean_spans(self):
        """Conditions whose dates are operands of an explicit operator."""
        for node in self.conditions:
            if isinstance(node, Function) and node.form in {'infix', 'prefix'}:
                yield node.span


def _fail(code, text, span):
    raise ExpressionError(Diagnostic(code, text, span))


def _scan(text, names, tokens, diagnostics, *, native, legacy):
    functions = not (native or legacy)
    separator = ARGUMENT_SEPARATOR if functions else None
    quotes = {'"': '"'} if legacy else QUOTES
    groups = []
    calls = 0
    index = 0
    while index < len(text):
        start = index
        char = text[index]
        pair = text[index:index + 2]
        if char.isspace():
            index += 1
            continue
        index += 1
        value, closed = '', True
        if pair in ('&&', '||'):
            index += 1
            kind = SYMBOLS[pair]
        elif char in SYMBOLS:
            kind = SYMBOLS[char]
        elif char == '(':
            kind = 'LP'
            previous = tokens[-1] if tokens else None
            name = previous if previous and (previous.kind == 'CALL' or previous.raw in names) else None
            groups.append(name)
            calls += bool(name and name.kind == 'CALL')
        elif char == ')':
            kind = 'RP'
            if groups:
                name = groups.pop()
                calls -= bool(name and name.kind == 'CALL')
        elif groups and char == separator:
            name = groups[-1]
            if name is None or name.kind != 'CALL':
                _separator_outside_call(name, separator, Span(start, index))
            kind = 'SEP'
        elif calls and char == ',':
            kind = 'COMMA'
        elif char in quotes:
            kind = 'PHRASE'
            index, value, closed = _read_phrase(text, start, quotes[char], diagnostics)
        else:
            delimiters = {'(', ')', *quotes, separator if groups else None, ',' if calls else None}
            index = _word_end(text, start, delimiters)
            raw = text[start:index]
            value = ESCAPED.sub(r'\1', raw)
            meaning = names.get(raw)
            if functions and meaning and text[index:index + 1] == '(':
                kind, value = 'CALL', meaning
            else:
                kind = meaning or 'WORD'
        tokens.append(Token(kind, Span(start, index), text[start:index], value, closed))


def _read_phrase(text, start, closing, diagnostics):
    """End, value and whether the closing quotation mark is there, for the phrase opened at ``start``."""
    index = start + 1
    while index < len(text) and text[index] != closing:
        index = _advance(text, index)
    value = ESCAPED.sub(r'\1', text[start + 1:index])
    closed = index < len(text)
    if not value.strip():
        _fail('empty_phrase', lambda: ExpressionTexts.tr("A search phrase is empty"), Span(start, index + closed))
    if not closed:
        diagnostics.append(Diagnostic('quote_completed', lambda: ExpressionTexts.tr("Closing quotation mark added"),
                                      Span(start, start + 1), False))
    return index + closed, value, closed


def _word_end(text, start, delimiters):
    index = start
    while index < len(text):
        char = text[index]
        if char.isspace() or char in delimiters or text[index:index + 2] in ('&&', '||'):
            break
        index = _advance(text, index)
    return index


def _separator_outside_call(name, separator, span):
    if name is None:
        text = deferred(lambda: ExpressionTexts.tr("“%1” can only separate arguments in a function"), separator)
    else:
        text = lambda: _adjacency_message(name)
    _fail('separator_outside_call', text, span)


def _adjacency_message(name):
    language = interface_operators()
    arguments = ('…',) if name.kind == 'NOT' else ('…', '…')
    example = language.call(name.kind, arguments)
    return deferred(lambda: ExpressionTexts.tr("Put the opening parenthesis immediately after %1 to call the function: %2"),
                    name.raw, example)()


def _not_arity_message(name):
    language = interface_operators()
    example = language.call('NOT', (language.call('OR', ('…', '…')),))
    return deferred(lambda: ExpressionTexts.tr("%1 expects one argument. For “neither nor”: %2"), name, example)()


def _advance(text, index):
    if text[index] != '\\':
        return index + 1
    if index + 1 == len(text):
        _fail('escape', lambda: ExpressionTexts.tr("An escape character must be followed by another character"), Span(index, index + 1))
    return index + 2


class _Parser:
    def __init__(self, tokens, end, diagnostics):
        self.tokens = iter((*tokens, Token('END', Span(end, end), '')))
        self.current = next(self.tokens)
        self.diagnostics = diagnostics

    def take(self):
        token = self.current
        self.current = next(self.tokens)
        return token

    def parse(self):
        if self.current.kind == 'END':
            return None
        root = self.disjunction(0)
        if self.current.kind != 'END':
            self.expected_operand(self.current)
        return root

    def disjunction(self, depth):
        arguments = [self.conjunction(depth)]
        operators = []
        while self.current.kind == 'OR':
            token = self.take()
            operators.append(token.span)
            arguments.append(self.conjunction(depth, token))
        return self.combine('OR', arguments, operators)

    def conjunction(self, depth, preceding=None):
        arguments = [self.operand(depth, preceding)]
        operators = []
        while self.current.kind in {'AND', 'WORD', 'PHRASE', 'CALL', 'LP', 'NOT', 'REQUIRED'}:
            token = self.take() if self.current.kind == 'AND' else None
            if token:
                operators.append(token.span)
            arguments.append(self.operand(depth, token))
        return self.combine('AND', arguments, operators)

    @staticmethod
    def combine(operator, arguments, operators):
        if len(arguments) == 1:
            return arguments[0]
        span = Span(arguments[0].span.start, arguments[-1].span.end)
        return Function(span, operator, tuple(arguments), 'infix' if operators else 'implicit', tuple(operators))

    def operand(self, depth, preceding=None):
        token = self.current
        if depth > MAX_DEPTH:
            _fail('depth', lambda: ExpressionTexts.tr("The search condition is nested too deeply"), token.span)
        kind = token.kind
        if kind == 'WORD':
            self.take()
            return Word(token.span, token.value, token.raw)
        if kind == 'PHRASE':
            self.take()
            return Phrase(token.span, token.value, Span(token.span.start, token.span.start + 1),
                          Span(token.span.end - 1, token.span.end) if token.closed else None)
        if kind in {'NOT', 'REQUIRED'}:
            self.take()
            child = self.operand(depth + 1, token)
            return Function(Span(token.span.start, child.span.end), kind, (child,), 'prefix', (token.span,))
        if kind == 'LP':
            self.take()
            child = self.disjunction(depth + 1)
            closing, end = self.close(token)
            return Group(Span(token.span.start, end), child, token.span, closing)
        if kind == 'CALL':
            return self.call(depth)
        self.expected_operand(token, preceding)

    def call(self, depth):
        name, opening = self.take(), self.take()
        empty = deferred(lambda: ExpressionTexts.tr("%1 expects a search term as an argument"), name.raw)
        if self.current.kind in {'RP', 'END', 'SEP'}:
            _fail('empty_argument', empty,
                  opening.span if self.current.kind == 'END' else self.current.span)
        arguments = [self.disjunction(depth + 1)]
        separators = []
        while self.current.kind == 'SEP':
            separator = self.take()
            if name.value == 'NOT':
                _fail('not_arity', lambda: _not_arity_message(name.raw), separator.span)
            if self.current.kind in {'RP', 'END', 'SEP'}:
                _fail('empty_argument', empty,
                      self.current.span if self.current.kind == 'SEP' else separator.span)
            separators.append(separator.span)
            arguments.append(self.disjunction(depth + 1))
        closing, end = self.close(opening)
        return Function(Span(name.span.start, end), name.value, tuple(arguments), 'call', (name.span,),
                        opening.span, closing, tuple(separators))

    def close(self, opening):
        if self.current.kind == 'RP':
            token = self.take()
            return token.span, token.span.end
        if self.current.kind == 'END':
            self.diagnostics.append(Diagnostic('paren_completed', lambda: ExpressionTexts.tr("Closing parenthesis added"), opening.span, False))
            return None, self.current.span.end
        self.expected_operand(self.current)

    def expected_operand(self, token, preceding=None):
        if token.kind == 'COMMA':
            _fail('separator', deferred(
                lambda: ExpressionTexts.tr("Separate arguments with %1"), ARGUMENT_SEPARATOR), token.span)
        if preceding and token.kind in {'END', 'RP', 'SEP'}:
            token = preceding
        if token.kind == 'RP':
            _fail('unexpected_close', lambda: ExpressionTexts.tr("Closing parenthesis without an opening search condition"), token.span)
        text = (deferred(lambda: ExpressionTexts.tr("“%1” without a matching search term"), token.raw)
                if token.raw else lambda: ExpressionTexts.tr("Search operator without a matching search term"))
        _fail('missing_operand', text, token.span)


def _without_placeholders(node):
    if node is None or isinstance(node, Phrase):
        return node
    if isinstance(node, Word):
        return None if is_placeholder(node.raw) else node
    if isinstance(node, Group):
        child = _without_placeholders(node.child)
        return None if child is None else replace(node, child=child)
    arguments = tuple(argument for argument in map(_without_placeholders, node.arguments) if argument is not None)
    if not arguments:
        return None
    if len(arguments) == 1 and node.form in {'infix', 'implicit'}:
        return arguments[0]
    return replace(node, arguments=arguments) if arguments != node.arguments else node


def _blanked(text, spans):
    """The text with spaces in place of the spans, so that all other positions stay."""
    masked = list(text)
    for span in spans:
        masked[span.start:span.end] = ' ' * (span.end - span.start)
    return ''.join(masked)


def parse_expression(text, *, language=None, dates=False, now=None, native=False, legacy=False,
                     _masked=False):
    """Parse user input or an already compiled NAS keyword.

    The language option applies only to the pre-0.45 English-only reading.
    """
    limit = MAX_REQUEST if native else MAX_TEXT
    if not isinstance(text, str) or len(text) > limit:
        span = Span(limit, len(text)) if isinstance(text, str) else Span(0, 0)
        diagnostic = Diagnostic('text_limit', deferred(
            lambda: ExpressionTexts.tr("Search text may contain at most %1 characters"), limit), span)
        return Expression(None, (), (diagnostic,))
    tokens, diagnostics = [], []
    try:
        names = OPERATOR_LANGUAGES['en'].names if legacy and language == 'en' else operator_names()
        _scan(text, names, tokens, diagnostics, native=native, legacy=legacy)
        root = _Parser(tokens, len(text), diagnostics).parse()
        if not native and root is not None:
            root = _without_placeholders(root)
            if root is None and not _masked:
                first = next(token for token in tokens if token.kind == 'WORD' and is_placeholder(token.raw))
                _fail('placeholder', lambda: ExpressionTexts.tr("Replace placeholders with search terms"), first.span)
    except ExpressionError as error:
        root = None
        diagnostics.append(error.diagnostic)
    expression = Expression(root, tuple(tokens), tuple(diagnostics))
    if native or not dates or root is None:
        return expression

    from .native_time import expression_dates

    found = tuple(expression_dates(text, now=now, legacy=legacy))
    if not found:
        return expression
    filtered = parse_expression(_blanked(text, [date.span for date in found]), language=language, legacy=legacy, _masked=True)
    if any(diagnostic.blocking for diagnostic in filtered.diagnostics):
        return expression
    return replace(filtered, dates=found)
