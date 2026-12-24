"""Spellings in the content, without Qt.

1. Which words. The same rule and function as for filenames (``name_spellings.spelling_words``).
Base forms: the word and, if it contains ae, oe, ue or ss, every form with ä, ö, ü, ß that is a
German word. Without a German dictionary only the word.

2. Variants per base form (chosen by measurements on the NAS):
a. split: every split point as a phrase, but not with a stop word of the index and not if both
   parts are German words;
b. umlaut stored differently (base letter plus U+0308): phrase up to the umlaut with base letter, rest;
c. ligature (ﬃ ﬄ ﬀ ﬁ ﬂ);
d. ue for ü, u for ü (also ä, ö), l for i, i for l; only if the variant is not a German word.
Without a German dictionary: a without the word check, b and c.

3. Texts of the queries A "(variants) NOT base forms" (at most ``QUERY_LIMIT`` characters each) and
B "(variants) other words NOT base forms".

4. Accepting a result by its snippets (``accept``).

``known`` is always a function ``word → bool`` (German Hunspell) or ``None`` (no dictionary).
"""
from __future__ import annotations

from dataclasses import dataclass
import html
import itertools
import re
import unicodedata

from .highlights import END, START
from .name_spellings import remove_word, spelling_words

# Stop words of the index in phrases (English Lucene list, measured on the NAS).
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
QUERY_LIMIT = 1000  # spread longer queries A over several
MAX_BASE_POSITIONS = 6  # at most 2**6 forms with umlauts per word

SPLIT = 'split'
STORED = 'umlaut stored differently'
LIGATURE = 'ligature'
L_FOR_I = 'l instead of i'
I_FOR_L = 'i instead of l'
LINE_END = 'split at line end'
# Between two marked parts only spaces, tab, line break, hyphen with
# line break, soft hyphen or U+0308.
SEPARATOR = re.compile(r'[ \t]*(?:[-‐‑‒–][ \t]*\n|\n|­\s*|̈)?[ \t]*')
MARK = re.compile(re.escape(START) + r'(.*?)' + re.escape(END), re.S)
TAG = re.compile(r'<[^>]+>')


def spelled_kind(umlaut):
    return f'{SPELLED[umlaut]} instead of {umlaut}'


def base_kind(umlaut):
    return f'{BASE_LETTER[umlaut]} instead of {umlaut}'


def kind_order():
    """Order of the kinds in the result filter."""
    return (SPLIT, *(spelled_kind(u) for u in 'äöü'), *(base_kind(u) for u in 'äöü'), L_FOR_I, I_FOR_L,
            LIGATURE, STORED)


@dataclass(frozen=True)
class Variant:
    """One spelling: ``text`` as in the query (a phrase in quotation marks), ``kind``,
    ``base`` (base form), ``word`` (word from ``content_words``)."""
    text: str
    kind: str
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
    """The same words as for filenames (at most three, from 5 letters, without operators)."""
    return spelling_words(text, exact_terms)


def base_forms(word, known=None):
    """Base forms (lower case): the word, and every form with ä, ö, ü, ß instead of ae, oe,
    ue, ss that is a German word."""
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
            yield base[:index] + SPELLED[letter] + base[index + 1:], spelled_kind(letter)
            yield base[:index] + BASE_LETTER[letter] + base[index + 1:], base_kind(letter)
        elif letter == 'i':
            yield base[:index] + 'l' + base[index + 1:], L_FOR_I
        elif letter == 'l':
            yield base[:index] + 'i' + base[index + 1:], I_FOR_L


def content_variants(word, known=None):
    """Variants of all base forms of a word (without the base forms themselves), each text once."""
    bases = base_forms(word, known)
    word = normalized(word)
    found = {}
    for base in bases:
        candidates = [*_split_variants(base, known), *_stored_variants(base), *_ligature_variants(base)]
        if known is not None:
            candidates += [(text, kind) for text, kind in _letter_variants(base) if not known(text)]
        for text, kind in candidates:
            if text.strip('"') in bases or text in found:
                continue
            found[text] = Variant(text, kind, base, word)
    return list(found.values())


def _not_clause(bases):
    return ''.join(f' NOT {base}' for base in bases)


def queries_a(variants, bases, limit=QUERY_LIMIT):
    """Query A "(variants) NOT base forms", spread over several if one would be longer than
    ``limit`` characters. Result: list of ``(text, variants)``."""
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
    """Other words as in the normal search (with their terms), without ``word``."""
    from dataclasses import replace

    terms = tuple((key, values) for key, values in query.word_terms if key.casefold() != word.casefold())
    return replace(query, text=remove_word(query.text, word), word_terms=terms).search_text


def query_b(variants, rest, bases, limit=QUERY_LIMIT):
    """Query B "(variants) other words NOT base forms", at most ``limit`` characters each."""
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


# Accepting results -------------------------------------------------------------------------------
@dataclass(frozen=True)
class Finding:
    """Accepted match: kind (result filter), text of "Found as", kind for the preview."""
    kind: str
    found: str
    detail: str


def prepared(fragment):
    """Snippet as in the app: NAS marks as START/END, tags removed, HTML characters converted."""
    text = fragment.replace('<em>', START).replace('</em>', END)
    return html.unescape(TAG.sub('', text)).replace('\r', '')


def _letter(character):
    return bool(character) and (character.isalpha() or character == DIAERESIS
                                or unicodedata.category(character) == 'Mn')


def _fits(value, bases):
    value = normalized(value)
    return any(value.startswith(base) and value[len(base):] in ENDINGS for base in bases)


def _joined(first, between, second):
    """Text of "Found as": line break and soft hyphen are dropped (or become "-")."""
    if DIAERESIS in between:
        return unicodedata.normalize('NFC', first + DIAERESIS + second)
    middle = between.replace(SOFT_HYPHEN, '-').replace('\n', '').replace('\t', ' ')
    middle = re.sub(r'(-)\s+', r'\1', middle)
    return first + middle + second


def accept(snippets, bases, variants):
    """``Finding`` for the first snippet that shows a spelling as a separate word; otherwise
    ``None``. ``bases`` are the base forms, ``variants`` the searched ``Variant`` objects."""
    bases = [normalized(base) for base in bases]
    singles = [(normalized(item.bare), item.kind) for item in variants if not item.phrase]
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
                for value, kind in singles:
                    if folded.startswith(value) and folded[len(value):] in ENDINGS:
                        return Finding(kind, inner, kind)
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
    """Test run: the plan writes marks as «…»; turned into snippets with the marks of the NAS."""
    return text.replace('«', START).replace('»', END)
