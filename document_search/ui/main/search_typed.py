"""The "Use as typed" offer.

If a word was replaced automatically in this search (unique correction) and is still replaced in the field
when the search starts, two searches with ``size=1`` check whether the typed word finds something and the
correction does not. Only then is there an offer to use the typed word: no number, no ``total``, no
``Indicate``, no ``suggest``; only Universal Search, per account through ``account_search.parallel``; each probe
has its own ``query_id`` (the ``query_id`` of the normal search would cancel that search, error 1600).

The probes start only after the first page of the normal search, run in a lane of their own (at most
two requests at a time, the normal search keeps its slots per connection) and reach the interface only
through ``submit`` in the GUI thread. Results of an earlier search or of a changed text are discarded.

Display: no banner above the list. In "Searching for" the word changes to ``typo`` with the sentence as its
tooltip; the word menu has the sentence, notes under "Did you mean" and the action "Use as typed";
without results the empty area offers the same.
"""
from time import perf_counter

from PySide6.QtCore import QObject


class SearchTypedTexts(QObject):
    pass


MAX_WORDS = 3
PROBE_REQUESTS = 2  # concurrent requests of all probes (of 4 slots per NAS, api/transport.py)
def offer_action():
    return SearchTypedTexts.tr("Use as typed")

def finds():
    return SearchTypedTexts.tr("finds files")

def finds_nothing():
    return SearchTypedTexts.tr("finds nothing")



def offer_sentence(typed, fix):
    return SearchTypedTexts.tr("“%1” finds files, “%2” finds none.").replace("%2", str(fix)).replace("%1", str(typed))


def probe_queries(query, start, end, typed, word):
    """``(typed, correction)`` as ``NasQuery``: the word at its position without similar terms and without the
    additional typed word; other words with their terms, search scope and search filters unchanged."""
    from dataclasses import replace

    keys = {word.casefold(), typed.casefold()}
    terms = tuple((key, values) for key, values in query.word_terms if key.casefold() not in keys)
    text = query.text
    typed_query = replace(query, text=text[:start] + typed + text[end:], word_terms=terms)
    fix_query = replace(query, word_terms=terms)
    return typed_query, fix_query


def run_probe(service, query, cancelled, gate=None):
    """One probe: a search with ``size=1`` and its own ``query_id``. ``liefert`` means: at least one result
    delivered in one account. If an account is missing and none delivers, the outcome is unclear (error).
    ``gate`` limits the concurrent requests of all probes."""
    import secrets
    from contextlib import nullcontext

    from ...errors import SearchError
    from ...search.account_search import parallel

    query_id = 'p' + secrets.token_hex(8)
    started = perf_counter()

    def one(_account, target):
        from ...search.search_load import request

        with gate if gate is not None else nullcontext(), request('Probe S-c', cancelled=cancelled):
            return target.search(query.search_text, query.mode, 0, cancelled, size=1, filters=query,
                                 query_id=query_id, query_serial=1, probe_only=True)

    accounts = getattr(service, 'accounts', None)
    if accounts is not None:
        results = [value for _, value in parallel(accounts, cancelled, one)]
        delivered = any(not isinstance(value, SearchError) and value.page.hits for value in results)
        if not delivered and any(isinstance(value, SearchError) for value in results):
            raise SearchError(lambda: SearchTypedTexts.tr("Probe failed for at least one account."))
    else:
        delivered = bool(one(None, service).page.hits)
    return dict(query_id=query_id, liefert=delivered, dauer_ms=round((perf_counter() - started) * 1000, 1))


def run_probes(service, plans, cancelled):
    """Two concurrent probes per word (typed, correction), the words one after another."""
    import threading
    from concurrent.futures import ThreadPoolExecutor
    from contextvars import copy_context

    from ...errors import UserCancelled

    gate = threading.BoundedSemaphore(PROBE_REQUESTS)
    results = []
    for plan in plans:
        outcome = {}
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = {kind: pool.submit(copy_context().run, run_probe, service, plan[kind], cancelled, gate)
                       for kind in ('getippt', 'korrektur')}
            for kind, future in futures.items():
                try:
                    outcome[kind] = future.result()
                except UserCancelled:
                    raise
                except Exception as error:  # probe: any error means "no offer", never a message
                    outcome[kind] = dict(fehler=type(error).__name__)
        results.append(outcome)
        if cancelled.is_set():
            raise UserCancelled()
    return results


class TypedOffers:
    """Mixin for ``RelatedFlow`` (after ``MeantWords``): probes, offer, "Use as typed"."""

    typed_probes_enabled = True  # test run ``echt_wie_getippt``: comparison search without probes

    def typed_state(self):
        state = self.__dict__.get('_typed_state')
        if state is None:
            state = self._typed_state = dict(pending=None, offers=None, task=None, log=[], runs=0)
        return state

    def typed_probe_runs(self):
        """Number of probe runs started (the log keeps only the last 50)."""
        return self.typed_state()['runs']

    def typed_probe_log(self):
        """Per search start with probes: words, probes (``query_id``, duration), outcome (only in memory)."""
        return self.typed_state()['log']

    # Search start and first page -----------------------------------------------
    def typed_candidates(self, text):
        """Automatically replaced words that are still replaced in the field: at most three, in the order of
        the field ``[(start, end, typed, word)]``."""
        state = self.meant_state()
        result = []
        for (start, end), typed in sorted(self.replaced_map().items()):
            key = typed.casefold()
            word = text[start:end] if 0 <= start < end <= len(text) else ''
            if (not word or word.casefold() == key or key not in state['auto'] or key in state['as_typed']
                    or key in state['reverted']):
                continue
            result.append((start, end, typed, word))
        return result[:MAX_WORDS]

    def prepare_typed_offers(self, query):
        """New search: discard the offer and running probes, remember the words for the probes."""
        state = self.typed_state()
        self.cancel_typed_probes('neue_suche')
        state['offers'] = None
        state['first_page_at'] = None
        text = self.controls.search_input.text().strip()
        if (not self.typed_probes_enabled or not query.text or query.labels or query.where in {'shared', 'mydrive'}
                or query.text != text):
            state['pending'] = None
            return
        words = self.typed_candidates(text)
        state['pending'] = dict(query=query, text=text, words=words) if words else None

    def first_page_arrived(self):
        """The first page of the normal search has arrived: start the probes once per search start."""
        from ... import diagnostics
        from ...search.search_load import bound
        from ..deferred import lane, submit

        state = self.typed_state()
        state['first_page_at'] = perf_counter()
        pending, state['pending'] = state['pending'], None
        if pending is None or getattr(self.tasks, 'closing', False):
            return
        if self.controls.search_input.text().strip() != pending['text']:
            return
        plans = []
        for start, end, typed, word in pending['words']:
            try:
                typed_query, fix_query = probe_queries(pending['query'], start, end, typed, word)
            except Exception:
                continue  # the text does not match the request (any more): do not check this word
            plans.append(dict(getippt=typed_query, korrektur=fix_query, typed=typed, word=word))
        if not plans:
            return
        service = getattr(self.runtime, 'search_service', self.runtime.service)
        entry = dict(text=pending['text'], woerter=[(plan['typed'], plan['word']) for plan in plans],
                     beginn=perf_counter(), ende=None, ergebnis=None, proben=[])
        state['log'].append(entry)
        state['runs'] += 1
        del state['log'][:-50]
        diagnostics.event('typed_probe', state='start', count=len(plans) * 2)
        probes = [dict(getippt=plan['getippt'], korrektur=plan['korrektur']) for plan in plans]

        def publish(results, entry=entry, plans=plans):
            self.typed_probes_done(entry, plans, results)

        def failed(_text, entry=entry):
            self.typed_probe_finished(entry, 'probe_fehler')

        operation = bound(None, lambda event: run_probes(service, probes, event))
        task = submit(self.controls.panel, 'typed_probe', operation, publish,
                      failed, pool=lane(self.controls.panel, 'proben'))
        state['task'] = (task, entry)

    def cancel_typed_probes(self, reason='abgebrochen'):
        state = self.typed_state()
        running = state.get('task')
        state['task'] = None
        if running is not None:
            task, entry = running
            task.cancelled.set()
            if entry['ergebnis'] is None:
                self.typed_probe_finished(entry, reason)

    def typed_probe_finished(self, entry, outcome):
        from ... import diagnostics

        if entry['ergebnis'] is None:
            entry.update(ergebnis=outcome, ende=perf_counter())
            diagnostics.event('typed_probe', state='end', reason=outcome,
                              elapsed_ms=round((entry['ende'] - entry['beginn']) * 1000, 1))
        running = self.typed_state().get('task')
        if running is not None and running[1] is entry:
            self.typed_state()['task'] = None

    def typed_probes_done(self, entry, plans, results):
        """In the GUI thread (``submit``): offer only if the typed word delivers and the correction does not."""
        state = self.typed_state()
        entry['proben'] = [dict(getippt=result.get('getippt', {}), korrektur=result.get('korrektur', {}))
                           for result in results]
        if entry['ergebnis'] is not None:
            return  # already discarded (new search) or canceled
        if self.controls.search_input.text().strip() != entry['text'] or not self.searched_with(entry['text']):
            self.typed_probe_finished(entry, 'text_geaendert')
            return
        offers = {}
        errors = False
        for plan, result in zip(plans, results):
            typed_result, fix_result = result.get('getippt', {}), result.get('korrektur', {})
            if 'fehler' in typed_result or 'fehler' in fix_result:
                errors = True
                continue
            if typed_result.get('liefert') and not fix_result.get('liefert'):
                offers[plan['typed'].casefold()] = dict(typed=plan['typed'], fix=plan['word'],
                                                        sentence=offer_sentence(plan['typed'], plan['word']))
        state['offers'] = dict(text=entry['text'], words=offers) if offers else None
        self.typed_probe_finished(entry, 'angebot' if offers else 'probe_fehler' if errors else 'kein_angebot')
        if offers:
            self.show_spelling()

    # Display -----------------------------------------------------------------
    def typed_offer(self, typed):
        """Offer for the typed word (``{typed, fix, sentence}``) or ``None``. Valid only while the text of the
        search is in the field (gone after a new search or changed text)."""
        offers = self.typed_state().get('offers')
        if not offers or not typed:
            return None
        if self.controls.search_input.text().strip() != offers['text']:
            return None
        offer = offers['words'].get(typed.casefold())
        if offer is None:
            return None
        # Only while the word is still replaced in the field.
        if not any(value.casefold() == offer['typed'].casefold() for value in self.replaced_map().values()):
            return None
        return offer

    def typed_offers(self):
        """Offers in the order of the field: ``[(typed, sentence)]``."""
        offers = self.typed_state().get('offers')
        if not offers:
            return []
        result = []
        for _, typed in sorted(self.replaced_map().items()):
            offer = self.typed_offer(typed)
            if offer is not None:
                result.append((offer['typed'], offer['sentence']))
        return result

    # "Use as typed" ----------------------------------------------------------
    def take_as_typed(self, typed):
        """The word in the field becomes the typed word (without a marking), is added to the own words, and a
        new search starts. Same effect from the menu and from the empty area."""
        from .search_words import TOKEN

        text = self.controls.search_input.text().strip()
        spans = {span for span, value in self.replaced_map().items() if value.casefold() == typed.casefold()}
        match = next((match for match in TOKEN.finditer(text)
                      if (match.start(), match.end()) in spans or match[0].casefold() == typed.casefold()), None)
        if match is None:
            return False
        context = self.meant_context(text, match)
        if context['word'].casefold() != typed.casefold() and not self.choose_meant(context, context['typed']):
            return False
        related = getattr(self.runtime, 'related', None)
        if related is not None and typed.casefold() not in {value.casefold() for value in related.own_words}:
            related.add_word(context['typed'])
        self.typed_state()['offers'] = None
        self.show_spelling()
        self.spelling_search_requested.emit()
        return True
