"""Test-run actions for plan 0481 ("Use as typed"; no banner when there are results).

``as_typed_offer`` and ``as_typed_protection`` work like plan 0480 with a generated dictionary ("rechung" →
"Rechnung", unambiguous), with a staged search service that reports "delivers" or "does not deliver" per word (no
request to the NAS), and with a store of terms in the test-run folder (no traces in the user's own words and
remembered terms). ``real_as_typed`` stages only the replacement; search and probes go to the NAS (read-only).
"""
import re
from contextlib import contextmanager
from dataclasses import replace
from functools import partial
from time import perf_counter

from .test_run_real_way import _Events, _picture, _wait
from .test_run_search_words import PAGE, PagedSearch, close_menu, finish, line, link_of, meant_session, open_menu, type_slowly
from .test_run_wait import wait_ms

WORD = re.compile(r'[^\s()"]+')
_wait_for_completion = partial(_wait, seconds=30)


class ProbeSearch(PagedSearch):
    """Staged service for "Use as typed": a search delivers if one of its words is in ``delivers``. Probes
    (``size=1``) are recorded with ``query_id`` and time; ``raises`` makes probes with this word fail, ``duration_ms``
    delays every probe. ``normal_hits`` always returns this many results for the normal search (case
    ``result_filters_priority``)."""

    def __init__(self, real, *, delivers=(), raises='', duration_ms=0, normal_hits=None, hits=3):
        import threading

        super().__init__(real, hits=hits)
        self.base_hits = hits
        self.delivers = set(delivers)
        self.raises = raises
        self.duration_ms = duration_ms
        self.normal_hits = normal_hits
        self.probes = []
        self.variant_searches = []  # spelling searches (``s…``, filename and content), no probes
        self.pages = []
        self.lock = threading.Lock()

    def search(self, keyword, mode, offset, event, **options):
        from .errors import SearchError, UserCancelled
        from .search.models import SearchHit, SearchPage
        from .search.service import SearchResults

        words = set(WORD.findall(keyword)) - {'OR', 'AND', 'NOT'}
        delivered = bool(words & self.delivers)
        if options.get('probe_only'):
            record = dict(search_text=keyword, query_id=options.get('query_id'), size=1, started=perf_counter())
            # Probes of "Use as typed" have ``p…`` (``search_typed.py``); the variant searches of the spellings
            # (``s…``, ``search_name_spellings.py``) also request only one page.
            with self.lock:
                (self.probes if is_probe(record['query_id']) else self.variant_searches).append(record)
            if self.duration_ms and event is not None and event.wait(self.duration_ms / 1000):
                raise UserCancelled()
            if self.raises and self.raises in words:
                record.update(error=True, end=perf_counter())
                raise SearchError('Gestellter Fehler der Probe.')
            record.update(delivers=delivered, end=perf_counter())
            hits = (SearchHit(name='Probe.pdf', share_path='/erfunden/probe.pdf', nas_path='/erfunden/probe.pdf',
                              is_dir=False, extension='pdf', doc_id='probe'),) if delivered else ()
            return SearchResults(SearchPage(hits, len(hits), 0, 1), (None,) * len(hits), keyword, mode)
        # Pass the number per request. Through ``self.hits`` alone, a new search under load returned the results of
        # an older one running at the same time (``test_as_typed``, "noch 3 Treffer").
        total = self.normal_hits if self.normal_hits is not None else self.base_hits if delivered else 0
        self.hits = total  # for the staged count (``indicate``)
        record = dict(search_text=keyword, offset=offset, query_id=options.get('query_id'), started=perf_counter())
        result = super().search(keyword, mode, offset, event, _hits=total, **options)
        record['end'] = perf_counter()
        with self.lock:
            self.pages.append(record)
        return result


def is_probe(query_id):
    """Request of a "Use as typed" probe (``search_typed.py``: ``'p' + token``)."""
    return str(query_id or '').startswith('p')


@contextmanager
def typed_session(runner, name, *, delivers=(), raises='', duration_ms=0, normal_hits=None, hits=3):
    """Like ``meant_session`` (plan 0480), plus the staged service for probes and an own store of terms in the
    test-run folder; everything is restored afterwards."""
    from .search.related_terms import TermsStore
    from .test_run_round_0460g import _stage_search

    with meant_session(runner, hits=hits) as session:
        flow, related = session['flow'], session['related']
        runtime = flow.runtime
        staged = ProbeSearch(session['staged'].real, delivers=delivers, raises=raises, duration_ms=duration_ms,
                             normal_hits=normal_hits, hits=hits)
        _stage_search(runtime, staged)
        # Plan 0481 checks "Use as typed"; the staged service would take requests of the content spellings (plan
        # 0520) for probes.
        runtime.config = replace(runtime.config, content_spellings=False)
        path = runner.directory / f'terms-{name}.json'
        if path.exists():
            path.unlink()
        saved_store = runtime.related
        runtime.related = TermsStore(path)
        reset_typed(related)
        session.update(staged=staged, store_path=path)
        try:
            yield session
        finally:
            related.cancel_typed_probes()
            reset_typed(related)
            runtime.related = saved_store


@contextmanager
def probes_switched(related, enabled):
    """Switch probes on or off through ``typed_probes_enabled`` (``search_typed.py``); afterwards the old value (also
    the value of the class if the instance had none of its own)."""
    missing = object()
    saved = related.__dict__.get('typed_probes_enabled', missing)
    related.typed_probes_enabled = enabled
    try:
        yield
    finally:
        if saved is missing:
            related.__dict__.pop('typed_probes_enabled', None)
        else:
            related.typed_probes_enabled = saved


def reset_typed(related):
    state = related.typed_state()
    state.update(pending=None, offers=None, task=None)
    related.meant_state()['auto'].clear()


def search_with_enter(session):
    """Enter like a user; waits until the normal search has settled and the probes of this search are finished."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    field, flow, related, staged = session['field'], session['flow'], session['related'], session['staged']
    before = related.typed_probe_runs()
    pages = len(staged.pages)
    QTest.keyClick(field, Qt.Key.Key_Return)
    return settle(session, before, pages)


def settle(session, before, pages, new=None, *, menu_status=''):
    """Until the new normal search has its first page, is no longer running and its probes are finished.
    ``new(search_text)`` recognizes the page of the new search (under load a page of the old one still arrived
    first). Result: entry of the probe log, or ``None`` (no probes)."""
    flow, related, staged = session['flow'], session['related'], session['staged']
    def page_matches():
        return len(staged.pages) > pages and (new is None or new(staged.pages[-1]['search_text']))

    def search_status():
        progress = flow.search_progress
        return (f'The staged search does not end. New pages={len(staged.pages) - pages}, matching page='
                f'{page_matches()}, search running={flow.search_running()}, loading={progress.loading}, loading more='
                f'{progress.prefetch_pending}, count={progress.count_state}'
                + (f'. {menu_status}' if menu_status else ''))

    _wait_for_completion(lambda: page_matches() and not flow.search_running(), message=search_status)
    wait_ms(100)
    log = related.typed_probe_log()
    if related.typed_probe_runs() > before:
        _wait_for_completion(lambda: log[-1]['result'] is not None, message='The probes do not end.')
        wait_ms(50)
        return log[-1]
    return None


def menu_view(menu):
    """Texts of the menu in order (sections, subheadings, entries)."""
    from PySide6.QtWidgets import QLabel, QWidgetAction

    rows = []
    for action in menu.actions():
        if isinstance(action, QWidgetAction) and isinstance(action.defaultWidget(), QLabel):
            rows.append(action.defaultWidget().text())
        elif not action.isSeparator():
            rows.append(action.text())
    return rows


def click_action(menu, key):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    action = next((item for item in menu.actions() if item.data() == key), None)
    if action is None:
        raise AssertionError(f'“{key}” is missing in the menu: {menu_view(menu)}')
    QTest.mouseClick(menu, Qt.MouseButton.LeftButton, pos=menu.actionGeometry(action).center())
    QApplication.processEvents()


def visible_texts(window, sentence):
    """Visible captions in the window with ``sentence`` (a banner above the list would be one)."""
    from PySide6.QtWidgets import QLabel

    return [label.text() for label in window.findChildren(QLabel) if label.isVisible() and sentence in label.text()]


def probe_values(staged, normal_ids):
    probes = list(staged.probes)
    return dict(probes=len(probes), probes_size=sorted({probe['size'] for probe in probes}),
                spellings_queries=len(staged.variant_searches),
                query_ids=[probe['query_id'] for probe in probes],
                own_query_id=len({probe['query_id'] for probe in probes}) == len(probes)
                and not ({probe['query_id'] for probe in probes} & set(normal_ids)),
                duration_ms=[round((probe.get('end', probe['started']) - probe['started']) * 1000, 1) for probe in probes])


def uncheck_also(session, word, typed):
    """Uncheck "also search for “…”" in the menu at the word; closing searches again."""
    from .test_run_search_words import click_entry

    related, staged = session['related'], session['staged']
    before, pages = related.typed_probe_runs(), len(staged.pages)
    menu, _ = open_menu(session['bar'], word)
    key = 'term:' + typed
    # The menu rebuilds its entries once more after opening (loading more); a remembered entry is then deleted and a
    # click can miss. So fetch the entry again every time, click only when it has stayed under the click position
    # for three rounds, and check that it is unchecked.
    from shiboken6 import isValid

    last = {}

    def entry():
        item = menu._checks.get(key)
        return item if item is not None and isValid(item) else None

    def steady():
        item = entry()
        if item is None:
            last.clear()
            return False
        rect = menu.actionGeometry(item)
        same = last.get('item') is item and last.get('rect') == rect and menu.actionAt(rect.center()) is item
        last.update(item=item, rect=rect, runs=last.get('runs', 0) + 1 if same else 0)
        return last['runs'] >= 3

    def checked():
        item = entry()
        return item.isChecked() if item is not None else None

    before_click, after_click = [], []
    at_close = None

    def record_close():
        nonlocal at_close
        at_close = checked()

    def menu_status():
        return (f'Checkmark before the click={before_click}, after the click={after_click}, on closing={at_close}')

    menu.aboutToHide.connect(record_close)
    try:
        try:
            for attempt in range(3):
                last.clear()
                _wait_for_completion(steady, message=f'The entry “{typed}” does not stay in place in the menu.')
                before_click.append(checked())
                if before_click[-1] is False:
                    if not after_click:
                        raise AssertionError(f'Also searching for “{typed}” is already cleared before the first click.')
                    break
                click_entry(menu, key)
                after_click.append(checked())
                try:
                    _wait(lambda: checked() is False, 1, '')
                    break
                except AssertionError:
                    if attempt == 2:
                        raise AssertionError(f'Also searching for “{typed}” cannot be cleared.') from None
        finally:
            close_menu(menu)
    except AssertionError as error:
        raise AssertionError(f'{error} {menu_status()}') from error
    if at_close is not False:
        raise AssertionError(f'Also searching for “{typed}” is not cleared on closing. {menu_status()}')
    folded = typed.casefold()
    return settle(session, before, pages, new=lambda text: folded not in text.casefold(), menu_status=menu_status())


# as_typed_offer --------------------------------------------------------------
def offer_step(runner, step):
    """``as_typed_offer``: offer to use the word as typed. With ``without_probes`` (only case
    ``no_new_probes``) the same sequence with probes switched off: no offer expected and none checked;
    ``ui_stall`` applies as usual (comparison whether the stall comes from the probes)."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    from .search.result_filters import ResultFilters
    from .test_run_search_words import click_entry
    from .ui.main.search_words import menu_captions

    case = step['case']
    problems = []
    hits = 3 * PAGE if case == 'no_new_probes' else 3
    options = dict(delivers=step.get('delivers', ()), raises=step.get('probe_raises', ''),
                   duration_ms=step.get('probe_duration_ms', 0), hits=hits,
                   normal_hits=3 if case == 'result_filters_priority' else None)
    if case == 'probe_error' and not options['delivers']:
        options['delivers'] = ('rechung',)
    if case == 'text_changed' and not options['delivers']:
        options['delivers'] = ('rechung',)
    without_probes = bool(step.get('without_probes'))
    with _Events({'ui_stall', 'typed_probe'}) as events, typed_session(runner, 'angebot-' + case, **options) as session, \
            probes_switched(session['related'], not without_probes):
        window, field, related, bar, flow, staged = (session[key] for key in ('window', 'field', 'related', 'bar', 'flow', 'staged'))
        type_slowly(field, step['type'])
        wait_ms(700)
        values = dict(case=case, typed=step['type'])
        if without_probes:
            values['without_probes'] = True
        if step.get('choose'):
            word, value = step['choose']
            menu, _ = open_menu(bar, word)
            click_entry(menu, 'meant:' + value)
            close_menu(menu)
            values['chosen'] = field.text()
        if case == 'text_changed':
            pages, before = len(staged.pages), related.typed_probe_runs()
            QTest.keyClick(field, Qt.Key.Key_Return)
            _wait_for_completion(lambda: staged.probes, message='The probes do not start.')
            field.setCursorPosition(len(field.text()))
            type_slowly(field, step['type_meanwhile'])
            _wait_for_completion(
                lambda: len(staged.pages) > pages and related.typed_probe_runs() > before
                and related.typed_probe_log()[-1]['result'] is not None, message='The probes do not end.')
            wait_ms(100)
            entry = related.typed_probe_log()[-1]
        else:
            entry = search_with_enter(session)
        text = field.text().strip()
        normal_ids = [page['query_id'] for page in staged.pages]
        values.update(field=field.text(), line=line(bar), result=entry['result'] if entry else None,
                      **probe_values(staged, normal_ids))
        offers = related.typed_offers()
        values['offers'] = offers
        if case in ('offer', 'click', 'without_results', 'result_filters_priority', 'no_new_probes') and not without_probes:
            if not offers:
                problems.append(f'No offer: {values}')
        if 'probes' in step and values['probes'] != step['probes']:
            problems.append(f'{values["probes"]} probes instead of {step["probes"]}')
        if step.get('probes_size') and values['probes_size'] not in ([], [step['probes_size']]):
            problems.append(f'Probes with size {values["probes_size"]} instead of {step["probes_size"]}')
        if step.get('own_query_id') and not values['own_query_id']:
            problems.append(f'Probes without their own query_id: {values["query_ids"]} (normal {normal_ids})')
        if step.get('start_after_first_page') and staged.probes:
            first_page = min(page['end'] for page in staged.pages if page['offset'] == 0)
            values['start_after_first_page_ms'] = round((min(probe['started'] for probe in staged.probes) - first_page) * 1000, 1)
            if values['start_after_first_page_ms'] < 0:
                problems.append(f'Probes before the first page: {values["start_after_first_page_ms"]} ms')
        if step.get('offer') is False and offers:
            problems.append(f'Offer although none was expected: {offers}')
        if case == 'offer':
            offer = related.typed_offer('rechung')
            sentence = offer['sentence'] if offer else ''
            item = next((item for item in values['line'] if item[0] == 'Rechnung'), None)
            link = link_of(bar, 'Rechnung')
            values.update(line_tooltip=link.toolTip() if link is not None else '', wavy=field.marks(),
                          dotted=field.changed_marks(), band=visible_texts(window, sentence),
                          did_you_mean=related.unclear_words(text), notice=window.meant_notice.texts())
            if step.get('line_kind') and (item is None or item[1] != step['line_kind'] or item[2] != '+1'):
                problems.append(f'Line: “Rechnung” not {step["line_kind"]} with “+1”: {values["line"]}')
            if step.get('line_tooltip') and values['line_tooltip'] != sentence:
                problems.append(f'Tooltip {values["line_tooltip"]!r}')
            if step.get('field_unchanged') and (values['wavy'] or [(a, b, t) for a, b, t in values['dotted']] != [(8, 16, 'rechung')]):
                problems.append(f'The field is not unchanged with a dotted underline: {values["wavy"]}, '
                                f'{values["dotted"]}')
            if step.get('no_banner') and (values['band'] or values['notice']['above_list'] or values['notice']['empty']):
                problems.append(f'Banner or hint above the list: {values["band"]}, {values["notice"]}')
            if step.get('not_in_did_you_mean') and values['did_you_mean']:
                problems.append(f'The word counts as unclear for “Did you mean”: {values["did_you_mean"]}')
            if step.get('picture'):
                _picture(runner, bar.word_line, 'as-typed-line')
            menu, opened = open_menu(bar, 'Rechnung')
            rows = menu_view(menu)
            values.update(menu=rows, menu_open_ms=opened, menu_subheadings=menu_captions(menu))
            if step.get('menu_sentence') and (not values['menu_subheadings']
                                           or values['menu_subheadings'][0] != sentence):
                problems.append(f'The sentence is not first in the menu: {values["menu_subheadings"]}')
            for word, note in (step.get('menu_notes') or {}).items():
                choice = next((a for a in menu.actions() if a.data() == 'meant:' + word), None)
                if choice is None or not choice.text().partition("\t")[2]:
                    problems.append(f'“{word}” without the note “{note}”: {rows}')
            wanted = step.get('menu_action')
            if wanted:
                typed_row = next((index for index, row in enumerate(rows) if row.startswith('rechung\t')), None)
                if typed_row is None or typed_row + 1 >= len(rows) or not any(a.data() == "use_as_typed" for a in menu.actions()):
                    problems.append(f'“{wanted}” is not directly below “as typed”: {rows}')
            if step.get('picture'):
                _picture(runner, menu, 'as-typed-menu')
            close_menu(menu)
        elif case == 'click':
            before, pages = related.typed_probe_runs(), len(staged.pages)
            menu, _ = open_menu(bar, 'Rechnung')
            click_action(menu, 'use_as_typed')
            after = settle(session, before, pages)
            values.update(field=field.text(), marking=bool(field.marks() or field.changed_marks()),
                          own_words=sorted(flow.runtime.related.own_words),
                          searched_again=staged.pages[-1]['search_text'], offer_afterwards=bool(related.typed_offers()),
                          probes_afterwards=after['result'] if after else None)
            if field.text() != step['expected_field']:
                problems.append(f'Field {field.text()!r} instead of {step["expected_field"]!r}')
            if values['marking'] != step.get('marking', False):
                problems.append(f'Marking after the click: {field.marks()}, {field.changed_marks()}')
            if step['own_word'].casefold() not in flow.runtime.related.own_words:
                problems.append(f'“{step["own_word"]}” is not in the user\'s own words: {values["own_words"]}')
            if step.get('searched_again') and len(staged.pages) <= pages:
                problems.append('The click does not search again')
            if values['offer_afterwards'] != step.get('offer_afterwards', False):
                problems.append(f'Offer after the click: {related.typed_offers()}')
            if step.get('type_again'):
                field.clear()
                type_slowly(field, step['type_again'])
                wait_ms(700)
                related.offer_replacements(final=True)
                wait_ms(100)
                again = step['type_again'].strip()
                values.update(field_again=field.text(), wavy_again=[field.text()[a:b] for a, b in field.marks()])
                if (field.text().strip() != again) != step.get('replaced_again', False):
                    problems.append(f'Typed again: {field.text()!r}')
                if bool(values['wavy_again']) != step.get('wavy_again', False):
                    problems.append(f'Wavy underline after typing again: {values["wavy_again"]}')
        elif case in ('without_results', 'result_filters_priority'):
            entry = uncheck_also(session, 'Rechnung', 'rechung') if step.get('include_off') else entry
            values.update(second_search=staged.pages[-1]['search_text'], result_second=entry['result'] if entry else None,
                          results=len(window.model.rows), offers=related.typed_offers())
            if case == 'result_filters_priority':
                window.filters.restore(replace(window.filters.current, extensions='zzz'))
                window.proxy.set_filters(replace(window.proxy.filters, extensions='zzz'))
                flow.update_load_controls()
                related.update_meant_notice()
                wait_ms(200)
                texts = window.meant_notice.texts()
                values.update(notice=texts, empty_message=window.empty_notice.text(),
                              empty_reason=window.empty_notice.property("emptyReason"))
                if texts['empty'] or texts['above_list']:
                    problems.append(f'Result filters take precedence, no follow-up offer: {texts}')
                if values['empty_reason'] != 'filtered' or not values['empty_message']:
                    problems.append(f'The message of the result filters is missing: {values["empty_message"]!r}')
                window.filters.restore(ResultFilters())
                window.proxy.set_filters(ResultFilters())
                return finish(values, problems, events)
            notice = window.meant_notice
            empty = window.connection_notice.empty
            button = notice.button
            values.update(notice=notice.texts(), button=button.text() if button is not None else '',
                          button_highlighted=bool(getattr(button, 'primary', False)),
                          sentence=empty.question.text() if not empty.question.isHidden() else '',
                          line_without_results=line(bar))
            if values['results']:
                problems.append(f'Still {values["results"]} results after switching “also search for” off')
            offer = related.typed_offer('rechung')
            if not offer or values['sentence'] != offer['sentence'] or button is None:
                problems.append(f'Empty area: {values["notice"]}')
            if step.get('button_highlighted') and not values['button_highlighted']:
                problems.append('The button “Use as typed” is not highlighted')
            if not any(item[0] == 'Rechnung' and item[1] == 'typo' for item in values['line_without_results']):
                problems.append(f'The marking in the line is missing without results: {values["line_without_results"]}')
            if step.get('picture'):
                _picture(runner, window.results_container if hasattr(window, 'results_container') else window,
                         'as-typed-without-results')
            if button is not None and step.get('way') == 'empty_area':
                before, pages = related.typed_probe_runs(), len(staged.pages)
                QTest.mouseClick(button, Qt.MouseButton.LeftButton)
                settle(session, before, pages)
                values.update(field_after_click=field.text(), own_words=sorted(flow.runtime.related.own_words),
                              notice_after_click=window.meant_notice.texts(), searched_again=staged.pages[-1]['search_text'])
                if field.text().strip() != 'angebot rechung' or field.changed_marks() or field.marks():
                    problems.append(f'Click in the empty area: field {field.text()!r}')
                if 'rechung' not in flow.runtime.related.own_words:
                    problems.append('Click in the empty area: “rechung” is not in the user\'s own words')
                if related.typed_offers() or values['notice_after_click']['empty']:
                    problems.append(f'Follow-up offer after the click: {values["notice_after_click"]}')
        elif case == 'probe_error':
            values.update(message=window.status.text() if window.status.isVisible() else '',
                          modal=QApplication.activeModalWidget() is not None, notice=window.meant_notice.texts())
            if values['result'] != 'probe_error':
                problems.append(f'Reason in the log {values["result"]!r} instead of “probe_error”')
            if step.get('message') is False and (values['modal'] or 'Probe' in values['message'] or values['notice']['empty']):
                problems.append(f'Message about the probe: {values}')
        elif case == 'text_changed':
            values['discarded'] = values['result'] == 'text_changed'
            if step.get('discarded') and not values['discarded']:
                problems.append(f'The result was not discarded: {values["result"]}')
            if any(kind == 'typo' and text == 'Rechnung' for text, kind, _ in line(bar)):
                problems.append(f'Marking after the text was changed: {line(bar)}')
        elif case == 'no_new_probes':
            before = len(staged.probes)
            done = []
            for action in step.get('afterwards', []):
                if action == 'paging':
                    if flow.search_progress.last_results is not None and flow.search_progress.last_results.page.next_offset is not None:
                        flow.resume_loading()
                    _wait_for_completion(lambda: not flow.search_running(), message='Paging does not end.')
                elif action == 'sort':
                    window.table.sortByColumn(0, Qt.SortOrder.DescendingOrder)
                    wait_ms(100)
                    window.table.sortByColumn(0, Qt.SortOrder.AscendingOrder)
                elif action == 'result_filters':
                    window.filters.restore(ResultFilters(extensions='pdf'))
                    window.proxy.set_filters(ResultFilters(extensions='pdf'))
                    wait_ms(100)
                    window.filters.restore(ResultFilters())
                    window.proxy.set_filters(ResultFilters())
                wait_ms(200)
                done.append(action)
            values.update(afterwards=done, pages=len(staged.pages), more_probes=len(staged.probes) - before,
                          offer_stays=bool(related.typed_offers()))
            if values['more_probes'] != step.get('more_probes', 0):
                problems.append(f'{values["more_probes"]} further probes after {done}')
        values['log'] = [record.get('reason') for record in events.records
                               if record.get('event') == 'typed_probe' and record.get('state') == 'end']
        return finish(values, problems, events)


# as_typed_protection -----------------------------------------------------------------
def protect_step(runner, step):
    """``as_typed_protection``: each way with a restart (newly loaded store of terms, empty states); permanently
    protected after "Remember selection for “…”" with "as typed", "Stop marking “…” as an error" and "Use as
    typed"; "as typed" alone applies only to this search."""
    from .search.related_terms import TermsStore
    from .test_run_search_words import click_entry

    way = step['way']
    typed = step['type']
    word = typed.strip()
    problems = []
    with _Events({'ui_stall'}) as events, typed_session(runner, 'schutz-' + way, delivers=('rechung',)) as session:
        window, field, related, bar, flow, staged = (session[key] for key in ('window', 'field', 'related', 'bar', 'flow', 'staged'))
        type_slowly(field, typed)
        _wait_for_completion(lambda: field.text().strip() == 'Rechnung',
                             message=lambda: f'“{word}” is not replaced: {field.text()!r}')
        values = dict(way=way, before=field.text())
        if way == 'offer':
            search_with_enter(session)
            if not related.typed_offers():
                raise AssertionError(f'No offer: {line(bar)}')
            menu, _ = open_menu(bar, 'Rechnung')
            click_action(menu, 'use_as_typed')
            wait_ms(200)
        else:
            menu, _ = open_menu(bar, 'Rechnung')
            click_entry(menu, 'meant:' + word)
            wait_ms(100)
            if way == 'selection_remember':
                click_entry(menu, 'remember:' + word)
            elif way == 'not_as_error':
                click_entry(menu, 'own:' + word)
            close_menu(menu)
        values['after_leaving'] = field.text()
        _wait_for_completion(lambda: not flow.search_running(), message='The search does not end.')
        if step.get('restart', True):
            # Restart: store of terms read again from disk, states of the search empty.
            flow.runtime.related = TermsStore(session['store_path'])
            related.word_results().clear()
            for key in ('as_typed', 'replaced', 'reverted', 'auto'):
                related.meant_state()[key].clear()
            reset_typed(related)
            bar.word_terms, bar.word_info = ('', ()), ('', {})
        field.clear()
        field.set_changed_marks([])
        type_slowly(field, typed)
        _wait_for_completion(
            lambda: related.word_result(word) is not None or word.casefold() in flow.runtime.related.own_words,
            message=f'The check of “{word}” is missing.')
        wait_ms(300)
        related.offer_replacements(final=True)
        wait_ms(100)
        query = flow.prepared_query()
        values.update(field=field.text(), line=line(bar), wavy=[field.text()[a:b] for a, b in field.marks()],
                      search_request=query.search_text, own_words=sorted(flow.runtime.related.own_words))
        replaced = field.text().strip() != word
        values['replaced'] = replaced
        if replaced != step['replaced']:
            problems.append(f'After a restart {"replaced" if replaced else "not replaced"}: {field.text()!r}')
        if 'wavy' in step and bool(values['wavy']) != step['wavy']:
            problems.append(f'Wavy underline after a restart: {values["wavy"]}')
        if not step['replaced']:
            # Field, line and search request are the same: only the typed text.
            if values['line'] != [(word, 'plain', '')] or query.search_text != word:
                problems.append(f'The line or the search request differs: {values["line"]}, {query.search_text!r}')
        _picture(runner, bar, f'as-typed-protection-{way}')
        return finish(values, problems, events)


# real_as_typed -------------------------------------------------------------------
PAGE_SLOT_WAIT_MS = 500  # limit relaxed after the test run of plan 0481


class _TimedEvents(_Events):
    """Like ``_Events``, plus the arrival time of each event (``time``, ``perf_counter``): diagnostic events carry no
    time, but the waiting time for a slot must be assigned to the time of the probes."""

    def listen(self, record):
        if record.get('event') in self.names:
            record['time'] = perf_counter()
            self.records.append(record)


def split_1600(records, mark):
    """Errors 1600 (``search_retry`` and ``failure`` with ``code`` 1600) of the run with probes and of the comparison
    run without probes. To the comparison run belongs everything before ``mark`` and everything a task started
    there (``task_start`` before ``mark``) still reports later."""
    earlier = {record.get('request') for record in records[:mark]
               if record.get('event') == 'task_start' and record.get('request') is not None}
    own, comparison = [], []
    for index, record in enumerate(records):
        if record.get('event') not in ('search_retry', 'failure') or record.get('code') != 1600:
            continue
        (comparison if index < mark or record.get('request') in earlier else own).append(record)
    return own, comparison


def page_slot_waits(records, begin, end):
    """Waiting time for a slot (``nas_slot_wait``) per page loaded later (task of kind ``fetch``), as far as the
    waiting time falls into the time of the probes (``begin`` to ``end``); a page with several waiting times
    (retry) counts with their sum. Only tasks whose ``task_start`` is in ``records``."""
    kinds = {record['request']: record.get('kind') for record in records
             if record.get('event') == 'task_start' and record.get('request') is not None}
    pages = {}
    for record in records:
        if record.get('event') != 'nas_slot_wait' or kinds.get(record.get('request')) != 'fetch':
            continue
        elapsed = float(record.get('elapsed_ms') or 0)
        stop = record.get('time')
        if stop is None or stop < begin or stop - elapsed / 1000 > end:
            continue
        pages[record['request']] = pages.get(record['request'], 0) + elapsed
    return [dict(request=request, wait_ms=round(total, 1)) for request, total in pages.items()]


def real_step(runner, step):
    """``real_as_typed``: replacement staged, search and probes on the NAS (read-only). Comparison of the first
    page with and without probes, no error 1600, offer at most ``offer_max_ms`` after the first page;
    duration and ``query_id`` per probe, waiting time for a slot per connection. Errors 1600 count only in the run
    with probes (normal search and probes), those of the comparison run are listed without a verdict in
    ``error_1600_comparison``; while probes are running, a page loaded later waits at most ``PAGE_SLOT_WAIT_MS``
    for a slot."""
    window = runner.window
    flow = window.search_flow_part
    related = flow.related
    field = window.search_input
    typed, fix = step['word'], step['correction_simulated']
    problems = []
    saved_text = field.text()
    names = {'ui_stall', 'search_retry', 'failure', 'nas_slot_wait', 'typed_probe', 'search_request', 'task_start'}

    def run(probes):
        related.typed_probes_enabled = probes
        _wait(lambda: not flow.search_running(), 60, 'The search from the previous step is still running.')
        field.clear()
        field.setText(fix)
        field.set_changed_marks([(0, len(fix), typed)])
        related.meant_state()['auto'].add(typed.casefold())
        before = related.typed_probe_runs()
        started = perf_counter()
        flow.start_search()
        state = related.typed_state()
        _wait(lambda: state.get('first_page_at') is not None, 60, 'The first page does not arrive.')
        _wait(lambda: flow.search_progress.first_visible_page_at is not None or not flow.search_running(), 60,
              'The first page does not appear in the list.')
        page = flow.search_progress.first_search_request
        first = [(hit.account_id, hit.share_path, hit.name) for hit, _ in window.model.rows[:page['size']]]
        entry = None
        if probes:
            _wait(lambda: related.typed_probe_runs() > before and related.typed_probe_log()[-1]['result'] is not None,
                  30, 'The probes do not end.')
            entry = related.typed_probe_log()[-1]
        values = dict(first_page=first, query_id=page['query_id'], search_text=page['query'].search_text,
                      until_first_page_ms=round((state['first_page_at'] - started) * 1000), entry=entry,
                      offer=bool(related.typed_offer(typed)), line=line(window.search_bar))
        flow.cancel_search()  # loading more pages is not part of the step
        return values

    with _TimedEvents(names) as events:
        try:
            without = run(False) if step.get('main_search_unchanged') else None
            mark = len(events.records)
            with_probes = run(True)
        finally:
            related.__dict__.pop('typed_probes_enabled', None)
            flow.cancel_search()
            related.meant_state()['auto'].discard(typed.casefold())
            field.set_changed_marks([])
            field.setText(saved_text)
    entry = with_probes['entry'] or {}
    probes = [dict(kind=kind, query_id=item.get(kind, {}).get('query_id'), duration_ms=item.get(kind, {}).get('duration_ms'),
                   delivers=item.get(kind, {}).get('delivers'), error=item.get(kind, {}).get('error'))
              for item in entry.get('probes', []) for kind in ('as_typed', 'correction')]
    records = events.records[mark:]
    retries, comparison = split_1600(events.records, mark)
    waits = [record.get('elapsed_ms') for record in records if record.get('event') == 'nas_slot_wait']
    offer_ms = round((entry['ended'] - entry['started']) * 1000) if entry.get('ended') else None
    pages = page_slot_waits(records, entry['started'], entry['ended']) if entry.get('ended') else []
    page_max = max((page['wait_ms'] for page in pages), default=0)
    values = dict(word=typed, correction_simulated=fix, search_text=with_probes['search_text'], query_id=with_probes['query_id'],
                  probes=probes, result=entry.get('result'), offer=with_probes['offer'], offer_after_ms=offer_ms,
                  error_1600=len(retries), error_1600_comparison=len(comparison), room_wait_ms=waits,
                  room_wait_pages_ms=pages, room_wait_page_max_ms=page_max,
                  room_wait_limit_ms=PAGE_SLOT_WAIT_MS, line=with_probes['line'],
                  requests=sum(record.get('event') == 'search_request' for record in records))
    if with_probes['offer'] != step['offer']:
        problems.append(f'Offer {with_probes["offer"]} instead of {step["offer"]} ({entry.get("result")})')
    if step.get('error_1600') is False and retries:
        problems.append(f'Error 1600 in the run with probes: {len(retries)}')
    if page_max > PAGE_SLOT_WAIT_MS:
        problems.append(f'A page loaded later waits {page_max} ms for a slot during the probes (at most '
                        f'{PAGE_SLOT_WAIT_MS} ms)')
    if any(probe['query_id'] == with_probes['query_id'] for probe in probes):
        problems.append('Probe with the query_id of the normal search')
    if step.get('offer') and step.get('offer_max_ms') and (offer_ms is None or offer_ms > step['offer_max_ms']):
        problems.append(f'Offer {offer_ms} ms after the first page')
    if without is not None:
        values['without_probes'] = dict(query_id=without['query_id'], until_first_page_ms=without['until_first_page_ms'],
                                     results_first_page=len(without['first_page']))
        values['main_search_equal'] = sorted(without['first_page']) == sorted(with_probes['first_page'])
        if not values['main_search_equal']:
            problems.append('The normal search returns other results with probes than without')
    return finish(values, problems, events)


# operator_undo --------------------------------------------------------------
def operator_undo_step(runner, step):
    """``operator_undo``: per command of the search field menu ("Exclude", "Add alternative", "As a phrase",
    "Word prefix (*)"; the plan calls the first two "Ausschließen (NOT)" and "Alternative hinzufügen (OR)") at the
    word ``word`` in ``text``: text after the command, after Ctrl+Z (``ctrl_z_one_step``: exactly ``text``
    again) and after Ctrl+Y (``ctrl_y``: the text after the command again); selection of the placeholder as
    before."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from .ui.search_bar import SearchBarTexts

    problems = []
    text, word = step['text'], step['word']
    commands = []
    # Caption without "(NOT)"/"(OR)", function form; plan 0481 names the old captions.
    commands_by_name = {
        "Ausschließen (NOT)": "exclude", "Alternative hinzufügen (OR)": "alternative",
        "Als Phrase": "phrase", "Wortanfang (*)": "prefix",
    }
    term = SearchBarTexts.tr('term', 'placeholder for an alternative word')
    with _Events({'ui_stall'}) as events, meant_session(runner) as session:
        field = session['field']
        for label in step['commands']:
            field.setText(text)  # starting point without history (setText clears it)
            field.setFocus()
            field.setCursorPosition(text.index(word) + 1)
            command = commands_by_name[label]
            action = next((item for item in field.operator_actions() if item.data() == command), None)
            if action is None or not action.isEnabled():
                problems.append(f'The command “{label}” is missing or off')
                continue
            action.trigger()
            wait_ms(50)
            after, selected = field.text(), field.selectedText()
            QTest.keyClick(field, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
            wait_ms(50)
            undone = field.text()
            QTest.keyClick(field, Qt.Key.Key_Y, Qt.KeyboardModifier.ControlModifier)
            wait_ms(50)
            redone = field.text()
            entry = dict(command=label, afterwards=after, selection=selected, ctrl_z=undone, ctrl_y=redone)
            commands.append(entry)
            if after == text:
                problems.append(f'“{label}” does not change the text')
            if label == 'Alternative hinzufügen (OR)' and selected != term:
                problems.append(f'“{label}”: placeholder not selected ({selected!r})')
            if step.get('ctrl_z_one_step', True) and undone != text:
                problems.append(f'“{label}”: Ctrl+Z gives {undone!r} instead of {text!r}')
            if step.get('ctrl_y', True) and redone != after:
                problems.append(f'“{label}”: Ctrl+Y gives {redone!r} instead of {after!r}')
        field.setText('')
        values = dict(text=text, word=word, commands=commands)
        return finish(values, problems, events)
