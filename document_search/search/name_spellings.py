"""Abnahme S-d (Entwurf suchwoerter-0452f): Schreibweisen im Dateinamen, ohne Qt.

Punkt 2: Welche Wörter. Nur bei Suchtext ohne Operatoren (gleiche Regel wie
``expansion.py``: kein NOT, OR, AND, keine Klammern, kein ``*``, ``?``, ``!``, ``|``, ``&``, ``+``);
je Wort ab 5 Buchstaben, nicht in Anführungszeichen, ohne Ziffern, kein Datumswort. Es gilt das
Wort, wie es gesucht wird (nach Regel C oder „Gemeint“), nicht seine ähnlichen Begriffe.
Höchstens drei Wörter, die längsten.

Punkt 3: Varianten je Wort. Buchstabe fehlt, zwei Nachbarn vertauscht, Buchstabe doppelt,
Nachbartaste (QWERTZ), wie das Laborskript ``index_varianten.py``; erster Buchstabe fest, ohne
Anfänge des Worts, ohne das Wort selbst. Dazu Umlaute umgeschrieben in beide Richtungen
(ä/ae, ö/oe, ü/ue, ß/ss), nicht mit den übrigen Arten zusammen. Kein Wörterbuchfilter.

Punkte 4 und 5: Anfrage der Variantensuche, Übernahme der Treffer (Punkt 9 zählt ab S-e ohne Feldangabe).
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
    """Punkt 2: Wörter für die Variantensuche, höchstens drei, die längsten (bei gleicher Länge
    alphabetisch). Leer bei Operatoren im Text."""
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
    """Umlaute umgeschrieben in beide Richtungen: je Stelle einzeln und alle zusammen."""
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
    """Punkt 3: Varianten eines Wortes (klein geschrieben, sortiert)."""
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
    """Wert der Bedingung: ``(v1 OR v2 …)``."""
    return '(' + ' OR '.join(variants) + ')'


def variant_clause(variants):
    return {'field': FIELD, 'value': variant_value(variants)}


def plan_for(text, exact_terms=()):
    """``{Wort: [Varianten]}`` in der Reihenfolge der Wörter aus Punkt 2."""
    return {word: spelling_variants(word) for word in spelling_words(text, exact_terms)}


def matching_variant(name, variants):
    """Punkt 5: die Variante, die im Dateinamen steht (ohne Rücksicht auf Groß- und
    Kleinschreibung), die längste zuerst; sonst ``''``."""
    folded = unicodedata.normalize('NFC', name or '').lower()
    return next((value for value in sorted(variants, key=lambda item: (-len(item), item)) if value in folded), '')


def remove_word(text, word):
    """Suchtext ohne das Wort (Punkt 4: Suchwort der Variantensuche = die übrigen Wörter)."""
    folded = word.casefold()
    pieces = [token.raw for token in parse_expression(text or '').tokens
              if token.kind != 'WORD' or token.raw.casefold() != folded]
    return ' '.join(pieces)


class ClauseQuery:
    """Anfrage wie ``query`` mit zusätzlicher Bedingung (Punkt 4) oder anderem Suchtext (S-e, Punkt 3).
    Alles Übrige reicht sie an ``query`` weiter."""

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
    """Punkt 4: Anfrage der Variantensuche für ``word``: übrige Wörter mit ihren Begriffen (bei nur
    einem Wort leer), Suchfilter unverändert, dazu die Bedingung auf ``SYNOMDSearchFileName``."""
    from dataclasses import replace

    terms = tuple((key, values) for key, values in query.word_terms if key.casefold() != word.casefold())
    rest = replace(query, text=remove_word(query.text, word), word_terms=terms)
    return ClauseQuery(rest, clause=variant_clause(variants))

