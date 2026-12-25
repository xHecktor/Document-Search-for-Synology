"""Spellings in the filename, without Qt.

Which words. Only for search text without operators (same rule as
``expansion.py``: no NOT, OR, AND, no parentheses, no ``*``, ``?``, ``!``, ``|``, ``&``, ``+``);
each word from 5 letters, not in quotation marks, without digits, not a date word. What counts is
the word as it is searched (after automatic correction or "Did you mean"), not its similar terms.
At most three words, the longest ones.

Variants per word. Letter missing, two neighbors swapped, letter doubled, neighboring
key (QWERTZ); the first letter is fixed, without beginnings of the word and
without the word itself. In addition umlauts rewritten in both directions
(ä/ae, ö/oe, ü/ue, ß/ss), not combined with the other kinds. No dictionary filter.

Also here: the query of the variant search and taking over its results.
"""
from __future__ import annotations

import re

from .expression import Word, parse_expression
import unicodedata

MIN_LETTERS = 5
MAX_WORDS = 3
FIELD = 'SYNOMDSearchFileName'
KEYBOARD = ('qwertzuiopü', 'asdfghjklöä', 'yxcvbnm')
UMLAUTS = (('ä', 'ae'), ('ö', 'oe'), ('ü', 'ue'), ('ß', 'ss'))


def _neighbours():
    position = {key: (row, column) for row, keys in enumerate(KEYBOARD) for column, key in enumerate(keys)}
    return {key: tuple(sorted(other for other, (r, c) in position.items()
                              if other != key and abs(r - row) <= 1 and abs(c - column) <= 1))
            for key, (row, column) in position.items()}


NEIGHBOURS = _neighbours()


def spelling_words(text, exact_terms=()):
    """Words for the variant search, at most three, the longest ones (alphabetical at the same
    length). Empty if the text contains operators."""
    expression = parse_expression(text or '', dates=True)
    if expression.has_operators:
        return []
    exact = {value.casefold() for value in exact_terms}
    seen, words = set(), []
    for node, _ in expression.terms():
        if not isinstance(node, Word) or node.raw != node.value:
            continue
        piece = node.value
        key = piece.casefold()
        if not piece.isalpha() or len(piece) < MIN_LETTERS or key in exact or key in seen:
            continue
        seen.add(key)
        words.append(piece)
    return sorted(words, key=lambda word: (-len(word), word.casefold()))[:MAX_WORDS]


def _umlauts(word):
    """Umlauts rewritten in both directions: each position alone and all together."""
    result = set()
    for umlaut, spelled in UMLAUTS:
        for source, target in ((umlaut, spelled), (spelled, umlaut)):
            starts = [match.start() for match in re.finditer(re.escape(source), word)]
            for start in starts:
                result.add(word[:start] + target + word[start + len(source):])
            if len(starts) > 1:
                result.add(word.replace(source, target))
    return result


def spelling_variants(word):
    """Variants of a word (lower case, sorted)."""
    word = unicodedata.normalize('NFC', word).lower()
    typos = set()
    for index in range(len(word)):
        typos.add(word[:index] + word[index + 1:])
        typos.add(word[:index] + word[index] + word[index:])
        for key in NEIGHBOURS.get(word[index], ()):
            typos.add(word[:index] + key + word[index + 1:])
        if index < len(word) - 1 and word[index] != word[index + 1]:
            typos.add(word[:index] + word[index + 1] + word[index] + word[index + 2:])
    kept = {value for value in typos if len(value) >= 3 and value[0] == word[0] and not word.startswith(value)}
    kept |= _umlauts(word)
    kept.discard(word)
    return sorted(kept)


def variant_value(variants):
    """Value of the condition: ``(v1 OR v2 …)``."""
    return '(' + ' OR '.join(variants) + ')'


def variant_clause(variants):
    return {'field': FIELD, 'value': variant_value(variants)}


def plan_for(text, exact_terms=()):
    """``{word: [variants]}`` in the order of ``spelling_words``."""
    return {word: spelling_variants(word) for word in spelling_words(text, exact_terms)}


def matching_variant(name, variants):
    """The variant that is in the filename (ignoring case), the longest
    first; otherwise ``''``."""
    folded = unicodedata.normalize('NFC', name or '').lower()
    return next((value for value in sorted(variants, key=lambda item: (-len(item), item)) if value in folded), '')


def remove_word(text, word):
    """Search text without the word (the variant search searches for the other words)."""
    folded = word.casefold()
    pieces = [token.raw for token in parse_expression(text or '').tokens
              if token.kind != 'WORD' or token.raw.casefold() != folded]
    return ' '.join(pieces)


class ClauseQuery:
    """Query like ``query`` with an additional condition or another search text (spellings in the content).
    Passes everything else on to ``query``."""

    def __init__(self, query, *, clause=None, search_text=None):
        self._query = query
        self._clause = clause
        self._search_text = search_text

    def __getattr__(self, name):
        return getattr(self._query, name)

    @property
    def search_text(self):
        return self._query.search_text if self._search_text is None else self._search_text

    def criteria(self):
        criteria = list(self._query.criteria())
        if self._clause is not None:
            criteria.append(dict(self._clause))
        return criteria


def variant_query(query, word, variants):
    """Query of the variant search for ``word``: other words with their terms (empty if there is
    only one word), search filters unchanged, plus the condition on ``SYNOMDSearchFileName``."""
    from dataclasses import replace

    terms = tuple((key, values) for key, values in query.word_terms if key.casefold() != word.casefold())
    rest = replace(query, text=remove_word(query.text, word), word_terms=terms)
    return ClauseQuery(rest, clause=variant_clause(variants))

