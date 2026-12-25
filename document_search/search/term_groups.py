"""Groups of similar terms of a word in a fixed order.

The window "Manage similar terms" and the planner use the same grouping:
own terms (always searched first, as up to 0.44.0), word forms, the meanings in
menu order, the translations by language and subject, last by language the translations without
meaning information (WikDict ``is_good = 0``, by score, never checked in advance, searched only
when checked, not in the menu at the word). Terms move only inside a group.

Rank in the group: first the saved order of the word (``TermsStore`` ``order``), then
the order of the menu at the word (remembered choice, score, frequency). The earlier order covered
all terms; limited to one group it gives that group's new rank. This converts the old rank
into the group order without a separate migration of the saved data; at the next move
the window writes the order again group by group.
"""
from dataclasses import dataclass, field

from PySide6.QtCore import QObject


class TermGroupTexts(QObject):
    pass


KINDS = ('own', 'form', 'meaning', 'translation', 'unverified')
# Kinds offered by the menu at the word; ``unverified`` only in the window.
MENU_KINDS = ('own', 'form', 'meaning', 'translation')


@dataclass
class TermGroup:
    """``name`` is the text of a meaning (its first terms); the other kinds name themselves in ``title``."""

    kind: str
    name: str
    terms: list = field(default_factory=list)
    number: int = 0  # meaning 1, 2, … (only ``meaning`` from the dictionary; 0 for built-in suggestions)
    language: str = ''
    topic: str = ''

    @property
    def rank(self):
        return KINDS.index(self.kind)

    @property
    def title(self):
        """Heading in the interface language; built when shown."""
        if self.kind == 'own':
            return TermGroupTexts.tr('Own terms')
        if self.kind == 'form':
            return TermGroupTexts.tr('Word forms')
        if self.kind == 'translation':
            return translation_title(self.language, self.topic)
        if self.kind == 'unverified':
            return unverified_title(self.language)
        return self.name


def _word(term):
    from .related_terms import valid_word
    return valid_word(term)


def _phrase(term):
    from .related_terms import valid_word
    return isinstance(term, str) and 0 < len(term) <= 80 and all(valid_word(piece) for piece in term.split())


def _own(term):
    return isinstance(term, str) and 0 < len(term.strip()) and len(term) <= 80


def _language_name(code):
    try:
        from .mythes import language_name
        return language_name(code)
    except Exception:  # without Qt or unknown code
        return code


def translation_title(language, topic):
    #: Group of translations; %1 is the language.
    title = TermGroupTexts.tr('Translation (%1)').replace('%1', _language_name(language)) if language else TermGroupTexts.tr('Translation')
    #: Group of translations: %1 translation and language, %2 subject area from the dictionary.
    return TermGroupTexts.tr('%1 · %2').replace('%1', title).replace('%2', topic) if topic else title


def unverified_title(language):
    #: Group of translations without meaning information; %1 is the language.
    return TermGroupTexts.tr('Translation (%1), without meaning information').replace('%1', _language_name(language))


def term_groups(word, dictionary=None, store=None, *, data=None, mode='all', extra_own=()):
    """Groups for ``word`` in a fixed order; each term is only in the first group in which it occurs.

    ``extra_own``: further own terms (defaults without a term store)."""
    from .document_languages import DocumentLanguages
    from .related_terms import word_forms

    if dictionary is not None and data is None:
        data = dictionary.word_data(word)
    languages = DocumentLanguages.of(dictionary)
    language = getattr(data, 'language', '') or languages.unmarked

    def frequency(term, code):
        try:
            return dictionary.frequency(term, code or languages.unmarked) if hasattr(dictionary, 'frequency') else 0
        except Exception:
            return 0

    score_of = getattr(store, 'score', None)

    def rank(term, code):
        chosen = store.choice(word, term) if store is not None else None
        score = score_of(word, term) if score_of is not None else 0
        return chosen is not True, -score, -frequency(term, code)

    seen = {word.casefold()}

    def fresh(terms, valid=_word):
        result = []
        for term in terms:
            if not valid(term):
                continue
            key = term.casefold()
            if key not in seen:
                seen.add(key)
                result.append(term)
        return result

    own, suggestions = _own_terms(word, store, extra_own, languages)
    forms = (dictionary.inflections(word, filename=mode == 'name', data=data) if dictionary is not None
             else word_forms(word, filename=mode == 'name'))
    groups = [TermGroup('own', '', fresh(own, _own)), TermGroup('form', '', fresh(forms, _own))]
    if dictionary is not None:
        # Like the menu at the word (``related_groups``): a term belongs to the first meaning that
        # contains it; the meanings follow the frequency of their terms, the terms their rank.
        senses = [terms for sense in dictionary.synonym_senses(word, data=data) if (terms := fresh(sense))]
        senses.sort(key=lambda terms: -sum(frequency(term, language) for term in terms))
        for number, terms in enumerate(senses, 1):
            terms.sort(key=lambda term: rank(term, language))
            groups.append(TermGroup('meaning', ', '.join(terms[:3]), terms, number=number, language=language))
    if suggestions := fresh(suggestions, _own):
        groups.append(TermGroup('meaning', ', '.join(suggestions[:3]), suggestions,
                                language=language if dictionary is not None else ''))
    if dictionary is not None:
        groups.extend(_translation_groups(dictionary.translation_senses(word, data=data), fresh, rank))
        unverified = getattr(dictionary, 'unverified_translations', None)
        for code, terms in (unverified(word, data=data) if unverified is not None else ()):
            # Order of WikDict (score); only the saved rank of the window comes first.
            groups.append(TermGroup('unverified', '', fresh(terms, _phrase), language=code))
    _apply_saved_order(groups, store.entry(word).get('order', ()) if store else ())
    return [group for group in groups if group.terms]


def _own_terms(word, store, extra_own, languages):
    """Personal terms of the word and the supplied ones that nobody added.

    Supplied defaults (``DEFAULT_ADDITIONS``) are suggestions as up to 0.44.0 (after the meanings, not
    checked in advance). Without German they are left out (``without_builtin``)."""
    from .expansion import builtin_additions, without_builtin

    entry = store.entry(word) if store is not None else {'added': ()}
    own = list(entry['added'])
    known = {value.casefold() for value in own}
    own.extend(term for term in extra_own if term.casefold() not in known)
    manual = {term.casefold() for term in entry.get('manual_added', ())}
    own = without_builtin(word, own, {*manual, *(term.casefold() for term in extra_own)}, languages)
    supplied = {term.casefold() for term in builtin_additions(word, languages)} - manual
    return ([term for term in own if term.casefold() not in supplied],
            [term for term in own if term.casefold() in supplied])


def _translation_groups(senses, fresh, rank):
    """One group per language and subject; the subject stands before the colon of a description."""
    groups = {}
    for code, meanings in senses:
        for sense in meanings:
            topic, separator, _ = (getattr(sense, 'description', '') or '').partition(':')
            topic = topic.strip() if separator else ''
            group = groups.setdefault((code, topic), TermGroup('translation', '', [], language=code, topic=topic))
            group.terms.extend(sorted(fresh(sense, _phrase), key=lambda term, code=code: rank(term, code)))
    return groups.values()


def _apply_saved_order(groups, saved):
    """Inside each group the terms of the saved order first; the others keep their order."""
    order = {term.casefold(): index for index, term in enumerate(saved)}
    for group in groups:
        group.terms.sort(key=lambda term: order.get(term.casefold(), len(saved)))


def checked_unverified(groups, word, store):
    """Translations without meaning information that are checked (remembered choice ``True``), in group order.

    For the planner: it takes only these, never checked in advance."""
    if store is None:
        return []
    excluded = {term.casefold() for term in store.entry(word).get('excluded', ())}
    return [term for group in groups if group.kind == 'unverified' for term in group.terms
            if term.casefold() not in excluded and store.choice(word, term) is True]


def flat_order(groups):
    """All terms in group order."""
    return [term for group in groups for term in group.terms]


def positions(groups):
    """``{term.casefold(): (kind, position)}`` for the planner."""
    return {term.casefold(): (group.rank, index)
            for index, (group, term) in enumerate((group, term) for group in groups for term in group.terms)}


def moved(groups, term, delta=None, *, top=False):
    """New overall order after moving ``term`` inside its group, otherwise ``None``."""
    for group in groups:
        keys = [value.casefold() for value in group.terms]
        if term.casefold() not in keys:
            continue
        index = keys.index(term.casefold())
        target = 0 if top else index + (delta or 0)
        if not 0 <= target < len(group.terms) or target == index:
            return None
        terms = list(group.terms)
        terms.insert(target, terms.pop(index))
        return [value for other in groups for value in (terms if other is group else other.terms)]
    return None


def translation_pairs(dictionary):
    """Enabled WikDict pairs (foreign language) as ``Thesaurus.read_translation_senses`` reads them;
    none without German."""
    from .document_languages import DocumentLanguages

    wikdict = getattr(dictionary, 'wikdict', None)
    if wikdict is None or not DocumentLanguages.of(dictionary).german:
        return ()
    status = getattr(dictionary, 'wikdict_status', {}) or {}
    offered = tuple(status)
    if not getattr(dictionary, 'background', False) and hasattr(dictionary, 'translation_languages'):
        offered = dictionary.translation_languages()
    off = set(getattr(dictionary, 'disabled_translations', ()) or ())
    result = []
    for code in offered:
        try:
            if code not in off and (code in status or wikdict.path(code).exists()):
                result.append(code)
        except Exception:  # invalid language pair
            continue
    return tuple(result)


PORTION = 500


def in_portions(words):
    """Hand out ``words`` and give up the GIL after each portion, so that the interface thread gets its turn."""
    from time import sleep

    for count, word in enumerate(words, 1):
        yield word
        if count % PORTION == 0:
            sleep(0)


def word_languages(dictionary):
    """Words of foreign languages for the left list of the window: ``{word: {language, …}}`` (lower case).

    German comes from OpenThesaurus (``lookup``); in addition the headwords of the LibreOffice thesauri of chosen
    languages and the foreign words of every enabled WikDict pair. Runs in the background, in portions."""
    from .document_languages import DocumentLanguages

    result = {}
    languages = DocumentLanguages.of(dictionary)
    for item in getattr(dictionary, 'mythes', ()) or ():
        code = item.language.split('-')[0]
        if not languages.selected(item.language):
            continue
        try:
            words = item.entries[1]
            for word in in_portions(words):
                result.setdefault(str(word).casefold(), set()).add(code)
        except Exception:  # thesaurus not readable: without its words
            continue
    wikdict = getattr(dictionary, 'wikdict', None)
    for code in translation_pairs(dictionary):
        for word in in_portions(wikdict.headwords(code)):
            result.setdefault(word, set()).add(code)
    return result


def source_summary(dictionary):
    """Line "Sources: …" below the window."""
    from .document_languages import DocumentLanguages

    parts = []
    languages = DocumentLanguages.of(dictionary)
    try:
        if languages.german and dictionary.installed():
            from .related_terms import date_label

            status = dictionary.status()
            #: Source of similar terms: %1 is the date of the OpenThesaurus dictionary, as in "As of 05.03.2026".
            parts.append(TermGroupTexts.tr('OpenThesaurus, %1').replace('%1', date_label(status)) if status and status != '–' else 'OpenThesaurus')
    except Exception:
        pass
    office = sorted({item.language.split('-')[0] for item in languages.select(getattr(dictionary, 'mythes', ()) or ())},
                    key=_language_name)
    if office:
        #: Source of similar terms: %1 lists the languages of the LibreOffice thesauri.
        parts.append(TermGroupTexts.tr('LibreOffice: %1').replace('%1', ', '.join(_language_name(code) for code in office)))
    pairs = sorted(translation_pairs(dictionary), key=_language_name)
    if pairs:
        #: A WikDict language pair; %1 is the other language.
        pair = TermGroupTexts.tr('German–%1')
        #: Source of similar terms: %1 lists the WikDict language pairs.
        parts.append(TermGroupTexts.tr('WikDict: %1').replace('%1', ', '.join(pair.replace('%1', _language_name(code)) for code in pairs)))
    #: Line under the similar terms window; %1 lists the dictionaries.
    return TermGroupTexts.tr('Sources: %1').replace('%1', ' · '.join(parts) if parts else TermGroupTexts.tr('no dictionaries set up'))
