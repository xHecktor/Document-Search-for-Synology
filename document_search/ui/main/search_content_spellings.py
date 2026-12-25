"""Spellings in the content.

For each word that ``search/content_spellings.py`` selects, and each account: request A
"(spellings) NOT base forms" in "content only" mode, ``size=100``, first page, its own ``query_id``; with several
words and at least one accepted file, request B "(spellings) other words NOT base forms". Acceptance is
decided from the excerpts in the worker; for results without an excerpt the match is fetched (at most
``HIGHLIGHT_LIMIT`` per word). Starts after the first page and after the filename-spelling requests of the same
search start (same lane ``spellings``), never when paging, sorting or filtering; together with the filename
spellings at most ``SPELLING_REQUESTS`` requests at a time. The result arrives only through ``submit`` in the GUI
thread and is checked against the text. On errors: no section, no message, the reason is in the log.
"""
from time import perf_counter

from .search_name_spellings import SEARCH_SIZE, SPELLING_REQUESTS, request_slot

HIGHLIGHT_LIMIT = 10  # at most 10 match requests per word
CONTENT = 'content'


def german_known(items, languages=None):
    """``word → bool`` using the German Hunspell dictionaries (the word or its capitalized form); ``None`` if
    none loads (then there is no word check) or German is not a language of the documents
    (``languages``). Call only in the worker."""
    from ...search.document_languages import GERMAN, DocumentLanguages, base_code
    from ...search.hunspell import speller_for

    languages = languages or DocumentLanguages()
    spellers = [speller for item in items if base_code(getattr(item, 'language', '')) == GERMAN
                and languages.selected(item.language)
                for speller in (speller_for(item),) if speller is not None]
    if not spellers:
        return None
    cache = {}

    def known(word):
        if word not in cache:
            cache[word] = len(word) > 1 and any(speller.known(word) or speller.known(word.capitalize())
                                                for speller in spellers)
        return cache[word]

    return known


def _accounts(service):
    accounts = getattr(service, 'accounts', None)
    return tuple(accounts) if accounts is not None else None


def _search_each(service, cancelled, operation):
    """``operation(account, target)`` per account (parallel, as for filename spellings) or once without accounts.
    Returns a list ``(account, target, value or SearchError)``; if all fail, the first error is raised."""
    from ...errors import SearchError
    from ...search.account_search import parallel

    accounts = _accounts(service)
    if accounts is None:
        return [(None, service, operation(None, service))]
    targets = {id(account): target for account, target in accounts}
    outcome = parallel(accounts, cancelled, operation)
    failures = [value for _, value in outcome if isinstance(value, SearchError)]
    if failures and len(failures) == len(outcome):
        raise failures[0]
    return [(account, targets[id(account)], value) for account, value in outcome]


def fetch_excerpt(target, hit, text, cancelled, gate):
    """(Excerpt of a result that came without one, error text); at most one of them is filled."""
    from dataclasses import replace

    from ...errors import UserCancelled
    from ...search.search_load import request

    try:
        with request('Match', cancelled=cancelled), request_slot(gate, cancelled):
            fragment = target.highlight(replace(hit, highlight_keyword=text), text, 0, cancelled)
    except UserCancelled:
        raise
    except Exception as error:  # seen in lab tests: codes 605, 121 → rejected
        return '', f'{type(error).__name__}: {error}'[:200]
    return (fragment.get('text', '') if isinstance(fragment, dict) else ''), ''


def spelling_row(account, target, hit, finding, text, snippets):
    """(Hit, path) for the result list."""
    from dataclasses import replace

    from ...search.account_search import account_row

    path = None
    if hit.readable and callable(getattr(target, 'route', None)):
        try:
            path = target.route(hit)
        except Exception:
            path = None
    if account is not None:
        hit, path = account_row(hit, account, path)
    return replace(hit, spelling=finding.kind, spelling_source=CONTENT, spelling_found=finding.found,
                   spelling_detail=finding.detail, highlight_keyword=text, snippets=tuple(snippets),
                   match_source='content'), path


def word_requests(service, query, query_id, records, cancelled, gate):
    """``ask(kind, text)`` for the requests of one word; each request adds a record for the log."""
    from dataclasses import replace

    from ...errors import SearchError
    from ...search.search_load import request

    serial = [0]

    def ask(kind, text):
        """One request per account (A or B); results with their account."""
        from ...search.nas_query import NasQuery

        nas = replace(query, text=text, word_terms=(), exact_terms=(), mode='content') \
            if isinstance(query, NasQuery) else query
        serial[0] += 1
        number = serial[0]

        def one(account, target):
            began = perf_counter()
            with request('S-e ' + kind, cancelled=cancelled), request_slot(gate, cancelled):
                waited = perf_counter() - began
                results = target.search(text, 'content', 0, cancelled, size=SEARCH_SIZE, filters=nas,
                                        query_id=query_id, query_serial=number, probe_only=True)
            return results, round(waited * 1000, 1), round((perf_counter() - began) * 1000, 1)

        found = []
        for account, target, value in _search_each(service, cancelled, one):
            record = dict(kind=kind, chars=len(text), account=getattr(account, 'name', ''))
            records.append(record)
            if isinstance(value, SearchError):
                record['error'] = f'{type(value).__name__}: {value}'[:200]
                continue
            results, waited, elapsed = value
            hits = results.page.hits
            record.update(delivered=len(hits), wait_ms=waited, duration_ms=elapsed)
            found.append((account, target, hits))
        return found

    return ask


def confirm_with_rest(ask, accepted, variants, rest, bases):
    """Request B: (accepted files that also contain the other words, more than one page found)."""
    from ...search.content_spellings import query_b

    used = {item[3].kind for item in accepted.values()}
    found, full = set(), False
    for text in query_b([variant for variant in variants if variant.kind in used], rest, bases):
        for account, _, hits in ask('B', text):
            full |= len(hits) >= SEARCH_SIZE
            found.update(file_key(account, hit) for hit in hits)
    return {key: item for key, item in accepted.items() if key in found}, full


def run_word(service, plan, known, cancelled, gate):
    """Requests A (and B) for one word; acceptance in the worker. Returns ``dict(rows, requests, …)``."""
    import secrets

    from ...search.content_spellings import accept, base_forms, content_variants, queries_a

    word, query, rest = plan['word'], plan['query'], plan['rest']
    started = perf_counter()
    bases = base_forms(word, known)
    variants = content_variants(word, known)
    requests, fetched, full = [], 0, False
    if not variants:
        return dict(rows=[], requests=[], fetched=0, full=False, duration_ms=0.0)
    query_id = 'e' + secrets.token_hex(8)
    ask = word_requests(service, query, query_id, requests, cancelled, gate)
    accepted = {}  # file of an account → arguments of ``spelling_row``; the first finding counts

    def examine(account, target, hit, text, group, snippets):
        finding = accept(snippets, bases, group)
        if finding is not None:
            accepted.setdefault(file_key(account, hit), (account, target, hit, finding, text, snippets))
        return finding is not None

    for text, group in queries_a(variants, bases):
        missing = []
        for account, target, hits in ask('A', text):
            full |= len(hits) >= SEARCH_SIZE
            for hit in hits:
                if hit.is_dir:
                    continue
                if any(value.strip() for value in hit.snippets):
                    examine(account, target, hit, text, group, hit.snippets)
                else:
                    missing.append((account, target, hit))
        for account, target, hit in missing:
            if fetched >= HIGHLIGHT_LIMIT or cancelled.is_set():
                break
            fetched += 1
            snippet, error = fetch_excerpt(target, hit, text, cancelled, gate)
            if error:
                requests.append(dict(kind='Match', error=error))
                continue
            found = bool(snippet) and examine(account, target, hit, text, group, (snippet,))
            requests.append(dict(kind='Match', accepted=found))
    rows = accepted
    searched_rest = bool(accepted and rest)
    if searched_rest:
        rows, more = confirm_with_rest(ask, accepted, variants, rest, bases)
        full |= more
    return dict(rows=[spelling_row(*item) for item in rows.values()], requests=requests, fetched=fetched, full=full,
                query_id=query_id, accepted_a=len(accepted), in_b=len(rows) if searched_rest else None,
                duration_ms=round((perf_counter() - started) * 1000, 1))


def file_key(account, hit):
    return getattr(account, 'id', ''), hit.absolute_nas_path


def run_content(service, plans, dictionary_items, cancelled, languages=None):
    """All words, together at most ``SPELLING_REQUESTS`` requests at a time. Errors per word stay in the
    result (``error``)."""
    import threading
    from concurrent.futures import ThreadPoolExecutor
    from contextvars import copy_context

    from ...errors import UserCancelled

    known = german_known(dictionary_items, languages)
    gate = threading.BoundedSemaphore(SPELLING_REQUESTS)
    results = {}
    with ThreadPoolExecutor(max_workers=SPELLING_REQUESTS) as pool:
        futures = {plan['word']: pool.submit(copy_context().run, run_word, service, plan, known, cancelled, gate)
                   for plan in plans}
        for word, future in futures.items():
            try:
                results[word] = future.result()
            except UserCancelled:
                raise
            except Exception as error:  # no section, no message, reason in the log
                results[word] = dict(rows=[], requests=[], error=f'{type(error).__name__}: {error}'[:200])
    if cancelled.is_set():
        raise UserCancelled()
    return dict(words=results, dictionary=known is not None)


def request_record(word, value):
    """What the log keeps of the requests for one word."""
    return dict(word=word, query_id=value.get('query_id'), duration_ms=value.get('duration_ms'),
                requests=value.get('requests', []), fetched=value.get('fetched', 0),
                accepted_a=value.get('accepted_a'), in_b=value.get('in_b'),
                taken=len(value.get('rows', ())), error=value.get('error', ''))


WAITING = 'waiting'


class ContentSpellings:
    """Mixin for ``RelatedFlow`` (before ``NameSpellings``): spellings in the content."""

    content_spellings_enabled = True  # tests: off when a test expects a fixed sequence of requests

    def content_spelling_state(self):
        state = self.__dict__.get('_content_spelling_state')
        if state is None:
            state = self._content_spelling_state = dict(
                words=(), pending=None, task=None, status='', found={}, normal=None, minimum=False, text='',
                log=[], runs=0)
        return state

    # Rules -------------------------------------------------------------------------------
    def content_spellings_apply(self, text, mode, exact_terms=()):
        """Setting on, not "name only", text with words that qualify for content spellings."""
        from ...search.content_spellings import content_words

        if not (self.content_spellings_enabled and self.name_spellings_enabled):
            return False
        if not getattr(self.runtime.config, 'content_spellings', True) or mode == 'name':
            return False
        return bool(content_words(text, exact_terms))

    def content_spelling_words(self, query):
        from ...search.content_spellings import content_words

        if (not query.text or query.labels or query.where in {'shared', 'mydrive'}
                or not self.content_spellings_apply(query.text, query.mode, query.exact_terms)):
            return ()
        return tuple(content_words(query.text, query.exact_terms))

    def content_spellings_pending(self):
        status = self.content_spelling_state()['status']
        return status == 'running' or (status == 'waiting' and (
            self.search_progress.stalled_offset is None or self.search_progress.loading))

    def content_spelling_view(self):
        state = self.content_spelling_state()
        return dict(status=state['status'], found=state['found'], words=state['words'], minimum=state['minimum'],
                    planned=bool(state['words']), normal=state['normal'])

    # Search start ------------------------------------------------------------------------
    def prepare_content_spellings(self, query):
        """New search: discard what is running, remember the words (starts after the first page)."""
        state = self.content_spelling_state()
        self.cancel_content_spellings('new_search')
        words = self.content_spelling_words(query)
        text = self.controls.search_input.text().strip()
        if query.text != text:
            words = ()
        state.update(words=words, pending=dict(query=query, text=text, words=words) if words else None,
                     status=WAITING if words else '', found={}, normal=None, minimum=False, text=text)
        self.show_name_spellings()

    def name_spellings_first_page(self):
        name = super().name_spellings_first_page()  # first, so that the filename requests lead in the lane
        content = self.content_spellings_first_page()
        return tuple(task for task in (name, content) if task is not None)

    def content_spellings_first_page(self):
        from ... import diagnostics
        from ...search.content_spellings import rest_text
        from ...search.document_languages import DocumentLanguages
        from ...search.search_load import bound
        from ..deferred import lane, submit

        state = self.content_spelling_state()
        pending, state['pending'] = state['pending'], None
        if pending is None or getattr(self.tasks, 'closing', False):
            return
        if self.controls.search_input.text().strip() != pending['text']:
            state['status'] = ''
            self.show_name_spellings(refresh_results=True)
            return
        query = pending['query']
        plans = [dict(word=word, query=query, rest=rest_text(query, word)) for word in pending['words']]
        service = getattr(self.runtime, 'search_service', self.runtime.service)
        dictionary = getattr(self.runtime, 'dictionary', None)
        items = tuple(getattr(dictionary, 'spelling', ()) or ()) if dictionary is not None else ()
        languages = DocumentLanguages.of(dictionary)
        entry = dict(text=pending['text'], words=list(pending['words']), started=perf_counter(), ended=None,
                     result=None, requests=[], errors=[])
        state['log'].append(entry)
        state['runs'] += 1
        del state['log'][:-50]
        state['status'] = 'running'
        diagnostics.event('content_spellings', state='start', count=len(plans))

        def publish(results, entry=entry):
            self.content_spellings_done(entry, results)

        def failed(text, entry=entry):
            entry['errors'].append(text[:200])
            self.content_spellings_finished(entry, 'error')

        operation = bound(None, lambda event: run_content(service, plans, items, event, languages))
        task = submit(self.controls.panel, 'content_spellings', operation,
                      publish, failed, pool=lane(self.controls.panel, 'spellings'))
        state['task'] = (task, entry)
        self.show_name_spellings()
        return task

    def cancel_content_spellings(self, reason='canceled'):
        state = self.content_spelling_state()
        state['pending'] = None
        running, state['task'] = state.get('task'), None
        if running is not None:
            task, entry = running
            task.cancelled.set()
            self.content_spellings_finished(entry, reason)
        if state['status'] in {'waiting', 'running'}:
            state['status'] = ''
            self.show_name_spellings(refresh_results=True)

    def cancel_name_spellings(self, reason='canceled'):
        """One cancel signal for filename and content spellings together (new search, Cancel)."""
        self.cancel_content_spellings(reason)
        super().cancel_name_spellings(reason)

    def content_spellings_finished(self, entry, outcome):
        from ... import diagnostics

        if entry['result'] is None:
            entry.update(result=outcome, ended=perf_counter())
            diagnostics.event('content_spellings', state='end', reason=outcome,
                              elapsed_ms=round((entry['ended'] - entry['started']) * 1000, 1))
        state = self.content_spelling_state()
        running = state.get('task')
        if running is not None and running[1] is entry:
            state['task'] = None
            if outcome == 'error':
                state['status'] = ''
                self.show_name_spellings(refresh_results=True)

    # Result --------------------------------------------------------------------------------
    def content_spellings_done(self, entry, results):
        """In the GUI thread: take over results that neither the normal search nor the filename spellings have."""
        from collections import Counter

        from ... import diagnostics

        state = self.content_spelling_state()
        words = results.get('words', {})
        entry['dictionary'] = results.get('dictionary')
        entry['requests'] = [request_record(word, value) for word, value in words.items()]
        if entry['result'] is not None:
            return
        if self.controls.search_input.text().strip() != entry['text'] or not self.searched_with(entry['text']):
            self.content_spellings_finished(entry, 'text_changed')
            state['status'] = ''
            self.show_name_spellings(refresh_results=True)
            return
        failed = [value['error'] for value in words.values() if value.get('error')]
        for reason in (*failed, *(request['error'] for value in words.values() for request in value.get('requests', ())
                                  if request.get('error') and request.get('kind') in ('A', 'B'))):
            diagnostics.event('content_spellings', state='error', reason=reason[:120])
        rows = self.new_content_rows(entry, state, words)
        if not rows and failed:
            self.content_spellings_finished(entry, 'error')
            return
        state['found'] = dict(Counter(hit.spelling for hit, _ in rows))
        state['minimum'] = any(value.get('full') for value in words.values())
        state['status'] = 'done'
        self.content_spellings_finished(entry, 'found' if rows else 'none')
        if rows:
            self.add_spelling_rows(rows)
        self.show_name_spellings(refresh_results=True)

    def new_content_rows(self, entry, state, words):
        """Each file once, without those the list already has; the numbers go into the log entry."""
        def key(hit):
            return hit.account_id, hit.absolute_nas_path

        rows = self.controls.model.rows
        normal = {key(hit) for hit, _ in rows if not hit.spelling}
        named = {key(hit) for hit, _ in rows if hit.spelling and hit.spelling_source != CONTENT}
        new, already, by_name = {}, 0, 0
        for value in words.values():
            for hit, path in value.get('rows', ()):
                if key(hit) in normal:
                    already += 1
                elif key(hit) in named:
                    by_name += 1
                else:
                    new.setdefault(key(hit), (hit, path))
        entry.update(already_normal=already, already_by_name=by_name, new=len(new))
        state['normal'] = len(normal)
        return list(new.values())
