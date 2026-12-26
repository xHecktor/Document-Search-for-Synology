"""Test-run actions for plan 0490 (spellings in filenames).

``repetition_1600`` calls ``DocumentService.search`` with a staged client (no NAS), ``spellings_variants``
checks words and variants without a window, ``spellings`` works like plan 0480 with a generated dictionary and a
staged search service that returns results per condition on ``SYNOMDSearchFileName`` (no request to the NAS, no
traces in the user's settings). ``real_spellings`` searches on the NAS (read-only).
"""
import threading
from contextlib import contextmanager
from dataclasses import replace
from time import perf_counter

from .test_run_real_way import _picture, _wait
from .test_run_report import SECTION_NAMES
from .test_run_search_words import PagedSearch, finish, meant_session
from .test_run_wait import wait_ms
from .test_run_as_typed import PAGE_SLOT_WAIT_MS, _TimedEvents, page_slot_waits, split_1600

FIELD = 'SYNOMDSearchFileName'
SECTION_TITLE = 'Schreibweisen im Dateinamen'
SCOPE_NOTE = 'Schreibweisen im Dateinamen'
EMPTY_CASES = ('empty_during_variant_search', 'empty_without_spelling')
SPELLING_CASES = ('section', 'requests', 'only_one_word', 'double', 'is_searched', 'only_spelling',
                  *EMPTY_CASES, 'result_filters', 'other_sorting', 'none', 'setting_off', 'only_content', 'text_changed',
                  'no_new_search', 'counting_time_limit', 'error')
REPEAT_CASES = ('timeout', 'code_1600')
AFTER_ACTIONS = ('paging', 'sort', 'result_filters')
SORTINGS = {'relevance': 5, 'date': 4, 'name': 0, 'size': 3, 'type': 1}


# repetition_1600 -----------------------------------------------------------------
class _NoWait(threading.Event):
    """Waiting times of the retry pass at once (recorded in ``delays``)."""

    def __init__(self):
        super().__init__()
        self.delays = []

    def wait(self, timeout=None):
        self.delays.append(timeout)
        return self.is_set()


class _RepeatClient:
    """Staged client: the first ``failures`` requests fail (timeout or 1600)."""

    def __init__(self, case, failures):
        from types import SimpleNamespace

        self.case = case
        self.failures = failures
        self.requests = []
        self.session = object()
        self.transport = SimpleNamespace(defer_timeout_status=False, timeout=8)

    def search(self, keyword, **options):
        from .errors import ApiError, TransportError
        from .search.models import SearchPage

        self.requests.append(dict(query_id=options.get('query_id'), query_serial=options.get('query_serial'),
                                  offset=options.get('offset'), size=options.get('size')))
        if len(self.requests) <= self.failures:
            if self.case == 'timeout':
                raise TransportError('Zeitüberschreitung (gestellt)', retryable=True, kind='timeout')
            raise ApiError(1600)
        return SearchPage((), 0, options.get('offset') or 0, options.get('size') or 1)


def repeat_step(runner, step):
    """``repetition_1600``: after a timeout or 1600 every retry sends ``query_serial`` + 1 with the same
    ``query_id``. ``DocumentService.search`` with a staged client and session, without waiting time; no request to
    the NAS."""
    from types import SimpleNamespace

    from .search.service import DocumentService

    case = step['case']
    failures = 1 if case == 'timeout' else step.get('success_after_attempt', 1)
    client = _RepeatClient(case, failures)
    sessions = SimpleNamespace(state='', recover=lambda *args: object(), activity=lambda **kwargs: None)
    vault = SimpleNamespace(session=lambda: object(), invalidate_session=lambda session: None)
    stub = SimpleNamespace(
        resolver=SimpleNamespace(forget_unreachable=lambda: None), vault=lambda: vault, sessions=lambda: sessions,
        client=lambda session: client, config=SimpleNamespace(page_size=100, directories_first=False),
        _first_search_lock=threading.Lock(), _first_search=True, own_hit=lambda hit: hit, route=lambda hit: None)
    event = _NoWait()
    problems = []
    DocumentService.search(stub, 'sd0490 zwirbelquast', 'all', 0, event, size=100,
                           query_id='test-run-0490', query_serial=7)
    serials = [request['query_serial'] for request in client.requests]
    ids = [request['query_id'] for request in client.requests]
    values = dict(case=case, requests=len(client.requests), serials=serials, query_ids=ids,
                  serials_rise=all(b == a + 1 for a, b in zip(serials, serials[1:])) and len(serials) > 1,
                  query_id_equal=len(set(ids)) == 1, success_after_attempt=len(client.requests) - 1,
                  waits_s=event.delays)
    for key in ('serials_rise', 'query_id_equal', 'success_after_attempt'):
        if key in step and values[key] != step[key]:
            problems.append(f'{key} {values[key]} instead of {step[key]}')
    if problems:
        raise AssertionError('; '.join(problems) + f': {values}')
    return values


# spellings_variants ----------------------------------------------------------------
def variants_step(runner, step):
    """``spellings_variants``: words of a search text or variants of a word (without a window, without the NAS)."""
    from .search.name_spellings import spelling_variants, spelling_words

    problems = []
    values = {}
    if 'search' in step:
        words = spelling_words(step['search'])
        values.update(search=step['search'], words=words)
        if words != step['words']:
            problems.append(f'Words {words} instead of {step["words"]}')
    if 'word' in step:
        variants = spelling_variants(step['word'])
        missing = [value for value in step.get('contains', []) if value not in variants]
        wrong = [value for value in step.get('does_not_contain', []) if value in variants]
        values.update(word=step['word'], variants=len(variants), missing=missing, wrong=wrong)
        if missing:
            problems.append(f'Variants are missing: {missing}')
        if wrong:
            problems.append(f'Unexpected variants: {wrong}')
    if problems:
        raise AssertionError('; '.join(problems) + f': {values}')
    return values


# spellings ----------------------------------------------------------------------------------
class SpellingSearch(PagedSearch):
    """Staged service for filename spellings: the normal search returns ``normal`` results; a search with a condition
    on ``SYNOMDSearchFileName`` returns per variant from ``variants`` (``{variant: number}``) that many files
    whose name contains the variant; the first ``already`` of them are files of the normal search. ``Indicate``
    with a field counts both without duplicates. ``release`` can also stop the first page."""

    def __init__(self, real, *, normal, variants, already=0, delay_ms=0, raises='', count_raises='', name=''):
        super().__init__(real, hits=normal)
        self.normal = normal
        self.variants = dict(variants)
        self.already = already
        self.delay_ms = delay_ms
        self.raises = raises
        self.count_raises = count_raises
        self.name = name
        self.spelling_requests = []
        self.pages = []
        self.counts = []
        self.lock = threading.Lock()

    def clause(self, options):
        filters = options.get('filters')
        criteria = filters.criteria() if filters is not None else []
        return next((item for item in criteria if isinstance(item, dict) and item.get('field') == FIELD), None)

    def variant_hits(self, value):
        from .search.models import SearchHit

        asked = set(value.strip('()').split(' OR '))
        hits = []
        for variant, count in self.variants.items():
            if variant not in asked:
                continue
            for index in range(count):
                number = len(hits) + 1
                if number <= self.already:
                    path = f'/erfunden/{number}.pdf'  # same file as result ``number`` of the normal search
                else:
                    path = f'/erfunden/sd/{variant}-{index + 1}.txt'
                hits.append(SearchHit(name=f'{variant.capitalize()} Beispiel {index + 1}.txt', share_path=path,
                                      nas_path=path, is_dir=False, extension='txt', doc_id=f'sd-{variant}-{index}'))
        return hits

    def search(self, keyword, mode, offset, event, **options):
        from .errors import ApiError, UserCancelled
        from .search.models import SearchPage
        from .search.service import SearchResults

        clause = self.clause(options)
        if clause is None:
            if options.get('probe_only'):
                return super().search(keyword, mode, offset, event, **options)
            record = dict(search_text=keyword, offset=offset, query_id=options.get('query_id'), started=perf_counter())
            while offset == 0 and not self.release.wait(.02):
                if event is not None and event.is_set():
                    raise UserCancelled()
            result = super().search(keyword, mode, offset, event, **options)
            record['end'] = perf_counter()
            with self.lock:
                self.pages.append(record)
            return result
        record = dict(search_text=keyword, query_id=options.get('query_id'), size=options.get('size'),
                      field=clause['field'], value=clause['value'], started=perf_counter(), account=self.name)
        with self.lock:
            self.spelling_requests.append(record)
        if self.delay_ms and event is not None and event.wait(self.delay_ms / 1000):
            raise UserCancelled()
        if self.raises:
            record.update(error=self.raises, end=perf_counter())
            raise ApiError(int(''.join(ch for ch in self.raises if ch.isdigit()) or 1001))
        hits = tuple(self.variant_hits(clause['value']))
        record.update(results=len(hits), end=perf_counter())
        return SearchResults(SearchPage(hits, len(hits), 0, options.get('size') or 100), (None,) * len(hits),
                             keyword, mode)

    def indicate(self, query, event):
        from .errors import TransportError, UserCancelled
        from .search.counts import NativeCounts

        text = query.search_text
        with_field = FIELD in text
        self.counts.append(dict(with_field=with_field, started=perf_counter()))
        if with_field:
            if self.delay_ms and event is not None and event.wait(self.delay_ms / 1000):
                raise UserCancelled()
            if self.count_raises:
                raise TransportError(self.count_raises + ' (gestellt)', retryable=True, kind='timeout')
            return NativeCounts(self.normal + sum(self.variants.values()) - self.already, 0, 0, 0, 0)
        return super().indicate(query, event)


def _account(identifier, name):
    from types import SimpleNamespace

    return SimpleNamespace(id=identifier, name=name, username='test_run', color='gray',
                           dsm_url='https://nas.test_run.invalid', account_disabled=False)


@contextmanager
def spelling_session(runner, step):
    """Like ``meant_session`` (plan 0480), plus the staged service for the variant search, the setting from the step
    (only in memory), sorting and search scope; everything is restored afterwards. Case ``requests`` searches
    through two staged accounts (``per_account``)."""
    from PySide6.QtCore import Qt

    from .search.account_search import AccountSearch
    from .test_run_round_0460g import _stage_search

    window = runner.window
    options = dict(normal=step.get('normal', 0), variants=step.get('variants', {}),
                   already=step.get('already_normal', 0), delay_ms=step.get('variants_duration_ms', 0),
                   raises=step.get('variant_search_raises', ''), count_raises=step.get('counting_with_field_raises', ''))
    with meant_session(runner, hits=options['normal']) as session:
        flow, related = session['flow'], session['related']
        runtime = flow.runtime
        real = session['staged'].real
        staged = SpellingSearch(real, name='Konto 1', **options)
        _stage_search(runtime, staged)
        services = [staged]
        if step.get('per_account'):
            second = SpellingSearch(real, name='Konto 2', **dict(options, normal=0))
            services.append(second)
            accounts = AccountSearch(((_account('sd-1', 'Konto 1'), staged), (_account('sd-2', 'Konto 2'), second)))
            runtime.account_search = accounts
            runtime.prepare_account_search = lambda **_: setattr(runtime, 'account_search', accounts)
        # Plan 0490 checks the filename spellings alone; the content spellings (plan 0520) only if the step asks for
        # them.
        runtime.config = replace(runtime.config, name_spellings=step.get('setting', True),
                                 content_spellings=step.get('content_setting', False))
        table = window.table
        saved_sort = (window.proxy.inner.sortColumn(), table.horizontalHeader().sortIndicatorOrder())
        mode = window.mode
        saved_mode = mode.currentIndex()
        if step.get('search_scope') == 'content':
            mode.setCurrentIndex(mode.findData('content'))
        sort = SORTINGS.get(step.get('sorting', 'relevance'), 5)
        table.sortByColumn(sort if sort != 5 else -1, Qt.SortOrder.AscendingOrder)
        related.__dict__.pop('name_spellings_enabled', None)
        session.update(staged=staged, services=services, window=window)
        try:
            yield session
        finally:
            related.cancel_name_spellings()
            window.filters.spelling_filters.clear()
            window.proxy.set_spelling_choice(())
            window.proxy.set_spellings(False)
            mode.setCurrentIndex(saved_mode)
            table.sortByColumn(*saved_sort)
            runtime.account_search = None


def search_and_settle(session, text, *, wait_spellings=True):
    """Type text, search with Enter; wait until the first page is there, the search has settled, the variant search
    is finished and the count is no longer running."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    field, flow, related, staged = session['field'], session['flow'], session['related'], session['staged']
    field.clear()
    field.setText(text)
    before = related.name_spelling_state()['runs']
    pages = len(staged.pages)
    started = perf_counter()
    QTest.keyClick(field, Qt.Key.Key_Return)
    if not wait_spellings:
        _wait(lambda: len(staged.pages) > pages and related.name_spelling_state()['status'] != 'waiting', 10,
              'The first page of the staged search does not arrive.')
        return None, started
    _wait(lambda: len(staged.pages) > pages and not flow.search_running(), 10, 'The staged search does not end.')
    entry = None
    if related.name_spelling_state()['plan']:
        _wait(lambda: related.name_spelling_state()['runs'] > before, 10, 'The variant search does not start.')
        entry = related.name_spelling_state()['log'][-1]
        _wait(lambda: entry['result'] is not None, 10, 'The variant search does not end.')
        _wait(lambda: flow.search_progress.count_state != 'pending', 10, 'The count does not end.')
    wait_ms(80)
    return entry, started


def headers(window):
    """Section rows in the list, with the names of the report."""
    proxy = window.proxy
    return [SECTION_NAMES.get(proxy.entries[row], proxy.entries[row]) for row in proxy.header_positions]


def filter_counts(window):
    """Result filter "Spelling": ``{key: number}`` (without group rows) or ``None`` (no section)."""
    panel = window.filters
    if panel.spelling_section.isHidden():
        return None
    return panel.spelling_filters.counts_by_key()


def planned_filter_counts(counts):
    """``result_filters`` of a plan (row names) as ``{key: number}``."""
    return None if counts is None else {filter_key(name): number for name, number in counts.items()}


def filter_key(name):
    """Key of a row from its name in a plan: "as searched", a kind of spelling ("split") or the spelling itself."""
    from .ui.spelling_filters import AS_SEARCHED, CONTENT_PREFIX, known_keys

    key = AS_SEARCHED if name == 'as searched' else CONTENT_PREFIX + name
    return key if key in known_keys() else name


def set_checks(window, labels):
    """Check exactly these rows (names as in the plan, e.g. "as searched", "split")."""
    window.filters.spelling_filters.set_checked_keys([filter_key(name) for name in labels])
    wait_ms(50)


def state_values(session, step):
    """Shared values after the search."""
    from .ui.results_model import SPELLING_SECTION

    window, related = session['window'], session['related']
    proxy = window.proxy
    rows = window.model.rows
    heads = headers(window)
    hint = window.name_spelling_hint
    empty = window.connection_notice.empty
    presentation = window.count_presentation()
    title = ''
    if 'spellings' in heads:
        row = proxy.header_positions[heads.index('spellings')]
        title = proxy.index(row, 0).data().split('    ')[0]
    bar = window.search_bar
    active = window.search_state.active
    query = active.query if active is not None else window.prepared_query()
    spelling_scope = related.spellings_scope(query.text, query.mode, query.exact_terms)
    return dict(
        type=step['type'], normal=sum(not hit.spelling for hit, _ in rows),
        spellings=sum(bool(hit.spelling) for hit, _ in rows), sections=heads,
        section='spellings' in heads, section_first=bool(heads) and heads[0] == 'spellings',
        section_title=title, section_number=proxy.filtered_counts.get(SPELLING_SECTION, 0) if heads else 0,
        # Spellings are in the full scope (tooltip), no longer in the line.
        line=bar.word_scope_full, line_with=spelling_scope in {"name", "both"},
        line_spellings=spelling_scope,
        result_filters=filter_counts(window), counting=presentation.native_file,
        footer=presentation.summary(), min_count=presentation.native_minimum or presentation.native_lower_bound is not None,
        notice=hint.text() if hint.isVisible() else '',
        did_you_mean=bool(getattr(window.meant_notice, 'key', None)),
        empty_state=window.connection_notice.body_stack.currentWidget() is window.connection_notice.empty_scroll,
        empty_text=empty.text.text() if empty.text.isVisible() else '',
        empty_reason=empty.text.property("emptyReason"),
        shown=proxy.visible_hits, requests_variants=sum(len(item.spelling_requests) for item in session['services']),
        sorting=proxy.inner.sortColumn())


def compare(values, step, keys, problems):
    states = {
        "footer_meanwhile": ("wird gezählt …", "counting_pending"),
        "empty_title_meanwhile": ("Suche läuft", "empty_searching_meanwhile"),
        "empty_text_meanwhile": ("Schreibweisen im Dateinamen werden gesucht …", "empty_searching_meanwhile"),
    }
    for key in keys:
        if key in states and step.get(key) == states[key][0]:
            if not values.get(states[key][1]):
                problems.append(f"{key}: {values.get(key)!r} instead of {step[key]!r}")
            continue
        if key == "empty_text" and step.get(key) == "Keine Dokumente gefunden. Suchtext ändern oder Suchfilter lockern.":
            if values["empty_reason"] != "no_results" or not values["empty_text"]:
                problems.append(f"Empty state without results: {values['empty_text']!r}")
            continue
        if key in {"section_title", "notice"} and key in step and isinstance(step[key], str):
            actual = values.get(key, "")
            if bool(actual) != bool(step[key]):
                problems.append(f"{key}: {actual!r} instead of {step[key]!r}")
            continue
        if key == 'result_filters_meanwhile' and key in step and step[key] == 'wird gesucht …':
            if not values.get('result_filters_waiting'):
                problems.append('The spelling section shows no running request.')
            continue
        if key == 'result_filters' and key in step:
            if values.get(key) != planned_filter_counts(step[key]):
                problems.append(f'{key} {values.get(key)!r} instead of {step[key]!r}')
            continue
        if key in step and values.get(key) != step[key]:
            problems.append(f'{key} {values.get(key)!r} instead of {step[key]!r}')


def spellings_step(runner, step):
    """``spellings``: one search with a staged service per ``case``."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    case = step['case']
    problems = []
    names = {'ui_stall', 'name_spellings', 'search_request', 'task_start'}
    with _TimedEvents(names) as events, spelling_session(runner, step) as session:
        window, flow, related, staged = session['window'], session['flow'], session['related'], session['staged']
        extra = {}
        if case == 'is_searched':
            entry, extra = running_view(session, step)
        elif case in EMPTY_CASES:
            entry, extra = empty_running_view(session, step)
        elif case == 'text_changed':
            entry, _ = search_and_settle(session, step['type'], wait_spellings=False)
            _wait(lambda: related.name_spelling_state()['status'] == 'running', 5, 'The variant search is not running.')
            entry = related.name_spelling_state()['log'][-1]
            session['field'].setCursorPosition(len(session['field'].text()))
            QTest.keyClicks(session['field'], step['type_meanwhile'])
            _wait(lambda: entry['result'] is not None, 10, 'The variant search does not end.')
            wait_ms(80)
            extra['discarded'] = entry['result'] == 'text_changed' and not any(
                hit.spelling for hit, _ in window.model.rows)
        else:
            entry, _ = search_and_settle(session, step['type'])
        values = state_values(session, step)
        values.update(extra, case=case, result=(entry or {}).get('result'))
        requests = [item for service in session['services'] for item in service.spelling_requests]
        normal_ids = {page['query_id'] for page in staged.pages}
        first_page_end = min((page['end'] for page in staged.pages if page['offset'] == 0), default=None)
        values.update(
            requests=[dict(search_word=item['search_text'], size=item['size'], field=item['field'], account=item['account'])
                      for item in requests],
            requests_size=sorted({item['size'] for item in requests})[0] if requests else None,
            condition_field=requests[0]['field'] if requests else None,
            search_word_of_variant_search=next((item['search_text'] for item in requests
                                              if set(step.get('variants', {})) & set(item['value'].strip('()').split(' OR '))),
                                             requests[0]['search_text'] if requests else None),
            own_query_id=bool(requests) and not ({item['query_id'] for item in requests} & normal_ids),
            start_after_first_page=bool(requests) and first_page_end is not None
            and all(item['started'] >= first_page_end for item in requests),
            per_account=len({item['account'] for item in requests}) == len(session['services']) if requests else False,
            counting_with_field=[count['with_field'] for count in staged.counts])
        if case == 'double':
            values['already_normal'] = (entry or {}).get('already_normal')
        if case == 'result_filters':
            set_checks(window, step['tick'])
            values['shown'] = window.proxy.visible_hits
            set_checks(window, step['tick_afterwards'])
            values['shown_afterwards'] = window.proxy.visible_hits
            set_checks(window, ())
        if case == 'other_sorting':
            window.table.sortByColumn(-1, Qt.SortOrder.AscendingOrder)
            wait_ms(50)
            heads = headers(window)
            values['back_relevance'] = bool(heads) and heads[0] == 'spellings'
            values['section_first'] = values['back_relevance']
        if case == 'no_new_search':
            values['more_variant_searches'] = after_actions(session, step)
        if case == 'counting_time_limit':
            # No count with a field any more; Indicate of the normal search plus new files, "at least" only if a
            # variant search returned 100 results.
            values['counting_normal'] = staged.normal
            values['min'] = values['min_count']
            if any(values['counting_with_field']):
                problems.append(f'A count with a field was sent: {values["counting_with_field"]}')
        if case == 'error':
            values['message'] = bool(flow.search_progress.universal_error)
            values['log'] = any(record.get('event') == 'name_spellings' and record.get('state') == 'error'
                                      for record in events.records)
            if not values['log']:
                problems.append('The reason for the error is missing in the log (name_spellings, state error)')
        if step.get('picture'):
            values['picture'] = _picture(runner, window, f'spellings-{case}')
    checks(values, step, case, problems)
    return finish(values, problems, events)


def checks(values, step, case, problems):
    """Plan values against the measured values."""
    compare(values, step, ('section_first', 'section_title', 'section_number', 'result_filters', 'counting',
                           'requests_size', 'condition_field', 'search_word_of_variant_search', 'own_query_id',
                           'start_after_first_page', 'per_account', 'already_normal', 'notice', 'did_you_mean',
                           'empty_state', 'shown', 'shown_afterwards', 'back_relevance', 'requests_variants',
                           'discarded', 'more_variant_searches', 'counting_normal', 'message',
                           'result_filters_meanwhile', 'footer_meanwhile', 'selection_stays',
                           'empty_title_meanwhile', 'empty_text_meanwhile', 'did_you_mean_meanwhile',
                           'empty_text'), problems)
    if case in EMPTY_CASES and not values['empty_loading_before_first_page']:
        problems.append(f'Before the first page: {values["empty_text_before_first_page"]!r} instead of “Loading results'
                        ' …”')
    expected_normal = step.get('normal', 0) if case != 'no_new_search' else None
    if expected_normal is not None and values['normal'] != expected_normal:
        problems.append(f'normal {values["normal"]} instead of {expected_normal}')
    spellings = {
        "Schreibweisen im Dateinamen": "name",
        "Schreibweisen im Inhalt": "content",
        "Schreibweisen im Dateinamen und im Inhalt": "both",
    }
    wanted = spellings.get(step.get("line"))
    if wanted is not None and wanted != values["line_spellings"]:
        problems.append(f'Line without “{step["line"]}”: {values["line"]}')
    if step.get('line_without') and values['line_with']:
        problems.append(f'The line names the spellings: {values["line"]}')
    if 'section' in step and values['section'] != step['section']:
        problems.append(f'section {values["section"]} instead of {step["section"]}')
    if 'sections' in step and bool(values['sections']) != step['sections']:
        problems.append(f'Sections {values["sections"]} instead of {step["sections"]}')
    if 'result_filters_section' in step and (values['result_filters'] is not None) != step['result_filters_section']:
        problems.append(f'Result filter section {values["result_filters"]} instead of {step["result_filters_section"]}')


def running_view(session, step):
    """Case ``is_searched``: result filters and footer while the variant search is running; select something before;
    afterwards compare the selection and its position on the screen."""
    from PySide6.QtCore import QItemSelectionModel

    window, related = session['window'], session['related']
    entry, _ = search_and_settle(session, step['type'], wait_spellings=False)
    _wait(lambda: related.name_spelling_state()['status'] == 'running', 5, 'The variant search is not running.')
    panel = window.filters
    presentation = window.count_presentation()
    summary = presentation.summary()
    during = dict(result_filters_waiting=(panel.spelling_section.isVisible() and not panel.spelling_section.body.isVisible()),
                  result_filters_meanwhile=panel.spelling_section.summary_label.text()
                  if hasattr(panel.spelling_section, 'summary_label') and not panel.spelling_section.isHidden() else '',
                  footer_meanwhile=summary,
                  counting_pending=presentation.counting or presentation.native_lower_bound is not None)
    table = window.table
    index = window.proxy.index(min(2, window.proxy.rowCount() - 1), 0)
    table.setCurrentIndex(index)
    table.selectionModel().select(index, QItemSelectionModel.SelectionFlag.ClearAndSelect
                                  | QItemSelectionModel.SelectionFlag.Rows)
    chosen = window.proxy.mapToSource(index).row() if hasattr(window.proxy, 'mapToSource') else None
    top = table.visualRect(index).top()
    entry = related.name_spelling_state()['log'][-1]
    _wait(lambda: entry['result'] is not None, 10, 'The variant search does not end.')
    _wait(lambda: window.search_flow_part.search_progress.count_state != 'pending', 10, 'The count does not end.')
    wait_ms(80)
    current = table.currentIndex()
    same = current.isValid() and window.proxy.mapToSource(current).row() == chosen
    after = table.visualRect(current).top() if current.isValid() else None
    bar = table.verticalScrollBar()
    # If the whole list fits on the screen it cannot scroll further: then "as far as possible" applies.
    limited = after is not None and after > top and bar.value() == bar.maximum()
    place = not table.isVisible() or (after is not None and (abs(after - top) <= 1 or limited))
    during['selection_stays'] = bool(same and place)
    during['selection_position_px'] = (top, after)
    during['picture_position_limited'] = limited
    return entry, during


def empty_running_view(session, step):
    """Check the empty area before the first page and during the variant search."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from .search.name_spellings import spelling_words

    window, flow, related = session['window'], session['flow'], session['related']
    # A staged, ambiguous word result makes the follow-up offer checkable.
    word = next(iter(spelling_words(step['type'])), None)
    if word is not None:
        related.word_results()[related.word_key(word)] = dict(candidates=(word + 'e', word + 'en'), unique=False)
    empty = window.connection_notice.empty
    field, services = session['field'], session['services']
    for service in services:
        service.release.clear()
    try:
        field.clear()
        field.setText(step['type'])
        QTest.keyClick(field, Qt.Key.Key_Return)
        _wait(lambda: flow.search_progress.loading and flow.search_progress.last_results is None, 5,
              'The first page is not requested.')
        before = empty.text.text() if empty.text.isVisible() else ''
        loading_before = bool(before) and empty.text.property("emptyReason") == "loading"
    finally:
        for service in services:
            service.release.set()
    state = related.name_spelling_state()
    _wait(lambda: state['status'] == 'running', 5, 'The variant search is not running.')
    during = dict(empty_text_before_first_page=before,
                  empty_loading_before_first_page=loading_before,
                  empty_searching_meanwhile=empty.text.isVisible() and empty.title.isVisible()
                  and empty.text.property("emptyReason") == "spellings",
                  empty_title_meanwhile=empty.title.text() if empty.title.isVisible() else '',
                  empty_text_meanwhile=empty.text.text() if empty.text.isVisible() else '',
                  did_you_mean_meanwhile=empty.isVisible() and bool(window.meant_notice.texts()['empty']))
    entry = state['log'][-1]
    _wait(lambda: entry['result'] is not None, 10, 'The variant search does not end.')
    _wait(lambda: flow.search_progress.count_state != 'pending', 10, 'The count does not end.')
    return entry, during


def after_actions(session, step):
    """Case ``no_new_search``: scrolling, sorting and result filters start no variant search."""
    from PySide6.QtCore import Qt

    window, flow = session['window'], session['flow']
    before = sum(len(item.spelling_requests) for item in session['services'])
    for action in step.get('afterwards', []):
        if action == 'paging':
            if window.more_button.isEnabled():
                window.more_button.click()
            _wait(lambda: not flow.search_running(), 10, 'Loading more does not end.')
        elif action == 'sort':
            window.table.sortByColumn(0, Qt.SortOrder.AscendingOrder)
            wait_ms(50)
            window.table.sortByColumn(-1, Qt.SortOrder.AscendingOrder)
        elif action == 'result_filters':
            set_checks(window, ('as searched',))
            set_checks(window, ())
        wait_ms(100)
    wait_ms(200)
    return sum(len(item.spelling_requests) for item in session['services']) - before


# real_spellings -----------------------------------------------------------------------
COMPARISON_WAIT_S = 60  # wait at most this long for the end of the comparison run
HOLDER_REPORT_MS = 100  # from this waiting time of a page on, name the holders of the slots


class SlotHolders:
    """Records which request (``REQUEST`` of the task) holds one of the slots per NAS at which time. Does not change
    the app: ``HttpsTransport.request_slot`` is wrapped only for the duration of the step and reset afterwards."""

    def __init__(self):
        self.holds = []

    def __enter__(self):
        from .api.transport import HttpsTransport
        from .diagnostics import REQUEST

        original = HttpsTransport.request_slot
        holds = self.holds

        @contextmanager
        def tracked(transport, cancelled):
            with original(transport, cancelled):
                item = dict(request=REQUEST.get(), started=perf_counter(), end=None)
                holds.append(item)
                try:
                    yield
                finally:
                    item['end'] = perf_counter()

        self._original = original
        HttpsTransport.request_slot = tracked
        return self

    def __exit__(self, *exc):
        from .api.transport import HttpsTransport

        HttpsTransport.request_slot = self._original
        return False


def _task_kinds(records):
    return {record['request']: record.get('kind') for record in records
            if record.get('event') == 'task_start' and record.get('request') is not None}


def comparison_open(records, mark, holds, until):
    """Requests of the comparison run that are still running: tasks with ``task_start`` before ``mark`` without
    ``task_finish``, plus slots taken before ``until`` (end of the comparison run) and not yet free. Number and
    kind per request."""
    records = list(records)
    started = _task_kinds(records[:mark])
    kinds = _task_kinds(records)
    finished = {record.get('request') for record in records if record.get('event') == 'task_finish'}
    running = {request: kind for request, kind in started.items() if request not in finished}
    for hold in list(holds):
        if hold['end'] is None and hold['started'] <= until:
            running.setdefault(hold['request'], kinds.get(hold['request']))
    return [dict(number=request, kind=kind or 'without a task') for request, kind in running.items()]


def wait_for_comparison(records, mark, holds, until, seconds=COMPARISON_WAIT_S):
    """Waits until all requests of the comparison run have ended, at most ``seconds``. Result: waiting time in ms,
    requests still open and the reason (empty if all have ended)."""
    started = perf_counter()
    while True:
        running = comparison_open(records, mark, holds, until)
        if not running or perf_counter() - started >= seconds:
            break
        wait_ms(20)
    elapsed = round((perf_counter() - started) * 1000)
    reason = ''
    if running:
        names = ', '.join(f'{item["number"]} ({item["kind"]})' for item in running)
        reason = f'After {seconds} s requests of the comparison run were still running: {names}.'
    return elapsed, running, reason


def slot_holders(records, holds, pages, comparison=(), threshold=HOLDER_REPORT_MS):
    """For each page loaded later that waited longer than ``threshold`` ms for a slot: the requests that held slots
    during this time (number, kind; from the comparison run or not)."""
    records = list(records)
    kinds = _task_kinds(records)
    comparison = set(comparison)
    result = []
    for page in pages:
        if page['wait_ms'] <= threshold:
            continue
        windows = [(record['time'] - float(record.get('elapsed_ms') or 0) / 1000, record['time'])
                   for record in records
                   if record.get('event') == 'nas_slot_wait' and record.get('request') == page['request']
                   and record.get('time') is not None]
        holders = {}
        for hold in list(holds):
            if hold['request'] == page['request']:
                continue
            if any(hold['started'] < stop and (hold['end'] is None or hold['end'] > start) for start, stop in windows):
                holders.setdefault(hold['request'], dict(number=hold['request'], kind=kinds.get(hold['request']) or 'without a task',
                                                         comparison_run=hold['request'] in comparison))
        result.append(dict(page=page['request'], wait_ms=page['wait_ms'], holder=list(holders.values())))
    return result


def _holder_text(item):
    return ', '.join(f'{holder["number"]} ({holder["kind"]}{", comparison run" if holder["comparison_run"] else ""})'
                     for holder in item['holder']) or 'none recorded'


def real_step(runner, step):
    """``real_spellings``: search and variant searches on the NAS (read-only). File found through the spelling,
    sentence above the list, no error 1600, first section at most ``max_ms_after_first_page`` after the
    first page; with ``main_search_unchanged`` comparison of the first page without the variant search, count
    with a field, waiting time per page. Before the measured run, wait until all requests of the comparison run
    have ended (at most ``COMPARISON_WAIT_S``, otherwise the reason in the report); if a page loaded later waits
    longer than ``HOLDER_REPORT_MS`` for a slot, the report names the requests that held the slots. The count with
    a field must cover the loaded files of the main search."""
    from PySide6.QtCore import Qt

    from .ui.result_merging import projected_photo_rows

    window = runner.window
    flow = window.search_flow_part
    related = flow.related
    field = window.search_input
    problems = []
    saved_text = field.text()
    saved_sort = (window.proxy.inner.sortColumn(), window.table.horizontalHeader().sortIndicatorOrder())
    names = {'ui_stall', 'search_retry', 'failure', 'nas_slot_wait', 'name_spellings', 'search_request', 'task_start',
             'task_finish'}
    comparison = dict(wait_ms=None, is_open=[], reason='', requests=[])

    def run(spellings):
        related.name_spellings_enabled = spellings
        _wait(lambda: not flow.search_running(), 60, 'The search from the previous step is still running.')
        field.clear()
        field.setText(step['type'])
        before = related.name_spelling_state()['runs']
        flow.start_search()
        state = related.typed_state()
        _wait(lambda: state.get('first_page_at') is not None, 60, 'The first page does not arrive.')
        first_page = state['first_page_at']
        _wait(lambda: flow.search_progress.first_visible_page_at is not None or not flow.search_running(), 60,
              'The first page does not appear in the list.')
        page = flow.search_progress.first_search_request
        first = [(hit.account_id, hit.share_path, hit.name) for hit, _ in window.model.rows[:page['size']]
                 if hit.source == 'universal' and not hit.spelling]
        entry = None
        if spellings and related.name_spelling_state()['plan']:
            _wait(lambda: related.name_spelling_state()['runs'] > before, 30, 'The variant search does not start.')
            entry = related.name_spelling_state()['log'][-1]
            _wait(lambda: entry['result'] is not None, 60, 'The variant search does not end.')
            _wait(lambda: flow.search_progress.count_state != 'pending', 90, 'The count does not end.')
        wait_ms(100)
        presentation = window.count_presentation()
        loaded_files = sum(hit.source == 'universal' and not hit.is_dir and not hit.spelling
                           for hit, _ in projected_photo_rows(window.model))
        values = dict(first_page=first, query_id=page['query_id'], entry=entry, first_page_at=first_page,
                      rows=[(hit.name, hit.spelling) for hit, _ in window.model.rows],
                      notice=window.name_spelling_hint.text() if window.name_spelling_hint.isVisible() else '',
                      sections=headers(window), counting=presentation.native_file,
                      footer=presentation.summary(), loaded_files_main_search=loaded_files,
                      min=bool(related.name_spelling_state().get('minimum')),
                      plan=list((related.name_spelling_state()['plan'] or {}).keys()))
        if spellings and step.get('picture'):
            values['picture'] = _picture(runner, window, 'real-spellings')
        flow.cancel_search()
        return values

    with _TimedEvents(names) as events, SlotHolders() as slots:
        try:
            window.table.sortByColumn(-1, Qt.SortOrder.AscendingOrder)
            without = run(False) if step.get('main_search_unchanged') else None
            if without is not None:
                ended, end_mark = perf_counter(), len(events.records)
                comparison['requests'] = list(_task_kinds(events.records[:end_mark]))
                comparison['wait_ms'], comparison['is_open'], comparison['reason'] = wait_for_comparison(
                    events.records, end_mark, slots.holds, ended)
            mark = len(events.records)
            found = run(True)
        finally:
            related.__dict__.pop('name_spellings_enabled', None)
            flow.cancel_search()
            field.setText(saved_text)
            window.table.sortByColumn(*saved_sort)
    entry = found['entry'] or {}
    records = events.records[mark:]
    retries, retries_comparison = split_1600(events.records, mark)
    after_ms = round((entry['ended'] - found['first_page_at']) * 1000) if entry.get('ended') else None
    pages = page_slot_waits(records, entry['started'], entry['ended']) if entry.get('ended') else []
    page_max = max((item['wait_ms'] for item in pages), default=0)
    holders = slot_holders(events.records, slots.holds, pages, comparison['requests'])
    spelled = [name for name, spelling in found['rows'] if spelling]
    values = dict(type=step['type'], plan=found['plan'], normal=sum(not spelling for _, spelling in found['rows']),
                  spellings=spelled[:20], requests=entry.get('requests', []), result=entry.get('result'),
                  section_after_ms=after_ms, notice=found['notice'], sections=found['sections'],
                  counting=found['counting'], footer=found['footer'], min=found['min'],
                  loaded_files_main_search=found['loaded_files_main_search'],
                  error_1600=len(retries), error_1600_comparison=len(retries_comparison),
                  room_wait_pages_ms=pages, room_wait_page_max_ms=page_max,
                  room_wait_limit_ms=step.get('room_wait_page_max_ms', PAGE_SLOT_WAIT_MS),
                  room_holder=holders)
    if without is not None:
        values.update(comparison_ended_after_ms=comparison['wait_ms'], comparison_open=comparison['is_open'])
        if comparison['reason']:
            values['comparison_reason'] = comparison['reason']
    if found.get('picture'):
        values['picture'] = found['picture']
    if 'file' in step and step['file'] not in spelled:
        problems.append(f'“{step["file"]}” not found by the spelling: {spelled[:10]}')
    if 'normal' in step and values['normal'] != step['normal']:
        problems.append(f'normal {values["normal"]} instead of {step["normal"]}')
    if step.get('notice') and not values['notice']:
        problems.append('The sentence above the list is missing')
    if step.get('error_1600') is False and retries:
        problems.append(f'Error 1600: {len(retries)}')
    limit = step.get('max_ms_after_first_page')
    if limit and spelled and (after_ms is None or after_ms > limit):
        problems.append(f'Section {after_ms} ms after the first page (at most {limit} ms)')
    if page_max > values['room_wait_limit_ms']:
        slow = max(holders, key=lambda item: item['wait_ms'], default=None)
        problems.append(f'A page loaded later waits {page_max} ms for a slot'
                        + (f'; slots were held by: {_holder_text(slow)}' if slow else '')
                        + (f' ({comparison["reason"]})' if comparison['reason'] else ''))
    if step.get('counting_with_field'):
        # The count with a field no longer exists; the count without a field plus new files is checked against the
        # loaded files.
        count, loaded = values['counting'], values['loaded_files_main_search']
        if count is None:
            problems.append('The count is missing')
        if count is not None and count < loaded:
            problems.append(f'The count is smaller than the loaded results ({count} < {loaded})')
    if without is not None:
        values['main_search_equal'] = sorted(without['first_page']) == sorted(found['first_page'])
        values['without_variant_search'] = dict(query_id=without['query_id'], results_first_page=len(without['first_page']))
        if not values['main_search_equal']:
            before, now = set(without['first_page']), set(found['first_page'])
            values['only_without'] = [name for _, _, name in sorted(before - now)]
            values['only_with'] = [name for _, _, name in sorted(now - before)]
            problems.append('The normal search returns other results with the variant search than without')
    return finish(values, problems, events)
