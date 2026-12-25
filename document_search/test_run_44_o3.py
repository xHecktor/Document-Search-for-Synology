"""Plan 0600 measurements for related terms inside expressions."""

import re
from threading import Event

from .search.expansion import expanded_text
from .search.expression import MAX_TEXT

SYNTHETIC = 'operators_terms'
MENU = 'operators_terms_menu'
LIVE = 'real_operators_terms'
KEYS = {
    SYNTHETIC: {'search_text', 'terms', 'expected', 'left_out'},
    MENU: {'search_text', 'word', 'terms_min', 'number'},
    LIVE: {'search_text'},
}


def _text(step, require):
    text = step.get('search_text')
    require(isinstance(text, str) and 0 < len(text.strip()) and len(text) <= MAX_TEXT,
            f'{step["action"]} needs a search text.')


def _terms(value):
    return (isinstance(value, dict) and len(value) <= 20 and all(
        isinstance(word, str) and word and isinstance(terms, list) and len(terms) <= 20
        and all(isinstance(term, str) and 0 < len(term) <= 80 for term in terms) for word, terms in value.items()))


def validate(step, require):
    _text(step, require)
    action = step['action']
    if action == SYNTHETIC:
        require(_terms(step.get('terms')) and bool(step['terms']),
                'operators_terms needs terms: {word: [term, …]} as a staged dictionary.')
        require(_terms(step.get('expected')),
                'operators_terms needs expected: {word: [terms searched for]} (empty list: none).')
        require('left_out' not in step or type(step['left_out']) is int and step['left_out'] >= 0,
                'operators_terms: left_out is a number from 0.')
    elif action == MENU:
        require(isinstance(step.get('word'), str) and step['word'], 'operators_terms_menu needs the word.')
        minimum = step.get('terms_min', 1)
        require(type(minimum) is int and 0 <= minimum <= 50,
                'operators_terms_menu: terms_min is a number from 0 to 50.')
        require('number' not in step or isinstance(step['number'], str) and re.fullmatch(r'(\+\d{1,3})?', step['number']),
                'operators_terms_menu: number is the number at the word as displayed, for example "+1", or "" for'
                ' none.')


class StagedDictionary:
    """Dictionary without own entries for synthetic steps."""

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
    """Store of terms with only the terms of the plan.

    With a store the planner does not add the supplied terms (``DEFAULT_ADDITIONS``, such as "Rechnungsbeleg");
    without one it adds them."""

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
    """Searched terms per word and omitted terms with a staged dictionary (own terms)."""
    from .search.expansion import SearchExpansionPlanner
    from .search.nas_query import NasQuery

    # Staged dictionary: only the terms of the plan (as own terms), no word forms.
    planner = SearchExpansionPlanner(store=StagedStore(groups), dictionary=StagedDictionary())
    variants = planner.build_plan(NasQuery(text=text, expand=True))
    found = {}
    for variant in variants[1:]:
        if not variant.excluded:
            found.setdefault(variant.source_word, []).append(variant.related_word)
    return found, len(variants[0].omitted), variants


def synthetic_step(runner, step):
    found, omitted, _ = plan_terms(step['search_text'], step['terms'])
    runner.extra.update(searched=found, left_out=omitted)
    expected = {word: terms for word, terms in step['expected'].items() if terms}
    problems = [word for word in set(expected) | set(found) if found.get(word, []) != expected.get(word, [])]
    if problems:
        raise AssertionError(f'operators_terms: the terms for {", ".join(sorted(problems))} differ.')
    if 'left_out' in step and omitted != step['left_out']:
        raise AssertionError('operators_terms: the number of omitted terms differs.')


def _word_link(window, word):
    return next((link for link in window.search_bar.word_line.links() if link.text_value() == word), None)


def _planned(related, word):
    from time import monotonic
    from .test_run_wait import wait_ms

    deadline = monotonic() + 20
    while monotonic() < deadline and related.related_groups(word) is None:
        wait_ms(50)  # similar terms are planned in the background


def count_at_word(window, text, word):
    """Number at the word ("+n") after entering ``text`` and finished planning, without having opened the menu.

    "+n" counts the terms checked in the menu (``SearchBar.word_terms``) and the typed form of replaced words, not
    the planned word forms; without a choice it stays empty, with and without a function."""
    from .test_run_44_o2 import show_text

    show_text(window, text)
    _planned(window.search_flow_part.related, word)
    link = _word_link(window, word)
    return None if link is None else link._extra or ''


def menu_step(runner, step):
    """Open the menu at the word in the formula line and read the offered terms.

    The number at the word is read as outside functions, after finished planning and after closing the menu, and
    compared with the same word without operators."""
    from PySide6.QtWidgets import QWidgetAction
    from .search.expansion import expansion_words
    from .search.nas_query import NasQuery
    from .test_run_wait import wait_ms

    window = runner.window
    field = window.search_input
    old_text = field.text()
    related = window.search_flow_part.related
    word = step['word']
    try:
        plain_text = ' '.join(expansion_words(NasQuery(text=step['search_text']))) or word
        plain_count = count_at_word(window, plain_text, word)
        count = count_at_word(window, step['search_text'], word)
        link = _word_link(window, word)
        if link is None or count is None:
            raise AssertionError('operators_terms_menu: the word is not clickable in the formula.')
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
        runner.extra.update(menu_terms=terms, menu_headings=captions, number_at_word=closed,
                            number_without_operators=plain_count or '', groups=[title for title, _, _ in groups])
        if len(terms) < step.get('terms_min', 1):
            raise AssertionError('operators_terms_menu: the menu at the word shows too few similar terms.')
        if 'Keine ähnlichen Begriffe.' in captions and terms:
            raise AssertionError('operators_terms_menu: the menu reports no terms and still shows some.')
        if closed != (plain_count or ''):
            raise AssertionError('operators_terms_menu: the number at the word differs from the same input'
                                 ' without operators.')
        if 'number' in step and closed != step['number']:
            raise AssertionError('operators_terms_menu: the number at the word differs from the expected one.')
    finally:
        field.setText(old_text)


def live_step(runner, step):
    """ODER(Rechnung; Angebot): per word the same terms as without operators, number of results at least as high as
    without terms. A word without a confirmed word form and without chosen terms gets none in both cases; that is
    not caused by the expression."""
    from .search.expansion import expansion_words
    from .search.nas_query import NasQuery

    text = step['search_text']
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
    runner.extra.update(words=list(words), terms={word: len(found.get(word, ())) for word in words},
                        terms_without_operators={word: len(without.get(word, ())) for word in words},
                        results_without_terms=plain, results_with_terms=wide)
    if any(sorted(found.get(word, ())) != sorted(without.get(word, ())) for word in words):
        raise AssertionError('A word gets other terms in the expression than without operators.')
    if not any(found.values()):
        raise AssertionError('No word of the expression gets similar terms.')
    if wide < plain:
        raise AssertionError('With similar terms the NAS reports fewer results than without.')


def action(runner, step):
    {SYNTHETIC: synthetic_step, MENU: menu_step, LIVE: live_step}[step['action']](runner, step)
