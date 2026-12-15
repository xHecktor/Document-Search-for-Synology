"""Abnahme S-d: Testlauf-Aktionen für Plan 0490 „Schreibweisen im Dateinamen“ (Entwurf suchwoerter-0452f).

``wiederholung_1600`` ruft ``DocumentService.search`` mit einem gestellten Client (keine NAS),
``schreibweisen_varianten`` prüft Wörter und Varianten ohne Fenster, ``schreibweisen`` arbeitet wie
Plan 0480 mit erzeugtem Wörterbuch und einem gestellten Suchdienst, der je Bedingung auf
``SYNOMDSearchFileName`` Treffer liefert (keine Anfrage an die NAS, keine Spuren in den
Einstellungen des Anwenders). ``echt_schreibweisen`` sucht an der NAS (nur lesend).
"""
import threading
from contextlib import contextmanager
from dataclasses import replace
from time import perf_counter

from .testlauf_echter_weg import _picture, _wait
from .testlauf_suchwoerter import PagedSearch, finish, meant_session
from .testlauf_wait import wait_ms
from .testlauf_wie_getippt import PAGE_SLOT_WAIT_MS, _TimedEvents, page_slot_waits, split_1600

FIELD = 'SYNOMDSearchFileName'
SECTION_TITLE = 'Schreibweisen im Dateinamen'
SCOPE_NOTE = 'Schreibweisen im Dateinamen'
EMPTY_CASES = ('leer_waehrend_variantensuche', 'leer_ohne_schreibweise')
SPELLING_CASES = ('abschnitt', 'anfragen', 'nur_ein_wort', 'doppelt', 'wird_gesucht', 'nur_schreibweise',
                  *EMPTY_CASES, 'trefferfilter', 'andere_sortierung', 'keine', 'einstellung_aus', 'nur_inhalt', 'text_geaendert',
                  'kein_neues_suchen', 'zaehlung_zeitlimit', 'fehler')
REPEAT_CASES = ('zeitueberschreitung', 'code_1600')
AFTER_ACTIONS = ('blaettern', 'sortieren', 'trefferfilter')
SORTINGS = {'relevanz': 5, 'datum': 4, 'name': 0, 'groesse': 3, 'typ': 1}


# wiederholung_1600 -----------------------------------------------------------------
class _NoWait(threading.Event):
    """Wartezeiten der Wiederholung sofort vorbei (festgehalten in ``delays``)."""

    def __init__(self):
        super().__init__()
        self.delays = []

    def wait(self, timeout=None):
        self.delays.append(timeout)
        return self.is_set()


class _RepeatClient:
    """Gestellter Client: die ersten ``failures`` Anfragen scheitern (Zeitüberschreitung oder 1600)."""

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
            if self.case == 'zeitueberschreitung':
                raise TransportError('Zeitüberschreitung (gestellt)', retryable=True, kind='timeout')
            raise ApiError(1600)
        return SearchPage((), 0, options.get('offset') or 0, options.get('size') or 1)


def repeat_step(runner, step):
    """``wiederholung_1600`` (Abnahme S-d, Punkt 1): nach Zeitüberschreitung oder 1600 sendet jede
    Wiederholung ``query_serial`` + 1 bei gleicher ``query_id``. ``DocumentService.search`` mit gestelltem
    Client und Sitzung, ohne Wartezeit; keine Anfrage an die NAS."""
    from types import SimpleNamespace

    from .search.service import DocumentService

    case = step['fall']
    failures = 1 if case == 'zeitueberschreitung' else step.get('erfolg_nach_versuch', 1)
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
                           query_id='testlauf-0490', query_serial=7)
    serials = [request['query_serial'] for request in client.requests]
    ids = [request['query_id'] for request in client.requests]
    values = dict(fall=case, anfragen=len(client.requests), serials=serials, query_ids=ids,
                  serials_steigen=all(b == a + 1 for a, b in zip(serials, serials[1:])) and len(serials) > 1,
                  query_id_gleich=len(set(ids)) == 1, erfolg_nach_versuch=len(client.requests) - 1,
                  wartezeiten_s=event.delays)
    for key in ('serials_steigen', 'query_id_gleich', 'erfolg_nach_versuch'):
        if key in step and values[key] != step[key]:
            problems.append(f'{key} {values[key]} statt {step[key]}')
    if problems:
        raise AssertionError('; '.join(problems) + f': {values}')
    return values


# schreibweisen_varianten ----------------------------------------------------------------
def variants_step(runner, step):
    """``schreibweisen_varianten`` (Abnahme S-d, Punkte 2 und 3): Wörter eines Suchtextes oder
    Varianten eines Wortes (ohne Fenster, ohne NAS)."""
    from .search.name_spellings import spelling_variants, spelling_words

    problems = []
    values = {}
    if 'suche' in step:
        words = spelling_words(step['suche'])
        values.update(suche=step['suche'], woerter=words)
        if words != step['woerter']:
            problems.append(f'Wörter {words} statt {step["woerter"]}')
    if 'wort' in step:
        variants = spelling_variants(step['wort'])
        missing = [value for value in step.get('enthaelt', []) if value not in variants]
        wrong = [value for value in step.get('enthaelt_nicht', []) if value in variants]
        values.update(wort=step['wort'], varianten=len(variants), fehlt=missing, falsch=wrong)
        if missing:
            problems.append(f'Varianten fehlen: {missing}')
        if wrong:
            problems.append(f'Unerwartete Varianten: {wrong}')
    if problems:
        raise AssertionError('; '.join(problems) + f': {values}')
    return values


# schreibweisen ------------------------------------------------------------------------------
class SpellingSearch(PagedSearch):
    """Gestellter Dienst für S-d: die normale Suche liefert ``normal`` Treffer; eine Suche mit
    Bedingung auf ``SYNOMDSearchFileName`` liefert je Variante aus ``variants`` (``{Variante: Zahl}``)
    so viele Dateien, deren Name die Variante enthält; die ersten ``already`` davon sind Dateien der
    normalen Suche. ``Indicate`` mit Feldangabe zählt beides ohne Doppelte. ``release`` kann auch
    die erste Seite anhalten."""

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
                    path = f'/erfunden/{number}.pdf'  # dieselbe Datei wie Treffer ``number`` der normalen Suche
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
            record = dict(suchtext=keyword, offset=offset, query_id=options.get('query_id'), beginn=perf_counter())
            while offset == 0 and not self.release.wait(.02):
                if event is not None and event.is_set():
                    raise UserCancelled()
            result = super().search(keyword, mode, offset, event, **options)
            record['ende'] = perf_counter()
            with self.lock:
                self.pages.append(record)
            return result
        record = dict(suchtext=keyword, query_id=options.get('query_id'), size=options.get('size'),
                      feld=clause['field'], wert=clause['value'], beginn=perf_counter(), konto=self.name)
        with self.lock:
            self.spelling_requests.append(record)
        if self.delay_ms and event is not None and event.wait(self.delay_ms / 1000):
            raise UserCancelled()
        if self.raises:
            record.update(fehler=self.raises, ende=perf_counter())
            raise ApiError(int(''.join(ch for ch in self.raises if ch.isdigit()) or 1001))
        hits = tuple(self.variant_hits(clause['value']))
        record.update(treffer=len(hits), ende=perf_counter())
        return SearchResults(SearchPage(hits, len(hits), 0, options.get('size') or 100), (None,) * len(hits),
                             keyword, mode)

    def indicate(self, query, event):
        from .errors import TransportError, UserCancelled
        from .search.counts import NativeCounts

        text = query.search_text
        with_field = FIELD in text
        self.counts.append(dict(mit_feld=with_field, beginn=perf_counter()))
        if with_field:
            if self.delay_ms and event is not None and event.wait(self.delay_ms / 1000):
                raise UserCancelled()
            if self.count_raises:
                raise TransportError(self.count_raises + ' (gestellt)', retryable=True, kind='timeout')
            return NativeCounts(self.normal + sum(self.variants.values()) - self.already, 0, 0, 0, 0)
        return super().indicate(query, event)


def _account(identifier, name):
    from types import SimpleNamespace

    return SimpleNamespace(id=identifier, name=name, username='testlauf', color='grau',
                           dsm_url='https://nas.testlauf.invalid', account_disabled=False)


@contextmanager
def spelling_session(runner, step):
    """Wie ``meant_session`` (Plan 0480), dazu der gestellte Dienst für die Variantensuche, die
    Einstellung aus dem Schritt (nur im Speicher), Sortierung und Suchbereich; danach alles zurück.
    Fall ``anfragen`` sucht über zwei gestellte Konten (``je_konto``)."""
    from PySide6.QtCore import Qt

    from .search.account_search import AccountSearch
    from .testlauf_runde_0460g import _stage_search

    window = runner.window
    options = dict(normal=step.get('normal', 0), variants=step.get('varianten', {}),
                   already=step.get('schon_normal', 0), delay_ms=step.get('varianten_dauer_ms', 0),
                   raises=step.get('variantensuche_wirft', ''), count_raises=step.get('zaehlung_mit_feld_wirft', ''))
    with meant_session(runner, hits=options['normal']) as session:
        flow, related = session['flow'], session['related']
        runtime = flow.runtime
        real = session['staged'].real
        staged = SpellingSearch(real, name='Konto 1', **options)
        _stage_search(runtime, staged)
        services = [staged]
        if step.get('je_konto'):
            second = SpellingSearch(real, name='Konto 2', **dict(options, normal=0))
            services.append(second)
            accounts = AccountSearch(((_account('sd-1', 'Konto 1'), staged), (_account('sd-2', 'Konto 2'), second)))
            runtime.account_search = accounts
            runtime.prepare_account_search = lambda **_: setattr(runtime, 'account_search', accounts)
        # Plan 0490 prüft S-d allein; S-e (Plan 0520) nur, wenn der Schritt es verlangt.
        runtime.config = replace(runtime.config, name_spellings=step.get('einstellung', True),
                                 content_spellings=step.get('inhalt_einstellung', False))
        table = window.table
        saved_sort = (window.proxy.inner.sortColumn(), table.horizontalHeader().sortIndicatorOrder())
        mode = window.mode
        saved_mode = mode.currentIndex()
        if step.get('suchbereich') == 'inhalt':
            mode.setCurrentIndex(mode.findData('content'))
        sort = SORTINGS.get(step.get('sortierung', 'relevanz'), 5)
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
    """Text tippen, mit Enter suchen; warten, bis die erste Seite da ist, die Suche steht, die
    Variantensuche fertig ist und die Zählung nicht mehr läuft."""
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
        _wait(lambda: len(staged.pages) > pages and related.name_spelling_state()['status'] != 'wartet', 10,
              'Die erste Seite der gestellten Suche kommt nicht.')
        return None, started
    _wait(lambda: len(staged.pages) > pages and not flow.search_running(), 10, 'Die gestellte Suche endet nicht.')
    entry = None
    if related.name_spelling_state()['plan']:
        _wait(lambda: related.name_spelling_state()['runs'] > before, 10, 'Die Variantensuche startet nicht.')
        entry = related.name_spelling_state()['log'][-1]
        _wait(lambda: entry['ergebnis'] is not None, 10, 'Die Variantensuche endet nicht.')
        _wait(lambda: flow.search_progress.count_state != 'pending', 10, 'Die Zählung endet nicht.')
    wait_ms(80)
    return entry, started


def headers(window):
    proxy = window.proxy
    return [proxy.entries[row] for row in proxy.header_positions]


def filter_counts(window):
    """Trefferfilter „Schreibweise“: ``{Schlüssel: Zahl}`` (ohne Gruppenzeilen) oder ``None`` (kein Abschnitt)."""
    panel = window.filters
    if panel.spelling_section.isHidden():
        return None
    return panel.spelling_filters.counts_by_key()


def planned_filter_counts(counts):
    """``trefferfilter`` eines Plans (deutsche Zeilennamen) als ``{Schlüssel: Zahl}``."""
    from .ui.spelling_filters import keys_for_labels

    if counts is None:
        return None
    return dict(zip(keys_for_labels(list(counts)), counts.values()))


def set_checks(window, labels):
    """Haken genau bei diesen Zeilen (deutsche Namen wie im Plan, z. B. „wie gesucht“, „getrennt“)."""
    from .ui.spelling_filters import keys_for_labels

    window.filters.spelling_filters.set_checked_keys(keys_for_labels(labels))
    wait_ms(50)


def state_values(session, step):
    """Gemeinsame Werte nach der Suche."""
    window, related = session['window'], session['related']
    proxy = window.proxy
    rows = window.model.rows
    heads = headers(window)
    hint = window.name_spelling_hint
    empty = window.connection_notice.empty
    presentation = window.count_presentation()
    title = ''
    if 'schreibweisen' in heads:
        row = proxy.header_positions[heads.index('schreibweisen')]
        title = proxy.index(row, 0).data().split('    ')[0]
    bar = window.search_bar
    active = window.search_state.active
    query = active.query if active is not None else window.prepared_query()
    spelling_scope = related.spellings_scope(query.text, query.mode, query.exact_terms)
    return dict(
        tippen=step['tippen'], normal=sum(not hit.spelling for hit, _ in rows),
        schreibweisen=sum(bool(hit.spelling) for hit, _ in rows), abschnitte=heads,
        abschnitt='schreibweisen' in heads, abschnitt_erst=bool(heads) and heads[0] == 'schreibweisen',
        abschnitt_titel=title, abschnitt_zahl=proxy.filtered_counts.get('schreibweisen', 0) if heads else 0,
        # Auftrag 44 Runde 2 (5): Schreibweisen stehen im vollen Umfang (Tooltip), nicht mehr in der Zeile.
        zeile=bar.word_scope_full, zeile_mit=spelling_scope in {"name", "both"},
        zeile_schreibweisen=spelling_scope,
        trefferfilter=filter_counts(window), zaehlung=presentation.native_file,
        fusszeile=presentation.summary(), mindestzahl=presentation.native_minimum or presentation.native_lower_bound is not None,
        hinweis=hint.text() if hint.isVisible() else '',
        meinten_sie=bool(getattr(window.meant_notice, 'key', None)),
        leerzustand=window.connection_notice.body_stack.currentWidget() is window.connection_notice.empty_scroll,
        leer_text=empty.text.text() if empty.text.isVisible() else '',
        leer_grund=empty.text.property("emptyReason"),
        angezeigt=proxy.visible_hits, anfragen_varianten=sum(len(item.spelling_requests) for item in session['services']),
        sortierung=proxy.inner.sortColumn())


def compare(values, step, keys, problems):
    states = {
        "fusszeile_waehrenddessen": ("wird gezählt …", "zaehlung_ausstehend"),
        "leer_titel_waehrenddessen": ("Suche läuft", "leer_sucht_waehrenddessen"),
        "leer_text_waehrenddessen": ("Schreibweisen im Dateinamen werden gesucht …", "leer_sucht_waehrenddessen"),
    }
    for key in keys:
        if key in states and step.get(key) == states[key][0]:
            if not values.get(states[key][1]):
                problems.append(f"{key}: {values.get(key)!r} statt {step[key]!r}")
            continue
        if key == "leer_text" and step.get(key) == "Keine Dokumente gefunden. Suchtext ändern oder Suchfilter lockern.":
            if values["leer_grund"] != "no_results" or not values["leer_text"]:
                problems.append(f"Leerzustand ohne Treffer: {values['leer_text']!r}")
            continue
        if key in {"abschnitt_titel", "hinweis"} and key in step and isinstance(step[key], str):
            actual = values.get(key, "")
            if bool(actual) != bool(step[key]):
                problems.append(f"{key}: {actual!r} statt {step[key]!r}")
            continue
        if key == 'trefferfilter_waehrenddessen' and key in step and step[key] == 'wird gesucht …':
            if not values.get('trefferfilter_wartet'):
                problems.append('Abschnitt Schreibweise zeigt keinen laufenden Abruf.')
            continue
        if key == 'trefferfilter' and key in step:
            if values.get(key) != planned_filter_counts(step[key]):
                problems.append(f'{key} {values.get(key)!r} statt {step[key]!r}')
            continue
        if key in step and values.get(key) != step[key]:
            problems.append(f'{key} {values.get(key)!r} statt {step[key]!r}')


def spellings_step(runner, step):
    """``schreibweisen`` (Abnahme S-d, Punkte 4 bis 10): je ``fall`` eine Suche mit gestelltem Dienst."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    case = step['fall']
    problems = []
    names = {'ui_stall', 'name_spellings', 'search_request', 'task_start'}
    with _TimedEvents(names) as events, spelling_session(runner, step) as session:
        window, flow, related, staged = session['window'], session['flow'], session['related'], session['staged']
        extra = {}
        if case == 'wird_gesucht':
            entry, extra = running_view(session, step)
        elif case in EMPTY_CASES:
            entry, extra = empty_running_view(session, step)
        elif case == 'text_geaendert':
            entry, _ = search_and_settle(session, step['tippen'], wait_spellings=False)
            _wait(lambda: related.name_spelling_state()['status'] == 'läuft', 5, 'Die Variantensuche läuft nicht.')
            entry = related.name_spelling_state()['log'][-1]
            session['field'].setCursorPosition(len(session['field'].text()))
            QTest.keyClicks(session['field'], step['waehrenddessen_tippen'])
            _wait(lambda: entry['ergebnis'] is not None, 10, 'Die Variantensuche endet nicht.')
            wait_ms(80)
            extra['verworfen'] = entry['ergebnis'] == 'text_geaendert' and not any(
                hit.spelling for hit, _ in window.model.rows)
        else:
            entry, _ = search_and_settle(session, step['tippen'])
        values = state_values(session, step)
        values.update(extra, fall=case, ergebnis=(entry or {}).get('ergebnis'))
        requests = [item for service in session['services'] for item in service.spelling_requests]
        normal_ids = {page['query_id'] for page in staged.pages}
        first_page_end = min((page['ende'] for page in staged.pages if page['offset'] == 0), default=None)
        values.update(
            anfragen=[dict(suchwort=item['suchtext'], size=item['size'], feld=item['feld'], konto=item['konto'])
                      for item in requests],
            anfragen_size=sorted({item['size'] for item in requests})[0] if requests else None,
            bedingung_feld=requests[0]['feld'] if requests else None,
            suchwort_der_variantensuche=next((item['suchtext'] for item in requests
                                              if set(step.get('varianten', {})) & set(item['wert'].strip('()').split(' OR '))),
                                             requests[0]['suchtext'] if requests else None),
            eigene_query_id=bool(requests) and not ({item['query_id'] for item in requests} & normal_ids),
            start_nach_erster_seite=bool(requests) and first_page_end is not None
            and all(item['beginn'] >= first_page_end for item in requests),
            je_konto=len({item['konto'] for item in requests}) == len(session['services']) if requests else False,
            zaehlung_mit_feld=[count['mit_feld'] for count in staged.counts])
        if case == 'doppelt':
            values['schon_normal'] = (entry or {}).get('schon_normal')
        if case == 'trefferfilter':
            set_checks(window, step['haken'])
            values['angezeigt'] = window.proxy.visible_hits
            set_checks(window, step['haken_danach'])
            values['angezeigt_danach'] = window.proxy.visible_hits
            set_checks(window, ())
        if case == 'andere_sortierung':
            window.table.sortByColumn(-1, Qt.SortOrder.AscendingOrder)
            wait_ms(50)
            heads = headers(window)
            values['zurueck_relevanz'] = bool(heads) and heads[0] == 'schreibweisen'
            values['abschnitt_erst'] = values['zurueck_relevanz']
        if case == 'kein_neues_suchen':
            values['weitere_variantensuchen'] = after_actions(session, step)
        if case == 'zaehlung_zeitlimit':
            # Abnahme S-e, Punkt 9: keine Zählung mit Feldangabe mehr; Indicate normal plus neue Dateien,
            # „mindestens“ nur, wenn eine Variantensuche 100 Treffer geliefert hat (Plan 0490 anpassen).
            values['zaehlung_normal'] = staged.normal
            values['mindestens'] = values['mindestzahl']
            if any(values['zaehlung_mit_feld']):
                problems.append(f'Zählung mit Feldangabe gesendet: {values["zaehlung_mit_feld"]}')
        if case == 'fehler':
            values['meldung'] = bool(flow.search_progress.universal_error)
            values['protokoll'] = any(record.get('event') == 'name_spellings' and record.get('state') == 'error'
                                      for record in events.records)
            if not values['protokoll']:
                problems.append('Grund des Fehlers fehlt im Protokoll (name_spellings, state error)')
        if step.get('bild'):
            values['bild'] = _picture(runner, window, f'schreibweisen-{case}')
    checks(values, step, case, problems)
    return finish(values, problems, events)


def checks(values, step, case, problems):
    """Planwerte gegen die gemessenen Werte."""
    compare(values, step, ('abschnitt_erst', 'abschnitt_titel', 'abschnitt_zahl', 'trefferfilter', 'zaehlung',
                           'anfragen_size', 'bedingung_feld', 'suchwort_der_variantensuche', 'eigene_query_id',
                           'start_nach_erster_seite', 'je_konto', 'schon_normal', 'hinweis', 'meinten_sie',
                           'leerzustand', 'angezeigt', 'angezeigt_danach', 'zurueck_relevanz', 'anfragen_varianten',
                           'verworfen', 'weitere_variantensuchen', 'zaehlung_normal', 'meldung',
                           'trefferfilter_waehrenddessen', 'fusszeile_waehrenddessen', 'auswahl_bleibt',
                           'leer_titel_waehrenddessen', 'leer_text_waehrenddessen', 'meinten_sie_waehrenddessen',
                           'leer_text'), problems)
    if case in EMPTY_CASES and not values['leer_laed_vor_erster_seite']:
        problems.append(f'Vor der ersten Seite: {values["leer_text_vor_erster_seite"]!r}'
                        ' statt „Ergebnisse werden geladen …“')
    expected_normal = step.get('normal', 0) if case != 'kein_neues_suchen' else None
    if expected_normal is not None and values['normal'] != expected_normal:
        problems.append(f'normal {values["normal"]} statt {expected_normal}')
    spellings = {
        "Schreibweisen im Dateinamen": "name",
        "Schreibweisen im Inhalt": "content",
        "Schreibweisen im Dateinamen und im Inhalt": "both",
    }
    wanted = spellings.get(step.get("zeile"))
    if wanted is not None and wanted != values["zeile_schreibweisen"]:
        problems.append(f'Zeile ohne „{step["zeile"]}“: {values["zeile"]}')
    if step.get('zeile_ohne') and values['zeile_mit']:
        problems.append(f'Zeile nennt die Schreibweisen: {values["zeile"]}')
    if 'abschnitt' in step and values['abschnitt'] != step['abschnitt']:
        problems.append(f'abschnitt {values["abschnitt"]} statt {step["abschnitt"]}')
    if 'abschnitte' in step and bool(values['abschnitte']) != step['abschnitte']:
        problems.append(f'Abschnitte {values["abschnitte"]} statt {step["abschnitte"]}')
    if 'trefferfilter_abschnitt' in step and (values['trefferfilter'] is not None) != step['trefferfilter_abschnitt']:
        problems.append(f'Trefferfilter-Abschnitt {values["trefferfilter"]} statt {step["trefferfilter_abschnitt"]}')


def running_view(session, step):
    """Fall ``wird_gesucht``: während die Variantensuche läuft Trefferfilter und Fußzeile; Auswahl
    vorher wählen; danach Auswahl und Lage im Bild vergleichen (Legende 5)."""
    from PySide6.QtCore import QItemSelectionModel

    window, related = session['window'], session['related']
    entry, _ = search_and_settle(session, step['tippen'], wait_spellings=False)
    _wait(lambda: related.name_spelling_state()['status'] == 'läuft', 5, 'Die Variantensuche läuft nicht.')
    panel = window.filters
    presentation = window.count_presentation()
    summary = presentation.summary()
    during = dict(trefferfilter_wartet=(panel.spelling_section.isVisible() and not panel.spelling_section.body.isVisible()),
                  trefferfilter_waehrenddessen=panel.spelling_section.summary_label.text()
                  if hasattr(panel.spelling_section, 'summary_label') and not panel.spelling_section.isHidden() else '',
                  fusszeile_waehrenddessen=summary,
                  zaehlung_ausstehend=presentation.counting or presentation.native_lower_bound is not None)
    table = window.table
    index = window.proxy.index(min(2, window.proxy.rowCount() - 1), 0)
    table.setCurrentIndex(index)
    table.selectionModel().select(index, QItemSelectionModel.SelectionFlag.ClearAndSelect
                                  | QItemSelectionModel.SelectionFlag.Rows)
    chosen = window.proxy.mapToSource(index).row() if hasattr(window.proxy, 'mapToSource') else None
    top = table.visualRect(index).top()
    entry = related.name_spelling_state()['log'][-1]
    _wait(lambda: entry['ergebnis'] is not None, 10, 'Die Variantensuche endet nicht.')
    _wait(lambda: window.search_flow_part.search_progress.count_state != 'pending', 10, 'Die Zählung endet nicht.')
    wait_ms(80)
    current = table.currentIndex()
    same = current.isValid() and window.proxy.mapToSource(current).row() == chosen
    after = table.visualRect(current).top() if current.isValid() else None
    bar = table.verticalScrollBar()
    # Passt die Liste ganz ins Bild, kann sie nicht weiter blättern: dann gilt „so weit wie möglich“.
    limited = after is not None and after > top and bar.value() == bar.maximum()
    place = not table.isVisible() or (after is not None and (abs(after - top) <= 1 or limited))
    during['auswahl_bleibt'] = bool(same and place)
    during['auswahl_lage_px'] = (top, after)
    during['bildlage_begrenzt'] = limited
    return entry, during


def empty_running_view(session, step):
    """Den leeren Bereich vor der ersten Seite und während der Variantensuche prüfen."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from .search.name_spellings import spelling_words

    window, flow, related = session['window'], session['flow'], session['related']
    # Ein gestellter, mehrdeutiger Wortbefund macht das Folgeangebot prüfbar.
    word = next(iter(spelling_words(step['tippen'])), None)
    if word is not None:
        related.word_results()[related.word_key(word)] = dict(candidates=(word + 'e', word + 'en'), unique=False)
    empty = window.connection_notice.empty
    field, services = session['field'], session['services']
    for service in services:
        service.release.clear()
    try:
        field.clear()
        field.setText(step['tippen'])
        QTest.keyClick(field, Qt.Key.Key_Return)
        _wait(lambda: flow.search_progress.loading and flow.search_progress.last_results is None, 5,
              'Die erste Seite wird nicht abgerufen.')
        before = empty.text.text() if empty.text.isVisible() else ''
        loading_before = bool(before) and empty.text.property("emptyReason") == "loading"
    finally:
        for service in services:
            service.release.set()
    state = related.name_spelling_state()
    _wait(lambda: state['status'] == 'läuft', 5, 'Die Variantensuche läuft nicht.')
    during = dict(leer_text_vor_erster_seite=before,
                  leer_laed_vor_erster_seite=loading_before,
                  leer_sucht_waehrenddessen=empty.text.isVisible() and empty.title.isVisible()
                  and empty.text.property("emptyReason") == "spellings",
                  leer_titel_waehrenddessen=empty.title.text() if empty.title.isVisible() else '',
                  leer_text_waehrenddessen=empty.text.text() if empty.text.isVisible() else '',
                  meinten_sie_waehrenddessen=empty.isVisible() and bool(window.meant_notice.texts()['leer']))
    entry = state['log'][-1]
    _wait(lambda: entry['ergebnis'] is not None, 10, 'Die Variantensuche endet nicht.')
    _wait(lambda: flow.search_progress.count_state != 'pending', 10, 'Die Zählung endet nicht.')
    return entry, during


def after_actions(session, step):
    """Fall ``kein_neues_suchen``: Blättern, Sortieren, Trefferfilter lösen keine Variantensuche aus."""
    from PySide6.QtCore import Qt

    window, flow = session['window'], session['flow']
    before = sum(len(item.spelling_requests) for item in session['services'])
    for action in step.get('danach', []):
        if action == 'blaettern':
            if window.more_button.isEnabled():
                window.more_button.click()
            _wait(lambda: not flow.search_running(), 10, 'Das Nachladen endet nicht.')
        elif action == 'sortieren':
            window.table.sortByColumn(0, Qt.SortOrder.AscendingOrder)
            wait_ms(50)
            window.table.sortByColumn(-1, Qt.SortOrder.AscendingOrder)
        elif action == 'trefferfilter':
            set_checks(window, ('wie gesucht',))
            set_checks(window, ())
        wait_ms(100)
    wait_ms(200)
    return sum(len(item.spelling_requests) for item in session['services']) - before


# echt_schreibweisen -----------------------------------------------------------------------
COMPARISON_WAIT_S = 60  # Runde S-d1: höchstens so lange auf das Ende des Vergleichslaufs warten
HOLDER_REPORT_MS = 100  # Runde S-d1: ab dieser Wartezeit einer Seite die Halter der Plätze nennen


class SlotHolders:
    """Runde S-d1: hält fest, welche Anfrage (``REQUEST`` des Auftrags) wann einen der Plätze je NAS
    hält. Ändert die App nicht: ``HttpsTransport.request_slot`` wird nur für die Dauer des Schritts
    umhüllt und danach zurückgesetzt."""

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
                item = dict(request=REQUEST.get(), beginn=perf_counter(), ende=None)
                holds.append(item)
                try:
                    yield
                finally:
                    item['ende'] = perf_counter()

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
    """Anfragen des Vergleichslaufs, die noch laufen: Aufträge mit ``task_start`` vor ``mark`` ohne
    ``task_finish``, dazu Plätze, die vor ``until`` (Ende des Vergleichslaufs) belegt und noch nicht
    frei sind. Je Anfrage Nummer und Art."""
    records = list(records)
    started = _task_kinds(records[:mark])
    kinds = _task_kinds(records)
    finished = {record.get('request') for record in records if record.get('event') == 'task_finish'}
    running = {request: kind for request, kind in started.items() if request not in finished}
    for hold in list(holds):
        if hold['ende'] is None and hold['beginn'] <= until:
            running.setdefault(hold['request'], kinds.get(hold['request']))
    return [dict(nummer=request, art=kind or 'ohne Auftrag') for request, kind in running.items()]


def wait_for_comparison(records, mark, holds, until, seconds=COMPARISON_WAIT_S):
    """Runde S-d1 (1): wartet, bis alle Anfragen des Vergleichslaufs beendet sind, höchstens
    ``seconds``. Ergebnis: Wartezeit in ms, noch offene Anfragen und Grund (leer, wenn alle beendet)."""
    started = perf_counter()
    while True:
        running = comparison_open(records, mark, holds, until)
        if not running or perf_counter() - started >= seconds:
            break
        wait_ms(20)
    elapsed = round((perf_counter() - started) * 1000)
    reason = ''
    if running:
        names = ', '.join(f'{item["nummer"]} ({item["art"]})' for item in running)
        reason = f'Nach {seconds} s liefen noch Anfragen des Vergleichslaufs: {names}.'
    return elapsed, running, reason


def slot_holders(records, holds, pages, comparison=(), threshold=HOLDER_REPORT_MS):
    """Runde S-d1 (2): je Seite des Nachladens, die länger als ``threshold`` ms auf einen Platz
    wartete, die Anfragen, die in dieser Zeit Plätze hielten (Nummer, Art; aus dem Vergleichslauf
    oder nicht)."""
    records = list(records)
    kinds = _task_kinds(records)
    comparison = set(comparison)
    result = []
    for page in pages:
        if page['wartezeit_ms'] <= threshold:
            continue
        windows = [(record['zeit'] - float(record.get('elapsed_ms') or 0) / 1000, record['zeit'])
                   for record in records
                   if record.get('event') == 'nas_slot_wait' and record.get('request') == page['request']
                   and record.get('zeit') is not None]
        holders = {}
        for hold in list(holds):
            if hold['request'] == page['request']:
                continue
            if any(hold['beginn'] < stop and (hold['ende'] is None or hold['ende'] > start) for start, stop in windows):
                holders.setdefault(hold['request'], dict(nummer=hold['request'], art=kinds.get(hold['request']) or 'ohne Auftrag',
                                                         vergleichslauf=hold['request'] in comparison))
        result.append(dict(seite=page['request'], wartezeit_ms=page['wartezeit_ms'], halter=list(holders.values())))
    return result


def _holder_text(item):
    return ', '.join(f'{holder["nummer"]} ({holder["art"]}{", Vergleichslauf" if holder["vergleichslauf"] else ""})'
                     for holder in item['halter']) or 'keine erfasst'


def real_step(runner, step):
    """``echt_schreibweisen`` (Abnahme S-d, echter Weg): Suche und Variantensuchen an der NAS (nur
    lesend). Datei über die Schreibweise, Satz über der Liste, kein Fehler 1600, erster Abschnitt
    höchstens ``hoechstens_ms_nach_erster_seite`` nach der ersten Seite; bei ``hauptsuche_unveraendert``
    Vergleich der ersten Seite ohne Variantensuche, Zählung mit Feldangabe, Wartezeit je Seite.
    Runde S-d1: vor dem gemessenen Lauf warten, bis alle Anfragen des Vergleichslaufs beendet sind
    (höchstens ``COMPARISON_WAIT_S``, sonst Grund im Bericht); wartet eine Seite des Nachladens länger
    als ``HOLDER_REPORT_MS`` auf einen Platz, nennt der Bericht die Anfragen, die die Plätze hielten.
    Runde S-d3: Die Zählung mit Feldangabe muss die geladenen Dateien der Hauptsuche abdecken."""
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
    comparison = dict(wartezeit_ms=None, offen=[], grund='', anfragen=[])

    def run(spellings):
        related.name_spellings_enabled = spellings
        _wait(lambda: not flow.search_running(), 60, 'Suche aus dem Schritt davor läuft noch.')
        field.clear()
        field.setText(step['tippen'])
        before = related.name_spelling_state()['runs']
        flow.start_search()
        state = related.typed_state()
        _wait(lambda: state.get('first_page_at') is not None, 60, 'Die erste Seite kommt nicht.')
        first_page = state['first_page_at']
        _wait(lambda: flow.search_progress.first_visible_page_at is not None or not flow.search_running(), 60,
              'Die erste Seite erscheint nicht in der Liste.')
        page = flow.search_progress.first_search_request
        first = [(hit.account_id, hit.share_path, hit.name) for hit, _ in window.model.rows[:page['size']]
                 if not hit.spelling]
        entry = None
        if spellings and related.name_spelling_state()['plan']:
            _wait(lambda: related.name_spelling_state()['runs'] > before, 30, 'Die Variantensuche startet nicht.')
            entry = related.name_spelling_state()['log'][-1]
            _wait(lambda: entry['ergebnis'] is not None, 60, 'Die Variantensuche endet nicht.')
            _wait(lambda: flow.search_progress.count_state != 'pending', 90, 'Die Zählung endet nicht.')
        wait_ms(100)
        presentation = window.count_presentation()
        loaded_files = sum(hit.source == 'universal' and not hit.is_dir and not hit.spelling
                           for hit, _ in projected_photo_rows(window.model))
        values = dict(erste_seite=first, query_id=page['query_id'], eintrag=entry, erste_seite_at=first_page,
                      zeilen=[(hit.name, hit.spelling) for hit, _ in window.model.rows],
                      hinweis=window.name_spelling_hint.text() if window.name_spelling_hint.isVisible() else '',
                      abschnitte=headers(window), zaehlung=presentation.native_file,
                      fusszeile=presentation.summary(), geladene_dateien_hauptsuche=loaded_files,
                      mindestens=bool(related.name_spelling_state().get('minimum')),
                      plan=list((related.name_spelling_state()['plan'] or {}).keys()))
        if spellings and step.get('bild'):
            values['bild'] = _picture(runner, window, 'echt-schreibweisen')
        flow.cancel_search()
        return values

    with _TimedEvents(names) as events, SlotHolders() as slots:
        try:
            window.table.sortByColumn(-1, Qt.SortOrder.AscendingOrder)
            without = run(False) if step.get('hauptsuche_unveraendert') else None
            if without is not None:
                ended, end_mark = perf_counter(), len(events.records)
                comparison['anfragen'] = list(_task_kinds(events.records[:end_mark]))
                comparison['wartezeit_ms'], comparison['offen'], comparison['grund'] = wait_for_comparison(
                    events.records, end_mark, slots.holds, ended)
            mark = len(events.records)
            found = run(True)
        finally:
            related.__dict__.pop('name_spellings_enabled', None)
            flow.cancel_search()
            field.setText(saved_text)
            window.table.sortByColumn(*saved_sort)
    entry = found['eintrag'] or {}
    records = events.records[mark:]
    retries, retries_comparison = split_1600(events.records, mark)
    after_ms = round((entry['ende'] - found['erste_seite_at']) * 1000) if entry.get('ende') else None
    pages = page_slot_waits(records, entry['beginn'], entry['ende']) if entry.get('ende') else []
    page_max = max((item['wartezeit_ms'] for item in pages), default=0)
    holders = slot_holders(events.records, slots.holds, pages, comparison['anfragen'])
    spelled = [name for name, spelling in found['zeilen'] if spelling]
    values = dict(tippen=step['tippen'], plan=found['plan'], normal=sum(not spelling for _, spelling in found['zeilen']),
                  schreibweisen=spelled[:20], anfragen=entry.get('anfragen', []), ergebnis=entry.get('ergebnis'),
                  abschnitt_nach_ms=after_ms, hinweis=found['hinweis'], abschnitte=found['abschnitte'],
                  zaehlung=found['zaehlung'], fusszeile=found['fusszeile'], mindestens=found['mindestens'],
                  geladene_dateien_hauptsuche=found['geladene_dateien_hauptsuche'],
                  fehler_1600=len(retries), fehler_1600_vergleich=len(retries_comparison),
                  platz_wartezeit_seiten_ms=pages, platz_wartezeit_seite_hoechstens_ms=page_max,
                  platz_wartezeit_grenze_ms=step.get('platz_wartezeit_seite_hoechstens_ms', PAGE_SLOT_WAIT_MS),
                  platz_halter=holders)
    if without is not None:
        values.update(vergleich_beendet_nach_ms=comparison['wartezeit_ms'], vergleich_offen=comparison['offen'])
        if comparison['grund']:
            values['vergleich_grund'] = comparison['grund']
    if found.get('bild'):
        values['bild'] = found['bild']
    if 'datei' in step and step['datei'] not in spelled:
        problems.append(f'„{step["datei"]}“ nicht über die Schreibweise gefunden: {spelled[:10]}')
    if 'normal' in step and values['normal'] != step['normal']:
        problems.append(f'normal {values["normal"]} statt {step["normal"]}')
    if step.get('hinweis') and not values['hinweis']:
        problems.append('Satz über der Liste fehlt')
    if step.get('fehler_1600') is False and retries:
        problems.append(f'Fehler 1600: {len(retries)}')
    limit = step.get('hoechstens_ms_nach_erster_seite')
    if limit and spelled and (after_ms is None or after_ms > limit):
        problems.append(f'Abschnitt {after_ms} ms nach der ersten Seite (höchstens {limit} ms)')
    if page_max > values['platz_wartezeit_grenze_ms']:
        slow = max(holders, key=lambda item: item['wartezeit_ms'], default=None)
        problems.append(f'Seite des Nachladens wartet {page_max} ms auf einen Platz'
                        + (f'; Plätze hielten: {_holder_text(slow)}' if slow else '')
                        + (f' ({comparison["grund"]})' if comparison['grund'] else ''))
    if step.get('zaehlung_mit_feld'):
        # Abnahme S-e, Punkt 9: die Zählung mit Feldangabe entfällt (Labor ``suchlast.py``); geprüft wird
        # die Zählung ohne Feldangabe plus neue Dateien gegen die geladenen Dateien (Plan 0490 anpassen).
        count, loaded = values['zaehlung'], values['geladene_dateien_hauptsuche']
        if count is None:
            problems.append('Zählung fehlt')
        if count is not None and count < loaded:
            problems.append(f'Zählung kleiner als geladen ({count} < {loaded})')
    if without is not None:
        values['hauptsuche_gleich'] = sorted(without['erste_seite']) == sorted(found['erste_seite'])
        values['ohne_variantensuche'] = dict(query_id=without['query_id'], treffer_erste_seite=len(without['erste_seite']))
        if not values['hauptsuche_gleich']:
            problems.append('Normale Suche liefert mit Variantensuche andere Treffer als ohne')
    return finish(values, problems, events)
