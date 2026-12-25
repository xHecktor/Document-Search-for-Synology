"""Spellings in the filename.

One variant search per account for each word that ``search/name_spellings.py`` selects: ``size=100``, only the
first page, the other words as search words (empty if there is only one word), search filters unchanged plus the
condition ``SYNOMDSearchFileName``. Each search has its own ``query_id`` (the ``query_id`` of the normal search
would cancel that search, error 1600), at most two requests at a time, started only after the first page of the
normal search, never when paging, sorting or filtering. The result reaches the interface only through
``submit`` in the GUI thread and is valid only for the text that was searched. On errors: no section, no message,
the reason is in the log.
"""
from contextlib import contextmanager
from time import perf_counter

from PySide6.QtCore import QObject


from ..spelling_filters import AS_SEARCHED

class SearchNameSpellingsTexts(QObject):
    pass


WAITING = 'waiting'

SEARCH_SIZE = 100
SPELLING_REQUESTS = 2  # concurrent requests of all variant searches (4 slots per NAS, api/transport.py)
def running_caption():
    return SearchNameSpellingsTexts.tr("searching …")


GATE_POLL_S = .05  # how often a waiting request checks the cancel signal


@contextmanager
def request_slot(gate, cancelled):
    """Slot at the gate ``SPELLING_REQUESTS``; a waiting request checks the cancel signal, so that no waiting
    request is sent after a new search has started."""
    from time import perf_counter

    from ...errors import UserCancelled
    from ...search.search_load import waited

    if gate is None:
        yield
        return
    began = perf_counter()
    while not gate.acquire(timeout=GATE_POLL_S):
        if cancelled.is_set():
            waited((perf_counter() - began) * 1000)
            raise UserCancelled()
    waited((perf_counter() - began) * 1000)  # time spent waiting for a slot
    try:
        if cancelled.is_set():
            raise UserCancelled()
        yield
    finally:
        gate.release()


def hint_sentence(word, count, *, name=True, content=False):
    """Sentence above the list when only spellings find something."""
    start = SearchNameSpellingsTexts.tr("Nothing found for “%1” itself. ").replace("%1", word)
    if name and content:
        return start + SearchNameSpellingsTexts.tr("%Ln file(s) with a different spelling in the filename or content.", "", count)
    if content:
        return start + SearchNameSpellingsTexts.tr("%Ln file(s) where the word is split or spelled differently.", "", count)
    return start + SearchNameSpellingsTexts.tr("%Ln file(s) with a different spelling in the filename.", "", count)


def run_one(service, word, variants, query, cancelled, gate):
    """Variant search for one word: the first page per account, only results whose filename contains one of
    the spellings. Returns ``dict(rows, query_id, duration_ms, delivered, full)``."""
    import secrets
    from dataclasses import replace

    from ...errors import SearchError
    from ...search.account_search import account_row, parallel
    from ...search.name_spellings import matching_variant

    query_id = 's' + secrets.token_hex(8)
    started = perf_counter()

    def kept(target, results, account=None):
        rows = []
        for hit, path in zip(results.page.hits, results.paths or (None,) * len(results.page.hits)):
            variant = matching_variant(hit.name, variants)
            if not variant:
                continue
            if path is None and hit.readable and callable(getattr(target, 'route', None)):
                try:
                    path = target.route(hit)
                except Exception:
                    path = None
            if account is not None:
                hit, path = account_row(hit, account, path)
            rows.append((replace(hit, spelling=variant), path))
        return rows

    def one(account, target):
        from ...search.search_load import request

        with request('S-d', cancelled=cancelled), request_slot(gate, cancelled):
            results = target.search(query.search_text, query.mode, 0, cancelled, size=SEARCH_SIZE, filters=query,
                                    query_id=query_id, query_serial=1, probe_only=True)
        return len(results.page.hits), kept(target, results, account)

    accounts = getattr(service, 'accounts', None)
    rows, delivered, full = [], 0, False
    if accounts is not None:
        outcome = parallel(accounts, cancelled, one)
        failures = [value for _, value in outcome if isinstance(value, SearchError)]
        if failures and len(failures) == len(outcome):
            raise failures[0]
        for _, value in outcome:
            if not isinstance(value, SearchError):
                delivered += value[0]
                full |= value[0] >= SEARCH_SIZE
                rows.extend(value[1])
    else:
        delivered, rows = one(None, service)
        full = delivered >= SEARCH_SIZE
    # 100 results delivered: the number in the footer and the section becomes "at least".
    return dict(rows=rows, query_id=query_id, delivered=delivered, full=full,
                duration_ms=round((perf_counter() - started) * 1000, 1))


def run_spellings(service, plans, cancelled):
    """All words, at most ``SPELLING_REQUESTS`` requests at a time. Errors per word stay in the result
    (``error``); the interface shows nothing for them."""
    import threading
    from concurrent.futures import ThreadPoolExecutor
    from contextvars import copy_context

    from ...errors import UserCancelled

    gate = threading.BoundedSemaphore(SPELLING_REQUESTS)
    results = {}
    with ThreadPoolExecutor(max_workers=SPELLING_REQUESTS) as pool:
        futures = {plan['word']: pool.submit(copy_context().run, run_one, service, plan['word'], plan['variants'],
                                             plan['query'], cancelled, gate) for plan in plans}
        for word, future in futures.items():
            try:
                results[word] = future.result()
            except UserCancelled:
                raise
            except Exception as error:  # no section, no message, reason in the log
                results[word] = dict(rows=[], error=f'{type(error).__name__}: {error}'[:200])
    if cancelled.is_set():
        raise UserCancelled()
    return results


class NameSpellings:
    """Mixin for ``RelatedFlow``: variant search, section, result filters, hint, count."""

    name_spellings_enabled = True  # tests: off when a test expects a fixed sequence of requests

    def name_spelling_state(self):
        state = self.__dict__.get('_name_spelling_state')
        if state is None:
            state = self._name_spelling_state = dict(
                plan=None, pending=None, task=None, status='', found={}, normal=None, minimum=False,
                text='', log=[], runs=0, hidden_offer=set())
        return state

    def name_spellings_pending(self):
        status = self.name_spelling_state()['status']
        # If the first page failed, the plan waits for another request.
        return status == 'running' or (status == 'waiting' and (
            self.search_progress.stalled_offset is None or self.search_progress.loading))

    def setup_name_spellings(self):
        bar = self.controls.search_bar
        bar.spellings_note = self.spellings_note
        # Further pages of the normal search change the "as searched" number in the result filters.
        inserted = getattr(self.controls.model, 'rowsInserted', None)
        if inserted is not None:
            inserted.connect(self.refresh_spelling_counts)

    def refresh_spelling_counts(self, *_):
        state = self.name_spelling_state()
        content = self.content_spelling_view()
        if (state['status'] == 'done' and state['found'] or content['status'] == 'done' and content['found']) \
                and content['status'] not in {'waiting', 'running'} and state['status'] not in {'waiting', 'running'}:
            panel = self.filter_panel()
            if panel is not None and hasattr(panel, 'show_spellings'):
                panel.show_spellings('', self.spelling_counts())

    # Rules ------------------------------------------------------------------------
    def name_spellings_apply(self, text, mode, exact_terms=()):
        """Setting on, not "content only", text with words that qualify for spellings."""
        from ...search.name_spellings import spelling_words

        if not self.name_spellings_enabled or not getattr(self.runtime.config, 'name_spellings', True):
            return False
        if mode == 'content':
            return False
        return bool(spelling_words(text, exact_terms))

    def content_spellings_apply(self, text, mode, exact_terms=()):
        """Overridden by ``ContentSpellings``."""
        return False

    def spellings_scope(self, text, mode, exact_terms=()):
        name = self.name_spellings_apply(text, mode, exact_terms)
        content = self.content_spellings_apply(text, mode, exact_terms)
        return ("both" if name and content else "content" if content else "name" if name else "")

    def spellings_note(self, text, mode, exact_terms=()):
        return {
            "both": SearchNameSpellingsTexts.tr("Spellings in filenames and content"),
            "content": SearchNameSpellingsTexts.tr("Spellings in content"),
            "name": SearchNameSpellingsTexts.tr("Spellings in filenames"),
            "": "",
        }[self.spellings_scope(text, mode, exact_terms)]

    def name_spelling_plan(self, query):
        from ...search.name_spellings import plan_for

        if (not query.text or query.labels or query.where in {'shared', 'mydrive'}
                or not self.name_spellings_apply(query.text, query.mode, query.exact_terms)):
            return None
        return plan_for(query.text, query.exact_terms) or None

    def main_window(self):
        window = getattr(self.controls.search_bar, 'window', None)
        return window() if callable(window) else None

    def filter_panel(self):
        return getattr(self.main_window(), 'filters', None)

    def spelling_hint(self):
        return getattr(self.main_window(), 'name_spelling_hint', None)

    # Search start ----------------------------------------------------------------------
    def prepare_name_spellings(self, query):
        """New search: discard what is running, remove section and checkmarks, remember the plan."""
        state = self.name_spelling_state()
        self.cancel_name_spellings('new_search')
        plan = self.name_spelling_plan(query)
        text = self.controls.search_input.text().strip()
        if query.text != text:
            plan = None
        state.update(plan=plan, pending=dict(query=query, text=text, plan=plan) if plan else None,
                     status=WAITING if plan else '', found={}, normal=None, minimum=False, text=text)
        proxy = self.controls.proxy
        if hasattr(proxy, 'set_spellings'):
            proxy.set_spelling_choice(())
            proxy.set_spellings(False)
        self.show_name_spellings()

    def take_pending_spellings(self, state):
        """The planned searches; None while closing or when the search field has changed since."""
        pending, state['pending'] = state['pending'], None
        if pending is None or getattr(self.tasks, 'closing', False):
            return None
        if self.controls.search_input.text().strip() != pending['text']:
            state['status'] = ''
            self.show_name_spellings(refresh_results=True)
            return None
        return pending

    def name_spellings_first_page(self):
        """The first page of the normal search has arrived: run the variant searches once per search start."""
        from ... import diagnostics
        from ...search.name_spellings import variant_query
        from ...search.search_load import bound
        from ..deferred import lane, submit

        state = self.name_spelling_state()
        pending = self.take_pending_spellings(state)
        if pending is None:
            return
        query = pending['query']
        plans = [dict(word=word, variants=variants, query=variant_query(query, word, variants))
                 for word, variants in pending['plan'].items() if variants]
        if not plans:
            state['status'] = ''
            self.show_name_spellings(refresh_results=True)
            return
        service = getattr(self.runtime, 'search_service', self.runtime.service)
        entry = dict(text=pending['text'], words=[plan['word'] for plan in plans], started=perf_counter(),
                     ended=None, result=None, requests=[], errors=[])
        state['log'].append(entry)
        state['runs'] += 1
        del state['log'][:-50]
        state['status'] = 'running'
        diagnostics.event('name_spellings', state='start', count=len(plans))

        def publish(results, entry=entry, plans=plans):
            self.name_spellings_done(entry, plans, results)

        def failed(text, entry=entry):
            entry['errors'].append(text[:200])
            self.name_spellings_finished(entry, 'error')

        operation = bound(None, lambda event: run_spellings(service, plans, event))
        task = submit(self.controls.panel, 'name_spellings', operation,
                      publish, failed, pool=lane(self.controls.panel, 'spellings'))
        state['task'] = (task, entry)
        self.show_name_spellings()
        return task

    def cancel_name_spellings(self, reason='canceled'):
        state = self.name_spelling_state()
        state['pending'] = None
        running, state['task'] = state.get('task'), None
        if running is not None:
            task, entry = running
            task.cancelled.set()
            self.name_spellings_finished(entry, reason)
        if state['status'] in {'waiting', 'running'}:
            state['status'] = ''
            self.show_name_spellings(refresh_results=True)

    def name_spellings_finished(self, entry, outcome):
        from ... import diagnostics

        if entry['result'] is None:
            entry.update(result=outcome, ended=perf_counter())
            diagnostics.event('name_spellings', state='end', reason=outcome,
                              elapsed_ms=round((entry['ended'] - entry['started']) * 1000, 1))
        state = self.name_spelling_state()
        running = state.get('task')
        if running is not None and running[1] is entry:
            state['task'] = None
            if outcome == 'error':
                state['status'] = ''
                self.show_name_spellings(refresh_results=True)

    # Result -----------------------------------------------------------------------------
    def name_spellings_done(self, entry, plans, results):
        """In the GUI thread (``submit``): take over results that the normal search does not have yet."""
        from ... import diagnostics

        state = self.name_spelling_state()
        entry['requests'] = [dict(word=word, query_id=value.get('query_id'), duration_ms=value.get('duration_ms'),
                                  delivered=value.get('delivered'), taken=len(value.get('rows', ())),
                                  error=value.get('error', '')) for word, value in results.items()]
        if entry['result'] is not None:
            return
        if self.controls.search_input.text().strip() != entry['text'] or not self.searched_with(entry['text']):
            self.name_spellings_finished(entry, 'text_changed')
            state['status'] = ''
            self.show_name_spellings(refresh_results=True)
            return
        errors = [value['error'] for value in results.values() if value.get('error')]
        for reason in errors:
            diagnostics.event('name_spellings', state='error', reason=reason[:120])
        model = self.controls.model
        normal = {(hit.account_id, hit.absolute_nas_path) for hit, _ in model.rows if not hit.spelling}
        seen, rows, already = set(), [], 0
        for value in results.values():
            for hit, path in value.get('rows', ()):
                key = (hit.account_id, hit.absolute_nas_path)
                if key in normal:
                    already += 1
                    continue
                if key in seen:
                    continue
                seen.add(key)
                rows.append((hit, path))
        entry.update(already_normal=already, new=len(rows))
        state['normal'] = len(normal)
        if errors and not rows:
            self.name_spellings_finished(entry, 'error')
            return
        from collections import Counter
        state['found'] = dict(Counter(hit.spelling for hit, _ in rows))
        state['minimum'] = any(value.get('full') for value in results.values())
        state['status'] = 'done'
        self.name_spellings_finished(entry, 'found' if rows else 'none')
        if rows:
            self.add_spelling_rows(rows)
        self.show_name_spellings(refresh_results=True)

    def add_spelling_rows(self, rows):
        """Section at the top; selection and scroll position stay."""
        table = getattr(self.main_window(), 'table', None)
        anchor = keep_view(table)
        self.controls.proxy.set_spellings(True)
        self.controls.model.append_rows(rows)
        if anchor is not None:
            anchor()

    # Display (shared by filename and content spellings; content supplies its part through ``content_*``) --
    def content_spelling_view(self):
        """State of the content spellings for the shared display; nothing here, ``ContentSpellings`` overrides it."""
        return dict(status='', found={}, words=(), minimum=False, planned=False)

    def spellings_pending(self):
        """The search for filename or content spellings is still running (wait text, no "Did you mean")."""
        return self.name_spellings_pending() or bool(getattr(self, 'content_spellings_pending', lambda: False)())

    def spelling_wait_text(self):
        """Text of the empty list while spellings are searched (according to what this search start searches)."""
        name = bool(self.name_spelling_state()['plan'])
        content = self.content_spelling_view()['planned']
        if name and content:
            return SearchNameSpellingsTexts.tr("Searching for spellings in filenames and content …")
        if content:
            return SearchNameSpellingsTexts.tr("Searching for spellings in content …")
        return SearchNameSpellingsTexts.tr("Searching for spellings in filenames …")

    def spelling_counts(self):
        """Result filter "Spelling": the loaded results "as searched", per spelling in the filename and per kind
        in the content (keys as in ``results_filter_proxy.spelling_key``)."""
        from collections import Counter

        from ...search.content_spellings import kind_order
        from ..results_filter_proxy import CONTENT_PREFIX, spelling_key

        counts = Counter(spelling_key(hit) or AS_SEARCHED for hit, _ in self.controls.model.rows)
        plain = {AS_SEARCHED: counts.pop(AS_SEARCHED, 0)}
        content = {key: value for key, value in counts.items() if key.startswith(CONTENT_PREFIX)}
        name = {key: value for key, value in counts.items() if key not in content}
        ranks = {kind: index for index, kind in enumerate(kind_order())}
        order = sorted(content, key=lambda key: (-content[key], ranks.get(key[len(CONTENT_PREFIX):], 99), key))
        return dict(plain=plain, name=name, content=content, order=dict(content=order))

    def spelling_minimum(self):
        """A variant search (filename, or content request A or B) has delivered 100 results."""
        return bool(self.name_spelling_state().get('minimum') or self.content_spelling_view()['minimum'])

    def name_spelling_only_word(self):
        """Normal search 0, spellings at least 1: the sentence, otherwise ``None``."""
        state = self.name_spelling_state()
        content = self.content_spelling_view()
        if state['status'] in {'waiting', 'running'} or content['status'] in {'waiting', 'running'}:
            return None
        name_found = sum(state['found'].values()) if state['status'] == 'done' else 0
        content_found = sum(content['found'].values()) if content['status'] == 'done' else 0
        if not (name_found or content_found) or state['normal'] or content.get('normal'):
            return None
        if any(not hit.spelling for hit, _ in self.controls.model.rows):
            return None
        plan = state['plan'] or {}
        words = [word for word, variants in plan.items() if set(variants) & set(state['found'])] if name_found else []
        words += [word for word in content['words'] if word not in words]
        if not words:
            return None
        return hint_sentence(words[0], name_found + content_found, name=bool(name_found), content=bool(content_found))

    def show_name_spellings(self, *, refresh_results=False):
        state = self.name_spelling_state()
        content = self.content_spelling_view()
        panel = self.filter_panel()
        if panel is not None and hasattr(panel, 'show_spellings'):
            running = state['status'] in {'waiting', 'running'} or content['status'] in {'waiting', 'running'}
            found = ((state['status'] == 'done' and state['found'])
                     or (content['status'] == 'done' and content['found']))
            if running:
                panel.show_spellings(running_caption(), {})
            elif found:
                panel.show_spellings('', self.spelling_counts())
            else:
                panel.show_spellings(None, {})
        proxy = self.controls.proxy
        if hasattr(proxy, 'set_section_minimum'):
            from ..results_model import CONTENT_SPELLING_SECTION, SPELLING_SECTION

            proxy.set_section_minimum({section for section, full in (
                (SPELLING_SECTION, state.get('minimum')), (CONTENT_SPELLING_SECTION, content['minimum'])) if full})
        hint = self.spelling_hint()
        if hint is not None:
            sentence = self.name_spelling_only_word()
            if sentence:
                hint.setText(sentence)
            hint.setVisible(bool(sentence))
        if refresh_results:
            self.refresh_requested.emit()
        elif hasattr(self, 'update_meant_notice'):
            self.update_meant_notice()

    def spelling_choice_changed(self, keys):
        self.controls.proxy.set_spelling_choice({'' if key == AS_SEARCHED else key for key in keys})
        self.refresh_requested.emit()

    # Count (normal ``Indicate`` without a field, plus new files) ---------------------------------------
    def spelling_extra_files(self):
        """New files from filename and content spellings (no duplicates; the rows are already merged)."""
        return sum(1 for hit, _ in self.controls.model.rows if hit.spelling and not hit.is_dir)


def keep_view(table):
    """Before inserting at the top: remember the selected (otherwise the topmost) row; afterwards scroll so that
    it is at the same place on the screen. Returns a function to call afterwards, or ``None``."""
    if table is None or not hasattr(table, 'verticalScrollBar') or not table.isVisible():
        return None
    from PySide6.QtCore import QPersistentModelIndex

    model = table.model()
    current = table.currentIndex()
    if not current.isValid() or not table.visualRect(current).intersects(table.viewport().rect()):
        current = table.indexAt(table.viewport().rect().topLeft())
    if not current.isValid():
        return None
    anchor = QPersistentModelIndex(current)
    top = table.visualRect(current).top()

    def restore():
        if not anchor.isValid() or table.model() is not model:
            return
        index = model.index(anchor.row(), anchor.column())
        from PySide6.QtWidgets import QAbstractItemView

        shift = table.visualRect(index).top() - top
        if table.verticalScrollMode() == QAbstractItemView.ScrollMode.ScrollPerItem:
            shift = round(shift / max(1, table.rowHeight(index.row())))
        bar = table.verticalScrollBar()
        bar.setValue(bar.value() + shift)

    return restore
