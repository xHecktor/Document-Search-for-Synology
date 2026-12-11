"""Abnahme S-e (Entwurf schreibweisen-inhalt-0520): Schreibweisen im Inhalt, ohne Qt.

Punkt 1: Welche Wörter. Dieselbe Regel und Funktion wie S-d Punkt 2 (``name_spellings.spelling_words``).
Grundformen: das Wort und, wenn es ae, oe, ue oder ss enthält, jede Form mit ä, ö, ü, ß, die ein
deutsches Wort ist. Ohne deutsches Wörterbuch nur das Wort.

Punkt 2: Varianten je Grundform (Labor ``inhalt_gruppe.py``, ``inhalt_fundstelle.py``):
a. getrennt: jede Trennstelle als Phrase, nicht mit einem Stoppwort des Index und nicht, wenn beide
   Teile deutsche Wörter sind;
b. Umlaut anders gespeichert (Grundbuchstabe plus U+0308): Phrase bis zum Umlaut mit Grundbuchstabe, Rest;
c. Ligatur (ﬃ ﬄ ﬀ ﬁ ﬂ);
d. ue statt ü, u statt ü (auch ä, ö), l statt i, i statt l; nur, wenn die Variante kein deutsches Wort ist.
Ohne deutsches Wörterbuch: a ohne Wortprüfung, b und c.

Punkt 3: Texte der Anfragen A „(Varianten) NOT Grundformen“ (je höchstens ``QUERY_LIMIT`` Zeichen) und
B „(Varianten) übrige Wörter NOT Grundformen“.

Punkt 4: Annahme eines Treffers über seine Ausschnitte (``accept``).

``known`` ist überall eine Funktion ``Wort → bool`` (deutsches Hunspell) oder ``None`` (kein Wörterbuch).
"""
from __future__ import annotations

from dataclasses import dataclass
import html
import itertools
import re
import unicodedata

from .highlights import END, START
from .name_spellings import remove_word, spelling_words

# Stoppwörter des Index in Phrasen (englische Lucene-Liste, Labor ``inhalt_gruppe.py`` ``ENGLISCH``).
STOPWORDS = frozenset(
    'a an and are as at be but by for if in into is it no not of on or such that the their then '
    'there these they this to was will with'.split())
ENDINGS = ('', 's', 'es', 'e', 'en', 'n', 'ns', 'er', 'ern')
LIGATURES = (('ffi', 'ﬃ'), ('ffl', 'ﬄ'), ('ff', 'ﬀ'), ('fi', 'ﬁ'), ('fl', 'ﬂ'))
BASE_LETTER = {'ä': 'a', 'ö': 'o', 'ü': 'u'}
SPELLED = {'ä': 'ae', 'ö': 'oe', 'ü': 'ue'}
UMLAUT_FORMS = (('ae', 'ä'), ('oe', 'ö'), ('ue', 'ü'), ('ss', 'ß'))
DIAERESIS = '̈'
SOFT_HYPHEN = '­'
QUERY_LIMIT = 1000  # Punkt 3: längere Anfragen A auf mehrere verteilen
MAX_BASE_POSITIONS = 6  # höchstens 2**6 Formen mit Umlaut je Wort

SPLIT = 'getrennt'
STORED = 'Umlaut anders gespeichert'
LIGATURE = 'Ligatur'
L_FOR_I = 'l statt i'
I_FOR_L = 'i statt l'
LINE_END = 'getrennt am Zeilenende'
# Punkt 4: zwischen zwei markierten Teilen nur Leerzeichen, Tab, Zeilenumbruch, Trennstrich mit
# Zeilenumbruch, weicher Trennstrich oder U+0308.
SEPARATOR = re.compile(r'[ \t]*(?:[-‐‑‒–][ \t]*\n|\n|­\s*|̈)?[ \t]*')
MARK = re.compile(re.escape(START) + r'(.*?)' + re.escape(END), re.S)
TAG = re.compile(r'<[^>]+>')


def spelled_art(umlaut):
    return f'{SPELLED[umlaut]} statt {umlaut}'


def base_art(umlaut):
    return f'{BASE_LETTER[umlaut]} statt {umlaut}'


def art_order():
    """Reihenfolge der Arten im Trefferfilter (Punkt 7)."""
    return (SPLIT, *(spelled_art(u) for u in 'äöü'), *(base_art(u) for u in 'äöü'), L_FOR_I, I_FOR_L,
            LIGATURE, STORED)


@dataclass(frozen=True)
class Variant:
    """Eine Schreibweise: ``text`` wie in der Anfrage (Phrase in Anführungszeichen), ``art``,
    ``base`` (Grundform), ``word`` (Wort aus Punkt 1)."""
    text: str
    art: str
    base: str
    word: str

    @property
    def phrase(self):
        return self.text.startswith('"')

    @property
    def bare(self):
        return self.text.strip('"')


def normalized(word):
    return unicodedata.normalize('NFC', word or '').lower()


def content_words(text, exact_terms=()):
    """Punkt 1: dieselben Wörter wie S-d (höchstens drei, ab 5 Buchstaben, ohne Operatoren)."""
    return spelling_words(text, exact_terms)


def base_forms(word, known=None):
    """Punkt 1: Grundformen (klein geschrieben): das Wort, dazu jede Form mit ä, ö, ü, ß statt ae, oe,
    ue, ss, die ein deutsches Wort ist."""
    word = normalized(word)
    forms = [word]
    if known is None:
        return forms
    pattern = re.compile('|'.join(spelled for spelled, _ in UMLAUT_FORMS))
    targets = dict(UMLAUT_FORMS)
    positions = [match for match in pattern.finditer(word)][:MAX_BASE_POSITIONS]
    for count in range(1, len(positions) + 1):
        for chosen in itertools.combinations(positions, count):
            result, last = [], 0
            for match in chosen:
                result.append(word[last:match.start()])
                result.append(targets[match.group()])
                last = match.end()
            candidate = ''.join(result) + word[last:]
            if candidate not in forms and known(candidate):
                forms.append(candidate)
    return forms


def _split_variants(base, known):
    for index in range(1, len(base)):
        first, second = base[:index], base[index:]
        if first in STOPWORDS or second in STOPWORDS:
            continue
        if known is not None and len(first) > 1 and len(second) > 1 and known(first) and known(second):
            continue
        yield f'"{first} {second}"', SPLIT


def _stored_variants(base):
    for index, letter in enumerate(base[:-1]):
        if letter in BASE_LETTER:
            yield f'"{base[:index]}{BASE_LETTER[letter]} {base[index + 1:]}"', STORED


def _ligature_variants(base):
    for plain, joined in LIGATURES:
        if plain in base:
            yield base.replace(plain, joined), LIGATURE


def _letter_variants(base):
    for index, letter in enumerate(base):
        if letter in BASE_LETTER:
            yield base[:index] + SPELLED[letter] + base[index + 1:], spelled_art(letter)
            yield base[:index] + BASE_LETTER[letter] + base[index + 1:], base_art(letter)
        elif letter == 'i':
            yield base[:index] + 'l' + base[index + 1:], L_FOR_I
        elif letter == 'l':
            yield base[:index] + 'i' + base[index + 1:], I_FOR_L


def content_variants(word, known=None):
    """Punkt 2: Varianten aller Grundformen eines Wortes (ohne die Grundformen selbst), je Text einmal."""
    bases = base_forms(word, known)
    word = normalized(word)
    found = {}
    for base in bases:
        candidates = [*_split_variants(base, known), *_stored_variants(base), *_ligature_variants(base)]
        if known is not None:
            candidates += [(text, art) for text, art in _letter_variants(base) if not known(text)]
        for text, art in candidates:
            if text.strip('"') in bases or text in found:
                continue
            found[text] = Variant(text, art, base, word)
    return list(found.values())


def _not_clause(bases):
    return ''.join(f' NOT {base}' for base in bases)


def queries_a(variants, bases, limit=QUERY_LIMIT):
    """Punkt 3: Anfrage A „(Varianten) NOT Grundformen“, auf mehrere verteilt, wenn eine länger als
    ``limit`` Zeichen würde. Ergebnis: Liste ``(Text, Varianten)``."""
    tail = _not_clause(bases)
    result, group = [], []

    def text_for(items):
        return '(' + ' OR '.join(item.text for item in items) + ')' + tail

    for variant in variants:
        if group and len(text_for([*group, variant])) > limit:
            result.append((text_for(group), group))
            group = []
        group.append(variant)
    if group:
        result.append((text_for(group), group))
    return result


def rest_text(query, word):
    """Übrige Wörter wie in der normalen Suche (mit ihren Begriffen), ohne ``word``."""
    from dataclasses import replace

    terms = tuple((key, values) for key, values in query.word_terms if key.casefold() != word.casefold())
    return replace(query, text=remove_word(query.text, word), word_terms=terms).search_text


def query_b(variants, rest, bases, limit=QUERY_LIMIT):
    """Punkt 3: Anfrage B „(Varianten) übrige Wörter NOT Grundformen“, je höchstens ``limit`` Zeichen."""
    tail = (' ' + rest if rest else '') + _not_clause(bases)
    result, group = [], []

    def text_for(items):
        return '(' + ' OR '.join(item.text for item in items) + ')' + tail

    for variant in variants:
        if group and len(text_for([*group, variant])) > limit:
            result.append(text_for(group))
            group = []
        group.append(variant)
    if group:
        result.append(text_for(group))
    return result


# Punkt 4: Annahme --------------------------------------------------------------------------------
@dataclass(frozen=True)
class Finding:
    """Angenommene Fundstelle: Art (Trefferfilter), Text „Gefunden als“, Art für die Vorschau."""
    art: str
    found: str
    detail: str


def prepared(fragment):
    """Ausschnitt wie in der App: NAS-Markierung als START/END, Tags entfernt, HTML-Zeichen umgewandelt."""
    text = fragment.replace('<em>', START).replace('</em>', END)
    return html.unescape(TAG.sub('', text)).replace('\r', '')


def _letter(character):
    return bool(character) and (character.isalpha() or character == DIAERESIS
                                or unicodedata.category(character) == 'Mn')


def _fits(value, bases):
    value = normalized(value)
    return any(value.startswith(base) and value[len(base):] in ENDINGS for base in bases)


def _joined(first, between, second):
    """Text „Gefunden als“: Zeilenumbruch und weicher Trennstrich fallen weg (bzw. werden „-“)."""
    if DIAERESIS in between:
        return unicodedata.normalize('NFC', first + DIAERESIS + second)
    middle = between.replace(SOFT_HYPHEN, '-').replace('\n', '').replace('\t', ' ')
    middle = re.sub(r'(-)\s+', r'\1', middle)
    return first + middle + second


def accept(snippets, bases, variants):
    """Punkt 4: ``Finding`` für den ersten Ausschnitt, der eine Schreibweise frei stehend zeigt; sonst
    ``None``. ``bases`` sind die Grundformen, ``variants`` die gesuchten ``Variant``."""
    bases = [normalized(base) for base in bases]
    singles = [(normalized(item.bare), item.art) for item in variants if not item.phrase]
    singles.sort(key=lambda pair: -len(pair[0]))
    for fragment in snippets or ():
        if not isinstance(fragment, str):
            continue
        text = prepared(fragment)
        marks = [(match.start(), match.end(), match.group(1)) for match in MARK.finditer(text)]
        if not marks:
            continue

        def before(position):
            return text[position - 1:position] if position else ''

        def after(position):
            return text[position:position + 1]

        for number, (start, end, inner) in enumerate(marks):
            free_left = not _letter(before(start))
            if free_left and not _letter(after(end)):
                folded = normalized(inner)
                for value, art in singles:
                    if folded.startswith(value) and folded[len(value):] in ENDINGS:
                        return Finding(art, inner, art)
            if number + 1 < len(marks) and free_left:
                start2, end2, inner2 = marks[number + 1]
                between = text[end:start2]
                if SEPARATOR.fullmatch(between) and not _letter(after(end2)):
                    together = inner + (DIAERESIS if DIAERESIS in between else '') + inner2
                    if _fits(together, bases):
                        if DIAERESIS in between:
                            return Finding(STORED, _joined(inner, between, inner2), STORED)
                        line_end = '\n' in between or SOFT_HYPHEN in between
                        return Finding(SPLIT, _joined(inner, between, inner2), LINE_END if line_end else SPLIT)
    return None


def snippet_marks(text):
    """Testlauf: Plan schreibt Marken als «…»; daraus Ausschnitte mit den Marken der NAS."""
    return text.replace('«', START).replace('»', END)
