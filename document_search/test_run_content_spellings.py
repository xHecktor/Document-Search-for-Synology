"""Test-run actions for plan 0520 (spellings in the content).

``spellings_content_variants`` and ``spellings_content_acceptance`` check base forms, variants and acceptance
without a window using the generated dictionary (``test_run_vocabulary.fixture`` with ``SE_WORDS``); excerpts in the
plan carry «…» as marks of the NAS. ``spellings_content`` works like plan 0490
(``test_run_spellings.spelling_session``) with a staged search service that answers requests A and B in the mode
"content only" with excerpts (no request to the NAS, no traces in the user's settings). ``real_spellings_content``
searches on the NAS (read-only).

In this module S-d stands for the spellings in filenames, S-e for the spellings in the content.
"""
import re
import threading
from contextlib import contextmanager
from time import perf_counter

from .search import search_load
from .test_run_real_way import _picture, _wait
from .test_run_spellings import (SpellingSearch, after_actions, filter_counts, headers, planned_filter_counts,
                                     search_and_settle, set_checks, spelling_session)
from .test_run_search_words import finish
from .test_run_wait import wait_ms
from .test_run_as_typed import PAGE_SLOT_WAIT_MS, _TimedEvents, page_slot_waits, split_1600

# Kind of request in plans and report → short name of its fields in the event ``search_load``.
LOAD_FIELDS = search_load.KINDS
SECTION_TITLE = 'Schreibweisen im Inhalt'
CONTENT_SECTION = 'spellings_content'  # as ``headers`` names it
# German words of the generated dictionary (plan 0520: "überweisung" is a word, "steür" is not; "ein" and "Ladung"
# are words, so that "ein ladung" is dropped).
SE_WORDS = {'Überweisung': ['(n)|Zahlung'], 'Steuer': ['(n)|Abgabe'], 'ein': ['(art)|einer'],
            'eine': ['(art)|einer'], 'Ladung': ['(n)|Fracht'], 'Leitung': ['(n)|Kabel'],
            'Einladung': ['(n)|Bitte'], 'Anleitung': ['(n)|Hilfe'], 'Begriffe': ['(n)|Wörter'],
            'Angebot': ['(n)|Offerte']}
CASES = ('section', 'requests', 'two_words', 'two_words_without_fund', 'two_words_b_full', 'long', 'double',
         'page_full', 'is_searched', 'only_spelling', 'empty_during_search', 'result_filters', 'preview',
         'other_sorting', 'none', 'setting_off', 'only_name', 'only_content', 'text_changed',
         'no_new_search', 'new_search_discards', 'counting_without_field', 'search_load_event', 'match_doc_id',
         'match_catch_up', 'orig_keyword', 'error', 'last')
TARGETS = ('zwirbelquast', 'kraftfahrzeughaftpflichtversicherung')
STALL_MS = 100
# Split position of the match as in the acceptance steps of the plan ("der neue «Zwirbel»-\n«quast» für").
SPLIT_AT = {'zwirbelquast': 7, 'kraftfahrzeughaftpflichtversicherung': 13}


# Dictionary ---------------------------------------------------------------------------------------
_KNOWN = {}


def known_words(runner):
    """``word → bool`` through the generated German dictionary (built once per test run)."""
    from .search import hunspell
    from .test_run_vocabulary import MEANT_WORDS, fixture
    from .ui.latency import test_run_work
    from .ui.main.search_content_spellings import german_known

    if hunspell.library() is None:
        raise AssertionError('libhunspell is missing; steps with a dictionary cannot be checked.')
    root = runner.directory / 'synthetic-dictionary-se' if runner is not None else None
    key = str(root)
    if key not in _KNOWN:
        if root is None:
            import tempfile
            from pathlib import Path

            root = Path(tempfile.mkdtemp(prefix='se0520-'))
        with test_run_work():
            dictionary = fixture(root, extra={**MEANT_WORDS, **SE_WORDS})
        dictionary.sources_ready = True
        _KNOWN[key] = (dictionary, german_known(dictionary.spelling))
    return _KNOWN[key]


# spellings_content_variants ----------------------------------------------------------------------
def variants_step(runner, step):
    """``spellings_content_variants``: words of a search text, or base forms and variants of a word, with or
    without a dictionary."""
    from .search.content_spellings import base_forms, content_variants, content_words

    problems, values = [], {}
    if 'search' in step:
        words = content_words(step['search'])
        values.update(search=step['search'], words=words)
        if words != step['words']:
            problems.append(f'Words {words} instead of {step["words"]}')
    if 'word' in step:
        known = None if step.get('without_dictionary') else known_words(runner)[1]
        bases = base_forms(step['word'], known)
        variants = [item.text for item in content_variants(step['word'], known)]
        missing = [value for value in step.get('contains', []) if value not in variants]
        wrong = [value for value in step.get('does_not_contain', []) if value in variants]
        values.update(word=step['word'], dictionary=known is not None, base_forms=bases, variants=len(variants),
                      examples=variants[:12], missing=missing, wrong=wrong)
        if 'base_forms' in step and bases != step['base_forms']:
            problems.append(f'Base forms {bases} instead of {step["base_forms"]}')
        if missing:
            problems.append(f'Variants are missing: {missing}')
        if wrong:
            problems.append(f'Unexpected variants: {wrong}')
    if problems:
        raise AssertionError('; '.join(problems) + f': {values}')
    return values


# spellings_content_acceptance ------------------------------------------------------------------------
def accept_step(runner, step):
    """``spellings_content_acceptance``: match from the plan («…» = mark of the NAS)."""
    from .search.content_spellings import accept, base_forms, content_variants, snippet_marks

    known = known_words(runner)[1]
    word = step['word']
    finding = accept([snippet_marks(step['match'])], base_forms(word, known), content_variants(word, known))
    values = dict(word=word, match=step['match'], accepted=finding is not None,
                  kind=finding.kind if finding else '', found_as=finding.found if finding else '')
    problems = []
    if values['accepted'] != step['accepted']:
        problems.append(f'accepted {values["accepted"]} instead of {step["accepted"]}')
    if 'kind' in step and values['kind'] != step['kind']:
        problems.append(f'Kind {values["kind"]!r} instead of {step["kind"]!r}')
    if problems:
        raise AssertionError('; '.join(problems) + f': {values}')
    return values


# Staged service ---------------------------------------------------------------------------------------
QUERY = re.compile(r'^\((?P<variants>.*)\)(?P<rest>.*?)(?P<nots>(?: NOT \S+)+)$', re.S)


def parse_query(keyword):
    """Request A or B: ``(kind, base forms, other words)``; otherwise ``None``."""
    match = QUERY.match(keyword or '')
    if match is None:
        return None
    bases = [value for value in match['nots'].split(' NOT ') if value.strip()]
    rest = match['rest'].strip()
    return ('B' if rest else 'A'), bases, rest


def found_text(word, kind):
    """Excerpt with marks that is accepted for ``word`` as ``kind``."""
    from .search.content_spellings import BASE_LETTER, I_FOR_L, L_FOR_I, LIGATURE, LIGATURES, SPELLED, STORED
    from .search.highlights import END, START

    def mark(value):
        return START + value + END

    word = word.lower()
    if kind == L_FOR_I and 'i' in word:
        return f'ein {mark(word.replace("i", "l", 1).capitalize())} in'
    if kind == I_FOR_L and 'l' in word:
        return f'ein {mark(word.replace("l", "i", 1).capitalize())} in'
    if kind == STORED:
        index = next((i for i, letter in enumerate(word[:-1]) if letter in BASE_LETTER), None)
        if index is not None:
            return f'Das {mark(word[:index].capitalize() + BASE_LETTER[word[index]])}̈{mark(word[index + 1:])}-Muster'
    if kind == LIGATURE:
        for plain, joined in LIGATURES:
            if plain in word:
                return f'die {mark(word.replace(plain, joined).capitalize())} hier'
    for umlaut in 'äöü':
        if umlaut in word and kind in (f'{SPELLED[umlaut]} instead of {umlaut}', f'{BASE_LETTER[umlaut]} instead of {umlaut}'):
            replacement = SPELLED[umlaut] if kind.startswith(SPELLED[umlaut]) else BASE_LETTER[umlaut]
            return f'Die {mark(word.replace(umlaut, replacement, 1).capitalize())}-Lieferung'
    middle = SPLIT_AT.get(word, len(word) // 2)
    return f'der neue {mark(word[:middle].capitalize())}-\n{mark(word[middle:])} für'


class ContentSearch(SpellingSearch):
    """Staged service for S-e: like ``SpellingSearch`` (S-d), plus requests A and B in the mode "content only". A
    returns for the target word, per kind from ``content``, that many files with a matching excerpt; the first
    ``already`` are files of the normal search, the next ``by_name`` files of S-d. ``total``/``accepted``: that
    many results, of which that many have a matching excerpt. ``missing``: files without an excerpt whose match is
    delivered by ``fragments`` ("Fehler 605" = error). B returns the first ``in_b`` files of A (otherwise all),
    filled up to ``b_total``."""

    def __init__(self, real, *, content=None, target='', content_delay_ms=0, content_raises='', already=0,
                 by_name=0, total=0, accepted=None, missing=0, fragments=(), in_b=None, b_total=0, **options):
        super().__init__(real, **options)
        self.content = dict(content or {})
        self.target = target
        self.content_delay_ms = content_delay_ms
        self.content_raises = content_raises
        self.content_already = already
        self.by_name = by_name
        self.total = total
        self.accepted = accepted
        self.missing = missing
        self.fragments = list(fragments)
        self.in_b = in_b
        self.b_total = b_total
        self.content_requests = []
        self.highlights = []
        self.probe_options = []

    def content_hits(self, word):
        from .search.highlights import START
        from .search.models import SearchHit

        hits = []
        if word != self.target:
            return hits

        def add(path, snippets, name):
            hits.append(SearchHit(name=name, share_path=path, nas_path=path, is_dir=False, extension='txt',
                                  doc_id=str(500000 + len(hits)), snippets=tuple(snippets)))

        arts = [name for name, count in self.content.items() for _ in range(count)]
        if self.total:
            arts = ['split'] * (self.accepted if self.accepted is not None else self.total)
            arts += [''] * (self.total - len(arts))
        for index, kind in enumerate(arts):
            number = len(hits) + 1
            if number <= self.content_already:
                path = f'/erfunden/{number}.pdf'
            elif number <= self.content_already + self.by_name:
                variant = next(iter(self.variants), 'x')
                path = f'/erfunden/sd/{variant}-{number - self.content_already}.txt'
            else:
                path = f'/erfunden/se/{word}-{index + 1}.txt'
            snippet = found_text(word, kind) if kind else 'Text ohne Marken'
            add(path, [snippet], f'SE {word} {kind or "rejected"} {index + 1}.txt')
        for index in range(self.missing):
            add(f'/erfunden/se/without-{index + 1}.txt', [], f'SE ohne Ausschnitt {index + 1}.txt')
        assert not any(START in name for name in (hit.name for hit in hits))
        return hits

    def search(self, keyword, mode, offset, event, **options):
        from .errors import ApiError, UserCancelled
        from .search.models import SearchHit, SearchPage
        from .search.service import SEARCH_HISTORY, SearchResults

        parsed = parse_query(keyword) if mode == 'content' and options.get('probe_only') else None
        if parsed is not None:
            kind = 'S-e ' + parsed[0]
        elif self.clause(options) is not None:
            kind = 'S-d'
        elif options.get('probe_only'):
            kind = 'Probe S-c'
        elif not SEARCH_HISTORY.get():
            kind = 'Begriffe'
        else:
            kind = 'first page' if offset == 0 else 'further pages'
        self.probe_options.append(dict(kind=kind, offset=offset, probe_only=bool(options.get('probe_only')),
                                       history=SEARCH_HISTORY.get()))
        if parsed is None:
            return super().search(keyword, mode, offset, event, **options)
        kind, bases, rest = parsed
        record = dict(kind=kind, search_text=keyword, query_id=options.get('query_id'), size=options.get('size'),
                      mode=mode, base_forms=bases, started=perf_counter(), account=self.name,
                      probe_only=bool(options.get('probe_only')), history=SEARCH_HISTORY.get())
        with self.lock:
            self.content_requests.append(record)
        if self.content_delay_ms and event is not None and event.wait(self.content_delay_ms / 1000):
            raise UserCancelled()
        if self.content_raises:
            record.update(error=self.content_raises, end=perf_counter())
            raise ApiError(int(''.join(ch for ch in self.content_raises if ch.isdigit()) or 1001))
        word = bases[0] if bases else ''
        hits = self.content_hits(word)
        if kind == 'B':
            chosen = hits[:self.in_b] if self.in_b is not None else hits
            chosen = [hit for hit in chosen if hit.snippets]
            extra = max(0, self.b_total - len(chosen))
            chosen += [SearchHit(name=f'SE B {index + 1}.txt', share_path=f'/erfunden/se-b/{index + 1}.txt',
                                 nas_path=f'/erfunden/se-b/{index + 1}.txt', is_dir=False, extension='txt',
                                 doc_id=str(700000 + index)) for index in range(extra)]
            hits = chosen
        hits = tuple(hits[:options.get('size') or 100])
        record.update(results=len(hits), end=perf_counter())
        return SearchResults(SearchPage(hits, len(hits), 0, options.get('size') or 100), (None,) * len(hits),
                             keyword, mode)

    def highlight(self, hit, keyword, offset, cancelled):
        from .errors import ApiError

        self.highlights.append(dict(file=hit.nas_path, search_word=keyword, doc_id=hit.doc_id))
        if hit.snippets:
            return dict(text=hit.snippets[0], total=1)
        index = int(hit.nas_path.rsplit('-', 1)[-1].split('.')[0]) - 1 if '/without-' in hit.nas_path else -1
        fragment = self.fragments[index] if 0 <= index < len(self.fragments) else ''
        if fragment.startswith('Fehler'):
            raise ApiError(int(''.join(ch for ch in fragment if ch.isdigit()) or 605))
        from .search.content_spellings import snippet_marks

        return dict(text=snippet_marks(fragment), total=1 if fragment else 0)


def target_word(text):
    words = text.split()
    return next((word for word in words if word in TARGETS), words[-1] if words else '')


@contextmanager
def content_session(runner, step):
    """Like ``spelling_session`` (plan 0490), with a staged service for S-e, S-e on (unless off in the step), search
    scope name only or content only and a generated dictionary with ``SE_WORDS``; everything is restored
    afterwards."""
    from .search.account_search import AccountSearch
    from .test_run_round_0460g import _stage_search
    from .test_run_spellings import _account

    plan_step = dict(normal=step.get('normal', 0), variants=step.get('filename', {}), setting=True,
                     content_setting=step.get('setting', True), type=step['type'],
                     sorting=step.get('sorting', 'relevance'))
    if step.get('search_scope') == 'content':
        plan_step['search_scope'] = 'content'
    dictionary, _ = known_words(runner)
    with spelling_session(runner, plan_step) as session:
        window, flow = session['window'], session['flow']
        runtime = flow.runtime
        real = session['staged'].real
        options = dict(normal=step.get('normal', 0), variants=step.get('filename', {}),
                       content=step.get('content', {}), target=target_word(step['type']),
                       content_delay_ms=step.get('content_duration_ms', 0), content_raises=step.get('content_search_raises', ''),
                       already=step.get('already_normal', 0), by_name=step.get('already_by_name', 0),
                       total=step.get('content_results', 0), accepted=step.get('content_accepted'),
                       missing=step.get('content_without_snippet', 0), fragments=step.get('match_delivers', ()),
                       in_b=step.get('in_second_request'), b_total=step.get('b_results', 0))
        staged = ContentSearch(real, name='Konto 1', **options)
        _stage_search(runtime, staged)
        services = [staged]
        if step.get('case') == 'requests':
            second = ContentSearch(real, name='Konto 2', **dict(options, normal=0, variants={}))
            services.append(second)
            accounts = AccountSearch(((_account('se-1', 'Konto 1'), staged), (_account('se-2', 'Konto 2'), second)))
            runtime.account_search = accounts
            runtime.prepare_account_search = lambda **_: setattr(runtime, 'account_search', accounts)
        saved_dictionary = runtime.dictionary
        runtime.dictionary = dictionary
        mode = window.mode
        saved_mode = mode.currentIndex()
        if step.get('search_scope') == 'name':
            mode.setCurrentIndex(mode.findData('name'))
        session.update(staged=staged, services=services)
        related = session['related']
        related.__dict__.pop('content_spellings_enabled', None)
        try:
            yield session
        finally:
            related.cancel_name_spellings()
            mode.setCurrentIndex(saved_mode)
            runtime.dictionary = saved_dictionary


def search_settle(session, text, *, wait=True):
    """Type text, search with Enter; wait until the first page, S-d, S-e and the count are finished."""
    related, flow = session['related'], session['flow']
    before = related.content_spelling_state()['runs']
    entry, started = search_and_settle(session, text, wait_spellings=wait)
    if not wait:
        return None, started
    content = None
    if related.content_spelling_state()['words']:
        _wait(lambda: related.content_spelling_state()['runs'] > before, 10, 'S-e does not start.')
        content = related.content_spelling_state()['log'][-1]
        _wait(lambda: content['result'] is not None, 20, 'S-e does not end.')
        _wait(lambda: flow.search_progress.count_state != 'pending', 10, 'The count does not end.')
    wait_ms(80)
    return content, started


def section_title(window, key):
    proxy = window.proxy
    for row in proxy.header_positions:
        if proxy.entries[row] == key:
            return proxy.index(row, 0).data()
    return ''


def content_values(session, step):
    from .ui.results_model import CONTENT_SPELLING_SECTION

    window, related = session['window'], session['related']
    proxy = window.proxy
    rows = window.model.rows
    heads = headers(window)
    hint = window.name_spelling_hint
    empty = window.connection_notice.empty
    presentation = window.count_presentation()
    line = section_title(window, CONTENT_SPELLING_SECTION)
    title, _, number = line.partition('    ')
    requests = [item for service in session['services'] for item in service.content_requests]
    bar = window.search_bar
    active = window.search_state.active
    query = active.query if active is not None else window.prepared_query()
    spelling_scope = related.spellings_scope(query.text, query.mode, query.exact_terms)
    return dict(
        type=step['type'], normal=sum(not hit.spelling for hit, _ in rows),
        content=sum(hit.spelling_source == 'content' for hit, _ in rows), sections=heads,
        section=CONTENT_SECTION in heads, section_title=title, section_number_text=number,
        section_number=proxy.filtered_counts.get(CONTENT_SPELLING_SECTION, 0) if CONTENT_SECTION in heads else 0,
        line=bar.word_scope_full, line_spellings=spelling_scope, result_filters=filter_counts(window),
        section_title_result_filters=window.filters.spelling_section.title_label.text(),
        sublines=window.filters.spelling_filters.group_keys(), counting=presentation.native_file,
        footer=presentation.summary(), min_count=presentation.native_minimum or presentation.native_lower_bound is not None,
        notice=hint.text() if hint.isVisible() else '',
        did_you_mean=bool(getattr(window.meant_notice, 'key', None)),
        empty_state=window.connection_notice.body_stack.currentWidget() is window.connection_notice.empty_scroll,
        empty_text=empty.text.text() if empty.text.isVisible() else '', shown=proxy.visible_hits,
        requests_content=len(requests), sorting=proxy.inner.sortColumn(),
        result=(related.content_spelling_state()['log'] or [{}])[-1].get('result'))


def compare(values, step, keys, problems):
    from .ui.spelling_filters import title

    for key in keys:
        if key == 'section_title_result_filters' and key in step:
            if step[key] != 'Spelling' or values.get(key) != title():
                problems.append(f'{key}: {values.get(key)!r} instead of {step[key]!r}')
            continue
        if key == 'section_number_text' and str(step.get(key, '')).startswith('mindestens '):
            from .ui.results_model import ResultsModelTexts

            number = step[key].removeprefix('mindestens ')
            if values.get(key) != ResultsModelTexts.tr("at least %1").replace('%1', number):
                problems.append(f'{key} {values.get(key)!r} instead of {step[key]!r}')
            continue
        if key == 'result_filters' and key in step:
            if values.get(key) != planned_filter_counts(step[key]):
                problems.append(f'{key} {values.get(key)!r} instead of {step[key]!r}')
            continue
        if key in {"section_title", "notice", "empty_text_meanwhile"} and key in step and isinstance(step[key], str):
            actual = values.get(key, "")
            if bool(actual) != bool(step[key]):
                problems.append(f"{key}: {actual!r} instead of {step[key]!r}")
            continue
        if key == 'result_filters_meanwhile' and key in step and step[key] == 'wird gesucht …':
            if not values.get('result_filters_waiting'):
                problems.append('The spelling section shows no running request.')
            continue
        if key in step and values.get(key) != step[key]:
            problems.append(f'{key} {values.get(key)!r} instead of {step[key]!r}')


def content_step(runner, step):
    """``spellings_content``: one search with a staged service per ``case``; ``match_doc_id`` checks fetching
    the match with a staged transport."""
    case = step['case']
    stall_ms = step.get('no_stall_over_ms', STALL_MS)
    if case == 'match_doc_id':
        with _TimedEvents({'ui_stall'}) as events:
            values = doc_id_case(step)
        return finish(values, [], events, stall_ms=stall_ms)
    problems = []
    names = {'ui_stall', 'name_spellings', 'content_spellings', 'search_request', 'task_start', 'task_finish',
             'nas_slot_wait', 'search_load'}
    with _TimedEvents(names) as events, content_session(runner, step) as session:
        if case == 'search_load_event':
            from .search import search_load

            search_load.begin()  # finish the report of the earlier searches (setup of the step)
            wait_ms(50)
            del events.records[:]
        window, flow = session['window'], session['flow']
        extra = {}
        threads = []
        if case == 'is_searched':
            entry, extra = running_view(session, step)
        elif case == 'empty_during_search':
            entry, extra = empty_running_view(session, step)
        elif case == 'text_changed':
            entry, extra = changed_text(session, step)
        elif case == 'new_search_discards':
            entry, extra = new_search(session, step)
        elif case == 'last':
            entry, extra, threads = load_case(session, step)
        else:
            entry, _ = search_settle(session, step['type'])
        values = content_values(session, step)
        values.update(extra, case=case)
        entry = entry or {}
        requests = [item for service in session['services'] for item in service.content_requests]
        staged = session['staged']
        normal_ids = {page['query_id'] for page in staged.pages}
        first_end = min((page['end'] for page in staged.pages if page['offset'] == 0), default=None)
        name_requests = [item for service in session['services'] for item in service.spelling_requests]
        per_word = {}
        for item in requests:
            key = (item['base_forms'][0] if item['base_forms'] else '', item['account'])
            per_word[key] = per_word.get(key, 0) + 1
        values.update(
            requests=[dict(kind=item['kind'], chars=len(item['search_text']), size=item['size'], mode=item['mode'],
                           account=item['account']) for item in requests][:20],
            requests_size=min((item['size'] for item in requests), default=None),
            mode=requests[0]['mode'] if requests else None,
            own_query_id=bool(requests) and not ({item['query_id'] for item in requests} & normal_ids),
            start_after_first_page=bool(requests) and first_end is not None
            and all(item['started'] >= first_end for item in requests),
            after_spellings_filename=bool(requests) and all(
                item['started'] >= max((n.get('end') or n['started'] for n in name_requests), default=0)
                for item in requests),
            per_account=len({item['account'] for item in requests}) == len(session['services']) if requests else False,
            requests_per_word=max(per_word.values(), default=0),
            requests_a=sum(item['kind'] == 'A' for item in requests),
            chars_per_request=max((len(item['search_text']) for item in requests), default=0),
            in_second_request=next((item.get('in_b') for item in entry.get('requests', ())
                                     if item.get('word') == target_word(step['type'])), None),
            indicate_with_field=sum(count['with_field'] for count in staged.counts))
        b_requests = [item for item in requests if item['kind'] == 'B']
        values['second_request'] = b_requests[0]['search_text'] if b_requests else ''
        if case in ('double',):
            values.update(already_normal=entry.get('already_normal'), already_by_name=entry.get('already_by_name'))
        if case == 'result_filters':
            set_checks(window, step['tick'])
            values['shown'] = window.proxy.visible_hits
            set_checks(window, step['tick_afterwards'])
            values['shown_afterwards'] = window.proxy.visible_hits
            set_checks(window, ())
        if case == 'other_sorting':
            from PySide6.QtCore import Qt

            values['sections_on_sorting'] = headers(window)
            window.table.sortByColumn(-1, Qt.SortOrder.AscendingOrder)
            wait_ms(50)
            values['back_relevance'] = CONTENT_SECTION in headers(window)
        if case == 'no_new_search':
            before = len(requests)
            after_actions(session, step)
            values['more_requests_content'] = sum(len(item.content_requests) for item in session['services']) - before
        if case == 'preview':
            values.update(preview_values(session, step))
        if case == 'match_catch_up':
            values['fetched'] = len(staged.highlights)
            values['accepted'] = values['content']
        if case == 'orig_keyword':
            values.update(history_values(session, step))
        if case == 'error':
            values['message'] = bool(flow.search_progress.universal_error) or 'Code 1001' in window.status.text()
            values['log'] = any(record.get('event') == 'content_spellings' and record.get('state') == 'error'
                                      for record in events.records)
            if not values['log']:
                problems.append('The reason for the error is missing in the log (content_spellings, state error)')
        if case == 'search_load_event':
            values.update(load_event(events, step, problems))
        if case == 'last':
            values['acceptance_in_worker'] = bool(threads) and all(not main for main in threads)
            values['acceptances'] = len(threads)
        if step.get('picture'):
            values['picture'] = _picture(runner, window, f'spellings-content-{case}')
        values['result_entry'] = entry.get('result')
    checks(values, step, case, problems)
    return finish(values, problems, events, stall_ms=stall_ms)


def checks(values, step, case, problems):
    compare(values, step, ('section_title', 'section_number', 'section_number_text', 'result_filters', 'counting',
                           'requests_size', 'mode', 'own_query_id', 'start_after_first_page',
                           'after_spellings_filename', 'per_account', 'requests_per_word', 'already_normal',
                           'already_by_name', 'notice', 'did_you_mean', 'empty_state', 'shown', 'shown_afterwards',
                           'back_relevance', 'requests_content', 'discarded', 'more_requests_content', 'message',
                           'result_filters_meanwhile', 'selection_stays', 'empty_text_meanwhile',
                           'did_you_mean_meanwhile', 'section_title_result_filters', 'sublines',
                           'match_marked', 'sentence', 'sent_after_new_search', 'in_second_request',
                           'acceptance_in_worker', 'indicate_with_field'), problems)
    if 'normal' in step and case not in ('no_new_search', 'last', 'search_load_event', 'orig_keyword') \
            and values['normal'] != step['normal']:
        problems.append(f'normal {values["normal"]} instead of {step["normal"]}')
    spellings = {
        "Schreibweisen im Dateinamen": "name",
        "Schreibweisen im Inhalt": "content",
        "Schreibweisen im Dateinamen und im Inhalt": "both",
    }
    wanted = spellings.get(step.get("line"))
    if wanted is not None and wanted != values["line_spellings"]:
        problems.append(f'Line without “{step["line"]}”: {values["line"]}')
    if 'section' in step and values['section'] != step['section']:
        problems.append(f'section {values["section"]} instead of {step["section"]}')
    if 'sections' in step and bool(values.get('sections_on_sorting', values['sections'])) != step['sections']:
        problems.append(f'Sections {values.get("sections_on_sorting")} instead of {step["sections"]}')
    if 'result_filters_section' in step and (values['result_filters'] is not None) != step['result_filters_section']:
        problems.append(f'Result filter section {values["result_filters"]} instead of {step["result_filters_section"]}')
    if 'content' in step and case not in ('double', 'two_words', 'two_words_b_full', 'setting_off',
                                         'only_name', 'text_changed', 'new_search_discards', 'error', 'none'):
        expected = sum(step['content'].values())
        if case != 'requests' and values['content'] != expected:
            problems.append(f'Results in the content {values["content"]} instead of {expected}')
    if 'requests_a_min' in step and values['requests_a'] < step['requests_a_min']:
        problems.append(f'Requests A {values["requests_a"]} instead of at least {step["requests_a_min"]}')
    if 'chars_per_request_max' in step and values['chars_per_request'] > step['chars_per_request_max']:
        problems.append(f'Request with {values["chars_per_request"]} characters')
    if 'second_request_contains' in step and step['second_request_contains'] not in values['second_request']:
        problems.append(f'Request B without “{step["second_request_contains"]}”: {values["second_request"][-200:]!r}')
    values['second_request'] = values['second_request'][-200:]
    if step.get('footer_min') and not values['min_count']:
        problems.append(f'Footer without “at least”: {values["footer"]}')
    if case == 'match_catch_up':
        if values['accepted'] != step['accepted']:
            problems.append(f'accepted {values["accepted"]} instead of {step["accepted"]}')
        if values['fetched'] > step.get('fetches_max', 10):
            problems.append(f'{values["fetched"]} requests for the match')
    if case == 'orig_keyword':
        for kind in step.get('with_orig_keyword', ()):
            if values['orig_keyword'].get(kind) is not True:
                problems.append(f'{kind}: orig_keyword {values["orig_keyword"].get(kind)} instead of the sent one')
        for kind in step.get('without_orig_keyword', ()):
            if values['orig_keyword'].get(kind) is not False:
                problems.append(f'{kind}: orig_keyword {values["orig_keyword"].get(kind)} instead of empty')


# Cases with their own sequence ------------------------------------------------------------------------
def running_view(session, step):
    """``is_searched``: while S-e is running, the result filters are collapsed with "searching …"; the selection and
    its position on the screen stay when the section is added."""
    from PySide6.QtCore import QItemSelectionModel

    window, related = session['window'], session['related']
    search_settle(session, step['type'], wait=False)
    _wait(lambda: related.content_spelling_state()['status'] == 'running', 5, 'S-e is not running.')
    panel = window.filters
    section = panel.spelling_section
    during = dict(result_filters_waiting=(section.isVisible() and not section.body.isVisible()),
                  result_filters_meanwhile=section.summary_label.text()
                  if hasattr(section, 'summary_label') and not section.isHidden() else '')
    table = window.table
    index = window.proxy.index(min(2, window.proxy.rowCount() - 1), 0)
    table.setCurrentIndex(index)
    table.selectionModel().select(index, QItemSelectionModel.SelectionFlag.ClearAndSelect
                                  | QItemSelectionModel.SelectionFlag.Rows)
    chosen = window.proxy.mapToSource(index).row()
    top = table.visualRect(index).top()
    entry = related.content_spelling_state()['log'][-1]
    _wait(lambda: entry['result'] is not None, 10, 'S-e does not end.')
    wait_ms(80)
    current = table.currentIndex()
    same = current.isValid() and window.proxy.mapToSource(current).row() == chosen
    after = table.visualRect(current).top() if current.isValid() else None
    bar = table.verticalScrollBar()
    limited = after is not None and after > top and bar.value() == bar.maximum()
    place = not table.isVisible() or (after is not None and (abs(after - top) <= 1 or limited))
    during.update(selection_stays=bool(same and place), selection_position_px=(top, after))
    return entry, during


def empty_running_view(session, step):
    """``empty_during_search``: normal search empty, S-d and S-e running: empty text without "Did you mean"."""
    window, related = session['window'], session['related']
    empty = window.connection_notice.empty
    search_settle(session, step['type'], wait=False)
    _wait(lambda: related.content_spelling_state()['status'] == 'running', 5, 'S-e is not running.')
    wait_ms(30)
    during = dict(empty_text_meanwhile=empty.text.text() if empty.text.isVisible() else '',
                  did_you_mean_meanwhile=empty.isVisible() and bool(window.meant_notice.texts()['empty']))
    entry = related.content_spelling_state()['log'][-1]
    _wait(lambda: entry['result'] is not None, 10, 'S-e does not end.')
    wait_ms(80)
    return entry, during


def changed_text(session, step):
    from PySide6.QtTest import QTest

    window, related = session['window'], session['related']
    search_settle(session, step['type'], wait=False)
    _wait(lambda: related.content_spelling_state()['status'] == 'running', 5, 'S-e is not running.')
    entry = related.content_spelling_state()['log'][-1]
    field = session['field']
    field.setCursorPosition(len(field.text()))
    QTest.keyClicks(field, step['type_meanwhile'])
    _wait(lambda: entry['result'] is not None, 10, 'S-e does not end.')
    wait_ms(80)
    return entry, dict(discarded=entry['result'] == 'text_changed' and not any(
        hit.spelling_source == 'content' for hit, _ in window.model.rows))


def new_search(session, step):
    """``new_search_discards``: while S-e is running, a new search after ``after_ms``; after that no request of S-d or
    S-e goes out any more (not even one that was waiting for a slot)."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from .search.content_spellings import content_words
    from .search.name_spellings import spelling_variants

    related, staged, field = session['related'], session['staged'], session['field']
    search_settle(session, step['type'], wait=False)
    _wait(lambda: related.content_spelling_state()['status'] == 'running', 5, 'S-e is not running.')
    entry = related.content_spelling_state()['log'][-1]
    wait_ms(step.get('after_ms', 200))
    pages = len(staged.pages)
    field.clear()
    field.setText(step['new_search'])
    started = perf_counter()
    QTest.keyClick(field, Qt.Key.Key_Return)
    _wait(lambda: len(staged.pages) > pages, 10, 'The new search does not start.')
    first = min(page['started'] for page in staged.pages[pages:])
    wait_ms(max(400, step.get('content_duration_ms', 0) + 200))
    _wait(lambda: not related.spellings_pending(), 10, 'S-d and S-e of the new search do not end.')
    # Count only requests of the old search (the new search "anderes" has its own S-d and S-e).
    old_words = {word.casefold() for word in content_words(step['type'])}
    old_variants = {variant for word in old_words for variant in spelling_variants(word)}
    since = min(first, started)
    sent = [item for service in session['services'] for item in service.content_requests
            if item['started'] >= since and old_words & {base.casefold() for base in item['base_forms']}]
    sent += [item for service in session['services'] for item in service.spelling_requests
             if item['started'] >= since and old_variants & set(item['value'].strip('()').split(' OR '))]
    return entry, dict(sent_after_new_search=len(sent), result_old=entry['result'])


def load_case(session, step):
    """``last``: 300 normal results, 100 results in the content; acceptance in the worker, no stall."""
    from .search import content_spellings

    threads = []
    original = content_spellings.accept

    def recorded(*args, **kwargs):
        threads.append(threading.current_thread() is threading.main_thread())
        return original(*args, **kwargs)

    content_spellings.accept = recorded
    try:
        entry, _ = search_settle(session, step['type'])
    finally:
        content_spellings.accept = original
    return entry, {}, threads


def preview_values(session, step):
    """``preview``: select a result; the matches from the NAS index show the marked place, below it the line "Found
    as “…” (kind)" is shown."""
    window = session['window']
    proxy = window.proxy
    button = window.preview_button
    shown = button.isChecked()
    button.setChecked(True)
    try:
        rows = [row for row in range(proxy.rowCount()) if row not in proxy.header_positions]
        if rows:
            choice = rows[min(len(rows), step.get('choose', 1)) - 1]
            window.table.setCurrentIndex(proxy.index(choice, 0))
            window.table.selectRow(choice)
        info = window.preview.info
        _wait(lambda: not info.spelling_note.isHidden(), 5, 'No sentence “Found as” in the preview.')
        wait_ms(100)
        html = info.snippet.toHtml()
        values = dict(match_marked='font-weight:600' in html and 'background-color' in html,
                      sentence=info.spelling_note.text() if not info.spelling_note.isHidden() else '',
                      match_text=info.snippet.toPlainText()[:200])
    finally:
        button.setChecked(shown)
    return values


def history_values(session, step):
    """``orig_keyword``: per kind of request, whether ``orig_keyword`` would be sent (rule ``service.sends_history``
    with the values the app calls the service with). Further pages are loaded by scrolling; kinds the step does
    not trigger use the values of their call: probes S-c of "Use as typed" (``search_typed.py``,
    ``probe_only=True``), similar terms (``related_pages`` under ``without_history``)."""
    from .search.service import sends_history

    after_actions(session, dict(afterwards=['paging']))
    observed = {}
    for item in session['staged'].probe_options:
        observed.setdefault(item['kind'], []).append(sends_history(item['offset'], item['probe_only'], item['history']))
    seen = sorted(observed)
    observed.setdefault('Probe S-c', [sends_history(0, True, True)])
    observed.setdefault('Begriffe', [sends_history(0, False, False), sends_history(100, False, False)])
    observed.setdefault('further pages', [sends_history(100, False, True)])
    return dict(orig_keyword={kind: all(values) if all(values) or not any(values) else None
                              for kind, values in observed.items()}, observed=seen)


def load_metrics(record):
    """Values per kind of request from an entry with report names (``load_in_report``)."""
    return {'search_load_wait_per_kind_ms': {
        kind: record.get(f'{short}_wait_ms') for kind, short in LOAD_FIELDS.items()},
        'count_start_after_first_page_ms': record.get('count_start_after_first_page_ms')}


def load_event(events, step, problems):
    """``search_load_event``: one entry per search start as soon as all requests are finished; only numbers per kind,
    no search words and paths."""
    from .search.search_load import QUIET_S

    def records():
        return [record for record in events.records if record.get('event') == 'search_load'
                and not record.get('addendum')]

    try:
        _wait(lambda: records(), QUIET_S + 5, 'No event search_load.')
    except AssertionError as error:
        problems.append(str(error))
        return dict(search_load=0)
    found = records()
    record = found[-1]
    arts = sorted(kind for kind, short in LOAD_FIELDS.items() if record.get(f'{short}_requests'))
    values = dict(search_load=len(found), search_load_kinds=arts,
                  search_load_count={kind: record.get(f'{short}_requests') for kind, short in LOAD_FIELDS.items()},
                  search_load_parallel=record.get('max_parallel'),
                  search_load_wait_ms=record.get('wait_ms'), search_load_canceled=record.get('canceled'))
    values.update(load_metrics(record))
    if len(found) != 1:
        problems.append(f'{len(found)} entries search_load for one start of a search')
    missing = [kind for kind in step.get('kinds', ()) if kind not in arts]
    if missing:
        problems.append(f'search_load without kinds {missing}: {arts}')
    if any(values['search_load_wait_per_kind_ms'][kind] is None for kind in arts):
        problems.append('The waiting time per kind of request is missing')
    if 'Count' in arts and values['count_start_after_first_page_ms'] is None:
        problems.append('The start time of the count is missing')
    if step.get('without_search_words'):
        text = repr(record)
        leaked = [word for word in step['type'].split() if word in text]
        if leaked or '/erfunden/' in text:
            problems.append(f'search_load contains search words or paths: {leaked}')
    return values


def doc_id_case(step):
    """``match_doc_id``: fetching the match with a staged transport (no NAS)."""
    import json

    from .api.client import DsmClient, Session
    from .search.models import SearchHit

    class Transport:
        def __init__(self):
            self.requests = []

        def post(self, parameters):
            self.requests.append(dict(parameters))
            if parameters.get('api') == 'SYNO.API.Info':
                return {'success': True, 'data': {'SYNO.Finder.FileIndexing.Highlight': {
                    'minVersion': 1, 'maxVersion': 1, 'requestFormat': 'JSON'}}}
            return {'success': True, 'data': {'highlight': {'text': ''}, 'total': 0}}

    transport = Transport()
    client = DsmClient(transport, session=Session('test_run', 4102444800), clock=lambda: 100)
    hit = SearchHit(name='a.txt', share_path='/a.txt', nas_path='/volume1/a.txt', is_dir=False, doc_id=step['doc_id'])
    client.highlight(hit, 'word')
    sent = json.loads(transport.requests[-1]['doc_id'])
    values = dict(case='match_doc_id', doc_id=step['doc_id'], sent=sent,
                  sent_as_number=type(sent) is int)
    if values['sent_as_number'] != step.get('sent_as_number', True):
        raise AssertionError(f'doc_id sent as {type(sent).__name__}: {values}')
    return values


# real_spellings_content ------------------------------------------------------------------------------
def real_step(runner, step):
    """``real_spellings_content``: search, S-d and S-e on the NAS (read-only). Files found through S-e, sentence
    above the list, no error 1600, section at most ``max_ms_after_first_page`` after the first page; with
    ``main_search_unchanged`` comparison of the first page without spellings and the waiting time for a slot per
    page loaded later."""
    from PySide6.QtCore import Qt

    window = runner.window
    flow = window.search_flow_part
    related = flow.related
    field = window.search_input
    problems = []
    stall_ms = step.get('no_stall_over_ms', STALL_MS)
    saved_text = field.text()
    saved_sort = (window.proxy.inner.sortColumn(), window.table.horizontalHeader().sortIndicatorOrder())
    names = {'ui_stall', 'search_retry', 'failure', 'nas_slot_wait', 'content_spellings', 'name_spellings',
             'search_request', 'task_start', 'task_finish'}

    def run(spellings):
        related.name_spellings_enabled = spellings
        _wait(lambda: not flow.search_running(), 60, 'The search from the previous step is still running.')
        field.clear()
        field.setText(step['type'])
        before = related.content_spelling_state()['runs']
        started = perf_counter()
        flow.start_search()
        state = related.typed_state()
        _wait(lambda: state.get('first_page_at') is not None, 60, 'The first page does not arrive.')
        first_page = state['first_page_at']
        load = search_load.current()
        _wait(lambda: flow.search_progress.first_visible_page_at is not None or not flow.search_running(), 60,
              'The first page does not appear in the list.')
        page = flow.search_progress.first_search_request
        first = [(hit.account_id, hit.share_path, hit.name) for hit, _ in window.model.rows[:page['size']]
                 if not hit.spelling]
        entry = None
        if spellings and related.content_spelling_state()['words']:
            _wait(lambda: related.content_spelling_state()['runs'] > before, 30, 'S-e does not start.')
            entry = related.content_spelling_state()['log'][-1]
            _wait(lambda: entry['result'] is not None, 90, 'S-e does not end.')
        if spellings:
            _wait(lambda: flow.search_progress.count_state != 'pending', 90, 'The count does not end.')
        wait_ms(100)
        values = dict(first_page=first, entry=entry, first_page_at=first_page,
                      search_start=started, search_end=perf_counter(),
                      rows=[(hit.name, hit.spelling_source, hit.spelling) for hit, _ in window.model.rows],
                      notice=window.name_spelling_hint.text() if window.name_spelling_hint.isVisible() else '',
                      sections=headers(window), footer=window.count_presentation().summary(),
                      search_load=load.report_values() if load is not None else {})
        if spellings and step.get('picture'):
            values['picture'] = _picture(runner, window, 'real-spellings-content')
        flow.cancel_search()
        return values

    with _TimedEvents(names) as events:
        try:
            if step.get('sorting', 'relevance') == 'relevance':
                window.table.sortByColumn(-1, Qt.SortOrder.AscendingOrder)
            without = run(False) if step.get('main_search_unchanged') else None
            if without is not None:
                _wait(lambda: not flow.search_running(), 60, 'The comparison run does not end.')
                wait_ms(500)
            mark = len(events.records)
            found = run(True)
        finally:
            related.__dict__.pop('name_spellings_enabled', None)
            flow.cancel_search()
            field.setText(saved_text)
            window.table.sortByColumn(*saved_sort)
    entry = found['entry'] or {}
    records = events.records[mark:]
    retries, _ = split_1600(events.records, mark)
    after_ms = round((entry['ended'] - found['first_page_at']) * 1000) if entry.get('ended') else None
    pages = page_slot_waits(records, found['search_start'], found['search_end'])
    page_max = max((item['wait_ms'] for item in pages), default=0)
    content = [name for name, source, _ in found['rows'] if source == 'content']
    stalls = [record.get('elapsed_ms') for record in records if record.get('event') == 'ui_stall'
              and float(record.get('elapsed_ms') or 0) > stall_ms]
    values = dict(type=step['type'], normal=sum(not spelling for _, _, spelling in found['rows']),
                  content=content[:20], requests=entry.get('requests', []), result=entry.get('result'),
                  dictionary=entry.get('dictionary'), section_after_ms=after_ms, notice=found['notice'],
                  sections=found['sections'], footer=found['footer'], error_1600=len(retries),
                  room_wait_pages_ms=pages, room_wait_page_max_ms=page_max,
                  ui_stall_ms=stalls, search_load=[dict(found['search_load'], event='search_load')] if found['search_load'] else [])
    values.update(load_metrics(found['search_load']))
    if found.get('picture'):
        values['picture'] = found['picture']
    missing = [name for name in step.get('files', ()) if name not in content]
    if missing:
        problems.append(f'Not found by S-e: {missing}; found {content[:10]}')
    if 'normal' in step and values['normal'] != step['normal']:
        problems.append(f'normal {values["normal"]} instead of {step["normal"]}')
    if step.get('notice') and not values['notice']:
        problems.append('The sentence above the list is missing')
    if step.get('error_1600') is False and retries:
        problems.append(f'Error 1600: {len(retries)}')
    limit = step.get('max_ms_after_first_page')
    if limit and (after_ms is None or after_ms > limit):
        problems.append(f'Section {after_ms} ms after the first page (at most {limit} ms)')
    limit = step.get('room_wait_page_max_ms', PAGE_SLOT_WAIT_MS)
    if page_max > limit:
        problems.append(f'A page loaded later waits {page_max} ms for a slot (at most {limit} ms)')
    if stalls:
        problems.append(f'ui_stall above {stall_ms} ms: {stalls}')
    if without is not None:
        values['main_search_equal'] = sorted(without['first_page']) == sorted(found['first_page'])
        if not values['main_search_equal']:
            problems.append('The normal search returns other results with spellings than without')
    if problems:
        raise AssertionError('; '.join(problems) + f': {values}')
    return values


# Test plan -----------------------------------------------------------------------------------------------
HISTORY_KINDS = ('first page', 'further pages', 'Probe S-c', 'S-d', 'S-e A', 'S-e B', 'Begriffe')
LOAD_KINDS = tuple(LOAD_FIELDS)


def validate_step(step, require, text):
    """Plan 0520: steps ``spellings_content_variants``, ``…_annahme``, ``spellings_content`` and
    ``real_spellings_content``."""
    from .test_run_spellings import AFTER_ACTIONS, SORTINGS

    action = step['action']

    def flag(key):
        require(key not in step or type(step[key]) is bool, f'{action}: {key} is true or false.')

    def number(key, maximum=100000):
        require(key not in step or (type(step[key]) is int and 0 <= step[key] <= maximum),
                f'{action}: {key} is a whole number from 0 to {maximum}.')

    def words(key, allowed=None):
        value = step.get(key, [])
        require(isinstance(value, list) and len(value) <= 20 and all(
            isinstance(item, str) and item.strip() and len(item) <= 200 and (allowed is None or item in allowed)
            for item in value), f'{action}: {key} is a list of words'
                                + (f' from {", ".join(allowed)}.' if allowed else '.'))

    def counts(key):
        value = step.get(key, {})
        require(isinstance(value, dict) and len(value) <= 20 and all(
            isinstance(name, str) and name.strip() and type(amount) is int and 0 <= amount <= 1000
            for name, amount in value.items()), f'{action}: {key} is {{name: number}}.')

    if action == 'spellings_content_variants':
        require(('word' in step) != ('search' in step), f'{action} needs word or search.')
        if 'word' in step:
            text('word')
            for key in ('contains', 'does_not_contain', 'base_forms'):
                words(key)
            flag('without_dictionary')
        else:
            text('search')
            require(len(step['search']) <= 200, f'{action}: search is too long.')
            words('words')
        return
    if action == 'spellings_content_acceptance':
        text('word')
        require(isinstance(step.get('match'), str) and len(step['match']) <= 500,
                f'{action}: match is text.')
        require(type(step.get('accepted')) is bool, f'{action} needs accepted (true/false).')
        if 'kind' in step:
            text('kind')
        return
    number('no_stall_over_ms')
    if action == 'spellings_content' and step.get('case') == 'match_doc_id':
        require(isinstance(step.get('doc_id'), str) and step['doc_id'].isdigit(),
                f'{action}: doc_id must consist of digits.')
        flag('sent_as_number')
        return
    text('type')
    require(len(step['type']) <= 200, f'{action}: type is too long.')
    if 'sorting' in step:
        require(step['sorting'] in SORTINGS, f'{action}: sorting must be one of {", ".join(SORTINGS)}.')
    for key in ('normal', 'section_number', 'counting', 'requests_size', 'requests_per_word', 'in_second_request',
                'b_results', 'requests_a_min', 'chars_per_request_max', 'already_normal',
                'already_by_name', 'content_results', 'content_accepted', 'content_duration_ms', 'shown',
                'shown_afterwards', 'choose', 'requests_content', 'more_requests_content', 'after_ms',
                'sent_after_new_search', 'indicate_with_field', 'content_without_snippet', 'accepted',
                'fetches_max', 'max_ms_after_first_page',
                'room_wait_page_max_ms'):
        number(key)
    for key in ('picture', 'own_query_id', 'start_after_first_page', 'after_spellings_filename', 'per_account',
                'footer_min', 'selection_stays', 'did_you_mean', 'empty_state', 'did_you_mean_meanwhile',
                'match_marked', 'sections', 'back_relevance', 'result_filters_section', 'section',
                'setting', 'discarded', 'without_search_words', 'message', 'acceptance_in_worker', 'notice',
                'error_1600', 'main_search_unchanged', 'report_duration'):
        if action == 'spellings_content' and key == 'notice':
            continue
        flag(key)
    for key in ('section_title', 'section_number_text', 'line', 'section_title_result_filters', 'mode',
                'second_request_contains', 'result_filters_meanwhile', 'empty_text_meanwhile', 'sentence',
                'type_meanwhile', 'new_search', 'event', 'content_search_raises'):
        if key in step:
            text(key)
    if action == 'real_spellings_content':
        words('files')
        return
    require(step.get('case') in CASES, f'{action} needs case from {", ".join(CASES)}.')
    require('notice' not in step or isinstance(step['notice'], str), f'{action}: notice is a sentence.')
    require(step.get('search_scope', 'name') in ('name', 'content'), f'{action}: search_scope is name or content.')
    for key in ('content', 'filename', 'result_filters'):
        counts(key)
    for key in ('tick', 'tick_afterwards', 'sublines', 'match_delivers'):
        words(key)
    words('afterwards', AFTER_ACTIONS)
    words('kinds', LOAD_KINDS)
    words('with_orig_keyword', HISTORY_KINDS)
    words('without_orig_keyword', HISTORY_KINDS)
