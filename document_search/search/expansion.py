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


# Stages of the planner (category of the variant); ``UNVERIFIED`` only when checked
# (``term_groups.checked_unverified``).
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
    # Only on variant 0: terms ``(word, term)`` that the limit of 1024 characters
    # no longer allowed; the user's own words are never dropped.
    omitted: tuple = ()


def expansion_words(query):
    """Words eligible for related-term lookups, in query order."""
    from .related_terms import valid_word

    expression = parse_expression(query.text, dates=True)
    if query.syntax == 'boolean' or any(item.blocking for item in expression.diagnostics):
        return ()
    exact = {word.casefold() for word in query.exact_terms}
    # Also words inside functions, never words under NOT.
    return tuple(dict.fromkeys(node.value for node, excluded in expression.terms()
                               if isinstance(node, Word) and not excluded and node.raw == node.value
                               and valid_word(node.value) and node.value.casefold() not in exact))


def term_text(term):
    """Term as inserted into the search text: words as written, otherwise as a literal."""
    return term if re.fullmatch(r'\w[\w-]*', term) else literal(term, phrase=' ' in term)


def expansion_slots(text):
    """Positions for similar terms: ``[(position, word)]`` and ``render(position, term) -> (text, words)``.

    Without operators all words, with operators the words of the tree outside ``NOT``. The variant is
    the typed text in which only this word is replaced, so the limit of 1024 characters
    applies to what the user wrote. ``None`` on a blocking error."""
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
    """Plan each word in the spelling of the dictionary, so that "rechnung", "Rechnung" and
    the way through the typo "rechung" give the same similar terms."""
    spell = getattr(dictionary, 'dictionary_spelling', None)
    if spell is None or not query.expand:
        return query
    if not has_operators(query.text):
        text = re.sub(r'"(?:\\.|[^"\\])*"|\S+',
                      lambda match: match[0] if match[0].startswith('"') else spell(match[0]), query.text)
        return query if text == query.text else replace(query, text=text)
    # In expressions only the words, never function names, separators or phrases.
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

    def stages_and_groups(self, word, mode, *, data=None):
        """Stages (own, word forms, meanings, translations) and the groups of the word.

        Meanings and translations are chosen in the fixed group order of the window
        (``search/term_groups.py``); without all suggestions the first four per stage."""
        added, default_suggestions = self._added_terms(word)
        groups = term_groups(word, self.dictionary, self.store, data=data, mode=mode,
                             extra_own=() if self.store else added)
        inflections = tuple(term for group in groups if group.kind == 'form' for term in group.terms)
        if self.dictionary is None:
            return (added, inflections, default_suggestions, (), ()), groups
        limit = None if self.all_suggestions else 4
        synonyms = tuple(term for group in groups if group.kind == 'meaning' for term in group.terms)[:limit]
        translations = tuple(term for group in groups if group.kind == 'translation' for term in group.terms)[:limit]
        # Checked translations without meaning information, as a stage after the translations.
        unverified = tuple(checked_unverified(groups, word, self.store))
        return (added, inflections, (*synonyms, *default_suggestions), translations, unverified), groups

    def _added_terms(self, word):
        """Own terms of the word and, apart from them, the supplied ones that all suggestions show later."""
        from .document_languages import DocumentLanguages

        languages = DocumentLanguages.of(self.dictionary)
        custom = self.custom.get(word.casefold(), ())
        entry = self.store.entry(word) if self.store else {'added': custom}
        configured = (*entry.get('manual_added', ()), *custom)
        added = without_builtin(word, entry['added'], configured, languages)
        defaults = builtin_additions(word, languages)
        if self.store is None:
            added = (*defaults, *added)
        if not self.all_suggestions:
            return added, ()
        supplied = {term.casefold() for term in defaults} - {term.casefold() for term in configured}
        return (tuple(term for term in added if term.casefold() not in supplied),
                tuple(term for term in added if term.casefold() in supplied))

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

    def plan(self, query):
        if not getattr(self.dictionary, 'background', False) or not query.expand:
            return self.build_plan(query)
        from time import perf_counter
        from .. import diagnostics
        started = perf_counter()
        result = self.build_plan(query)
        diagnostics.event('vocabulary_foreground', elapsed_ms=round((perf_counter() - started) * 1000, 2))
        return result

    def _plan_word(self, word, mode, vocabulary):
        """Stages, dictionary data, meanings and the position of each term in its group."""
        data = vocabulary.get(word.casefold()) if vocabulary is not None else None
        if data is None and self.dictionary:
            data = self.dictionary.word_data(word)
        stages, groups = self.stages_and_groups(word, mode, data=data)
        return stages, data, self.meanings(word, data), positions(groups)

    def _in_group_order(self, variants, planned_words):
        """Fixed group order (``term_groups.KINDS``), inside a group the saved rank; so the cut to
        eight decides what is searched."""
        def rank(variant):
            group_positions = planned_words[variant.source_word][3]
            return *group_positions.get(variant.related_word.casefold(), (len(KINDS), 0)), variant.index

        variants = [variants[0], *sorted(variants[1:], key=rank)]
        if len(variants) <= 8 or self.all_suggestions:
            return variants
        kept = {variant.index for variant in sorted(variants, key=lambda item: item.excluded)[:8]}
        return [variant for variant in variants if variant.index in kept]

    def _is_excluded(self, piece, term, priority, data):
        """Whether the term is offered unchecked: excluded by the user or not chosen yet."""
        if self.store and term.casefold() in {item.casefold() for item in self.store.entry(piece)['excluded']}:
            return True
        if priority in (0, UNVERIFIED):  # own terms and checked translations without meaning information
            return False
        if self.management and priority >= 2:
            return not self.dictionary.initially_checked(
                piece, term, self.store, translation=priority == 3, data=data)
        choice = self.selections.get((piece.casefold(), term.casefold()))
        if choice is None and self.remember_choices and self.store:
            choice = self.store.choice(piece, term)
        return not (priority == 1 if choice is None else choice)

    def _is_fixed(self, piece, term, priority):
        """Own terms, word forms and supplied terms stand outside the meanings of the dictionary."""
        if not self.all_suggestions:
            return False
        return priority < 2 or priority == 2 and term.casefold() in {
            default.casefold() for default in DEFAULT_ADDITIONS.get(piece.casefold(), ())}

    def build_plan(self, query, vocabulary=None):
        variants = [SearchVariant(query, (query.text,), 0, None)]
        # Variants replace one word in the typed text with a term; together they work like
        # ``ODER(word; term …)``. Never phrases, wildcards or words under NOT.
        if not query.expand or not query.text.strip() or query.syntax == "boolean":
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
                    planned_words[piece] = self._plan_word(piece, query.mode, vocabulary)
                stages, data, meanings, _ = planned_words[piece]
                for term in stages[priority]:
                    if term.casefold() == piece.casefold():
                        continue
                    expression, words = render(position, term)
                    if len(expression) > MAX_TEXT:
                        # Terms are dropped by rank; "Searching for" names them.
                        omitted.append((piece, term))
                        continue
                    key = expression.lower()
                    if key in seen:
                        continue
                    seen.add(key)
                    fixed = self._is_fixed(piece, term, priority)
                    variants.append(
                        SearchVariant(
                            replace(query, text=expression, syntax="boolean", expand=False),
                            tuple(words),
                            len(variants),
                            1000,
                            piece,
                            term,
                            self._is_excluded(piece, term, priority, data),
                            STAGES[priority],
                            is_word_form=priority == 1,
                            meaning=(meanings[priority - 2].get(term.casefold())
                                     if priority in (2, 3) and not fixed else None),
                            fixed=fixed,
                        )
                    )
        variants = self._in_group_order(variants, planned_words)
        if omitted:
            variants[0] = replace(variants[0], omitted=tuple(dict.fromkeys(omitted)))
        return tuple(replace(variant,index=index) for index,variant in enumerate(variants))


def variant_counts(rows):
    counts = {}
    for hit, _ in rows:
        for index in set(hit.variant_matches or (hit.variant_index,)):
            counts[index] = counts.get(index, 0) + 1
    return counts
