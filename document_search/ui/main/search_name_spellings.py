"""Abnahme S-d (Entwurf suchwoerter-0452f): Schreibweisen im Dateinamen.

Je Wort aus Punkt 2 (``search/name_spellings.py``) eine Variantensuche je Konto: ``size=100``, nur
die erste Seite, übrige Wörter als Suchwort (bei nur einem Wort leer), Suchfilter unverändert plus
Bedingung ``SYNOMDSearchFileName``. Eigene ``query_id`` je Suche (die gleiche ``query_id`` wie die
normale Suche bricht diese ab, Fehler 1600), höchstens zwei Anfragen gleichzeitig, Start erst mit
der ersten Seite der normalen Suche, nie beim Blättern, Sortieren oder Filtern. Das Ergebnis
erreicht die Oberfläche nur über ``submit`` im GUI-Thread und gilt nur für den Text, mit dem
gesucht wurde. Fehler: kein Abschnitt, keine Meldung, Grund im Protokoll.
"""
from contextlib import contextmanager
from time import perf_counter

from PySide6.QtCore import QObject


from ..spelling_filters import AS_SEARCHED

class SearchNameSpellingsTexts(QObject):
    pass


WAITING = 'wartet'

SEARCH_SIZE = 100
SPELLING_REQUESTS = 2  # gleichzeitige Anfragen aller Variantensuchen (4 Plätze je NAS, api/transport.py)
def running_caption():
    return SearchNameSpellingsTexts.tr("searching …")


GATE_POLL_S = .05  # Abnahme S-e, Punkt 3: so oft prüft eine wartende Anfrage das Abbruchsignal


@contextmanager
def request_slot(gate, cancelled):
    """Platz am Tor ``SPELLING_REQUESTS``; wer wartet, prüft das Abbruchsignal (Abnahme S-e, Punkt 3:
    nach einer neuen Suche geht keine wartende Anfrage mehr hinaus)."""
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
    waited((perf_counter() - began) * 1000)  # Punkt 15: Wartezeit auf einen Platz
    try:
        if cancelled.is_set():
            raise UserCancelled()
        yield
    finally:
        gate.release()


def hint_sentence(word, count, *, name=True, content=False):
    """Punkt 10 (S-d) und S-e Punkt 10: Satz über der Liste, wenn nur Schreibweisen etwas finden."""
    files = '1 Datei' if count == 1 else f'{count} Dateien'
    start = SearchNameSpellingsTexts.tr("Nothing found for “%1” itself. ").replace("%1", str(word))
    if name and content:
        return start + SearchNameSpellingsTexts.tr("%1 with a different spelling in the filename or content.").replace("%1", str(files))
    if content:
        return start + SearchNameSpellingsTexts.tr("%1 in which %2 the word is split or spelled differently.").replace("%2", str("der" if count == 1 else "denen")).replace("%1", str(files))
    return start + SearchNameSpellingsTexts.tr("%1 with a different spelling in the filename.").replace("%1", str(files))


def run_one(service, word, variants, query, cancelled, gate):
    """Variantensuche für ein Wort: je Konto die erste Seite, nur Treffer, deren Dateiname eine
    der Schreibweisen enthält (Punkt 5). Ergebnis ``dict(rows, query_id, dauer_ms, gelieferte)``."""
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
    # Abnahme S-e, Punkt 9: 100 Treffer geliefert → Zahl in Fußzeile und Abschnitt „mindestens“.
    return dict(rows=rows, query_id=query_id, gelieferte=delivered, voll=full,
                dauer_ms=round((perf_counter() - started) * 1000, 1))


def run_spellings(service, plans, cancelled):
    """Alle Wörter, höchstens ``SPELLING_REQUESTS`` Anfragen gleichzeitig. Fehler je Wort bleiben im
    Ergebnis (``fehler``); die Oberfläche zeigt dafür nichts."""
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
            except Exception as error:  # S-d, Punkt 4: kein Abschnitt, keine Meldung, Grund ins Protokoll
                results[word] = dict(rows=[], fehler=f'{type(error).__name__}: {error}'[:200])
    if cancelled.is_set():
        raise UserCancelled()
    return results


class NameSpellings:
    """Mixin für ``RelatedFlow``: Variantensuche, Abschnitt, Trefferfilter, Hinweis, Zählung."""

    name_spellings_enabled = True  # Tests: aus, wenn ein Test eine feste Folge von Anfragen erwartet

    def name_spelling_state(self):
        state = self.__dict__.get('_name_spelling_state')
        if state is None:
            state = self._name_spelling_state = dict(
                plan=None, pending=None, task=None, status='', found={}, normal=None, minimum=False,
                text='', log=[], runs=0, hidden_offer=set())
        return state

    def name_spellings_pending(self):
        status = self.name_spelling_state()['status']
        # Bei einer fehlgeschlagenen ersten Seite wartet der Plan auf einen erneuten Abruf.
        return status == 'läuft' or (status == 'wartet' and (
            self.search_progress.stalled_offset is None or self.search_progress.loading))

    def setup_name_spellings(self):
        bar = self.controls.search_bar
        bar.spellings_note = self.spellings_note
        # Weitere Seiten der normalen Suche ändern die Zahl „wie gesucht“ im Trefferfilter.
        inserted = getattr(self.controls.model, 'rowsInserted', None)
        if inserted is not None:
            inserted.connect(self.refresh_spelling_counts)

    def refresh_spelling_counts(self, *_):
        state = self.name_spelling_state()
        content = self.content_spelling_view()
        if (state['status'] == 'fertig' and state['found'] or content['status'] == 'fertig' and content['found']) \
                and content['status'] not in {'wartet', 'läuft'} and state['status'] not in {'wartet', 'läuft'}:
            panel = self.filter_panel()
            if panel is not None and hasattr(panel, 'show_spellings'):
                panel.show_spellings('', self.spelling_counts())

    # Regeln -----------------------------------------------------------------------
    def name_spellings_apply(self, text, mode, exact_terms=()):
        """Punkt 8 und 4: Einstellung an, nicht „nur Inhalt“, Text mit Wörtern nach Punkt 2."""
        from ...search.name_spellings import spelling_words

        if not self.name_spellings_enabled or not getattr(self.runtime.config, 'name_spellings', True):
            return False
        if mode == 'content':
            return False
        return bool(spelling_words(text, exact_terms))

    def content_spellings_apply(self, text, mode, exact_terms=()):
        """S-e, Punkt 3 (``ContentSpellings`` überschreibt)."""
        return False

    def spellings_note(self, text, mode, exact_terms=()):
        """Punkt 8: „· Schreibweisen im Dateinamen und im Inhalt“, bei „nur Inhalt“ oder S-d aus
        „· Schreibweisen im Inhalt“."""
        name = self.name_spellings_apply(text, mode, exact_terms)
        content = self.content_spellings_apply(text, mode, exact_terms)
        if name and content:
            return SearchNameSpellingsTexts.tr("Spellings in filenames and content")
        return SearchNameSpellingsTexts.tr("Spellings in content") if content else SearchNameSpellingsTexts.tr("Spellings in filenames") if name else ''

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

    # Suchstart -------------------------------------------------------------------------
    def prepare_name_spellings(self, query):
        """Neue Suche: Laufendes verwerfen, Abschnitt und Haken weg, Plan merken."""
        state = self.name_spelling_state()
        self.cancel_name_spellings('neue_suche')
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

    def name_spellings_first_page(self):
        """Erste Seite der normalen Suche ist da: Variantensuchen einmal je Suchstart."""
        from ... import diagnostics
        from ...search.name_spellings import variant_query
        from ...search.search_load import bound
        from ..deferred import lane, submit

        state = self.name_spelling_state()
        pending, state['pending'] = state['pending'], None
        if pending is None or getattr(self.tasks, 'closing', False):
            return
        if self.controls.search_input.text().strip() != pending['text']:
            state['status'] = ''
            self.show_name_spellings(refresh_results=True)
            return
        query = pending['query']
        plans = [dict(word=word, variants=variants, query=variant_query(query, word, variants))
                 for word, variants in pending['plan'].items() if variants]
        if not plans:
            state['status'] = ''
            self.show_name_spellings(refresh_results=True)
            return
        service = getattr(self.runtime, 'search_service', self.runtime.service)
        entry = dict(text=pending['text'], woerter=[plan['word'] for plan in plans], beginn=perf_counter(),
                     ende=None, ergebnis=None, anfragen=[], fehler=[])
        state['log'].append(entry)
        state['runs'] += 1
        del state['log'][:-50]
        state['status'] = 'läuft'
        diagnostics.event('name_spellings', state='start', count=len(plans))

        def publish(results, entry=entry, plans=plans):
            self.name_spellings_done(entry, plans, results)

        def failed(text, entry=entry):
            entry['fehler'].append(text[:200])
            self.name_spellings_finished(entry, 'fehler')

        operation = bound(None, lambda event: run_spellings(service, plans, event))
        task = submit(self.controls.panel, 'name_spellings', operation,
                      publish, failed, pool=lane(self.controls.panel, 'schreibweisen'))
        state['task'] = (task, entry)
        self.show_name_spellings()
        return task

    def cancel_name_spellings(self, reason='abgebrochen'):
        state = self.name_spelling_state()
        state['pending'] = None
        running, state['task'] = state.get('task'), None
        if running is not None:
            task, entry = running
            task.cancelled.set()
            self.name_spellings_finished(entry, reason)
        if state['status'] in {'wartet', 'läuft'}:
            state['status'] = ''
            self.show_name_spellings(refresh_results=True)

    def name_spellings_finished(self, entry, outcome):
        from ... import diagnostics

        if entry['ergebnis'] is None:
            entry.update(ergebnis=outcome, ende=perf_counter())
            diagnostics.event('name_spellings', state='end', reason=outcome,
                              elapsed_ms=round((entry['ende'] - entry['beginn']) * 1000, 1))
        state = self.name_spelling_state()
        running = state.get('task')
        if running is not None and running[1] is entry:
            state['task'] = None
            if outcome == 'fehler':
                state['status'] = ''
                self.show_name_spellings(refresh_results=True)

    # Ergebnis ---------------------------------------------------------------------------
    def name_spellings_done(self, entry, plans, results):
        """Im GUI-Thread (``submit``): Treffer übernehmen, die nicht schon die normale Suche hat."""
        from ... import diagnostics

        state = self.name_spelling_state()
        entry['anfragen'] = [dict(wort=word, query_id=value.get('query_id'), dauer_ms=value.get('dauer_ms'),
                                  gelieferte=value.get('gelieferte'), uebernommen=len(value.get('rows', ())),
                                  fehler=value.get('fehler', '')) for word, value in results.items()]
        if entry['ergebnis'] is not None:
            return
        if self.controls.search_input.text().strip() != entry['text'] or not self.searched_with(entry['text']):
            self.name_spellings_finished(entry, 'text_geaendert')
            state['status'] = ''
            self.show_name_spellings(refresh_results=True)
            return
        errors = [value['fehler'] for value in results.values() if value.get('fehler')]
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
        entry.update(schon_normal=already, neu=len(rows))
        state['normal'] = len(normal)
        if errors and not rows:
            self.name_spellings_finished(entry, 'fehler')
            return
        from collections import Counter
        state['found'] = dict(Counter(hit.spelling for hit, _ in rows))
        state['minimum'] = any(value.get('voll') for value in results.values())
        state['status'] = 'fertig'
        self.name_spellings_finished(entry, 'treffer' if rows else 'keine')
        if rows:
            self.add_spelling_rows(rows)
        self.show_name_spellings(refresh_results=True)

    def add_spelling_rows(self, rows):
        """Punkt 6, Legende 5: Abschnitt oben; Auswahl und Bildlage bleiben."""
        table = getattr(self.main_window(), 'table', None)
        anchor = keep_view(table)
        self.controls.proxy.set_spellings(True)
        self.controls.model.append_rows(rows)
        if anchor is not None:
            anchor()

    # Anzeige (S-d und S-e gemeinsam; S-e liefert über ``content_*`` seinen Teil) -----------------
    def content_spelling_view(self):
        """Stand von S-e für die gemeinsame Anzeige; ohne S-e nichts (``ContentSpellings`` überschreibt)."""
        return dict(status='', found={}, words=(), minimum=False, planned=False)

    def spellings_pending(self):
        """S-d oder S-e läuft noch (Leertext, kein „Meinten Sie“)."""
        return self.name_spellings_pending() or bool(getattr(self, 'content_spellings_pending', lambda: False)())

    def spelling_wait_text(self):
        """Punkt 10: Leertext, solange S-d oder S-e läuft (nach dem, was dieser Suchstart sucht)."""
        name = bool(self.name_spelling_state()['plan'])
        content = self.content_spelling_view()['planned']
        if name and content:
            return SearchNameSpellingsTexts.tr("Searching for spellings in filenames and content …")
        if content:
            return SearchNameSpellingsTexts.tr("Searching for spellings in content …")
        return SearchNameSpellingsTexts.tr("Searching for spellings in filenames …")

    def spelling_counts(self):
        """Trefferfilter „Schreibweise“: „wie gesucht“, je Schreibweise im Dateinamen und je Art im Inhalt
        die geladenen Treffer (Schlüssel wie ``results_filter_proxy.spelling_key``)."""
        from collections import Counter

        from ...search.content_spellings import art_order
        from ..results_filter_proxy import CONTENT_PREFIX, spelling_key

        counts = Counter(spelling_key(hit) or AS_SEARCHED for hit, _ in self.controls.model.rows)
        plain = {AS_SEARCHED: counts.pop(AS_SEARCHED, 0)}
        content = {key: value for key, value in counts.items() if key.startswith(CONTENT_PREFIX)}
        name = {key: value for key, value in counts.items() if key not in content}
        ranks = {art: index for index, art in enumerate(art_order())}
        order = sorted(content, key=lambda key: (-content[key], ranks.get(key[len(CONTENT_PREFIX):], 99), key))
        return dict(plain=plain, name=name, inhalt=content, order=dict(inhalt=order),
                    labels={key: key[len(CONTENT_PREFIX):] for key in content})

    def spelling_minimum(self):
        """Punkt 9: eine Variantensuche von S-d, A oder B hat 100 Treffer geliefert."""
        return bool(self.name_spelling_state().get('minimum') or self.content_spelling_view()['minimum'])

    def name_spelling_only_word(self):
        """Punkt 10: normale Suche 0, Schreibweisen mindestens 1 → ``(Satz)`` oder ``None``."""
        state = self.name_spelling_state()
        content = self.content_spelling_view()
        if state['status'] in {'wartet', 'läuft'} or content['status'] in {'wartet', 'läuft'}:
            return None
        name_found = sum(state['found'].values()) if state['status'] == 'fertig' else 0
        content_found = sum(content['found'].values()) if content['status'] == 'fertig' else 0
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
            running = state['status'] in {'wartet', 'läuft'} or content['status'] in {'wartet', 'läuft'}
            found = ((state['status'] == 'fertig' and state['found'])
                     or (content['status'] == 'fertig' and content['found']))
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

    # Zählung (Punkt 9, ab S-e: ``Indicate`` normal plus neue Dateien, ohne Feldangabe) ---------------
    def spelling_extra_files(self):
        """Neue Dateien aus S-d und S-e (ohne Doppelte; die Zeilen sind schon zusammengeführt)."""
        return sum(1 for hit, _ in self.controls.model.rows if hit.spelling and not hit.is_dir)


def keep_view(table):
    """Vor dem Einfügen oben: gewählte (sonst oberste) Zeile merken; danach so blättern, dass sie an
    derselben Stelle im Bild steht. Ergebnis: Funktion für danach oder ``None``."""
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
