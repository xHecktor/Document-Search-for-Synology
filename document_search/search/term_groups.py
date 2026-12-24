"""Gruppen ähnlicher Begriffe eines Wortes in fester Folge (Auftrag 44 B, Entwurf 0510b).

Fenster „Ähnliche Begriffe verwalten“ und Planer verwenden dieselbe Einteilung (09.12.):
eigene Begriffe (wie bis 0.44.0 immer zuerst gesucht), Wortformen, die Bedeutungen in
Menüreihenfolge, die Übersetzungen je Sprache und Sachgebiet, zuletzt je Sprache die Übersetzungen ohne
Bedeutungsangabe (WikDict ``is_good = 0``, nach Score, nie vorab angehakt, nur angehakt
gesucht, nicht im Menü am Wort). Verschoben wird nur innerhalb einer Gruppe.

Rang in der Gruppe: zuerst die gespeicherte Reihenfolge des Wortes (``TermsStore`` ``order``), dann
die Reihenfolge des Menüs am Wort (gemerkte Wahl, Punkte, Häufigkeit). Die bisherige Reihenfolge lag
über alle Begriffe; auf eine Gruppe beschränkt ergibt sie deren neuen Rang. So wird der alte Rang
ohne eigenen Umbau der gespeicherten Daten in die Gruppenfolge umgerechnet; beim nächsten Verschieben
schreibt das Fenster die Reihenfolge Gruppe für Gruppe neu.
"""
from dataclasses import dataclass, field

from PySide6.QtCore import QObject


class TermGroupTexts(QObject):
    pass


KINDS = ('own', 'form', 'meaning', 'translation', 'unverified')
# Arten, die das Menü am Wort anbietet; ``unverified`` nur im Fenster (09.12.).
MENU_KINDS = ('own', 'form', 'meaning', 'translation')


@dataclass
class TermGroup:
    """``name`` is the text of a meaning (its first terms); the other kinds name themselves in ``title``."""

    kind: str
    name: str
    terms: list = field(default_factory=list)
    number: int = 0  # Bedeutung 1, 2, … (nur ``meaning`` aus dem Wörterbuch; 0 bei mitgelieferten Vorschlägen)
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
    except Exception:  # ohne Qt oder unbekannter Code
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
    """Gruppen zu ``word`` in fester Folge; jeder Begriff steht nur in der ersten Gruppe, in der er vorkommt.

    ``extra_own``: weitere eigene Begriffe (Vorgaben ohne Begriffsspeicher)."""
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

    own = list(store.entry(word)['added']) if store is not None else []
    own.extend(term for term in extra_own if term.casefold() not in {value.casefold() for value in own})
    # Mitgelieferte Vorgaben (``DEFAULT_ADDITIONS``), die niemand selbst hinzugefügt hat, sind Vorschläge wie bis
    # 0.44.0 (hinter den Bedeutungen, nicht vorab angehakt), keine eigenen Begriffe.
    # Ohne Deutsch entfallen sie (``without_builtin``).
    from .expansion import builtin_additions, without_builtin
    manual = {term.casefold() for term in (store.entry(word).get('manual_added', ()) if store is not None else ())}
    own = without_builtin(word, own, {*manual, *(term.casefold() for term in extra_own)}, languages)
    automatic = {term.casefold() for term in builtin_additions(word, languages)} - manual
    suggestions = [term for term in own if term.casefold() in automatic]
    own = [term for term in own if term.casefold() not in automatic]
    groups = [TermGroup('own', '', fresh(own, _own))]
    forms = (dictionary.inflections(word, filename=mode == 'name', data=data) if dictionary is not None
             else word_forms(word, filename=mode == 'name'))
    groups.append(TermGroup('form', '', fresh(forms, _own)))
    if dictionary is not None:
        # Wie das Menü am Wort (``related_groups``): ein Begriff gehört zur ersten Bedeutung, in der er
        # steht; die Bedeutungen folgen der Häufigkeit ihrer Begriffe, die Begriffe ihrem Rang.
        senses = [(index, terms) for index, sense in enumerate(dictionary.synonym_senses(word, data=data))
                  if (terms := fresh(sense))]
        senses.sort(key=lambda item: -sum(frequency(term, language) for term in item[1]))
        for number, (_, terms) in enumerate(senses, 1):
            terms.sort(key=lambda term: rank(term, language))
            groups.append(TermGroup('meaning', ', '.join(terms[:3]), terms, number=number, language=language))
        if suggestions := fresh(suggestions, _own):
            groups.append(TermGroup('meaning', ', '.join(suggestions[:3]), suggestions, language=language))
        translations = {}
        for code, meanings in dictionary.translation_senses(word, data=data):
            for sense in meanings:
                description = getattr(sense, 'description', '') or ''
                topic, separator, _ = description.partition(':')
                topic = topic.strip() if separator else ''
                group = translations.get((code, topic))
                if group is None:
                    group = translations[(code, topic)] = TermGroup(
                        'translation', '', [], language=code, topic=topic)
                group.terms.extend(sorted(fresh(sense, _phrase), key=lambda term, code=code: rank(term, code)))
        groups.extend(translations.values())
        unverified = getattr(dictionary, 'unverified_translations', None)
        for code, terms in (unverified(word, data=data) if unverified is not None else ()):
            # Reihenfolge von WikDict (Score); nur der gespeicherte Rang des Fensters geht vor.
            groups.append(TermGroup('unverified', '', fresh(terms, _phrase), language=code))
    if dictionary is None and (suggestions := fresh(suggestions, _own)):
        groups.append(TermGroup('meaning', ', '.join(suggestions[:3]), suggestions))
    order = {term.casefold(): index for index, term in enumerate(store.entry(word).get('order', ()))} if store else {}
    for group in groups:
        if order:
            group.terms = [term for _, term in sorted(enumerate(group.terms), key=lambda pair: (
                pair[1].casefold() not in order, order.get(pair[1].casefold(), 0), pair[0]))]
    return [group for group in groups if group.terms]


def checked_unverified(groups, word, store):
    """Übersetzungen ohne Bedeutungsangabe, die angehakt sind (gemerkte Wahl ``True``), in Gruppenfolge.

    Für den Planer (Strang 1, O3): nur diese nimmt er auf, nie vorab angehakt (09.12.)."""
    if store is None:
        return []
    excluded = {term.casefold() for term in store.entry(word).get('excluded', ())}
    return [term for group in groups if group.kind == 'unverified' for term in group.terms
            if term.casefold() not in excluded and store.choice(word, term) is True]


def flat_order(groups):
    """Alle Begriffe in Gruppenfolge."""
    return [term for group in groups for term in group.terms]


def positions(groups):
    """``{begriff.casefold(): (Art, Stelle)}`` für den Planer."""
    return {term.casefold(): (group.rank, index)
            for index, (group, term) in enumerate((group, term) for group in groups for term in group.terms)}


def moved(groups, term, delta=None, *, top=False):
    """Neue Gesamtreihenfolge nach dem Verschieben von ``term`` innerhalb seiner Gruppe, sonst ``None``."""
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
    """Eingeschaltete WikDict-Paare (Fremdsprache), wie ``Thesaurus.read_translation_senses`` sie liest;
    ohne Deutsch keine."""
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
        except Exception:  # ungültiges Sprachpaar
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

    German comes from OpenThesaurus (``lookup``); added are the headwords of the LibreOffice thesauri of chosen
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
        except Exception:  # Thesaurus nicht lesbar: ohne seine Wörter
            continue
    wikdict = getattr(dictionary, 'wikdict', None)
    for code in translation_pairs(dictionary):
        for word in in_portions(wikdict.headwords(code)):
            result.setdefault(word, set()).add(code)
    return result


def source_summary(dictionary):
    """Zeile „Quellen: …“ unter dem Fenster (Entwurf 0510b, Legende 4)."""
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
