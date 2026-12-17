"""Teil S-c (Entwurf suchwoerter-0452e H, Legende 1 und 7): „Wie getippt nehmen“.

Wurde ein Wort in dieser Suche von selbst ersetzt (Regel C) und steht es beim Suchstart noch
ersetzt im Feld, prüfen zwei Suchen mit ``size=1``, ob das Getippte etwas liefert und die
Korrektur nicht. Nur dann gibt es ein Angebot, das Getippte zu nehmen (Abnahme S-c, Punkte 1
bis 3): keine Zahl, kein ``total``, kein ``Indicate``, kein ``suggest``; nur Universal Search, je
Konto über ``account_search.parallel``; jede Probe mit eigener ``query_id`` (die gleiche
``query_id`` wie die normale Suche bricht diese ab, Fehler 1600).

Die Proben starten erst mit der ersten Seite der normalen Suche, laufen in einer eigenen Spur
(höchstens zwei Anfragen gleichzeitig, die normale Suche behält ihre Plätze je Verbindung) und
erreichen die Oberfläche nur über ``submit`` im GUI-Thread. Ergebnisse einer früheren Suche
oder eines geänderten Textes werden verworfen.

Anzeige (Entscheidung 02.12.): kein Band über der Liste. In „Gesucht wird“ wechselt
das Wort zu ``typo`` mit dem Satz als Tooltip; im Menü am Wort stehen Satz, Notizen unter
„Gemeint“ und die Aktion „Wie getippt nehmen“; ohne Treffer bietet der leere Bereich dasselbe an.
"""
from time import perf_counter

from PySide6.QtCore import QObject


class SearchTypedTexts(QObject):
    pass


MAX_WORDS = 3
PROBE_REQUESTS = 2  # gleichzeitige Anfragen aller Proben (von 4 Plätzen je NAS, api/transport.py)
def offer_action():
    return SearchTypedTexts.tr("Use as typed")

def finds():
    return SearchTypedTexts.tr("finds files")

def finds_nothing():
    return SearchTypedTexts.tr("finds nothing")



def offer_sentence(typed, fix):
    return SearchTypedTexts.tr("“%1” finds files, “%2” finds none.").replace("%2", str(fix)).replace("%1", str(typed))


def probe_queries(query, start, end, typed, word):
    """``(Getipptes, Korrektur)`` als ``NasQuery``: das Wort an seiner Stelle ohne ähnliche Begriffe
    und ohne „mitsuchen“; übrige Wörter samt Begriffen, Suchbereich und Suchfilter unverändert."""
    from dataclasses import replace

    keys = {word.casefold(), typed.casefold()}
    terms = tuple((key, values) for key, values in query.word_terms if key.casefold() not in keys)
    text = query.text
    typed_query = replace(query, text=text[:start] + typed + text[end:], word_terms=terms)
    fix_query = replace(query, word_terms=terms)
    return typed_query, fix_query


def run_probe(service, query, cancelled, gate=None):
    """Eine Probe: Suche mit ``size=1`` und eigener ``query_id``. ``liefert`` heißt: mindestens ein
    gelieferter Treffer in einem Konto. Fehlt ein Konto und liefert keines, ist das Ergebnis unklar
    (Fehler). ``gate`` begrenzt die gleichzeitigen Anfragen aller Proben."""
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
    """Je Wort zwei Proben gleichzeitig (Getipptes, Korrektur), Wörter nacheinander."""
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
                except Exception as error:  # Probe: jeder Fehler heißt „kein Angebot“, nie eine Meldung
                    outcome[kind] = dict(fehler=type(error).__name__)
        results.append(outcome)
        if cancelled.is_set():
            raise UserCancelled()
    return results


class TypedOffers:
    """Mixin für ``RelatedFlow`` (nach ``MeantWords``): Proben, Angebot, „Wie getippt nehmen“."""

    typed_probes_enabled = True  # Testlauf ``echt_wie_getippt``: Vergleichssuche ohne Proben

    def typed_state(self):
        state = self.__dict__.get('_typed_state')
        if state is None:
            state = self._typed_state = dict(pending=None, offers=None, task=None, log=[], runs=0)
        return state

    def typed_probe_runs(self):
        """Zahl der gestarteten Probenläufe (das Protokoll behält nur die letzten 50)."""
        return self.typed_state()['runs']

    def typed_probe_log(self):
        """Je Suchstart mit Proben: Wörter, Proben (``query_id``, Dauer), Ergebnis (nur im Speicher)."""
        return self.typed_state()['log']

    # Suchstart und erste Seite -------------------------------------------------
    def typed_candidates(self, text):
        """Von selbst ersetzte Wörter (Regel C), die noch ersetzt im Feld stehen: höchstens drei,
        in der Reihenfolge des Feldes ``[(Anfang, Ende, getippt, Wort)]``."""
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
        """Neue Suche: Angebot und laufende Proben verwerfen, Wörter für die Proben merken."""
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
        """Erste Seite der normalen Suche ist da: Proben einmal je Suchstart starten."""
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
                continue  # Text passt nicht (mehr) zur Anfrage: dieses Wort nicht prüfen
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
        """Im GUI-Thread (``submit``): Angebot nur, wenn das Getippte liefert und die Korrektur nicht."""
        state = self.typed_state()
        entry['proben'] = [dict(getippt=result.get('getippt', {}), korrektur=result.get('korrektur', {}))
                           for result in results]
        if entry['ergebnis'] is not None:
            return  # schon verworfen (neue Suche) oder abgebrochen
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

    # Anzeige -----------------------------------------------------------------
    def typed_offer(self, typed):
        """Angebot für das getippte Wort (``{typed, fix, sentence}``) oder ``None``. Gilt nur, solange
        der Text der Suche im Feld steht (neue Suche oder geänderter Text: weg)."""
        offers = self.typed_state().get('offers')
        if not offers or not typed:
            return None
        if self.controls.search_input.text().strip() != offers['text']:
            return None
        offer = offers['words'].get(typed.casefold())
        if offer is None:
            return None
        # Nur, solange das Wort noch ersetzt im Feld steht.
        if not any(value.casefold() == offer['typed'].casefold() for value in self.replaced_map().values()):
            return None
        return offer

    def typed_offers(self):
        """Angebote in der Reihenfolge des Feldes: ``[(getippt, Satz)]``."""
        offers = self.typed_state().get('offers')
        if not offers:
            return []
        result = []
        for _, typed in sorted(self.replaced_map().items()):
            offer = self.typed_offer(typed)
            if offer is not None:
                result.append((offer['typed'], offer['sentence']))
        return result

    # „Wie getippt nehmen“ ----------------------------------------------------
    def take_as_typed(self, typed):
        """Wort im Feld wird das Getippte (ohne Markierung), kommt in die eigenen Wörter, neue Suche
        (Abnahme S-c, Punkt 6). Gleiche Wirkung aus Menü und leerem Bereich."""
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
