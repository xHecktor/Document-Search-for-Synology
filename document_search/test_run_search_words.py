"""Test-run actions for plan 0480 (search words, their menu and the search button).

All steps work with a generated dictionary (``test_run_vocabulary.fixture`` with ``MEANT_WORDS``: "reifn" has several
corrections, "rechung" exactly one), with a staged search service (no request to the NAS) and without traces in the
user's settings: during the step the search history writes only to memory, the store of terms and own words stay
unchanged. Typing is done like a user (key by key), choices are made with the mouse in the open menu. Per step the
report holds ``ui_stall_ms`` (stalls over 100 ms while typing, opening and choosing).
"""
from contextlib import contextmanager, nullcontext
from dataclasses import replace
from time import monotonic, perf_counter

from .test_run_real_way import _Events, _picture, _wait
from .test_run_wait import wait_ms

STALL_MS = 100  # limit for a stall while typing, opening and choosing
PAGE = 50


class PagedSearch:
    """Staged search service: ``hits`` invented results per search, page by page; ``hold`` stops every page from the
    second one until ``release`` is set. Everything else is missing (no NAS)."""

    def __init__(self, real, *, hits=0, hold=False, count_hold=False):
        import threading

        self.real = real
        self.hits = hits
        self.requests = []
        self.release = threading.Event()
        if not hold:
            self.release.set()
        # Staged count (no NAS); ``count_hold`` stops it until it is released.
        self.count_release = threading.Event()
        if not count_hold:
            self.count_release.set()

    def indicate(self, query, event):
        from .errors import UserCancelled
        from .search.counts import NativeCounts

        while not self.count_release.is_set():
            if event is not None and event.is_set():
                raise UserCancelled()
            self.count_release.wait(.02)
        return NativeCounts(self.hits, 0, 0, 0, 0)

    def __getattr__(self, name):
        from .test_run_round_0460g import NAS_REQUESTS

        if name in NAS_REQUESTS:
            raise AttributeError(name)
        return getattr(self.real, name)

    def search(self, keyword, mode, offset, event, **options):
        from .errors import UserCancelled
        from .search.models import SearchHit, SearchPage
        from .search.service import SearchResults

        if options.get('probe_only'):
            # Probes of "Use as typed" are no search request of the step (they return nothing).
            self.__dict__.setdefault('probes', []).append(keyword)
            return SearchResults(SearchPage((), 0, offset, 1), (), keyword, mode)
        # Number of results per request (``_hits``), not through ``self.hits`` between simultaneous searches.
        total = options.pop('_hits', self.hits)
        self.requests.append((keyword, offset))
        while offset and not self.release.is_set():
            if event is not None and event.is_set():
                raise UserCancelled()
            self.release.wait(.02)
        size = min(options.get('size') or PAGE, PAGE)
        count = max(0, min(size, total - offset))
        hits = tuple(SearchHit(name=f'Erfunden {offset + index + 1:04d}.pdf', share_path=f'/erfunden/{offset + index + 1}.pdf',
                               nas_path=f'/erfunden/{offset + index + 1}.pdf', is_dir=False, extension='pdf',
                               doc_id=f'erfunden-{offset + index + 1}') for index in range(count))
        return SearchResults(SearchPage(hits, total, offset, size), (None,) * len(hits), keyword, mode)


@contextmanager
def meant_session(runner, *, hits=0, hold=False, ready=True, count_hold=False):
    """Generated dictionary, staged search service, history only in memory; everything is restored afterwards."""
    from .test_run_round_0460g import _restore_text, _stage_search, _unstage_search
    from .test_run_vocabulary import MEANT_WORDS, fixture
    from .ui.latency import test_run_work

    window = runner.window
    flow = window.search_flow_part
    runtime = flow.runtime
    bar = window.search_bar
    field = window.search_input
    history = flow.controls.search_history
    state = flow.controls.search_state
    saved = dict(dictionary=runtime.dictionary, config=runtime.config, service=runtime.service,
                 expand=bar.expand_check.isChecked(), text=field.text(), active=state.active,
                 nas=flow.controls.nas_filters.base, terms=bar.word_terms, info=bar.word_info,
                 auto_rejected=getattr(bar, 'auto_rejected', None))
    _wait(lambda: not flow.search_running(), 60, 'The search from the previous step is still running.')
    with test_run_work():
        dictionary = fixture(runner.directory / ('synthetic-word-menu-sb' if ready else 'synthetic-preliminary'),
                             extra=MEANT_WORDS)
    dictionary.sources_ready = True
    if not ready:
        dictionary.spelling_engines = {}
        dictionary.wordlist_states = {'de': dict(language='de-de', state='building', percent=40.0, size=0,
                                                 message='', duration_s=None, path='', full=True),
                                      'en': dict(language='en-us', state='waiting', percent=0.0, size=0,
                                                 message='', duration_s=None, path='', full=True)}
    staged = PagedSearch(saved['service'], hits=hits, hold=hold, count_hold=count_hold)
    recorded = []
    history.add_query = lambda query, *args, **kwargs: recorded.append(query) or None
    history.set_count = lambda *args, **kwargs: None
    related = flow.related
    try:
        runtime.dictionary = dictionary
        runtime.config = replace(runtime.config, spelling_enabled=True, suggest_few=False, include_drive_shared=False)
        _stage_search(runtime, staged)
        state.active = None
        related.word_results().clear()
        related.meant_state()['as_typed'].clear()
        related.meant_state()['reverted'].clear()
        related.meant_state()['replaced'].clear()
        # Restoring the field blocks textChanged, so clearing an already empty field cannot reset old choices.
        bar.word_terms, bar.word_info = ('', ()), ('', {})
        bar.auto_rejected = set()
        if not bar.expand_check.isChecked():
            bar.expand_check.setChecked(True)
        field.clear()
        field.set_changed_marks([])
        field.setFocus()
        yield dict(window=window, flow=flow, related=related, bar=bar, field=field, staged=staged,
                   recorded=recorded, dictionary=dictionary)
    finally:
        staged.release.set()
        staged.count_release.set()
        for name in ('add_query', 'set_count'):
            history.__dict__.pop(name, None)
        flow.cancel_search()
        related.word_results().clear()
        related.meant_state()['as_typed'].clear()
        related.meant_state()['reverted'].clear()
        related.meant_state()['replaced'].clear()
        _unstage_search(runtime, saved['service'])
        dictionary.spelling_engines = {}
        runtime.dictionary, runtime.config = saved['dictionary'], saved['config']
        flow.controls.nas_filters.restore(saved['nas'])
        bar.expand_check.setChecked(saved['expand'])
        field.set_changed_marks([])
        _restore_text(field, saved['text'])
        bar.word_terms, bar.word_info = saved['terms'], saved['info']
        if saved['auto_rejected'] is None:
            bar.__dict__.pop('auto_rejected', None)
        else:
            bar.auto_rejected = saved['auto_rejected']
        state.active = saved['active']
        related.clear_spelling()


def type_slowly(field, text, pause=20):
    from .test_run_spellcheck import type_text

    for char in text:
        type_text(field, char)
        wait_ms(pause)


def link_of(bar, text):
    from .ui.main.search_words import word_links

    return next((link for link in word_links(bar) if link.text_value() == text), None)


def line(bar):
    from .ui.main.search_words import word_links

    return [(link.text_value(), link.kind, getattr(link, '_extra', '')) for link in word_links(bar)]


def open_menu(bar, text):
    """Open the menu of a word in the line (click like a user); ``(menu, ms until open)``."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    _wait(lambda: link_of(bar, text) is not None, 5, lambda: f'“{text}” is missing in the line: {line(bar)}')
    link = link_of(bar, text)
    started = perf_counter()
    QTest.mouseClick(link, Qt.MouseButton.LeftButton, pos=link.rect().center())
    menu = link.menu
    _wait(lambda: menu is not None and menu.isVisible(), 3, f'The menu of “{text}” does not open.')
    QApplication.processEvents()
    return menu, round((perf_counter() - started) * 1000, 1)


def click_entry(menu, key):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    action = menu._checks.get(key) or next((item for item in menu.actions() if item.data() == key), None)
    if action is None:
        raise AssertionError(f'Entry {key} is missing in the menu: {[item.text() for item in menu.actions()]}')
    QTest.mouseClick(menu, Qt.MouseButton.LeftButton, pos=menu.actionGeometry(action).center())
    QApplication.processEvents()


def close_menu(menu):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    if menu.isVisible():
        QTest.keyClick(menu, Qt.Key.Key_Escape)
    _wait(lambda: not menu.isVisible(), 3, 'The menu does not close.')
    wait_ms(50)


def stalls(events, *, stall_ms=STALL_MS):
    return [record.get('elapsed_ms') for record in events.records if record.get('event') == 'ui_stall'
            and record.get('source') != 'test_run' and (record.get('elapsed_ms') or 0) > stall_ms]


def finish(values, problems, events, *, stall_ms=STALL_MS):
    values['ui_stall_ms'] = stalls(events, stall_ms=stall_ms)
    if values['ui_stall_ms']:
        problems.append(f'ui_stall above {stall_ms} ms: {values["ui_stall_ms"]}')
    if problems:
        raise AssertionError('; '.join(problems) + f': {values}')
    return values


# Replacing in the field -----------------------------------------------------
def replace_step(runner, step):
    """``search_words_replace``: replacing typed words with their correction in the field."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from .ui.kit import SearchField

    problems = []
    with _Events({'ui_stall'}) as events, meant_session(runner) as session:
        field, related, bar = session['field'], session['related'], session['bar']
        typed = step['type']
        values = dict(typed=typed)
        if step.get('enter_at_once'):
            # Enter right after the last letter: wait at most 400 ms.
            type_slowly(field, typed, pause=5)
            started = monotonic()
            QTest.keyClick(field, Qt.Key.Key_Return)
            _wait(lambda: related.meant_state()['enter'] is not None, 3, 'Enter starts no search.')
            enter = dict(related.meant_state()['enter'])
            _wait(lambda: session['staged'].requests, 3, 'No search job after Enter.')
            values.update(enter=dict(waited_ms=enter['waited_ms'], done=enter['done'],
                                     started=enter['started'], is_open=enter['open']),
                          waited_ms=enter['waited_ms'], field=field.text(),
                          searched=session['staged'].requests[-1][0], until_search_ms=round((monotonic() - started) * 1000))
            limit = step.get('enter_waits_max_ms', 400)
            if enter['waited_ms'] > limit + 50:
                problems.append(f'Enter waited {enter["waited_ms"]} ms (at most {limit})')
            if enter['done'] and field.text().strip() != 'Rechnung':
                problems.append(f'The check is finished but the word was not replaced: {field.text()!r}')
            if not enter['done'] and field.marks() == []:
                problems.append('The check is not finished: the correction must be offered (wavy underline)')
            return finish(values, problems, events)
        type_slowly(field, typed)
        if step.get('cursor_in_word_unchanged'):
            _wait(lambda: related.word_result(typed.strip()) is not None, 5, f'The check of “{typed}” is missing.')
            wait_ms(100)
            values['field_with_cursor'] = field.text()
            if field.text() != typed:
                problems.append(f'The word with the cursor was replaced: {field.text()!r}')
            if step.get('focus_lost_replaced'):
                session['bar'].search_button.setFocus() if hasattr(session['bar'], 'search_button') else field.clearFocus()
                field.clearFocus()
                _wait(lambda: field.text() != typed, 3, 'Focus gone: the last word is not replaced.')
                values['field_focus_lost'] = field.text()
                if field.text() != 'Rechnung':
                    problems.append(f'Focus gone: {field.text()!r} instead of “Rechnung”')
            return finish(values, problems, events)
        expected = step.get('expected_field')
        _wait(lambda: field.text() == expected, 5, lambda: f'Field {field.text()!r} instead of {expected!r}; line {line(bar)}')
        values.update(field=field.text(), line=line(bar), wavy=[field.text()[a:b] for a, b in field.marks()],
                      dotted=[(field.text()[a:b], typed_word) for a, b, typed_word in field.changed_marks()],
                      cursor=field.cursorPosition())
        if sorted(values['wavy']) != sorted(step.get('unclear', [])):
            problems.append(f'wavy {values["wavy"]} instead of {step.get("unclear")}')
        wanted = [(new, old) for old, new in step.get('replaced', [])]
        if values['dotted'] != wanted:
            problems.append(f'dotted {values["dotted"]} instead of {wanted}')
        tips = [SearchField.changed_tip(typed_word) for _, _, typed_word in field.changed_marks()]
        values['tooltip'] = tips
        if step.get('cursor_stays') and field.cursorPosition() != len(field.text()):
            problems.append(f'Cursor at {field.cursorPosition()} instead of the end')
        _picture(runner, field, 'search-words-field')
        back = {}
        for way in step.get('back', []):
            if way == 'backspace':
                QTest.keyClick(field, Qt.Key.Key_Backspace)
            else:
                QTest.keyClick(field, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
            wait_ms(50)
            back[way] = field.text()
            restored = all(old in field.text().split() for old, _ in step.get('replaced', []))
            if not restored:
                problems.append(f'{way}: the typed text is not back ({field.text()!r})')
            if step.get('after_back_wavy'):
                values.setdefault('after_back', {})[way] = after = reverted_state(field, related, bar, step)
                if not after['wavy'] or after['kind'] != 'typo':
                    problems.append(f'{way}: the restored word has no wavy underline with a menu: {after}')
                if after['chosen'] != after['word']:
                    problems.append(f'{way}: “as typed” is not preselected under “Did you mean”: {after}')
                if not after['not_replaced_again']:
                    problems.append(f'{way}: the restored word was replaced once more: {after}')
            # Type again for the next way (empty field: nothing counts as decided any more).
            field.clear()
            type_slowly(field, typed)
            _wait(lambda: field.text() == expected, 5, lambda: f'Typed again: {field.text()!r} instead of {expected!r}')
        values['back'] = back
        return finish(values, problems, events)


def reverted_state(field, related, bar, step):
    """After backspace or Ctrl+Z the word stays wavy, with its menu in "Searching for" and "as typed" preselected,
    and it is not replaced by itself again."""
    word = step['replaced'][0][0]
    field.setCursorPosition(len(field.text()))
    related.offer_replacements(final=True)  # as on losing focus or searching: not replaced again then either
    wait_ms(100)
    text = field.text()
    spans = [text[a:b] for a, b in field.marks()]
    item = next(((value, kind) for value, kind, _ in line(bar) if value == word), (None, None))
    menu, _ = open_menu(bar, word)
    chosen = next((str(action.data())[6:] for action in menu.actions()
                   if action.isCheckable() and str(action.data()).startswith('meant:') and action.isChecked()), '')
    close_menu(menu)
    return dict(word=word, field=text, wavy=word in spans, kind=item[1], chosen=chosen,
                not_replaced_again=word in field.text().split())


# "Did you mean" in the word menu ----------------------------------------------
def meant_step(runner, step):
    """``search_words_meant``: choosing the meant word in the menu."""
    from .ui.main.search_words import menu_sections

    problems = []
    with _Events({'ui_stall'}) as events, meant_session(runner) as session:
        field, related, bar = session['field'], session['related'], session['bar']
        type_slowly(field, step['type'])
        wait_ms(700)
        word = step['word']
        menu, opened = open_menu(bar, word)
        values = dict(word=word, open_ms=opened, meant=[str(key)[6:] for key in menu.state() if str(key).startswith('meant:')])
        choice = step['choose']
        if choice == 'as_typed':
            choice = menu._meant['typed']
        if step.get('previous_ticks_dropped'):
            # first choose another word and check one of its terms; after the change the check mark is gone
            other = next(value for value in values['meant'] if value not in (choice, menu._meant['typed']))
            click_entry(menu, 'meant:' + other)
            _wait(lambda: any(str(key).startswith('term:') and str(key)[5:] != menu._meant['typed'] for key in menu.state()),
                  3, f'Similar terms for “{other}” are missing in the menu.')
            first_term = next(str(key) for key in menu.state() if str(key).startswith('term:') and str(key)[5:] != menu._meant['typed'])
            click_entry(menu, first_term)
            values['before'] = dict(chosen=other, ticked=first_term[5:])
        started = perf_counter()
        click_entry(menu, 'meant:' + choice)
        values['switch_ms'] = round((perf_counter() - started) * 1000, 1)
        values['menu_open'] = menu.isVisible()
        values['field'] = field.text()
        if field.text() != step['expected_field']:
            problems.append(f'Field {field.text()!r} instead of {step["expected_field"]!r}')
        if not menu.isVisible():
            problems.append('The menu closed after the choice (a click leaves it open)')
        if step.get('similar_to'):
            heading = f'Ähnliche Begriffe zu „{step["similar_to"]}“'
            _wait(lambda: any(a.data() == ("word_related", step["similar_to"]) for a in menu.actions()) and any(str(key).startswith('term:') and str(key)[5:] != menu._meant['typed']
                                                                 for key in menu.state()), 5,
                  lambda: f'{heading} is missing: {menu_sections(menu)}')
            values['sections'] = menu_sections(menu)
        if step.get('previous_ticks_dropped') and ('term:' + values['before']['ticked']) in menu.state():
            problems.append(f'The checkmark “{values["before"]["ticked"]}” of the word chosen before is still there')
        _picture(runner, menu, 'search-words-meant')
        close_menu(menu)
        values['line'] = line(bar)
        if step.get('marking') is False:
            values['markings'] = dict(wavy=field.marks(), dotted=field.changed_marks())
            if field.marks() or field.changed_marks():
                problems.append(f'“as typed”: expected no marking: {values["markings"]}')
        if step.get('no_repeated_replacing'):
            related.offer_replacements(final=True)
            field.clearFocus()
            wait_ms(100)
            values['field_afterwards'] = field.text()
            if field.text() != step['expected_field']:
                problems.append(f'Replaced again: {field.text()!r}')
        return finish(values, problems, events)


# Menu --------------------------------------------------------------------------
def menu_step(runner, step):
    """``search_words_menu``: content and use of the word menu."""
    from .ui.main.search_words import menu_captions, menu_sections

    problems = []
    with _Events({'ui_stall'}) as events, meant_session(runner) as session:
        field, related, bar, window = session['field'], session['related'], session['bar'], session['window']
        type_slowly(field, step['type'])
        word = step['word']
        _wait(lambda: link_of(bar, word) is not None, 5, lambda: f'“{word}” is missing in the line: {line(bar)}')
        wait_ms(700)  # wait until the similar terms are planned
        times = []
        for _ in range(8):
            menu, opened = open_menu(bar, word)
            times.append(opened)
            close_menu(menu)
        menu, opened = open_menu(bar, word)
        rest = sorted(times[1:]) or [0]
        values = dict(first_open_ms=times[0], median_ms=rest[len(rest) // 2], sections=menu_sections(menu),
                      subheadings=menu_captions(menu))
        terms = [str(key)[5:] for key in menu.state() if str(key).startswith('term:') and str(key)[5:] != menu._meant['typed']]
        groups = related.related_groups(word) or []
        synonyms = [term for term in terms if any(term in group for _, group, category in groups if category == 'synonym')]
        translations = [term for term in terms if any(term in group for _, group, category in groups if category == 'translation')]
        values.update(terms=terms, dictionary=synonyms, translations=translations)
        if step.get('only_first_meaning'):
            first = next((group for _, group, category in groups if category == 'synonym'), [])
            if not set(synonyms) <= set(first) or len(synonyms) > 4 or len(translations) > 2:
                problems.append(f'Not only the first meaning (at most 4 and 2): {synonyms}, {translations}')
        if step.get('plus_counts'):
            click_entry(menu, 'term:' + synonyms[0])
            close_menu(menu)
            link = link_of(bar, word)
            values['plus'] = getattr(link, '_extra', '')
            if values['plus'] != '+2':
                problems.append(f'“+n” counts everything additional (“also search for” and a term): {values["plus"]!r} instead of “+2”')
            menu, _ = open_menu(bar, word)
        if step.get('more_opens_window'):
            more = next((action for action in menu.actions() if action.data() == 'more_terms'), None)
            if more is None or more.menu() is not None:
                problems.append('“More terms and meanings …” is missing or is a submenu')
            else:
                more.trigger()
                menu.hide()
                dialog = getattr(window, '_terms_dialog', None)
                _wait(lambda: dialog is not None or getattr(window, '_terms_dialog', None) is not None, 3,
                      'The window “Related terms” does not open.')
                dialog = getattr(window, '_terms_dialog', None)
                values['window'] = dict(is_open=dialog.isVisible(), word=getattr(dialog, 'current_word', ''))
                if not dialog.isVisible():
                    problems.append('The window “Related terms” is not visible')
                dialog.close()
        if menu.isVisible():
            close_menu(menu)
        if values['first_open_ms'] > step.get('first_open_max_ms', 350):
            problems.append(f'first opening {values["first_open_ms"]} ms')
        if values['median_ms'] > step.get('median_max_ms', 100):
            problems.append(f'Opening median {values["median_ms"]} ms')
        return finish(values, problems, events)


# The terms window keeps the word ------------------------------------------------------
def terms_window_step(runner, step):
    """``terms_window``: "More terms and meanings …" opens the window with the word selected on the left
    (ignoring upper and lower case, filter "All" if needed); refreshing (``dictionary_changed``, a change in the
    store of terms) keeps it. Other words count as edited (only in memory; ``save`` writes nothing in this step)."""
    from PySide6.QtCore import Qt

    problems = []
    with _Events({'ui_stall'}) as events, meant_session(runner) as session:
        field, bar, flow = session['field'], session['bar'], session['flow']
        store = flow.runtime.related
        word = step['word']
        owner = flow.controls.dialog_parent
        earlier = owner.__dict__.get('_terms_dialog')
        owner._terms_dialog = None  # fresh window with the generated dictionary
        edited = {value.casefold(): dict(word=value, added=['test run-Begriff'], excluded=[])
                  for value in step.get('other_edited', [])}
        saved = {key: store.entries.get(key) for key in edited}
        store.save = lambda *, notify=True: store.changed.emit() if notify else None
        dialog = None
        try:
            store.entries.update(edited)
            type_slowly(field, word + ' ')
            _wait(lambda: link_of(bar, word) is not None, 5, lambda: f'“{word}” is missing in the line: {line(bar)}')
            wait_ms(700)  # wait until the similar terms are planned
            menu, _ = open_menu(bar, word)
            more = next((action for action in menu.actions() if action.data() == 'more_terms'), None)
            if more is None:
                raise AssertionError(f'“More terms and meanings …” is missing: {[a.text() for a in menu.actions()]}')
            more.trigger()
            menu.hide()
            _wait(lambda: getattr(owner, '_terms_dialog', None) is not None, 3, 'The window “Related terms” does not open.')
            dialog = owner._terms_dialog
            _wait(lambda: dialog.model.rowCount() > 0, 10, 'The word list of the window does not load.')
            wait_ms(200)

            def selected():
                current = dialog.list.currentIndex()
                return dict(right=dialog.current_word, links=current.data(Qt.ItemDataRole.UserRole) if current.isValid() else '',
                            filter=dialog.filter.currentIndex(), search_text=dialog.search.text())

            values = dict(word=word, edited=sorted(edited), word_edited=word.casefold() in store.entries,
                          opened=selected())
            if not values['word_edited'] and values['opened']['filter'] != 0:
                problems.append(f'“{word}” is not under “Edited”: the filter must be “All” ({values["opened"]})')
            flow.dictionary_changed.emit()
            wait_ms(200)
            values['after_dictionary_changed'] = selected()
            store.changed.emit()
            wait_ms(200)
            values['after_memory'] = selected()
            for name in ('opened', 'after_dictionary_changed', 'after_memory'):
                state = values[name]
                if state['right'].casefold() != word.casefold() or str(state['links']).casefold() != word.casefold():
                    problems.append(f'{name}: “{word}” not chosen: {state}')
            if step.get('stays_chosen', True) and any(value.casefold() in (str(values[name]['links']).casefold(), values[name]['right'].casefold())
                                                         for value in edited for name in ('opened', 'after_dictionary_changed', 'after_memory')):
                problems.append(f'The window jumps to another word: {values}')
            _picture(runner, dialog, 'terms-window')
            return finish(values, problems, events)
        finally:
            store.__dict__.pop('save', None)
            for key, entry in saved.items():
                if entry is None:
                    store.entries.pop(key, None)
                else:
                    store.entries[key] = entry
            if dialog is not None:
                dialog.close()
                dialog.deleteLater()
            owner._terms_dialog = earlier
            store.changed.emit()


@contextmanager
def own_terms(runner, name):
    """Own store of terms in the test-run folder (no traces in the user's remembered terms); afterwards the old
    store."""
    from .search.related_terms import TermsStore

    runtime = runner.window.search_flow_part.runtime
    path = runner.directory / f'terms-{name}.json'
    if path.exists():
        path.unlink()
    saved = runtime.related
    runtime.related = TermsStore(path)
    try:
        yield runtime.related
    finally:
        runtime.related = saved


# Notice "Did you mean" ------------------------------------------------------------
def meant_notice_step(runner, step):
    """``did_you_mean``: the notice "Did you mean" for misspelled words.

    ``after_as_typed`` chooses ``choose`` (word, choice; "as typed") in the menu at the word before the search;
    with 0 results "Did you mean" offers the word all the same, and the line stays without a wavy underline
    (``line_wavy``). ``after_remembered``: the word is remembered permanently "as typed" (own store of terms in the
    test-run folder); then no "Did you mean" (``did_you_mean: false``)."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from .search.result_filters import ResultFilters

    case = step['case']
    problems = []
    hits = 0 if case == 'without_results' else 3
    variant = 'after_as_typed' if step.get('after_as_typed') else 'after_remembered' if step.get('after_remembered') else ''
    with _Events({'ui_stall'}) as events, meant_session(runner, hits=hits) as session, \
            (own_terms(runner, 'meant-you-' + variant) if variant else nullcontext()) as store:
        window, field, flow = session['window'], session['field'], session['flow']
        bar = session['bar']
        word = step['search'].split()[0]
        if variant == 'after_remembered':
            store.choose(word, word, True, notify=False, save=False)
        type_slowly(field, step['search'])
        wait_ms(700)
        clicks = []
        if step.get('choose'):
            chosen, value = step['choose']
            menu, _ = open_menu(bar, chosen)
            # A click on the preselected "as typed" decides (``CheckMenu.choice_confirmed``); no detour through the
            # correction any more.
            click_entry(menu, 'meant:' + value)
            clicks.append(value)
            close_menu(menu)
            wait_ms(100)
        QTest.keyClick(field, Qt.Key.Key_Return)
        _wait(lambda: session['staged'].requests and not flow.search_running(), 10, 'The staged search does not end.')
        if case == 'result_filters_priority':
            window.filters.restore(replace(window.filters.current, extensions='zzz'))
            window.proxy.set_filters(replace(window.proxy.filters, extensions='zzz'))
            flow.update_load_controls()
        wait_ms(200)
        notice = window.meant_notice
        texts = notice.texts()
        values = dict(case=case, search=step['search'], notice=texts, empty_message=window.empty_notice.text(),
                      requests=len(session['staged'].requests))
        if variant:
            text = field.text()
            values.update(variant=variant, wavy=[text[a:b] for a, b in field.marks()], line=line(bar),
                          search_request=session['staged'].requests[-1][0], chosen=clicks)
            curly = word in values['wavy'] or any(item[0] == word and item[1] == 'typo' for item in values['line'])
            values['line_wavy'] = curly
            if step.get('line_wavy') is False and curly:
                problems.append(f'“{word}” has a wavy underline after the choice: {values["wavy"]}, '
                                f'{values["line"]}')
        if variant and step.get('did_you_mean') is False:
            # "Did you mean" does not offer permanently protected words.
            values['button'] = notice.button.text() if notice.button is not None else ''
            if texts['empty'] or values['button']:
                problems.append(f'“Did you mean” for the permanently remembered “{word}”: {texts}')
            if values['line_wavy']:
                problems.append(f'“{word}” has a wavy underline although it is remembered: {values["line"]}')
            _picture(runner, window.results_container if hasattr(window, 'results_container') else window,
                     'meant-you-' + variant)
            return finish(values, problems, events)
        if case == 'with_results':
            # With results there is no notice; the word is wavy in the field and in the line.
            text = field.text()
            values.update(wavy=[text[a:b] for a, b in field.marks()], line=line(session['bar']))
            if step.get('no_notice', True) and (texts['above_list'] or texts['empty']):
                problems.append(f'With results there must be no “Did you mean”: {texts}')
            if 'reifn' not in values['wavy'] or ('reifn', 'typo', '') not in values['line']:
                problems.append(f'“reifn” has no wavy underline in field and line: {values}')
        elif case == 'without_results':
            empty = window.connection_notice.empty
            button = notice.button
            values.update(button=button.text() if button is not None else '',
                          button_component=type(button).__name__ if button is not None else '',
                          button_highlighted=bool(getattr(button, 'primary', False)),
                          question=empty.question.text() if not empty.question.isHidden() else '',
                          note=empty.note.text() if not empty.note.isHidden() else '')
            if (not notice.key or notice.key[0] != 'meant'
                    or not values['question'] or not values['note']):
                problems.append(f'Expected the follow-up offer in the empty area: {values}')
            wanted = step.get('button', 'Reifen')
            if values['button'] != wanted or values['button_component'] != 'Button':
                problems.append(f'Button {values["button"]!r} ({values["button_component"]}) instead of “{wanted}”')
            # Button highlighted; picture before the click.
            if step.get('button_highlighted') and not values['button_highlighted']:
                problems.append('The button in “Did you mean” is not highlighted (primary)')
            if step.get('picture_before_click', not variant):
                _picture(runner, window.results_container if hasattr(window, 'results_container') else window,
                         'meant-you-' + (variant or 'without_results') + '-before-click')
            if button is not None:
                before = len(session['staged'].requests)
                QTest.mouseClick(button, Qt.MouseButton.LeftButton)
                _wait(lambda: len(session['staged'].requests) > before, 5, 'A click on the button does not search'
                                                                           ' again.')
                values.update(field=field.text(), searched_again=session['staged'].requests[-1][0])
                if wanted not in field.text():
                    problems.append(f'A click does not choose “{wanted}”: {field.text()!r}')
        else:
            if texts['above_list'] or texts['empty']:
                problems.append(f'Result filters take precedence, no “Did you mean”: {texts}')
            if not values['empty_message'] or not window.model.rows or window.proxy.visible_hits:
                problems.append(f'The message of the result filters is missing: {values["empty_message"]!r}')
            window.filters.restore(ResultFilters())
            window.proxy.set_filters(ResultFilters())
        if case != 'without_results':
            _picture(runner, window.results_container if hasattr(window, 'results_container') else window, 'meant-you-' + case)
        return finish(values, problems, events)


# Setup ---------------------------------------------------------------------------
def setup_hint_step(runner, step):
    """``spellcheck_setup``: the hint to set up the spelling check."""
    from .ui.main.search_words import menu_captions

    problems = []
    with _Events({'ui_stall'}) as events, meant_session(runner, ready=False) as session:
        field, related, bar = session['field'], session['related'], session['bar']
        typed = step['type']
        type_slowly(field, typed)
        word = typed.strip()
        _wait(lambda: related.word_result(word) is not None, 5, f'The check of “{word}” is missing.')
        wait_ms(200)
        result = related.word_result(word)
        menu, _ = open_menu(bar, word)
        captions = menu_captions(menu)
        values = dict(field=field.text(), way=result.get('way'), suggestions=list(result.get('candidates', ())),
                      by_itself=result.get('unique'), wavy=[field.text()[a:b] for a, b in field.marks()],
                      subheadings=captions)
        _picture(runner, menu, 'spelling-setup')
        provisional = any(a.data() == 'spelling_setup' for a in menu.actions())
        close_menu(menu)
        if field.text() != typed:
            problems.append(f'Before the build nothing is replaced: {field.text()!r}')
        if result.get('way') != 'preliminary' or not result.get('candidates'):
            problems.append(f'Expected provisional suggestions from Hunspell: {result}')
        if word not in values['wavy']:
            problems.append(f'A clear case keeps its wavy underline: {values["wavy"]}')
        if not provisional:
            problems.append(f'The hint in the menu is missing: {captions}')
        return finish(values, problems, events)


# Search filters as chips -------------------------------------------------------------
def chips_step(runner, step):
    """``search_filter_chips``: search filters shown as chips."""
    from .search.nas_query import NasQuery

    problems = []
    width = int(step['width'])
    with _Events({'ui_stall'}) as events, meant_session(runner) as session:
        window, field, bar, flow = session['window'], session['field'], session['bar'], session['flow']
        old_size = window.size()
        try:
            filters = NasQuery(kind='files', extensions='pdf')
            flow.controls.nas_filters.restore(filters)
            window.resize(width, max(old_size.height(), 700))
            type_slowly(field, 'qy zor reifn rechung ')
            _wait(lambda: link_of(bar, 'Rechnung') is not None, 5, lambda: f'Line: {line(bar)}')
            wait_ms(300)
            chips = [chip for chip in window.chip_bar.chips if chip.isVisible()]
            words = [link for link in bar.word_line.links()]
            cut = [link.text_value() for link in words if link.width() < link.sizeHint().width() - 1]
            hidden = [link.text_value() for link in words if not link.isVisible()]
            scope = bar.word_line.scope
            values = dict(width=window.width(), chips=[chip.base_text for chip in chips], words=[link.text_value() for link in words],
                          clipped=cut, invisible=hidden, rest_visible=scope.isVisible(),
                          tooltip=bar.word_line.label.toolTip())
            if len(chips) != int(step.get('filter', 2)):
                problems.append(f'{len(chips)} chips visible instead of {step.get("filter", 2)}')
            if cut or hidden:
                problems.append(f'Words not completely visible: {cut or hidden}')
            if not scope.isVisible() and not values['tooltip']:
                problems.append('The dimmed part is neither visible nor in the tooltip of “Searching for:”')
            _picture(runner, window, f'search-filter-chips-{width}')
        finally:
            window.resize(old_size)
        return finish(values, problems, events)


# Search button and loading more pages ------------------------------------------------
def paging_step(runner, step):
    """``search_button_load_more``: search button and footer while more pages load."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    problems = []
    with _Events({'ui_stall'}) as events, meant_session(runner, hits=3 * PAGE, hold=True, count_hold=True) as session:
        window, field, flow, staged = session['window'], session['field'], session['flow'], session['staged']
        button, status, footer = window.search_button, window.status, window.total
        type_slowly(field, 'rechnung')
        QTest.keyClick(field, Qt.Key.Key_Return)
        _wait(lambda: window.model.rows, 10, 'The first page does not arrive.')
        wait_ms(200)
        values = dict(during=dict(button=button.text(), line_under_search_bar=status.text() if status.isVisible() else '',
                                    footer=footer.text(), progress=window.progress.isVisible(),
                                    details_x=details_x(window), details_distance_right=details_gap_right(window)))
        if window.search_bar.search_button_mode() != 'cancel':
            problems.append(f'While loading more the button is named {button.text()!r}')
        if values['during']['line_under_search_bar']:
            problems.append(f'Line below the search bar: {values["during"]["line_under_search_bar"]!r}')
        # Between two pages the next one is only planned; the footer names both states the same.
        if not (flow.search_progress.loading or flow.search_progress.prefetch_pending) or not window.model.rows:
            problems.append(f'Footer without “Loading more results …”: {footer.text()!r}')
        # While counting it says "counting …", not "file count unknown".
        counting = step.get('count_text_during', 'wird gezählt')
        summary = window.result_status.summary
        values['counting'] = dict(state=flow.search_progress.count_state, footer=summary.text())
        if not window.result_status.summary.presentation.counting:
            problems.append(f'Expected “{counting}” during the count: {values["counting"]}')
        session['staged'].count_release.set()
        _wait(lambda: flow.search_progress.count_state != 'pending', 5, 'The staged count does not end.')
        wait_ms(150)
        values['counting'].update(afterwards=summary.text(), state_afterwards=flow.search_progress.count_state)
        # "Details" at two points of loading with different state texts.
        values['details_x_loading'] = [values['during']['details_x'], details_x(window)]
        if values['counting']['footer'] != values['counting']['afterwards'] and len(set(values['details_x_loading'])) != 1:
            problems.append(f'“Details” moves with the state text while loading: {values["details_x_loading"]}')
        if window.result_status.summary.presentation.native_file is None or window.result_status.summary.presentation.counting:
            problems.append(f'No number after the count: {values["counting"]}')
        # change the text: "Update search"
        type_slowly(field, ' x')
        wait_ms(400)
        values['changed'] = button.text()
        if window.search_bar.search_button_mode() != 'update':
            problems.append(f'Changed text: button {button.text()!r}')
        for _ in range(2):
            QTest.keyClick(field, Qt.Key.Key_Backspace)
        wait_ms(400)
        # cancel while more pages load
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        wait_ms(200)
        values['halted'] = dict(button=button.text(), footer=footer.text(), resume=window.more_button.isVisible(),
                                    message=status.text() if status.isVisible() else '', details_x=details_x(window),
                                    details_distance_right=details_gap_right(window))
        if not flow.search_progress.load_halted or not window.more_button.isVisible():
            problems.append(f'After “Cancel”: expected “Loading stopped” and “Load all”: {values["halted"]}')
        if window.connection_notice.aborted:
            problems.append('“Search canceled” although results are loaded')
        # "Load all" until finished
        staged.release.set()
        QTest.mouseClick(window.more_button, Qt.MouseButton.LeftButton)
        _wait(lambda: not flow.search_running(), 15, 'Loading more does not end.')
        wait_ms(200)
        values['done'] = dict(button=button.text(), footer=footer.text(), progress=window.progress.isVisible(),
                                resume=window.more_button.isVisible(), results=len(window.model.rows),
                                details_x=details_x(window), details_distance_right=details_gap_right(window))
        if window.progress.isVisible() or window.more_button.isVisible():
            problems.append(f'Finished: no progress, no button: {values["done"]}')
        # Right of "Details" the bar spacing, in every state.
        from .ui.kit import tokens
        gaps = {state: values[state]['details_distance_right'] for state in ('during', 'halted', 'done')}
        if any(gap is not None and gap != tokens.SPACE_S for gap in gaps.values()):
            problems.append(f'The margin to the right of “Details” is not {tokens.SPACE_S} px: {gaps}')
        # Pages without a pause; largest gap in the GUI thread and painting time by number of rows.
        values['fast'] = fast_pages(window, flow, staged, field, pages=FAST_PAGES)
        if values['fast']['largest_gap_ms'] > STALL_MS:
            problems.append(f'{FAST_PAGES} pages without a pause: gap in the GUI thread {values["fast"]["largest_gap_ms"]} ms')
        if values['fast']['repaints'] > values['fast']['duration_ms'] / 100 + 2:
            problems.append(f'Repaints while loading more are not combined: {values["fast"]}')
        # 200 against 2,000 rows (with 20 the visible part is not full).
        values['paint_ms'] = paint_by_rows(window, flow, staged, field, rows=(200, 2000))
        if values['paint_ms']['2000'] > values['paint_ms']['200'] + 10:
            problems.append(f'Drawing grows with the number of rows: {values["paint_ms"]}')
        # cancel before the first page: "Search canceled"
        staged.release.clear()
        staged.hits = 0
        field.clear()
        type_slowly(field, 'urlaub')
        flow.related.offer_replacements(final=True)
        flow.start_search()
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        wait_ms(200)
        values['before_first_page'] = status.text() if status.isVisible() else ''
        staged.release.set()
        return finish(values, problems, events)


FAST_PAGES = 20


def details_x(window):
    """x position of "Details" in the window."""
    from PySide6.QtCore import QPoint

    return window.result_status.details_button.mapTo(window, QPoint(0, 0)).x()


def details_gap_right(window):
    """px from the right edge of "Details" to the next visible element on the right in the same line of the footer
    (loading buttons, otherwise folder/"Downloads" …); ``None`` if there is nothing on the right."""
    from PySide6.QtCore import QPoint
    from PySide6.QtWidgets import QWidget

    footer = window.status_footer
    details = window.result_status.details_button
    right = details.mapTo(footer, QPoint(details.width(), 0)).x()
    top, bottom = details.mapTo(footer, QPoint(0, 0)).y(), details.mapTo(footer, QPoint(0, details.height())).y()
    lefts = []
    for widget in (*window.result_status.side_widgets(), *footer.controls.findChildren(QWidget)):
        if widget.parentWidget() not in (window.result_status, footer.controls) or not widget.isVisible():
            continue
        x, y = widget.mapTo(footer, QPoint(0, 0)).x(), widget.mapTo(footer, QPoint(0, 0)).y()
        if x >= right and y < bottom and y + widget.height() > top and widget.width() > 0:
            lefts.append(x)
    return min(lefts) - right if lefts else None


def _paged_search(window, flow, staged, field, hits):
    staged.release.set()
    staged.hits = hits
    _wait(lambda: not flow.search_running(), 15, 'The search before does not end.')
    field.clear()
    field.setText('urlaub')
    flow.related.offer_replacements(final=True)
    flow.start_search()


def fast_pages(window, flow, staged, field, *, pages):
    """The staged service delivers ``pages`` pages without a pause: largest gap in the GUI thread (heartbeat every 2
    ms), number of repaints of the list and duration."""
    from time import perf_counter

    from PySide6.QtCore import QEvent, QObject, QTimer

    beats, paints = [], []

    class Paints(QObject):
        def eventFilter(self, _receiver, event):
            if event.type() == QEvent.Type.Paint:
                paints.append(perf_counter())
            return False

    viewport = window.table.viewport()
    counter = Paints()
    viewport.installEventFilter(counter)
    heartbeat = QTimer()
    heartbeat.setInterval(2)
    heartbeat.timeout.connect(lambda: beats.append(perf_counter()))
    try:
        heartbeat.start()
        started = perf_counter()
        _paged_search(window, flow, staged, field, pages * PAGE)
        _wait(lambda: not flow.search_running(), 30, 'Loading more without a pause does not end.')
        ended = perf_counter()
        wait_ms(150)
    finally:
        heartbeat.stop()
        viewport.removeEventFilter(counter)
    gaps = [(later - earlier) * 1000 for earlier, later in zip(beats, beats[1:])]
    return dict(pages=pages, results=len(window.model.rows), duration_ms=round((ended - started) * 1000),
                largest_gap_ms=round(max(gaps, default=0), 1),
                repaints=sum(1 for moment in paints if started <= moment <= ended))


def paint_ms(view, repeat=7):
    """Median of the time for a complete repaint of the visible part of the list."""
    from statistics import median
    from time import perf_counter

    from .ui.latency import test_run_work

    viewport = view.viewport()
    times = []
    # The measurement repaints several times synchronously; that is work of the test run, not a stall.
    with test_run_work():
        viewport.repaint()
        for _ in range(repeat):
            started = perf_counter()
            viewport.repaint()
            times.append((perf_counter() - started) * 1000)
    return round(median(times), 2)


def paint_by_rows(window, flow, staged, field, *, rows):
    """Painting time of the list per number of rows (``{"200": ms, "2000": ms}``); it depends only on the visible
    part, not on the number of loaded rows."""
    result = {}
    for count in rows:
        _paged_search(window, flow, staged, field, count)
        _wait(lambda: not flow.search_running(), 30, f'A search with {count} results does not end.')
        wait_ms(150)
        result[str(count)] = paint_ms(window.table)
        result[f'zeilen_{count}'] = window.table.model().rowCount()
    return result


# Remembered text ------------------------------------------------------------------
def remembered_text_step(runner, step):
    """``saved_search_text``: in saved searches and "Recently searched" stands the text of the field (the meant
    one) with its additions. History only in memory."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from .search.nas_query import NasQuery

    problems = []
    with _Events({'ui_stall'}) as events, meant_session(runner) as session:
        field, flow, recorded = session['field'], session['flow'], session['recorded']
        type_slowly(field, step['type'])
        wait_ms(700)
        QTest.keyClick(field, Qt.Key.Key_Return)
        _wait(lambda: recorded and session['staged'].requests and not flow.search_running(), 10, 'The search does not end.')
        query = recorded[-1]
        saved = NasQuery.from_dict(query.to_dict())
        values = dict(field=field.text().strip(), history_text=query.text, additions=[[word, list(terms)] for word, terms in query.word_terms],
                      searched=query.search_text, saved_text=saved.text,
                      saved_additions=[[word, list(terms)] for word, terms in saved.word_terms])
        if query.text != field.text().strip():
            problems.append(f'“Recently searched”: {query.text!r} instead of field {field.text().strip()!r}')
        if not query.word_terms or saved.word_terms != query.word_terms or saved.text != query.text:
            problems.append(f'Additions are missing or get lost when saving: {values}')
        if 'rechung' not in query.search_text:
            problems.append(f'The typed text is not searched too: {query.search_text}')
        return finish(values, problems, events)
