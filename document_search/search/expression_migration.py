"""Preserve pre-0.45 search expressions when loading local search documents."""

from datetime import datetime
from functools import lru_cache, partial
from glob import escape
from itertools import count
import os
import re

from ..errors import ConfigurationError
from .expression import MAX_TEXT, parse_expression
from .native_time import expression_dates, native_request
from .query import compile_query, native_keyword

EXPRESSION_VERSION = 1
BACKUP_SUFFIX = '.v0450.bak'
_LITERAL_PUNCTUATION = re.compile(r'\\[\s\S]|[„“”;]')
_OPERATOR_WORDS = {'AND', 'OR', 'NOT'}
_FUTURE_YEAR = re.compile(r'(?<!\d)[1-9]\d{3}(?!\d)')
# A fixed date keeps source ranges stable and fits Windows local timestamp conversion.
_DATE_REFERENCE = datetime(2099, 6, 15, 12)


def _lift_scoped_dates(text, syntax, expression):
    scopes = (*expression.groups(), *expression.boolean_spans())
    if not scopes or expression.diagnostics:
        return text
    try:
        dates = tuple(expression_dates(text, now=_DATE_REFERENCE, legacy=True))
        if not any(scope.start < date.span.end and date.span.start < scope.end
                   for scope in scopes for date in dates):
            return text
        _, criteria = native_request(text, legacy_compiler(syntax), now=_DATE_REFERENCE, legacy=True)
        if len(criteria) != len(dates):
            return text
        remaining = text
        for date in reversed(dates):
            remaining = remaining[:date.span.start] + remaining[date.span.end:]
        remaining = remaining.strip()
        root = parse_expression(remaining)
        if not root.root or root.diagnostics:
            return text
        if any(root.boolean_spans()) and getattr(root.root, 'form', None) == 'infix':
            remaining = '(' + remaining + ')'
        candidate = ' '.join((remaining, *(date.value for date in dates)))
        current = parse_expression(candidate, dates=True, now=_DATE_REFERENCE)
        if [date.value for date in current.dates] == [date.value for date in dates]:
            return candidate
    except (ConfigurationError, ValueError, OverflowError, OSError):
        pass  # The original compiler still evaluates dates at the time of the search.
    return text


@lru_cache(maxsize=256)
def _rewrite(text, syntax):
    expression = parse_expression(text, legacy=True)
    tokens = expression.tokens
    edits = []
    depth = 0
    for index, token in enumerate(tokens):
        if token.kind == 'LP':
            depth += 1
        elif token.kind == 'RP':
            depth = max(0, depth - 1)
        elif token.kind == 'WORD':
            def protect(match):
                value = match[0]
                return value if value.startswith('\\') or (value == ';' and not depth) else '\\' + value
            value = _LITERAL_PUNCTUATION.sub(protect, token.raw)
            if value != token.raw:
                edits.append((token.span.start, token.span.end, value))
        elif token.kind in _OPERATOR_WORDS and token.raw.isalpha():
            if syntax == 'simple' and token.raw != token.kind:
                edits.append((token.span.start, token.span.start, '\\'))
            elif index + 1 < len(tokens):
                following = tokens[index + 1]
                if following.kind == 'LP' and token.span.end == following.span.start:
                    edits.append((token.span.end, token.span.end, ' '))
    if not edits:
        return _lift_scoped_dates(text, syntax, expression)
    for start, end, value in reversed(edits):
        text = text[:start] + value + text[end:]
    return text


def legacy_display(text, syntax):
    """Use explicit literals when they fit the supported input length."""
    rewritten = _rewrite(text, syntax)
    return rewritten if len(rewritten) <= MAX_TEXT else text


def legacy_compiler(syntax):
    return partial(compile_query, preserve_groups=True, legacy=True) if syntax == 'boolean' else str


def migrate_query(values):
    """Return query fields with a compatibility source when a request can change."""
    if not isinstance(values, dict) or 'legacy_text' in values:
        return values
    text = values.get('text', '')
    syntax = values.get('syntax', 'simple')
    if not isinstance(text, str) or not text or len(text) > MAX_TEXT or syntax not in ('simple', 'boolean'):
        return values
    expression = parse_expression(text)
    changed = _rewrite(text, syntax) != text or bool(expression.diagnostics)
    if not changed and (any(expression.groups()) or any(expression.boolean_spans())):
        # A year that is still in the future can become a date on a later replay.
        changed = bool(_FUTURE_YEAR.search(text))
    if not changed:
        compiler = partial(compile_query, preserve_groups=True) if syntax == 'boolean' else native_keyword
        now = datetime.now()
        try:
            changed = (native_request(text, legacy_compiler(syntax), now=now, legacy=True)
                       != native_request(text, compiler, now=now))
        except (ConfigurationError, ValueError, OverflowError, OSError):
            changed = True
    if not changed:
        return values
    return dict(values, text=legacy_display(text, syntax), legacy_text=text)


def backup_expression_file(path, original):
    """Complete an exclusive byte-for-byte backup before replacing the input."""
    for number in count():
        serial = f'.{number}' if number else ''
        backup = path.with_name(path.name + serial + BACKUP_SUFFIX)
        try:
            descriptor = os.open(backup, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            break
        except FileExistsError:
            try:
                if not backup.is_symlink() and backup.is_file() and backup.read_bytes() == original:
                    return
            except OSError:
                continue
    try:
        with os.fdopen(descriptor, 'wb') as output:
            output.write(original)
            output.flush()
            os.fsync(output.fileno())
    except BaseException:
        backup.unlink(missing_ok=True)
        raise


def remove_expression_backups(path):
    """Remove the original migration backup and its numbered copies."""
    path.with_name(path.name + BACKUP_SUFFIX).unlink(missing_ok=True)
    for backup in path.parent.glob(escape(path.name) + '.*' + BACKUP_SUFFIX):
        number = backup.name[len(path.name) + 1:-len(BACKUP_SUFFIX)]
        if number.isdecimal() and (backup.is_symlink() or backup.is_file()):
            backup.unlink(missing_ok=True)
