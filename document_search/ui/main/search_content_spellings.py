"""Spellings in the content.

For each word that ``search/content_spellings.py`` selects, and each account: request A
"(spellings) NOT base forms" in "content only" mode, ``size=100``, first page, its own ``query_id``; with several
words and at least one accepted file, request B "(spellings) other words NOT base forms". Acceptance is
decided from the excerpts in the worker; for results without an excerpt the match is fetched (at most
``HIGHLIGHT_LIMIT`` per word). Starts after the first page and after the filename-spelling requests of the same
search start (same lane ``schreibweisen``), never when paging, sorting or filtering; together with the filename
spellings at most ``SPELLING_REQUESTS`` requests at a time. The result arrives only through ``submit`` in the GUI
thread and is checked against the text. On errors: no section, no message, the reason is in the log.
"""
from time import perf_counter

from .search_name_spellings import SEARCH_SIZE, SPELLING_REQUESTS, request_slot

HIGHLIGHT_LIMIT = 10  # at most 10 match requests per word
CONTENT = 'inhalt'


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


def run_word(service, plan, known, cancelled, gate):
    """Requests A (and B) for one word; acceptance in the worker. Returns ``dict(rows, anfragen, …)``."""
    import secrets
    from dataclasses import replace

    from ...errors import SearchError, UserCancelled
    from ...search.account_search import account_row
    from ...search.search_load import request
    from ...search.content_spellings import accept, base_forms, content_variants, queries_a, query_b

    word, query, rest = plan['word'], plan['query'], plan['rest']
    started = perf_counter()
    bases = base_forms(word, known)
    variants = content_variants(word, known)
    requests, rows, fetched, full = [], [], 0, False
    if not variants:
        return dict(rows=[], anfragen=[], abrufe=0, voll=False, dauer_ms=0.0)
    query_id = 'e' + secrets.token_hex(8)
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
            record = dict(art=kind, zeichen=len(text), konto=getattr(account, 'name', ''))
            if isinstance(value, SearchError):
                record['fehler'] = f'{type(value).__name__}: {value}'[:200]
                requests.append(record)
                continue
            results, waited, elapsed = value
            hits = results.page.hits
            record.update(gelieferte=len(hits), wartezeit_ms=waited, dauer_ms=elapsed)
            requests.append(record)
            found.append((account, target, hits))
        return found

    accepted = {}
    for text, group in queries_a(variants, bases):
        missing = []
        for account, target, hits in ask('A', text):
            full |= len(hits) >= SEARCH_SIZE
            for hit in hits:
                if hit.is_dir:
                    continue
                if not any(value.strip() for value in hit.snippets):
                    missing.append((account, target, hit))
                    continue
                finding = accept(hit.snippets, bases, group)
                if finding is not None:
                    accepted.setdefault((getattr(account, 'id', ''), hit.absolute_nas_path),
                                        (account, target, hit, finding, text, hit.snippets))
        for account, target, hit in missing:
            if fetched >= HIGHLIGHT_LIMIT or cancelled.is_set():
                break
            fetched += 1
            try:
                with request('Fundstelle', cancelled=cancelled), request_slot(gate, cancelled):
                    fragment = target.highlight(replace(hit, highlight_keyword=text), text, 0, cancelled)
            except UserCancelled:
                raise
            except Exception as error:  # seen in lab tests: codes 605, 121 → rejected
                requests.append(dict(art='Fundstelle', fehler=f'{type(error).__name__}: {error}'[:200]))
                continue
            snippet = (fragment or {}).get('text', '') if isinstance(fragment, dict) else ''
            finding = accept([snippet], bases, group) if snippet else None
            requests.append(dict(art='Fundstelle', angenommen=finding is not None))
            if finding is not None:
                accepted.setdefault((getattr(account, 'id', ''), hit.absolute_nas_path),
                                    (account, target, hit, finding, text, (snippet,)))
    in_b = None
    if accepted and rest:
        used = {item[3].art: None for item in accepted.values()}
        chosen = [variant for variant in variants if variant.art in used]
        in_b = set()
        for text in query_b(chosen, rest, bases):
            for account, target, hits in ask('B', text):
                full |= len(hits) >= SEARCH_SIZE
                in_b.update((getattr(account, 'id', ''), hit.absolute_nas_path) for hit in hits)
    for key, (account, target, hit, finding, text, snippets) in accepted.items():
        if in_b is not None and key not in in_b:
            continue
        path = None
        if hit.readable and callable(getattr(target, 'route', None)):
            try:
                path = target.route(hit)
            except Exception:
                path = None
        if account is not None:
            hit, path = account_row(hit, account, path)
        rows.append((replace(hit, spelling=finding.art, spelling_source=CONTENT, spelling_found=finding.found,
                             spelling_detail=finding.detail, highlight_keyword=text, snippets=tuple(snippets),
                             match_source='content'), path))
    return dict(rows=rows, anfragen=requests, abrufe=fetched, voll=full, query_id=query_id,
                angenommen_a=len(accepted), in_b=None if in_b is None else len(rows),
                dauer_ms=round((perf_counter() - started) * 1000, 1))


def run_content(service, plans, dictionary_items, cancelled, languages=None):
    """All words, together at most ``SPELLING_REQUESTS`` requests at a time. Errors per word stay in the
    result (``fehler``)."""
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
                results[word] = dict(rows=[], anfragen=[], fehler=f'{type(error).__name__}: {error}'[:200])
    if cancelled.is_set():
        raise UserCancelled()
    return dict(woerter=results, woerterbuch=known is not None)


WAITING = 'wartet'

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
        return status == 'läuft' or (status == 'wartet' and (
            self.search_progress.stalled_offset is None or self.search_progress.loading))

    def content_spelling_view(self):
        state = self.content_spelling_state()
        return dict(status=state['status'], found=state['found'], words=state['words'], minimum=state['minimum'],
                    planned=bool(state['words']), normal=state['normal'])

    # Search start ------------------------------------------------------------------------
    def prepare_content_spellings(self, query):
        """New search: discard what is running, remember the words (starts after the first page)."""
        state = self.content_spelling_state()
        self.cancel_content_spellings('neue_suche')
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
        entry = dict(text=pending['text'], woerter=list(pending['words']), beginn=perf_counter(), ende=None,
                     ergebnis=None, anfragen=[], fehler=[])
        state['log'].append(entry)
        state['runs'] += 1
        del state['log'][:-50]
        state['status'] = 'läuft'
        diagnostics.event('content_spellings', state='start', count=len(plans))

        def publish(results, entry=entry):
            self.content_spellings_done(entry, results)

        def failed(text, entry=entry):
            entry['fehler'].append(text[:200])
            self.content_spellings_finished(entry, 'fehler')

        operation = bound(None, lambda event: run_content(service, plans, items, event, languages))
        task = submit(self.controls.panel, 'content_spellings', operation,
                      publish, failed, pool=lane(self.controls.panel, 'schreibweisen'))
        state['task'] = (task, entry)
        self.show_name_spellings()
        return task

    def cancel_content_spellings(self, reason='abgebrochen'):
        state = self.content_spelling_state()
        state['pending'] = None
        running, state['task'] = state.get('task'), None
        if running is not None:
            task, entry = running
            task.cancelled.set()
            self.content_spellings_finished(entry, reason)
        if state['status'] in {'wartet', 'läuft'}:
            state['status'] = ''
            self.show_name_spellings(refresh_results=True)

    def cancel_name_spellings(self, reason='abgebrochen'):
        """One cancel signal for filename and content spellings together (new search, Cancel)."""
        self.cancel_content_spellings(reason)
        super().cancel_name_spellings(reason)

    def content_spellings_finished(self, entry, outcome):
        from ... import diagnostics

        if entry['ergebnis'] is None:
            entry.update(ergebnis=outcome, ende=perf_counter())
            diagnostics.event('content_spellings', state='end', reason=outcome,
                              elapsed_ms=round((entry['ende'] - entry['beginn']) * 1000, 1))
        state = self.content_spelling_state()
        running = state.get('task')
        if running is not None and running[1] is entry:
            state['task'] = None
            if outcome == 'fehler':
                state['status'] = ''
                self.show_name_spellings(refresh_results=True)

    # Result --------------------------------------------------------------------------------
    def content_spellings_done(self, entry, results):
        """In the GUI thread: take over results that neither the normal search nor the filename spellings have."""
        from collections import Counter

        from ... import diagnostics

        state = self.content_spelling_state()
        words = results.get('woerter', {})
        entry['woerterbuch'] = results.get('woerterbuch')
        entry['anfragen'] = [dict(wort=word, query_id=value.get('query_id'), dauer_ms=value.get('dauer_ms'),
                                  anfragen=value.get('anfragen', []), abrufe=value.get('abrufe', 0),
                                  angenommen_a=value.get('angenommen_a'), in_b=value.get('in_b'),
                                  uebernommen=len(value.get('rows', ())), fehler=value.get('fehler', ''))
                             for word, value in words.items()]
        if entry['ergebnis'] is not None:
            return
        if self.controls.search_input.text().strip() != entry['text'] or not self.searched_with(entry['text']):
            self.content_spellings_finished(entry, 'text_geaendert')
            state['status'] = ''
            self.show_name_spellings(refresh_results=True)
            return
        errors = [value['fehler'] for value in words.values() if value.get('fehler')]
        errors += [request['fehler'] for value in words.values() for request in value.get('anfragen', ())
                   if request.get('fehler') and request.get('art') in ('A', 'B')]
        for reason in errors:
            diagnostics.event('content_spellings', state='error', reason=reason[:120])
        model = self.controls.model
        normal = {(hit.account_id, hit.absolute_nas_path) for hit, _ in model.rows if not hit.spelling}
        named = {(hit.account_id, hit.absolute_nas_path) for hit, _ in model.rows
                 if hit.spelling and hit.spelling_source != CONTENT}
        seen, rows, already, by_name = set(), [], 0, 0
        for value in words.values():
            for hit, path in value.get('rows', ()):
                key = (hit.account_id, hit.absolute_nas_path)
                if key in normal:
                    already += 1
                    continue
                if key in named:
                    by_name += 1
                    continue
                if key in seen:
                    continue
                seen.add(key)
                rows.append((hit, path))
        entry.update(schon_normal=already, schon_dateiname=by_name, neu=len(rows))
        state['normal'] = len(normal)
        if not rows and any(value.get('fehler') for value in words.values()):
            self.content_spellings_finished(entry, 'fehler')
            return
        state['found'] = dict(Counter(hit.spelling for hit, _ in rows))
        state['minimum'] = any(value.get('voll') for value in words.values())
        state['status'] = 'fertig'
        self.content_spellings_finished(entry, 'treffer' if rows else 'keine')
        if rows:
            self.add_spelling_rows(rows)
        self.show_name_spellings(refresh_results=True)
