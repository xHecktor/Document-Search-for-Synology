"""Test-run steps for the window "Manage similar terms" (plan 0610).

``b_terms_groups`` (synthetic): generated dictionary with one example ("Spülmaschine", invented English and
Spanish words), own store of terms in the test-run folder. ``b_terms_real``: the user's dictionaries, own (empty)
store of terms in the test-run folder, so that moving terms leaves no traces in the remembered terms.

Both open the window the same way as the menu (``manage_related_terms``), check the order of the groups (own terms,
word forms, meanings, translations, translations without a stated meaning), the filter "Language" and the rank
(right-click "Move up"/"Move down" only inside the group, planner in the same order) and then restore dictionary,
store of terms and window.
"""
from contextlib import contextmanager
from pathlib import Path

from .search.related_terms import Thesaurus, VocabularyWord
from .search.term_groups import KINDS, positions
from .search.wikdict import TranslationSense
from .test_run_real_way import _picture, _wait


class SyntheticPairs:
    """Replacement for WikDict: pair German–English with invented words."""

    def __init__(self, root):
        self.root = Path(root)

    def path(self, language):
        return self.root / f'de-{language}.sqlite3'

    def headwords(self, language):
        return ('dishwasher', 'lavavajillas') if language == 'en' else ()

    def meanings(self, word, source, target):
        if source == 'en' and word == 'dishwasher':
            return (TranslationSense(('Spülmaschine', 'Geschirrspüler')),)
        return ()


class SyntheticDictionary(Thesaurus):
    """Thesaurus with fixed word data, without Hunspell and without files."""

    FREQUENCY = {'Geschirrspüler': 50, 'Geschirrspülmaschine': 40, 'Abwaschmaschine': 30, 'Spüle': 5,
                 'Spülbecken': 4, 'dishwasher': 20, 'dishwashing machine': 1}

    def __init__(self, root):
        super().__init__(Path(root) / 'dict.txt')
        self.lookup = {'spülmaschine': ['Geschirrspüler', 'Abwaschmaschine'], 'spülicht': ['Abwaschwasser']}
        self.wikdict = SyntheticPairs(root)
        self.wikdict_status = {'en': '2026-12-09'}

    def ensure_loaded(self):
        pass

    def word_data(self, word):
        if word.casefold() == 'spülmaschine':
            return VocabularyWord('de', (('Spüle', 'Spülbecken'),
                                         ('Geschirrspüler', 'Abwaschmaschine', 'Geschirrspülmaschine')),
                                  (('en', (TranslationSense(('dishwasher',), 'Haushalt: Gerät'),
                                           TranslationSense(('dishwashing machine',), 'Haushalt: Maschine'))),))
        return VocabularyWord('de' if word.casefold() in self.lookup else '')

    def unverified_translations(self, word, *, data=None):
        # WikDict rows without a stated meaning ("dishwasher" is already assigned).
        return (('en', ('dishwasher', 'washer')),) if word.casefold() == 'spülmaschine' else ()

    def inflections(self, word, *, filename=False, data=None):
        return ('Spülmaschinen',) if word.casefold() == 'spülmaschine' else ()

    def frequency(self, term, language=''):
        return self.FREQUENCY.get(term, 0)

    def status(self):
        return '2026-11-25'

    def installed(self):
        return True


@contextmanager
def _window(runner, name, dictionary=None):
    """Fresh window through ``manage_related_terms`` with an own store of terms; everything is restored afterwards."""
    from .test_run_search_words import own_terms

    window = runner.window
    runtime = window.search_flow_part.runtime
    owner = window.search_flow_part.controls.dialog_parent
    earlier = owner.__dict__.get('_terms_dialog')
    saved = runtime.dictionary
    dialog = None
    with own_terms(runner, name) as store:
        try:
            if dictionary is not None:
                runtime.dictionary = dictionary
            owner._terms_dialog = None
            dialog = window.auxiliaryWindows.manage_related_terms()
            yield store, dialog
        finally:
            runtime.dictionary = saved
            if dialog is not None:
                dialog.close()
                dialog.deleteLater()
            owner._terms_dialog = earlier


def _groups(dialog):
    """Groups with an identifier instead of a heading: kind, for meanings the name, for translations language and
    topic."""
    def key(group):
        if group.kind == 'meaning':
            return f'meaning:{group.name}'
        if group.kind in ('translation', 'unverified'):
            return f'{group.kind}:{group.language}:{group.topic}'
        return group.kind

    return [dict(kind=group.kind, identifier=key(group), title=group.title, terms=list(group.terms))
            for group in dialog.groups]


def _shown(dialog):
    """Terms per group as the table shows them (not ``dialog.groups``)."""
    from .ui.terms_dialog import KIND_ROLE

    table = dialog.table
    result = []
    for row in range(table.rowCount()):
        term = dialog.term_at(row)[0]
        item = table.item(row, 0)
        if term:
            result[-1][1].append(term)
        elif item is not None:
            result.append((item.text(), []))
    return result


def _layout(dialog, problems):
    """Switch not shortened, sources on one line, columns fill the width, "State" wide enough."""
    from .test_run_wait import wait_ms

    wait_ms(100)
    table = dialog.table
    columns = table.column_layout()
    widths = [table.columnWidth(column) for column in range(table.columnCount())]
    values = dict(columns=widths, visible=table.viewport().width(),
                  state_needed=columns.content_width(2, limit=False),
                  switch=[dialog.filter.width(), dialog.filter.sizeHint().width()],
                  sources_height=dialog.dictionary_note.height(),
                  line=dialog.dictionary_note.fontMetrics().lineSpacing())
    if abs(sum(widths) - values['visible']) > 2:
        problems.append(f'The columns do not fill the table: {widths} in {values["visible"]} px')
    if widths[2] < values['state_needed']:
        problems.append(f'Column “State” too narrow: {widths[2]} instead of {values["state_needed"]} px')
    if dialog.filter.width() < dialog.filter.sizeHint().width():
        problems.append(f'Switch shortened: {values["switch"]}')
    if values['sources_height'] > values['line'] * 1.5:
        problems.append(f'Source line wrapped: {values["sources_height"]} px')
    return values


def _without_word(dialog, problems):
    """Without a chosen word: tabs with number and a hint instead of an empty table."""
    dialog.select('')
    values = dict(tab=[dialog.filter.itemText(index) for index in range(dialog.filter.count())],
                  notice=dialog.no_word.isVisibleTo(dialog) and dialog.no_word.title.text(),
                  table=dialog.table.isVisibleTo(dialog), reset=dialog.reset_word.isVisibleTo(dialog))
    if not all(text.endswith(')') for text in values['tab'][1:]):
        problems.append(f'Tab without a number: {values["tab"]}')
    from .ui.terms_dialog import TermsDialogTexts

    if values['notice'] != TermsDialogTexts.tr('Choose a search word on the left') or values['table'] or values['reset']:
        problems.append(f'Without a word: {values}')
    return values


def _states(dialog):
    """State per term as an identifier (searched, reserve, excluded), not as displayed text."""
    from .ui.terms_dialog import STATE_ID_ROLE

    table = dialog.table
    return {dialog.term_at(row)[0]: table.item(row, 2).data(STATE_ID_ROLE)
            for row in range(table.rowCount()) if dialog.term_at(row)[0]}


def _checked(dialog, term):
    from PySide6.QtCore import Qt

    row = next(row for row in range(dialog.table.rowCount()) if dialog.term_at(row)[0] == term)
    return dialog.table.item(row, 0).checkState() == Qt.CheckState.Checked


def _check_order(dialog, problems):
    kinds = [KINDS.index(group.kind) for group in dialog.groups]
    if kinds != sorted(kinds):
        problems.append(f'The group order is not fixed: {[group.kind for group in dialog.groups]}')
    terms = [term.casefold() for group in dialog.groups for term in group.terms]
    if len(terms) != len(set(terms)):
        problems.append('A term is in more than one group')


def _action(dialog, term, label):
    """Trigger the entry ``label`` in the context menu of the row of ``term`` (as by hand).

    ``label`` is the English source text; it is compared with the text in the interface language.
    """
    from .ui.terms_dialog import TermsDialogTexts

    label = TermsDialogTexts.tr(label)
    row = next(row for row in range(dialog.table.rowCount()) if dialog.term_at(row)[0] == term)
    menu = dialog.term_actions(row)
    try:
        action = next(action for action in menu.actions() if action.text() == label)
        enabled = action.isEnabled()
        if enabled:
            action.trigger()
        return enabled
    finally:
        menu.deleteLater()


def _languages(dialog, problems, sample=50):
    """Filter "Language": number of rows per language; the first ``sample`` rows carry the language."""
    result = {}
    choice = dialog.language
    dialog.show_all()
    for index in range(1, choice.count()):
        code = choice.itemData(index)
        choice.setCurrentIndex(index)
        rows = dialog.model.rows
        result[code] = len(rows)
        wrong = [word for word in rows[:sample] if code not in dialog.model.word_languages(word)]
        if wrong:
            problems.append(f'{choice.itemText(index)}: rows without this language {wrong[:5]}')
    choice.setCurrentIndex(0)
    return result


def _planner_follows(dialog, problems):
    from .search.expansion import SearchExpansionPlanner
    from .search.nas_query import NasQuery

    planned = SearchExpansionPlanner(store=dialog.store, dictionary=dialog.dictionary, management=True).plan(
        NasQuery(text=dialog.display_word(), expand=True))
    # Check against the order of the table, not against the model of the window.
    shown = [term.casefold() for _, terms in _shown(dialog) for term in terms]
    rank = {term: index for index, term in enumerate(shown)}
    words = [variant.related_word for variant in planned[1:]]
    known = [word for word in words if word.casefold() in rank]
    if known != sorted(known, key=lambda word: rank[word.casefold()]):
        problems.append(f'The planner does not follow the order in the window: {words}, window {shown[:12]}')
    if positions(dialog.groups) and [term for term in sorted(positions(dialog.groups), key=positions(dialog.groups).get)] != shown:
        problems.append('The window does not show the groups from term_groups')
    return words


def groups_step(runner):
    """``b_terms_groups``: groups, filter "Language" and rank with the generated dictionary."""
    problems = []
    dictionary = SyntheticDictionary(runner.directory / 'synthetic-terms-b')
    with _window(runner, 'b-groups', dictionary) as (store, dialog):
        store.add('Spülmaschine', 'Abwasch')
        dialog.show_word('Spülmaschine')
        _wait(lambda: dialog.current_word.casefold() == 'spülmaschine' and dialog.groups, 5,
              'The window does not show “Spülmaschine”.')
        values = dict(groups=_groups(dialog), state=_states(dialog), sources=dialog.dictionary_note.text())
        expected = ['own', 'form', 'meaning:Geschirrspüler, Geschirrspülmaschine, Abwaschmaschine',
                    'meaning:Spüle, Spülbecken', 'translation:en:Haushalt', 'unverified:en:']
        if [group['identifier'] for group in values['groups']] != expected:
            problems.append(f'Groups: {[group["identifier"] for group in values["groups"]]}')
        _check_order(dialog, problems)
        if values['state'].get('washer') != 'reserve' or _checked(dialog, 'washer'):
            problems.append('“washer” (without a meaning) is checked in advance or not in reserve')
        values['without_word'] = _without_word(dialog, problems)
        values['languages'] = _languages(dialog, problems)
        if values['languages'] != {'de': 2, 'en': 2}:
            problems.append(f'Filter “Language”: {values["languages"]}')
        dialog.show_word('Spülmaschine')
        values['first_to_top'] = _action(dialog, 'Geschirrspüler', 'Move up')
        values['moved'] = _action(dialog, 'Abwaschmaschine', 'Move up')
        values['after_move'] = next(terms for title, terms in _shown(dialog) if title.startswith('Geschirrspüler'))
        if values['first_to_top'] or not values['moved'] or values['after_move'] != [
                'Geschirrspüler', 'Abwaschmaschine', 'Geschirrspülmaschine']:
            problems.append(f'Rank in the group: {values}')
        values['planner'] = _planner_follows(dialog, problems)
        values['build'] = _layout(dialog, problems)
        _picture(runner, dialog, 'terms-groups-b')
    if problems:
        raise AssertionError('; '.join(problems) + f' ({values})')
    return {'terms_groups': values}


# Limit for stalls in the step ``b_terms_real`` (``stall_max_ms``).
STALL_LIMIT_MS = 1000


class _Stalls:
    """Largest stall of the interface (ms): longest gap between two ticks of a 10 ms timer while the block runs
    (opening the window, jumping to a word, moving); ``pause`` leaves out work of the test run."""

    def __enter__(self):
        from time import perf_counter
        from PySide6.QtCore import QTimer

        self.clock = perf_counter
        self.largest = 0.0
        self.last = perf_counter()
        self.timer = QTimer()
        self.timer.setInterval(10)
        self.timer.timeout.connect(self.beat)
        self.timer.start()
        return self

    def beat(self):
        now = self.clock()
        self.largest = max(self.largest, (now - self.last) * 1000)
        self.last = now

    @contextmanager
    def pause(self):
        self.beat()
        try:
            yield
        finally:
            self.last = self.clock()

    def __exit__(self, *_):
        self.beat()
        self.timer.stop()

    def value(self):
        return round(self.largest, 1)


def real_step(runner, step=None):
    """``b_terms_real``: the same checks with the user's dictionaries for ``word`` (default "Rechnung").
    ``stall_ms`` is the largest stall in the step, above ``stall_max_ms`` (default 1000) an error."""
    word = (step or {}).get('word', 'Rechnung')
    limit = (step or {}).get('stall_max_ms', STALL_LIMIT_MS)
    problems = []
    with _Stalls() as stalls, _window(runner, 'b-real') as (store, dialog):
        _wait(lambda: dialog.model.rowCount() > 0, 60, 'The word list of the window does not load.')
        dialog.show_word(word)
        _wait(lambda: dialog.current_word.casefold() == word.casefold()
              and any(group.kind != 'form' for group in dialog.groups), 30,
              lambda: f'No meanings or translations for “{word}”: {_groups(dialog)}')
        values = dict(word=word, groups=[dict(kind=group['kind'], title=group['title'], count=len(group['terms']))
                                          for group in _groups(dialog)],
                      sources=dialog.dictionary_note.text(), words=len(dialog.model.words))
        _check_order(dialog, problems)
        # Translations without a stated meaning as a separate group, never checked in advance.
        values['without_sense_note'] = {group.title: list(group.terms[:5]) for group in dialog.groups
                                           if group.kind == 'unverified'}
        checked = [term for group in dialog.groups if group.kind == 'unverified' for term in group.terms
                   if _checked(dialog, term)]
        if checked:
            problems.append(f'Checked in advance without a meaning: {checked[:5]}')
        wikdict = getattr(dialog.dictionary, 'wikdict', None)
        values['read_again_pending'] = sorted(code for code in getattr(dialog.dictionary, 'wikdict_status', {}) or {}
                                              if wikdict is not None and wikdict.needs_reimport(code))
        values['languages'] = _languages(dialog, problems)
        dialog.show_word(word)
        group = next((group for group in dialog.groups if len(group.terms) >= 2), None)
        if group is not None:
            before = [terms for _, terms in _shown(dialog)]
            first = group.terms[0]
            values['first_to_top'] = _action(dialog, first, 'Move up')
            values['moved'] = _action(dialog, first, 'Move down')
            after = [terms for _, terms in _shown(dialog)]
            index = next(i for i, terms in enumerate(after) if first in terms)
            values['group'] = group.title
            values['after_move'] = after[index][:3]
            if values['first_to_top'] or not values['moved'] or after[index][1] != first:
                problems.append(f'Rank in the group “{group.title}”: before {before[index][:3]}, after {after[index][:3]}')
            if [terms for i, terms in enumerate(after) if i != index] != [terms for i, terms in enumerate(before) if i != index]:
                problems.append('Moving changed other groups')
        values['planner'] = _planner_follows(dialog, problems)[:8]
        values['build'] = _layout(dialog, problems)
        with stalls.pause():
            _picture(runner, dialog, 'terms-real-b')
    values['stall_ms'] = stalls.value()
    values['stall_max_ms'] = limit
    if values['stall_ms'] > limit:
        problems.append(f'Stall of {values["stall_ms"]} ms, above {limit} ms')
    if problems:
        raise AssertionError('; '.join(problems) + f' ({values})')
    return {'terms_real': values}


STEPS = {
    'b_terms_groups': lambda runner, step: groups_step(runner),
    'b_terms_real': real_step,
}


def run_step(runner, action, step=None):
    return STEPS[action](runner, step or {})
