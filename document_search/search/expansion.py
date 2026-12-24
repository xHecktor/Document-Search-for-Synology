"""Bounded, explicit, local query expansion. No document index or external service."""

from dataclasses import dataclass, replace
import re

from .interpretation import has_operators, word_operator
from .expression import MAX_TEXT, Word, interface_operators, is_placeholder, parse_expression
from .nas_query import NasQuery
from .query import literal
from .term_groups import KINDS, checked_unverified, positions, term_groups
from ..errors import ConfigurationError
from PySide6.QtCore import QObject


class ExpansionTexts(QObject):
    pass


# Application-authored, deliberately small German vocabulary under this project's MIT license.
DEFAULT_GROUPS = (
    (
        "Impfung",
        "Impfungen",
        "Impfbescheinigung",
        "Impfbescheinigungen",
        "Impfnachweis",
        "Impfnachweise",
        "Impfpass",
    ),
    ("Rechnung", "Rechnungen", "Rechnungsbeleg", "Rechnungsbelege"),
    ("Kündigung", "Kündigungen", "Kuendigung", "Kuendigungen"),
    (
        "Versicherung",
        "Versicherungen",
        "Versicherungsnachweis",
        "Versicherungsnachweise",
    ),
    ("Arbeitsvertrag", "Arbeitsverträge", "Arbeitsvertraege"),
)



DEFAULT_ADDITIONS = {
    'impfung': ('Impfbescheinigung', 'Impfnachweis', 'Impfpass'),
    'rechnung': ('Rechnungsbeleg',),
    'versicherung': ('Versicherungsnachweis',),
}


def variant_language_labels(dictionary, variants, remembered=(), *, vocabulary=None):
    from .document_languages import DocumentLanguages
    from .mythes import language_name

    if dictionary is None:
        return {}
    languages = DocumentLanguages.of(dictionary)
    words = {variant.source_word for variant in variants if variant.source_word}
    words.update(word for word, _ in remembered)
    result = {}
    for word in words:
        data = vocabulary.get(word.casefold()) if vocabulary is not None else dictionary.word_data(word)
        if data is None:
            continue
        if languages.marked(data.language):
            label = language_name(data.language)
            result.update({(variant.source_word, variant.related_word): label for variant in variants
                           if variant.source_word == word and (variant.category == 'synonym' or variant.is_word_form)})
        for term, (language, _) in dictionary.translations(word, data=data).items():
            if languages.marked(language):
                result.setdefault((word, term), language_name(language))
    return result


def builtin_additions(word, languages):
    """The supplied German terms of a word, only while German is a language of the documents."""
    return DEFAULT_ADDITIONS.get(word.casefold(), ()) if languages.german else ()


def without_builtin(word, terms, manual, languages):
    """``terms`` without the supplied German ones that nobody added, if German is not chosen."""
    if languages.german:
        return tuple(terms)
    supplied = {term.casefold() for term in DEFAULT_ADDITIONS.get(word.casefold(), ())}
    supplied -= {term.casefold() for term in manual}
    return tuple(term for term in terms if term.casefold() not in supplied)


def builtin_key(group):return group[0].casefold()


def validate_disabled(values):
    known={builtin_key(group) for group in DEFAULT_GROUPS}
    if not isinstance(values,(list,tuple)) or any(not isinstance(value,str) or value not in known for value in values):
        raise ConfigurationError(lambda: ExpansionTexts.tr("Invalid switched-off related terms."))
    return tuple(dict.fromkeys(values))


def validate_groups(groups):
    if not isinstance(groups, (list, tuple)) or len(groups) > 100:
        raise ConfigurationError(lambda: ExpansionTexts.tr("Use at most 100 related terms."))
    result = []
    seen = set()
    for group in groups:
        if (
            not isinstance(group, (list, tuple))
            or not 2 <= len(group) <= 20
            or any(
                not isinstance(term, str)
                or not 1 <= len(term.strip()) <= 80
                or not re.fullmatch(r"[\wÄÖÜäöüß -]+", term.strip())
                for term in group
            )
        ):
            raise ConfigurationError(
                lambda: ExpansionTexts.tr("Related terms need 2–20 words or terms, without search operators.")
            )
        cleaned = tuple(dict.fromkeys(term.strip() for term in group))
        if any(word_operator(term) for term in cleaned):
            raise ConfigurationError(lambda: ExpansionTexts.tr("Search operators are not related terms."))
        if len(cleaned) < 2 or any(term.casefold() in seen for term in cleaned):
            raise ConfigurationError(
                lambda: ExpansionTexts.tr("Terms may belong to only one set of related terms.")
            )
        seen.update(term.casefold() for term in cleaned)
        result.append(cleaned)
    return tuple(result)


# Stufen des Planers (Kategorie der Variante); ``UNVERIFIED`` nur angehakt (``term_groups.checked_unverified``).
STAGES = ("", "", "synonym", "translation", "translation")
UNVERIFIED = 4


@dataclass(frozen=True)
class SuggestionMeaning:
    word: str
    category: str
    position: int
    topic: str = ''
    language: str = ''
    description: str = ''


@dataclass(frozen=True)
class SearchVariant:
    query: NasQuery
    terms: tuple
    index: int = 0
    limit: int | None = None
    source_word: str = ""
    related_word: str = ""
    excluded: bool = False
    category: str = ""
    is_word_form: bool = False
    meaning: SuggestionMeaning | None = None
    fixed: bool = False
    # Auftrag 44 O3 (3): nur an Variante 0 – Begriffe ``(Wort, Begriff)``, die die Grenze von 1024 Zeichen
    # nicht mehr zuließ; Wörter des Nutzers entfallen nie.
    omitted: tuple = ()


def expansion_words(query):
    """Words eligible for related-term lookups, in query order."""
    from .related_terms import valid_word

    expression = parse_expression(query.text, dates=True)
    if query.syntax == 'boolean' or any(item.blocking for item in expression.diagnostics):
        return ()
    exact = {word.casefold() for word in query.exact_terms}
    # Auftrag 44 O3 (1): auch Wörter in Funktionen, nie Wörter unter NICHT.
    return tuple(dict.fromkeys(node.value for node, excluded in expression.terms()
                               if isinstance(node, Word) and not excluded and node.raw == node.value
                               and valid_word(node.value) and node.value.casefold() not in exact))


def term_text(term):
    """Begriff, wie er in den Suchtext eingesetzt wird: Wörter wie geschrieben, sonst als Literal."""
    return term if re.fullmatch(r'\w[\w-]*', term) else literal(term, phrase=' ' in term)


def expansion_slots(text):
    """Stellen für ähnliche Begriffe: ``[(Stelle, Wort)]`` und ``render(Stelle, Begriff) -> (Text, Wörter)``.

    Ohne Operatoren alle Wörter, mit Operatoren die Wörter des Baums außerhalb von ``NICHT`` (Auftrag 44
    O3, 1). Die Variante ist der getippte Text, in dem nur dieses Wort ersetzt ist (O3, Nacharbeit 1):
    die Grenze von 1024 Zeichen gilt so für die Schreibweise des Nutzers. ``None`` bei blockierendem Fehler."""
    if not has_operators(text):
        matches = [match for match in re.finditer(r'"(?:\\.|[^"\\])*"|\S+', text)
                   if not is_placeholder(match[0])]
        pieces = [match[0] for match in matches]

        def render_plain(position, term):
            words = pieces.copy()
            words[position] = term
            start, end = matches[position].span()
            return text[:start] + term_text(term) + text[end:], tuple(words)

        return list(enumerate(pieces)), render_plain
    expression = parse_expression(text)
    if expression.root is None or any(item.blocking for item in expression.diagnostics):
        return None, None
    positive = [node for node, excluded in expression.terms() if not excluded]
    nodes = [node for node in positive if isinstance(node, Word)]

    def render_tree(position, term):
        node = nodes[position]
        words = tuple(term if item is node else item.value for item in positive)
        return text[:node.span.start] + term_text(term) + text[node.span.end:], words

    slots = [(index, node.value) for index, node in enumerate(nodes)
             if node.raw == node.value and not any(char in node.raw for char in '*?')]
    return slots, render_tree


def expanded_text(text, variants):
    """Render the selected variants as function calls, preserving existing syntax."""
    language = interface_operators()
    terms = {}
    for variant in variants[1:]:
        if not variant.excluded:
            terms.setdefault(variant.source_word, []).append(variant.related_word)
    slots, _ = expansion_slots(text)
    if not slots:
        return text
    words = {piece for _, piece in slots}
    result = text
    for token in reversed(parse_expression(text).tokens):
        if token.kind == 'WORD' and token.raw in words and terms.get(token.raw):
            parts = [token.raw, *(literal(term, phrase=' ' in term) for term in terms[token.raw])]
            replacement = language.call('OR', parts)
            result = result[:token.span.start] + replacement + result[token.span.end:]
    return result


@dataclass(frozen=True)
class PlanningTerms:
    entries: dict
    choices: dict

    @classmethod
    def snapshot(cls, store, words, remember):
        entries = {word.casefold(): {key: tuple(value) if isinstance(value, list) else value
                                     for key, value in store.entry(word).items()}
                   for word in words}
        return cls(entries, dict(store.choices) if remember else {})

    def entry(self, word):
        return self.entries.get(word.casefold(), {'added': (), 'excluded': ()})

    def choice(self, word, term):
        from .related_terms import TermsStore

        return self.choices.get(TermsStore.term_key(word, term))


def dictionary_spellings(query, dictionary):
    """Handprüfung e8358ec (2): jedes Wort in der Schreibweise des Wörterbuchs planen, damit
    „rechnung“, „Rechnung“ und der Weg über „rechung“ dieselben ähnlichen Begriffe ergeben."""
    spell = getattr(dictionary, 'dictionary_spelling', None)
    if spell is None or not query.expand:
        return query
    if not has_operators(query.text):
        text = re.sub(r'"(?:\\.|[^"\\])*"|\S+',
                      lambda match: match[0] if match[0].startswith('"') else spell(match[0]), query.text)
        return query if text == query.text else replace(query, text=text)
    # Auftrag 44 O3: in Ausdrücken nur die Wörter, nie Funktionsnamen, Trenner oder Phrasen.
    text = query.text
    for token in reversed(parse_expression(text).tokens):
        if token.kind == 'WORD' and token.raw == token.value:
            text = text[:token.span.start] + spell(token.raw) + text[token.span.end:]
    return query if text == query.text else replace(query, text=text)


class SearchExpansionPlanner:
    def __init__(self, groups=(), *, disabled=(), store=None, dictionary=None,
                 remember_choices=False, selections=None, all_suggestions=False, management=False):
        self.store=store;self.dictionary=dictionary
        self.remember_choices = remember_choices
        self.selections = selections or {}
        self.all_suggestions = all_suggestions
        self.management = management
        # Compatibility for pure callers; production migrates these into TermsStore.
        self.custom={term.casefold():group for group in validate_groups(groups) for term in group}
        self.disabled=set(validate_disabled(disabled))

    def candidate_stages(self, word, mode, *, data=None):
        return self.stages_and_groups(word, mode, data=data)[0]

    def stages_and_groups(self, word, mode, *, data=None):
        """Stufen (eigene, Wortformen, Bedeutungen, Übersetzungen) und die Gruppen des Wortes.

        Auftrag 44 B: Bedeutungen und Übersetzungen werden in der festen Gruppenfolge des Fensters
        ausgewählt (``search/term_groups.py``), ohne alle Vorschläge die ersten vier je Stufe."""
        entry=self.store.entry(word) if self.store else {'added':self.custom.get(word.casefold(),()),'excluded':()}
        from .document_languages import DocumentLanguages
        languages = DocumentLanguages.of(self.dictionary)
        manual = entry.get('manual_added', ())
        added = without_builtin(word, entry['added'], (*manual, *self.custom.get(word.casefold(), ())), languages)
        defaults = builtin_additions(word, languages)
        if self.store is None:
            added = (*defaults, *added)
        default_suggestions = ()
        if self.all_suggestions and defaults:
            configured = {*manual, *self.custom.get(word.casefold(), ())}
            automatic = {term.casefold() for term in defaults} - {term.casefold() for term in configured}
            default_suggestions = tuple(term for term in added if term.casefold() in automatic)
            added = tuple(term for term in added if term.casefold() not in automatic)
        groups = term_groups(word, self.dictionary, self.store, data=data, mode=mode,
                             extra_own=() if self.store else added)
        inflections = tuple(term for group in groups if group.kind == 'form' for term in group.terms)
        if self.dictionary is None:
            return (added, inflections, default_suggestions, (), ()), groups
        limit = None if self.all_suggestions else 4
        synonyms = tuple(term for group in groups if group.kind == 'meaning' for term in group.terms)[:limit]
        translations = tuple(term for group in groups if group.kind == 'translation' for term in group.terms)[:limit]
        # Auftrag 44 B/O3 (4): angehakte Übersetzungen ohne Bedeutungsangabe als Stufe nach den Übersetzungen.
        unverified = tuple(checked_unverified(groups, word, self.store))
        return (added, inflections, (*synonyms, *default_suggestions), translations, unverified), groups

    def meanings(self, word, data):
        if not self.all_suggestions or self.dictionary is None or data is None:
            return {}, {}
        synonyms = {}
        for index, terms in enumerate(self.dictionary.synonym_senses(word, data=data)):
            meaning = SuggestionMeaning(word, 'synonym', index, language=data.language)
            for term in terms:
                synonyms.setdefault(term.casefold(), meaning)
        translations = {}
        position = 0
        for language, senses in self.dictionary.translation_senses(word, data=data):
            for sense in senses:
                description = getattr(sense, 'description', '')
                topic, separator, _ = description.partition(':')
                if not separator:
                    topic = ''
                meaning = SuggestionMeaning(word, 'translation', position, topic.strip(), language, description)
                for term in sense:
                    translations.setdefault(term.casefold(), meaning)
                position += 1
        return synonyms, translations

    def candidates(self, word, mode, *, include_excluded=False, stage=None):
        data = self.dictionary.word_data(word) if self.dictionary else None
        stages = self.candidate_stages(word, mode, data=data)
        excluded = {term.casefold() for term in self.store.entry(word)['excluded']} if self.store else set()
        terms=stages[stage] if stage is not None else tuple(term for group in stages for term in group)
        seen={word.lower()};result=[]
        for term in terms:
            key=term.lower()
            if key in seen or key in excluded and not include_excluded:continue
            seen.add(key);result.append(term)
        return result

    def plan(self, query):
        if not getattr(self.dictionary, 'background', False) or not query.expand:
            return self.build_plan(query)
        from time import perf_counter
        from .. import diagnostics
        started = perf_counter()
        result = self.build_plan(query)
        diagnostics.event('vocabulary_foreground', elapsed_ms=round((perf_counter() - started) * 1000, 2))
        return result

    def build_plan(self, query, vocabulary=None):
        variants = [SearchVariant(query, (query.text,), 0, None)]
        if not query.expand or not query.text.strip():
            return tuple(variants)
        # Auftrag 44 O3 (1): Varianten ersetzen ein Wort im getippten Text durch einen Begriff; zusammen wirken
        # sie wie ``ODER(Wort; Begriff …)``. Phrasen, Platzhalter und Wörter unter NICHT nie.
        if query.syntax == "boolean":
            return tuple(variants)
        slots, render = expansion_slots(query.text)
        if slots is None:
            return tuple(variants)
        exact = {word.casefold() for word in query.exact_terms}
        seen = {query.text.lower()}
        planned_words = {}
        omitted = []
        for priority in range(len(STAGES)):
            for position, piece in slots:
                if (piece.startswith('"') or piece.casefold() in exact
                        or vocabulary is not None and piece.casefold() not in vocabulary):
                    continue
                if piece not in planned_words:
                    data = vocabulary.get(piece.casefold()) if vocabulary is not None else None
                    if data is None and self.dictionary:
                        data = self.dictionary.word_data(piece)
                    stages, groups = self.stages_and_groups(piece, query.mode, data=data)
                    planned_words[piece] = (stages, data, self.meanings(piece, data), positions(groups))
                stages, data, meanings, _ = planned_words[piece]
                for term in stages[priority]:
                    if term.casefold() == piece.casefold():
                        continue
                    expression, words = render(position, term)
                    if len(expression) > MAX_TEXT:
                        # Auftrag 44 O3 (3): Begriffe entfallen nach Rang, „Gesucht wird“ nennt sie.
                        omitted.append((piece, term))
                        continue
                    key = expression.lower()
                    if key in seen:
                        continue
                    seen.add(key)
                    excluded = bool(self.store and term.casefold() in {
                        item.casefold() for item in self.store.entry(piece)['excluded']
                    })
                    if priority == UNVERIFIED:
                        pass  # Auftrag 44 B/O3 (4): nur angehakte Übersetzungen ohne Bedeutungsangabe
                    elif self.management and priority >= 2:
                        excluded |= not self.dictionary.initially_checked(
                            piece, term, self.store, translation=priority == 3, data=data)
                    elif priority:
                        choice = self.selections.get((piece.casefold(), term.casefold()))
                        if choice is None and self.remember_choices and self.store:
                            choice = self.store.choice(piece, term)
                        excluded |= not (priority == 1 if choice is None else choice)
                    fixed = self.all_suggestions and (priority < 2 or (
                        priority == 2 and any(term.casefold() == default.casefold()
                                              for default in DEFAULT_ADDITIONS.get(piece.casefold(), ()))))
                    variants.append(
                        SearchVariant(
                            replace(query, text=expression, syntax="boolean", expand=False),
                            tuple(words),
                            len(variants),
                            1000,
                            piece,
                            term,
                            excluded,
                            STAGES[priority],
                            is_word_form=priority == 1,
                            meaning=(meanings[priority - 2].get(term.casefold())
                                     if priority in (2, 3) and not fixed else None),
                            fixed=fixed,
                        )
                    )
        # Auftrag 44 B: feste Gruppenfolge (Wortformen, Bedeutungen, Übersetzungen, eigene Begriffe), in der
        # Gruppe der gespeicherte Rang; so entscheidet die Kappung auf acht, was gesucht wird.
        def group_position(variant):
            found = planned_words[variant.source_word][3].get(variant.related_word.casefold())
            return found if found is not None else (len(KINDS), 0)
        variants[1:] = sorted(variants[1:], key=lambda variant: (*group_position(variant), variant.index))
        if len(variants) > 8 and not self.all_suggestions:
            kept = {variant.index for variant in sorted(variants, key=lambda item: item.excluded)[:8]}
            variants = [variant for variant in variants if variant.index in kept]
        if omitted:
            variants[0] = replace(variants[0], omitted=tuple(dict.fromkeys(omitted)))
        return tuple(replace(variant,index=index) for index,variant in enumerate(variants))


def variant_counts(rows):
    counts = {}
    for hit, _ in rows:
        for index in set(hit.variant_matches or (hit.variant_index,)):
            counts[index] = counts.get(index, 0) + 1
    return counts
