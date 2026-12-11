"""Plan 0600 measurements for related terms inside expressions (Auftrag 44 O3)."""

import re
from threading import Event

from .search.expression import MAX_TEXT

SYNTHETIC = 'operatoren_begriffe'
MENU = 'operatoren_begriffe_menue'
LIVE = 'echt_operatoren_begriffe'
KEYS = {
    SYNTHETIC: {'suchtext', 'begriffe', 'erwartet', 'weggelassen'},
    MENU: {'suchtext', 'wort', 'begriffe_mindestens', 'zahl'},
    LIVE: {'suchtext'},
}


def _text(step, require):
    text = step.get('suchtext')
    require(isinstance(text, str) and 0 < len(text.strip()) and len(text) <= MAX_TEXT,
            f'{step["aktion"]} benötigt einen Suchtext.')


def _terms(value):
    return (isinstance(value, dict) and len(value) <= 20 and all(
        isinstance(word, str) and word and isinstance(terms, list) and len(terms) <= 20
        and all(isinstance(term, str) and 0 < len(term) <= 80 for term in terms) for word, terms in value.items()))


def validate(step, require):
    _text(step, require)
    action = step['aktion']
    if action == SYNTHETIC:
        require(_terms(step.get('begriffe')) and bool(step['begriffe']),
                'operatoren_begriffe benötigt begriffe: {Wort: [Begriff, …]} als gestelltes Wörterbuch.')
        require(_terms(step.get('erwartet')),
                'operatoren_begriffe benötigt erwartet: {Wort: [gesuchte Begriffe]} (leere Liste: keine).')
        require('weggelassen' not in step or type(step['weggelassen']) is int and step['weggelassen'] >= 0,
                'operatoren_begriffe: weggelassen ist eine Zahl ab 0.')
    elif action == MENU:
        require(isinstance(step.get('wort'), str) and step['wort'], 'operatoren_begriffe_menue benötigt das Wort.')
        minimum = step.get('begriffe_mindestens', 1)
        require(type(minimum) is int and 0 <= minimum <= 50,
                'operatoren_begriffe_menue: begriffe_mindestens ist eine Zahl von 0 bis 50.')
        require('zahl' not in step or isinstance(step['zahl'], str) and re.fullmatch(r'(\+\d{1,3})?', step['zahl']),
                'operatoren_begriffe_menue: zahl ist die Zahl am Wort wie angezeigt, etwa "+1" oder "" für keine.')


class StagedDictionary:
    """Wörterbuch ohne eigene Einträge für synthetische Schritte."""

    def word_data(self, word):
        return None

    def inflections(self, word, *, filename=False, data=None):
        return ()

    def synonym_senses(self, word, *, data=None):
        return []

    def translation_senses(self, word, *, data=None):
        return []

    def meanings(self, *args, **kwargs):
        return {}, {}


class StagedStore:
    """Begriffsspeicher nur mit den Begriffen des Plans (O3, Nacharbeit 2).

    Mit einem Speicher nimmt der Planer die mitgelieferten Begriffe (``DEFAULT_ADDITIONS``, etwa
    „Rechnungsbeleg“) nicht dazu; ohne ihn ergänzt er sie."""

    def __init__(self, groups):
        self.groups = {word.casefold(): list(terms) for word, terms in groups.items()}

    def entry(self, word):
        terms = self.groups.get(word.casefold(), [])
        return {'added': terms, 'manual_added': terms, 'excluded': [], 'order': []}

    def choice(self, word, term):
        return None

    def score(self, word, term):
        return 0


def plan_terms(text, groups):
    """Gesuchte Begriffe je Wort und weggelassene Begriffe mit gestelltem Wörterbuch (eigene Begriffe)."""
    from .search.expansion import SearchExpansionPlanner
    from .search.nas_query import NasQuery

    # Gestelltes Wörterbuch: nur die Begriffe des Plans (als eigene Begriffe), keine Wortformen.
    planner = SearchExpansionPlanner(store=StagedStore(groups), dictionary=StagedDictionary())
    variants = planner.build_plan(NasQuery(text=text, expand=True))
    found = {}
    for variant in variants[1:]:
        if not variant.excluded:
            found.setdefault(variant.source_word, []).append(variant.related_word)
    return found, len(variants[0].omitted), variants


def expanded_text(text, variants):
    """Suchtext mit ``ODER(Wort; Begriff …)`` je erweitertem Wort, wie die Varianten zusammen suchen."""
    from .search.expansion import expansion_slots
    from .search.expression import OPERATOR_LANGUAGES, DEFAULT_LANGUAGE, parse_expression
    from .search.query import literal

    language = OPERATOR_LANGUAGES[DEFAULT_LANGUAGE]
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
            replacement = language.names['OR'] + '(' + (language.separator + ' ').join(parts) + ')'
            result = result[:token.span.start] + replacement + result[token.span.end:]
    return result


def synthetic_step(runner, step):
    found, omitted, _ = plan_terms(step['suchtext'], step['begriffe'])
    runner.extra.update(gesucht=found, weggelassen=omitted)
    expected = {word: terms for word, terms in step['erwartet'].items() if terms}
    problems = [word for word in set(expected) | set(found) if found.get(word, []) != expected.get(word, [])]
    if problems:
        raise AssertionError(f'operatoren_begriffe: Begriffe für {", ".join(sorted(problems))} weichen ab.')
    if 'weggelassen' in step and omitted != step['weggelassen']:
        raise AssertionError('operatoren_begriffe: Zahl der weggelassenen Begriffe weicht ab.')


def _word_link(window, word):
    return next((link for link in window.search_bar.word_line.links() if link.text_value() == word), None)


def _planned(related, word):
    from time import monotonic
    from .testlauf_wait import wait_ms

    deadline = monotonic() + 20
    while monotonic() < deadline and related.related_groups(word) is None:
        wait_ms(50)  # Planung der ähnlichen Begriffe läuft im Hintergrund


def count_at_word(window, text, word):
    """Zahl am Wort („+n“) nach Eingabe von ``text`` und fertiger Planung, ohne Menü geöffnet zu haben.

    „+n“ zählt die im Menü angehakten Begriffe (``SearchBar.word_terms``) und das Getippte ersetzter
    Wörter, nicht die geplanten Wortformen; ohne Wahl bleibt es leer, mit und ohne Funktion."""
    from .testlauf_44_o2 import show_text

    show_text(window, text)
    _planned(window.search_flow_part.related, word)
    link = _word_link(window, word)
    return None if link is None else link._extra or ''


def menu_step(runner, step):
    """Menü am Wort in der Formelzeile öffnen und die angebotenen Begriffe lesen (Punkt 2, 4).

    Die Zahl am Wort wird wie außerhalb von Funktionen nach fertiger Planung und nach dem Schließen
    des Menüs gelesen und mit demselben Wort ohne Operatoren verglichen."""
    from PySide6.QtWidgets import QWidgetAction
    from .search.expansion import expansion_words
    from .search.nas_query import NasQuery
    from .testlauf_wait import wait_ms

    window = runner.window
    field = window.search_input
    old_text = field.text()
    related = window.search_flow_part.related
    word = step['wort']
    try:
        plain_text = ' '.join(expansion_words(NasQuery(text=step['suchtext']))) or word
        plain_count = count_at_word(window, plain_text, word)
        count = count_at_word(window, step['suchtext'], word)
        link = _word_link(window, word)
        if link is None or count is None:
            raise AssertionError('operatoren_begriffe_menue: Das Wort steht nicht anklickbar in der Formel.')
        related.word_menu_requested(link.key)
        menu = link.menu
        terms = [action.data()[5:] for action in (menu.actions() if menu is not None else ())
                 if isinstance(action.data(), str) and action.data().startswith('term:')]
        captions = [action.defaultWidget().text() for action in (menu.actions() if menu is not None else ())
                    if isinstance(action, QWidgetAction) and hasattr(action.defaultWidget(), 'text')]
        groups = related.related_groups(word) or []
        if menu is not None:
            menu.close()
        wait_ms(0)
        after = _word_link(window, word)
        closed = (after._extra or '') if after is not None else count
        runner.extra.update(menue_begriffe=terms, menue_ueberschriften=captions, zahl_am_wort=closed,
                            zahl_ohne_operatoren=plain_count or '', gruppen=[title for title, _, _ in groups])
        if len(terms) < step.get('begriffe_mindestens', 1):
            raise AssertionError('operatoren_begriffe_menue: Das Menü am Wort zeigt zu wenige ähnliche Begriffe.')
        if 'Keine ähnlichen Begriffe.' in captions and terms:
            raise AssertionError('operatoren_begriffe_menue: Das Menü meldet keine Begriffe und zeigt doch welche.')
        if closed != (plain_count or ''):
            raise AssertionError('operatoren_begriffe_menue: Die Zahl am Wort weicht von derselben Eingabe '
                                 'ohne Operatoren ab.')
        if 'zahl' in step and closed != step['zahl']:
            raise AssertionError('operatoren_begriffe_menue: Die Zahl am Wort weicht von der erwarteten ab.')
    finally:
        field.setText(old_text)


def live_step(runner, step):
    """ODER(Rechnung; Angebot): je Wort dieselben Begriffe wie ohne Operatoren, Trefferzahl mindestens
    wie ohne Begriffe. Ein Wort ohne bestätigte Wortform und ohne gewählte Begriffe bekommt in beiden
    Fällen keine; das liegt nicht am Ausdruck."""
    from .search.expansion import expansion_words
    from .search.nas_query import NasQuery

    text = step['suchtext']
    runner.report.remember_private_inputs(text)
    window = runner.window
    planner = window._runtime.expansion_planner()
    variants = planner.build_plan(NasQuery(text=text, expand=True))
    words = expansion_words(NasQuery(text=text))
    found = {}
    for variant in variants[1:]:
        if not variant.excluded:
            found.setdefault(variant.source_word, []).append(variant.related_word)
    plain_text = ' '.join(words)
    without = {}
    for variant in planner.build_plan(NasQuery(text=plain_text, expand=True))[1:] if words else ():
        if not variant.excluded:
            without.setdefault(variant.source_word, []).append(variant.related_word)
    expanded = expanded_text(text, variants)
    service = window._runtime.service
    cancel = Event()
    plain = service.indicate(NasQuery(text=text), cancel).file
    wide = service.indicate(NasQuery(text=expanded, syntax='boolean'), cancel).file
    runner.extra.update(woerter=list(words), begriffe={word: len(found.get(word, ())) for word in words},
                        begriffe_ohne_operatoren={word: len(without.get(word, ())) for word in words},
                        treffer_ohne_begriffe=plain, treffer_mit_begriffen=wide)
    if any(sorted(found.get(word, ())) != sorted(without.get(word, ())) for word in words):
        raise AssertionError('Ein Wort bekommt im Ausdruck andere Begriffe als ohne Operatoren.')
    if not any(found.values()):
        raise AssertionError('Kein Wort des Ausdrucks bekommt ähnliche Begriffe.')
    if wide < plain:
        raise AssertionError('Mit ähnlichen Begriffen meldet die NAS weniger Treffer als ohne.')


def action(runner, step):
    {SYNTHETIC: synthetic_step, MENU: menu_step, LIVE: live_step}[step['aktion']](runner, step)
