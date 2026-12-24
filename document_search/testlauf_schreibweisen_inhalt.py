"""Abnahme S-e: Testlauf-Aktionen für Plan 0520 „Schreibweisen im Inhalt“ (Entwurf schreibweisen-inhalt-0520).

``schreibweisen_inhalt_varianten`` und ``schreibweisen_inhalt_annahme`` prüfen Grundformen, Varianten und
Annahme ohne Fenster mit dem erzeugten Wörterbuch (``testlauf_vocabulary.fixture`` mit ``SE_WORDS``);
Ausschnitte im Plan tragen «…» als Marken der NAS. ``schreibweisen_inhalt`` arbeitet wie Plan 0490
(``testlauf_schreibweisen.spelling_session``) mit einem gestellten Suchdienst, der Anfragen A und B im
Modus „nur Inhalt“ mit Ausschnitten beantwortet (keine Anfrage an die NAS, keine Spuren in den
Einstellungen des Anwenders). ``echt_schreibweisen_inhalt`` sucht an der NAS (nur lesend).
"""
import re
import threading
from contextlib import contextmanager
from time import perf_counter

from .search import search_load
from .testlauf_echter_weg import _picture, _wait
from .testlauf_schreibweisen import (SpellingSearch, after_actions, filter_counts, headers, planned_filter_counts,
                                     search_and_settle, set_checks, spelling_session)
from .testlauf_suchwoerter import finish
from .testlauf_wait import wait_ms
from .testlauf_wie_getippt import PAGE_SLOT_WAIT_MS, _TimedEvents, page_slot_waits, split_1600

SECTION_TITLE = 'Schreibweisen im Inhalt'
CONTENT_SECTION = 'schreibweisen_inhalt'
# Deutsche Wörter des erzeugten Wörterbuchs (Plan 0520: „überweisung“ ist ein Wort, „steür“ nicht;
# „ein“ und „Ladung“ sind Wörter, damit „ein ladung“ entfällt).
SE_WORDS = {'Überweisung': ['(n)|Zahlung'], 'Steuer': ['(n)|Abgabe'], 'ein': ['(art)|einer'],
            'eine': ['(art)|einer'], 'Ladung': ['(n)|Fracht'], 'Leitung': ['(n)|Kabel'],
            'Einladung': ['(n)|Bitte'], 'Anleitung': ['(n)|Hilfe'], 'Begriffe': ['(n)|Wörter'],
            'Angebot': ['(n)|Offerte']}
CASES = ('abschnitt', 'anfragen', 'zwei_woerter', 'zwei_woerter_ohne_fund', 'zwei_woerter_b_voll', 'lang', 'doppelt',
         'seite_voll', 'wird_gesucht', 'nur_schreibweise', 'leer_waehrend_suche', 'trefferfilter', 'vorschau',
         'andere_sortierung', 'keine', 'einstellung_aus', 'nur_name', 'nur_inhalt', 'text_geaendert',
         'kein_neues_suchen', 'neue_suche_verwirft', 'zaehlung_ohne_feld', 'suchlast_ereignis', 'fundstelle_doc_id',
         'fundstelle_nachholen', 'orig_keyword', 'fehler', 'last')
TARGETS = ('zwirbelquast', 'kraftfahrzeughaftpflichtversicherung')
STALL_MS = 100
# Trennstelle der Fundstelle wie in den Annahme-Schritten des Plans („der neue «Zwirbel»-\n«quast» für“).
SPLIT_AT = {'zwirbelquast': 7, 'kraftfahrzeughaftpflichtversicherung': 13}


# Wörterbuch ----------------------------------------------------------------------------------------
_KNOWN = {}


def known_words(runner):
    """``Wort → bool`` über das erzeugte deutsche Wörterbuch (einmal je Testlauf aufgebaut)."""
    from .search import hunspell
    from .testlauf_vocabulary import MEANT_WORDS, fixture
    from .ui.latency import testlauf_work
    from .ui.main.search_content_spellings import german_known

    if hunspell.library() is None:
        raise AssertionError('libhunspell fehlt; Schritte mit Wörterbuch nicht prüfbar.')
    root = runner.directory / 'synthetisches-woerterbuch-se' if runner is not None else None
    key = str(root)
    if key not in _KNOWN:
        if root is None:
            import tempfile
            from pathlib import Path

            root = Path(tempfile.mkdtemp(prefix='se0520-'))
        with testlauf_work():
            dictionary = fixture(root, extra={**MEANT_WORDS, **SE_WORDS})
        dictionary.sources_ready = True
        _KNOWN[key] = (dictionary, german_known(dictionary.spelling))
    return _KNOWN[key]


# schreibweisen_inhalt_varianten ----------------------------------------------------------------------
def variants_step(runner, step):
    """``schreibweisen_inhalt_varianten`` (Punkte 1 und 2): Wörter eines Suchtextes oder Grundformen und
    Varianten eines Wortes, mit oder ohne Wörterbuch."""
    from .search.content_spellings import base_forms, content_variants, content_words

    problems, values = [], {}
    if 'suche' in step:
        words = content_words(step['suche'])
        values.update(suche=step['suche'], woerter=words)
        if words != step['woerter']:
            problems.append(f'Wörter {words} statt {step["woerter"]}')
    if 'wort' in step:
        known = None if step.get('ohne_woerterbuch') else known_words(runner)[1]
        bases = base_forms(step['wort'], known)
        variants = [item.text for item in content_variants(step['wort'], known)]
        missing = [value for value in step.get('enthaelt', []) if value not in variants]
        wrong = [value for value in step.get('enthaelt_nicht', []) if value in variants]
        values.update(wort=step['wort'], woerterbuch=known is not None, grundformen=bases, varianten=len(variants),
                      beispiele=variants[:12], fehlt=missing, falsch=wrong)
        if 'grundformen' in step and bases != step['grundformen']:
            problems.append(f'Grundformen {bases} statt {step["grundformen"]}')
        if missing:
            problems.append(f'Varianten fehlen: {missing}')
        if wrong:
            problems.append(f'Unerwartete Varianten: {wrong}')
    if problems:
        raise AssertionError('; '.join(problems) + f': {values}')
    return values


# schreibweisen_inhalt_annahme ------------------------------------------------------------------------
def accept_step(runner, step):
    """``schreibweisen_inhalt_annahme`` (Punkt 4): Fundstelle aus dem Plan («…» = Marke der NAS)."""
    from .search.content_spellings import accept, base_forms, content_variants, snippet_marks

    known = known_words(runner)[1]
    word = step['wort']
    finding = accept([snippet_marks(step['fundstelle'])], base_forms(word, known), content_variants(word, known))
    values = dict(wort=word, fundstelle=step['fundstelle'], angenommen=finding is not None,
                  art=finding.art if finding else '', gefunden_als=finding.found if finding else '')
    problems = []
    if values['angenommen'] != step['angenommen']:
        problems.append(f'angenommen {values["angenommen"]} statt {step["angenommen"]}')
    if 'art' in step and values['art'] != step['art']:
        problems.append(f'Art {values["art"]!r} statt {step["art"]!r}')
    if problems:
        raise AssertionError('; '.join(problems) + f': {values}')
    return values


# Gestellter Dienst ------------------------------------------------------------------------------------
QUERY = re.compile(r'^\((?P<variants>.*)\)(?P<rest>.*?)(?P<nots>(?: NOT \S+)+)$', re.S)


def parse_query(keyword):
    """Anfrage A oder B: ``(Art, Grundformen, übrige Wörter)``; sonst ``None``."""
    match = QUERY.match(keyword or '')
    if match is None:
        return None
    bases = [value for value in match['nots'].split(' NOT ') if value.strip()]
    rest = match['rest'].strip()
    return ('B' if rest else 'A'), bases, rest


def found_text(word, art):
    """Ausschnitt mit Marken, der für ``word`` als ``art`` angenommen wird (Punkt 4)."""
    from .search.content_spellings import BASE_LETTER, I_FOR_L, L_FOR_I, LIGATURE, LIGATURES, SPELLED, STORED
    from .search.highlights import END, START

    def mark(value):
        return START + value + END

    word = word.lower()
    if art == L_FOR_I and 'i' in word:
        return f'ein {mark(word.replace("i", "l", 1).capitalize())} in'
    if art == I_FOR_L and 'l' in word:
        return f'ein {mark(word.replace("l", "i", 1).capitalize())} in'
    if art == STORED:
        index = next((i for i, letter in enumerate(word[:-1]) if letter in BASE_LETTER), None)
        if index is not None:
            return f'Das {mark(word[:index].capitalize() + BASE_LETTER[word[index]])}̈{mark(word[index + 1:])}-Muster'
    if art == LIGATURE:
        for plain, joined in LIGATURES:
            if plain in word:
                return f'die {mark(word.replace(plain, joined).capitalize())} hier'
    for umlaut in 'äöü':
        if umlaut in word and art in (f'{SPELLED[umlaut]} statt {umlaut}', f'{BASE_LETTER[umlaut]} statt {umlaut}'):
            replacement = SPELLED[umlaut] if art.startswith(SPELLED[umlaut]) else BASE_LETTER[umlaut]
            return f'Die {mark(word.replace(umlaut, replacement, 1).capitalize())}-Lieferung'
    middle = SPLIT_AT.get(word, len(word) // 2)
    return f'der neue {mark(word[:middle].capitalize())}-\n{mark(word[middle:])} für'


class ContentSearch(SpellingSearch):
    """Gestellter Dienst für S-e: wie ``SpellingSearch`` (S-d), dazu Anfragen A und B im Modus „nur
    Inhalt“. A liefert für das Zielwort je Art aus ``content`` so viele Dateien mit passendem Ausschnitt;
    die ersten ``already`` sind Dateien der normalen Suche, die nächsten ``by_name`` Dateien von S-d.
    ``total``/``accepted``: so viele Treffer, davon so viele mit passendem Ausschnitt. ``missing``: Dateien
    ohne Ausschnitt, deren Fundstelle ``fragments`` liefert („Fehler 605“ = Fehler). B liefert die ersten
    ``in_b`` Dateien von A (sonst alle), aufgefüllt auf ``b_total``."""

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

        arts = [art for art, count in self.content.items() for _ in range(count)]
        if self.total:
            arts = ['getrennt'] * (self.accepted if self.accepted is not None else self.total)
            arts += [''] * (self.total - len(arts))
        for index, art in enumerate(arts):
            number = len(hits) + 1
            if number <= self.content_already:
                path = f'/erfunden/{number}.pdf'
            elif number <= self.content_already + self.by_name:
                variant = next(iter(self.variants), 'x')
                path = f'/erfunden/sd/{variant}-{number - self.content_already}.txt'
            else:
                path = f'/erfunden/se/{word}-{index + 1}.txt'
            snippet = found_text(word, art) if art else 'Text ohne Marken'
            add(path, [snippet], f'SE {word} {art or "abgelehnt"} {index + 1}.txt')
        for index in range(self.missing):
            add(f'/erfunden/se/ohne-{index + 1}.txt', [], f'SE ohne Ausschnitt {index + 1}.txt')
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
            kind = 'erste Seite' if offset == 0 else 'weitere Seiten'
        self.probe_options.append(dict(art=kind, offset=offset, probe_only=bool(options.get('probe_only')),
                                       history=SEARCH_HISTORY.get()))
        if parsed is None:
            return super().search(keyword, mode, offset, event, **options)
        kind, bases, rest = parsed
        record = dict(art=kind, suchtext=keyword, query_id=options.get('query_id'), size=options.get('size'),
                      modus=mode, grundformen=bases, beginn=perf_counter(), konto=self.name,
                      probe_only=bool(options.get('probe_only')), history=SEARCH_HISTORY.get())
        with self.lock:
            self.content_requests.append(record)
        if self.content_delay_ms and event is not None and event.wait(self.content_delay_ms / 1000):
            raise UserCancelled()
        if self.content_raises:
            record.update(fehler=self.content_raises, ende=perf_counter())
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
        record.update(treffer=len(hits), ende=perf_counter())
        return SearchResults(SearchPage(hits, len(hits), 0, options.get('size') or 100), (None,) * len(hits),
                             keyword, mode)

    def highlight(self, hit, keyword, offset, cancelled):
        from .errors import ApiError

        self.highlights.append(dict(datei=hit.nas_path, suchwort=keyword, doc_id=hit.doc_id))
        if hit.snippets:
            return dict(text=hit.snippets[0], total=1)
        index = int(hit.nas_path.rsplit('-', 1)[-1].split('.')[0]) - 1 if '/ohne-' in hit.nas_path else -1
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
    """Wie ``spelling_session`` (Plan 0490), mit gestelltem Dienst für S-e, S-e an (außer im Schritt aus),
    Suchbereich nur Name oder nur Inhalt und erzeugtem Wörterbuch mit ``SE_WORDS``; danach alles zurück."""
    from .search.account_search import AccountSearch
    from .testlauf_runde_0460g import _stage_search
    from .testlauf_schreibweisen import _account

    plan_step = dict(normal=step.get('normal', 0), varianten=step.get('dateiname', {}), einstellung=True,
                     inhalt_einstellung=step.get('einstellung', True), tippen=step['tippen'],
                     sortierung=step.get('sortierung', 'relevanz'))
    if step.get('suchbereich') == 'inhalt':
        plan_step['suchbereich'] = 'inhalt'
    dictionary, _ = known_words(runner)
    with spelling_session(runner, plan_step) as session:
        window, flow = session['window'], session['flow']
        runtime = flow.runtime
        real = session['staged'].real
        options = dict(normal=step.get('normal', 0), variants=step.get('dateiname', {}),
                       content=step.get('inhalt', {}), target=target_word(step['tippen']),
                       content_delay_ms=step.get('inhalt_dauer_ms', 0), content_raises=step.get('inhaltsuche_wirft', ''),
                       already=step.get('schon_normal', 0), by_name=step.get('schon_dateiname', 0),
                       total=step.get('inhalt_treffer', 0), accepted=step.get('inhalt_angenommen'),
                       missing=step.get('inhalt_ohne_ausschnitt', 0), fragments=step.get('fundstelle_liefert', ()),
                       in_b=step.get('in_zweiter_anfrage'), b_total=step.get('b_treffer', 0))
        staged = ContentSearch(real, name='Konto 1', **options)
        _stage_search(runtime, staged)
        services = [staged]
        if step.get('fall') == 'anfragen':
            second = ContentSearch(real, name='Konto 2', **dict(options, normal=0, variants={}))
            services.append(second)
            accounts = AccountSearch(((_account('se-1', 'Konto 1'), staged), (_account('se-2', 'Konto 2'), second)))
            runtime.account_search = accounts
            runtime.prepare_account_search = lambda **_: setattr(runtime, 'account_search', accounts)
        saved_dictionary = runtime.dictionary
        runtime.dictionary = dictionary
        mode = window.mode
        saved_mode = mode.currentIndex()
        if step.get('suchbereich') == 'name':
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
    """Text tippen, mit Enter suchen; warten, bis erste Seite, S-d, S-e und Zählung fertig sind."""
    related, flow = session['related'], session['flow']
    before = related.content_spelling_state()['runs']
    entry, started = search_and_settle(session, text, wait_spellings=wait)
    if not wait:
        return None, started
    content = None
    if related.content_spelling_state()['words']:
        _wait(lambda: related.content_spelling_state()['runs'] > before, 10, 'S-e startet nicht.')
        content = related.content_spelling_state()['log'][-1]
        _wait(lambda: content['ergebnis'] is not None, 20, 'S-e endet nicht.')
        _wait(lambda: flow.search_progress.count_state != 'pending', 10, 'Die Zählung endet nicht.')
    wait_ms(80)
    return content, started


def section_title(window, key):
    proxy = window.proxy
    for row in proxy.header_positions:
        if proxy.entries[row] == key:
            return proxy.index(row, 0).data()
    return ''


def content_values(session, step):
    window, related = session['window'], session['related']
    proxy = window.proxy
    rows = window.model.rows
    heads = headers(window)
    hint = window.name_spelling_hint
    empty = window.connection_notice.empty
    presentation = window.count_presentation()
    line = section_title(window, CONTENT_SECTION)
    title, _, number = line.partition('    ')
    requests = [item for service in session['services'] for item in service.content_requests]
    bar = window.search_bar
    active = window.search_state.active
    query = active.query if active is not None else window.prepared_query()
    spelling_scope = related.spellings_scope(query.text, query.mode, query.exact_terms)
    return dict(
        tippen=step['tippen'], normal=sum(not hit.spelling for hit, _ in rows),
        inhalt=sum(hit.spelling_source == 'inhalt' for hit, _ in rows), abschnitte=heads,
        abschnitt=CONTENT_SECTION in heads, abschnitt_titel=title, abschnitt_zahl_text=number,
        abschnitt_zahl=proxy.filtered_counts.get(CONTENT_SECTION, 0) if CONTENT_SECTION in heads else 0,
        zeile=bar.word_scope_full, zeile_schreibweisen=spelling_scope, trefferfilter=filter_counts(window),
        abschnitt_titel_trefferfilter=window.filters.spelling_section.title_label.text(),
        unterzeilen=window.filters.spelling_filters.group_keys(), zaehlung=presentation.native_file,
        fusszeile=presentation.summary(), mindestzahl=presentation.native_minimum or presentation.native_lower_bound is not None,
        hinweis=hint.text() if hint.isVisible() else '',
        meinten_sie=bool(getattr(window.meant_notice, 'key', None)),
        leerzustand=window.connection_notice.body_stack.currentWidget() is window.connection_notice.empty_scroll,
        leer_text=empty.text.text() if empty.text.isVisible() else '', angezeigt=proxy.visible_hits,
        anfragen_inhalt=len(requests), sortierung=proxy.inner.sortColumn(),
        ergebnis=(related.content_spelling_state()['log'] or [{}])[-1].get('ergebnis'))


def compare(values, step, keys, problems):
    from .ui.spelling_filters import german_title, group_keys_for_labels, title

    for key in keys:
        if key == 'abschnitt_titel_trefferfilter' and key in step:
            # Kennung statt Text: der Titel des Abschnitts ist der übersetzte Titel „Schreibweise“.
            if values.get(key) != title() or step[key] != german_title():
                problems.append(f'{key}: {values.get(key)!r} statt {step[key]!r}')
            continue
        if key == 'abschnitt_zahl_text' and str(step.get(key, '')).startswith('mindestens '):
            from .ui.results_model import ResultsModelTexts

            number = step[key].removeprefix('mindestens ')
            if values.get(key) != ResultsModelTexts.tr("at least %1").replace('%1', number):
                problems.append(f'{key} {values.get(key)!r} statt {step[key]!r}')
            continue
        if key == 'unterzeilen' and key in step:
            if values.get(key) != group_keys_for_labels(step[key]):
                problems.append(f'{key} {values.get(key)!r} statt {step[key]!r}')
            continue
        if key == 'trefferfilter' and key in step:
            if values.get(key) != planned_filter_counts(step[key]):
                problems.append(f'{key} {values.get(key)!r} statt {step[key]!r}')
            continue
        if key in {"abschnitt_titel", "hinweis", "leer_text_waehrenddessen"} and key in step and isinstance(step[key], str):
            actual = values.get(key, "")
            if bool(actual) != bool(step[key]):
                problems.append(f"{key}: {actual!r} statt {step[key]!r}")
            continue
        if key == 'trefferfilter_waehrenddessen' and key in step and step[key] == 'wird gesucht …':
            if not values.get('trefferfilter_wartet'):
                problems.append('Abschnitt Schreibweise zeigt keinen laufenden Abruf.')
            continue
        if key in step and values.get(key) != step[key]:
            problems.append(f'{key} {values.get(key)!r} statt {step[key]!r}')


def content_step(runner, step):
    """``schreibweisen_inhalt`` (Abnahme S-e, Punkte 0 bis 13 und 15): je ``fall`` eine Suche mit gestelltem
    Dienst; ``fundstelle_doc_id`` prüft den Abruf der Fundstelle mit gestelltem Transport."""
    case = step['fall']
    stall_ms = step.get('kein_haenger_ueber_ms', STALL_MS)
    if case == 'fundstelle_doc_id':
        with _TimedEvents({'ui_stall'}) as events:
            values = doc_id_case(step)
        return finish(values, [], events, stall_ms=stall_ms)
    problems = []
    names = {'ui_stall', 'name_spellings', 'content_spellings', 'search_request', 'task_start', 'task_finish',
             'nas_slot_wait', 'suchlast'}
    with _TimedEvents(names) as events, content_session(runner, step) as session:
        if case == 'suchlast_ereignis':
            from .search import search_load

            search_load.begin()  # Bericht der Suchen davor (Aufbau des Schritts) abschließen
            wait_ms(50)
            del events.records[:]
        window, flow = session['window'], session['flow']
        extra = {}
        threads = []
        if case == 'wird_gesucht':
            entry, extra = running_view(session, step)
        elif case == 'leer_waehrend_suche':
            entry, extra = empty_running_view(session, step)
        elif case == 'text_geaendert':
            entry, extra = changed_text(session, step)
        elif case == 'neue_suche_verwirft':
            entry, extra = new_search(session, step)
        elif case == 'last':
            entry, extra, threads = load_case(session, step)
        else:
            entry, _ = search_settle(session, step['tippen'])
        values = content_values(session, step)
        values.update(extra, fall=case)
        entry = entry or {}
        requests = [item for service in session['services'] for item in service.content_requests]
        staged = session['staged']
        normal_ids = {page['query_id'] for page in staged.pages}
        first_end = min((page['ende'] for page in staged.pages if page['offset'] == 0), default=None)
        name_requests = [item for service in session['services'] for item in service.spelling_requests]
        per_word = {}
        for item in requests:
            key = (item['grundformen'][0] if item['grundformen'] else '', item['konto'])
            per_word[key] = per_word.get(key, 0) + 1
        values.update(
            anfragen=[dict(art=item['art'], zeichen=len(item['suchtext']), size=item['size'], modus=item['modus'],
                           konto=item['konto']) for item in requests][:20],
            anfragen_size=min((item['size'] for item in requests), default=None),
            modus=requests[0]['modus'] if requests else None,
            eigene_query_id=bool(requests) and not ({item['query_id'] for item in requests} & normal_ids),
            start_nach_erster_seite=bool(requests) and first_end is not None
            and all(item['beginn'] >= first_end for item in requests),
            nach_schreibweisen_dateiname=bool(requests) and all(
                item['beginn'] >= max((n.get('ende') or n['beginn'] for n in name_requests), default=0)
                for item in requests),
            je_konto=len({item['konto'] for item in requests}) == len(session['services']) if requests else False,
            anfragen_je_wort=max(per_word.values(), default=0),
            anfragen_a=sum(item['art'] == 'A' for item in requests),
            zeichen_je_anfrage=max((len(item['suchtext']) for item in requests), default=0),
            in_zweiter_anfrage=next((item.get('in_b') for item in entry.get('anfragen', ())
                                     if item.get('wort') == target_word(step['tippen'])), None),
            indicate_mit_feld=sum(count['mit_feld'] for count in staged.counts))
        b_requests = [item for item in requests if item['art'] == 'B']
        values['zweite_anfrage'] = b_requests[0]['suchtext'] if b_requests else ''
        if case in ('doppelt',):
            values.update(schon_normal=entry.get('schon_normal'), schon_dateiname=entry.get('schon_dateiname'))
        if case == 'trefferfilter':
            set_checks(window, step['haken'])
            values['angezeigt'] = window.proxy.visible_hits
            set_checks(window, step['haken_danach'])
            values['angezeigt_danach'] = window.proxy.visible_hits
            set_checks(window, ())
        if case == 'andere_sortierung':
            from PySide6.QtCore import Qt

            values['abschnitte_bei_sortierung'] = headers(window)
            window.table.sortByColumn(-1, Qt.SortOrder.AscendingOrder)
            wait_ms(50)
            values['zurueck_relevanz'] = CONTENT_SECTION in headers(window)
        if case == 'kein_neues_suchen':
            before = len(requests)
            after_actions(session, step)
            values['weitere_anfragen_inhalt'] = sum(len(item.content_requests) for item in session['services']) - before
        if case == 'vorschau':
            values.update(preview_values(session, step))
        if case == 'fundstelle_nachholen':
            values['abrufe'] = len(staged.highlights)
            values['angenommen'] = values['inhalt']
        if case == 'orig_keyword':
            values.update(history_values(session, step))
        if case == 'fehler':
            values['meldung'] = bool(flow.search_progress.universal_error) or 'Code 1001' in window.status.text()
            values['protokoll'] = any(record.get('event') == 'content_spellings' and record.get('state') == 'error'
                                      for record in events.records)
            if not values['protokoll']:
                problems.append('Grund des Fehlers fehlt im Protokoll (content_spellings, state error)')
        if case == 'suchlast_ereignis':
            values.update(load_event(events, step, problems))
        if case == 'last':
            values['annahme_im_arbeiter'] = bool(threads) and all(not main for main in threads)
            values['annahmen'] = len(threads)
        if step.get('bild'):
            values['bild'] = _picture(runner, window, f'schreibweisen-inhalt-{case}')
        values['ergebnis_eintrag'] = entry.get('ergebnis')
    checks(values, step, case, problems)
    return finish(values, problems, events, stall_ms=stall_ms)


def checks(values, step, case, problems):
    compare(values, step, ('abschnitt_titel', 'abschnitt_zahl', 'abschnitt_zahl_text', 'trefferfilter', 'zaehlung',
                           'anfragen_size', 'modus', 'eigene_query_id', 'start_nach_erster_seite',
                           'nach_schreibweisen_dateiname', 'je_konto', 'anfragen_je_wort', 'schon_normal',
                           'schon_dateiname', 'hinweis', 'meinten_sie', 'leerzustand', 'angezeigt', 'angezeigt_danach',
                           'zurueck_relevanz', 'anfragen_inhalt', 'verworfen', 'weitere_anfragen_inhalt', 'meldung',
                           'trefferfilter_waehrenddessen', 'auswahl_bleibt', 'leer_text_waehrenddessen',
                           'meinten_sie_waehrenddessen', 'abschnitt_titel_trefferfilter', 'unterzeilen',
                           'fundstelle_markiert', 'satz', 'gesendet_nach_neuer_suche', 'in_zweiter_anfrage',
                           'annahme_im_arbeiter', 'indicate_mit_feld'), problems)
    if 'normal' in step and case not in ('kein_neues_suchen', 'last', 'suchlast_ereignis', 'orig_keyword') \
            and values['normal'] != step['normal']:
        problems.append(f'normal {values["normal"]} statt {step["normal"]}')
    spellings = {
        "Schreibweisen im Dateinamen": "name",
        "Schreibweisen im Inhalt": "content",
        "Schreibweisen im Dateinamen und im Inhalt": "both",
    }
    wanted = spellings.get(step.get("zeile"))
    if wanted is not None and wanted != values["zeile_schreibweisen"]:
        problems.append(f'Zeile ohne „{step["zeile"]}“: {values["zeile"]}')
    if 'abschnitt' in step and values['abschnitt'] != step['abschnitt']:
        problems.append(f'abschnitt {values["abschnitt"]} statt {step["abschnitt"]}')
    if 'abschnitte' in step and bool(values.get('abschnitte_bei_sortierung', values['abschnitte'])) != step['abschnitte']:
        problems.append(f'Abschnitte {values.get("abschnitte_bei_sortierung")} statt {step["abschnitte"]}')
    if 'trefferfilter_abschnitt' in step and (values['trefferfilter'] is not None) != step['trefferfilter_abschnitt']:
        problems.append(f'Trefferfilter-Abschnitt {values["trefferfilter"]} statt {step["trefferfilter_abschnitt"]}')
    if 'inhalt' in step and case not in ('doppelt', 'zwei_woerter', 'zwei_woerter_b_voll', 'einstellung_aus',
                                         'nur_name', 'text_geaendert', 'neue_suche_verwirft', 'fehler', 'keine'):
        expected = sum(step['inhalt'].values())
        if case != 'anfragen' and values['inhalt'] != expected:
            problems.append(f'Treffer im Inhalt {values["inhalt"]} statt {expected}')
    if 'anfragen_a_mindestens' in step and values['anfragen_a'] < step['anfragen_a_mindestens']:
        problems.append(f'Anfragen A {values["anfragen_a"]} statt mindestens {step["anfragen_a_mindestens"]}')
    if 'zeichen_je_anfrage_hoechstens' in step and values['zeichen_je_anfrage'] > step['zeichen_je_anfrage_hoechstens']:
        problems.append(f'Anfrage mit {values["zeichen_je_anfrage"]} Zeichen')
    if 'zweite_anfrage_enthaelt' in step and step['zweite_anfrage_enthaelt'] not in values['zweite_anfrage']:
        problems.append(f'Anfrage B ohne „{step["zweite_anfrage_enthaelt"]}“: {values["zweite_anfrage"][-200:]!r}')
    values['zweite_anfrage'] = values['zweite_anfrage'][-200:]
    if step.get('fusszeile_mindestens') and not values['mindestzahl']:
        problems.append(f'Fußzeile ohne „mindestens“: {values["fusszeile"]}')
    if case == 'fundstelle_nachholen':
        if values['angenommen'] != step['angenommen']:
            problems.append(f'angenommen {values["angenommen"]} statt {step["angenommen"]}')
        if values['abrufe'] > step.get('abrufe_hoechstens', 10):
            problems.append(f'{values["abrufe"]} Abrufe der Fundstelle')
    if case == 'orig_keyword':
        for kind in step.get('mit_orig_keyword', ()):
            if values['orig_keyword'].get(kind) is not True:
                problems.append(f'{kind}: orig_keyword {values["orig_keyword"].get(kind)} statt gesendet')
        for kind in step.get('ohne_orig_keyword', ()):
            if values['orig_keyword'].get(kind) is not False:
                problems.append(f'{kind}: orig_keyword {values["orig_keyword"].get(kind)} statt leer')


# Fälle mit eigenem Ablauf ------------------------------------------------------------------------------
def running_view(session, step):
    """``wird_gesucht``: während S-e läuft Trefferfilter eingeklappt mit „wird gesucht …“; Auswahl und
    Lage im Bild bleiben, wenn der Abschnitt dazukommt."""
    from PySide6.QtCore import QItemSelectionModel

    window, related = session['window'], session['related']
    search_settle(session, step['tippen'], wait=False)
    _wait(lambda: related.content_spelling_state()['status'] == 'läuft', 5, 'S-e läuft nicht.')
    panel = window.filters
    section = panel.spelling_section
    during = dict(trefferfilter_wartet=(section.isVisible() and not section.body.isVisible()),
                  trefferfilter_waehrenddessen=section.summary_label.text()
                  if hasattr(section, 'summary_label') and not section.isHidden() else '')
    table = window.table
    index = window.proxy.index(min(2, window.proxy.rowCount() - 1), 0)
    table.setCurrentIndex(index)
    table.selectionModel().select(index, QItemSelectionModel.SelectionFlag.ClearAndSelect
                                  | QItemSelectionModel.SelectionFlag.Rows)
    chosen = window.proxy.mapToSource(index).row()
    top = table.visualRect(index).top()
    entry = related.content_spelling_state()['log'][-1]
    _wait(lambda: entry['ergebnis'] is not None, 10, 'S-e endet nicht.')
    wait_ms(80)
    current = table.currentIndex()
    same = current.isValid() and window.proxy.mapToSource(current).row() == chosen
    after = table.visualRect(current).top() if current.isValid() else None
    bar = table.verticalScrollBar()
    limited = after is not None and after > top and bar.value() == bar.maximum()
    place = not table.isVisible() or (after is not None and (abs(after - top) <= 1 or limited))
    during.update(auswahl_bleibt=bool(same and place), auswahl_lage_px=(top, after))
    return entry, during


def empty_running_view(session, step):
    """``leer_waehrend_suche``: normale Suche leer, S-d und S-e laufen: Leertext ohne „Meinten Sie“."""
    window, related = session['window'], session['related']
    empty = window.connection_notice.empty
    search_settle(session, step['tippen'], wait=False)
    _wait(lambda: related.content_spelling_state()['status'] == 'läuft', 5, 'S-e läuft nicht.')
    wait_ms(30)
    during = dict(leer_text_waehrenddessen=empty.text.text() if empty.text.isVisible() else '',
                  meinten_sie_waehrenddessen=empty.isVisible() and bool(window.meant_notice.texts()['leer']))
    entry = related.content_spelling_state()['log'][-1]
    _wait(lambda: entry['ergebnis'] is not None, 10, 'S-e endet nicht.')
    wait_ms(80)
    return entry, during


def changed_text(session, step):
    from PySide6.QtTest import QTest

    window, related = session['window'], session['related']
    search_settle(session, step['tippen'], wait=False)
    _wait(lambda: related.content_spelling_state()['status'] == 'läuft', 5, 'S-e läuft nicht.')
    entry = related.content_spelling_state()['log'][-1]
    field = session['field']
    field.setCursorPosition(len(field.text()))
    QTest.keyClicks(field, step['waehrenddessen_tippen'])
    _wait(lambda: entry['ergebnis'] is not None, 10, 'S-e endet nicht.')
    wait_ms(80)
    return entry, dict(verworfen=entry['ergebnis'] == 'text_geaendert' and not any(
        hit.spelling_source == 'inhalt' for hit, _ in window.model.rows))


def new_search(session, step):
    """``neue_suche_verwirft``: während S-e läuft, nach ``nach_ms`` eine neue Suche; danach geht keine
    Anfrage von S-d oder S-e mehr hinaus (auch keine, die auf einen Platz wartete)."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from .search.content_spellings import content_words
    from .search.name_spellings import spelling_variants

    related, staged, field = session['related'], session['staged'], session['field']
    search_settle(session, step['tippen'], wait=False)
    _wait(lambda: related.content_spelling_state()['status'] == 'läuft', 5, 'S-e läuft nicht.')
    entry = related.content_spelling_state()['log'][-1]
    wait_ms(step.get('nach_ms', 200))
    pages = len(staged.pages)
    field.clear()
    field.setText(step['neue_suche'])
    started = perf_counter()
    QTest.keyClick(field, Qt.Key.Key_Return)
    _wait(lambda: len(staged.pages) > pages, 10, 'Die neue Suche startet nicht.')
    first = min(page['beginn'] for page in staged.pages[pages:])
    wait_ms(max(400, step.get('inhalt_dauer_ms', 0) + 200))
    _wait(lambda: not related.spellings_pending(), 10, 'S-d und S-e der neuen Suche enden nicht.')
    # Nur Anfragen der alten Suche zählen (die neue Suche „anderes“ hat eigene S-d und S-e).
    old_words = {word.casefold() for word in content_words(step['tippen'])}
    old_variants = {variant for word in old_words for variant in spelling_variants(word)}
    since = min(first, started)
    sent = [item for service in session['services'] for item in service.content_requests
            if item['beginn'] >= since and old_words & {base.casefold() for base in item['grundformen']}]
    sent += [item for service in session['services'] for item in service.spelling_requests
             if item['beginn'] >= since and old_variants & set(item['wert'].strip('()').split(' OR '))]
    return entry, dict(gesendet_nach_neuer_suche=len(sent), ergebnis_alt=entry['ergebnis'])


def load_case(session, step):
    """``last``: 300 normale Treffer, 100 Treffer im Inhalt; Annahme im Arbeiter, kein Hänger."""
    from .search import content_spellings

    threads = []
    original = content_spellings.accept

    def recorded(*args, **kwargs):
        threads.append(threading.current_thread() is threading.main_thread())
        return original(*args, **kwargs)

    content_spellings.accept = recorded
    try:
        entry, _ = search_settle(session, step['tippen'])
    finally:
        content_spellings.accept = original
    return entry, {}, threads


def preview_values(session, step):
    """``vorschau``: Treffer wählen; „Fundstellen im NAS-Index“ zeigt die markierte Stelle, darunter
    „Gefunden als „…“ (Art).“"""
    window = session['window']
    proxy = window.proxy
    button = window.preview_button
    shown = button.isChecked()
    button.setChecked(True)
    try:
        rows = [row for row in range(proxy.rowCount()) if row not in proxy.header_positions]
        if rows:
            choice = rows[min(len(rows), step.get('waehlen', 1)) - 1]
            window.table.setCurrentIndex(proxy.index(choice, 0))
            window.table.selectRow(choice)
        info = window.preview.info
        _wait(lambda: not info.spelling_note.isHidden(), 5, 'Kein Satz „Gefunden als“ in der Vorschau.')
        wait_ms(100)
        html = info.snippet.toHtml()
        values = dict(fundstelle_markiert='font-weight:600' in html and 'background-color' in html,
                      satz=info.spelling_note.text() if not info.spelling_note.isHidden() else '',
                      fundstelle_text=info.snippet.toPlainText()[:200])
    finally:
        button.setChecked(shown)
    return values


def history_values(session, step):
    """``orig_keyword`` (Punkt 0b): je Art der Anfrage, ob ``orig_keyword`` gesendet würde (Regel
    ``service.sends_history`` mit den Werten, mit denen die App den Dienst aufruft). Weitere Seiten
    werden geblättert; Arten, die der Schritt nicht auslöst, mit den Werten ihres Aufrufs: Proben S-c
    (``search_typed.py``, ``probe_only=True``), ähnliche Begriffe (``related_pages`` unter ``without_history``)."""
    from .search.service import sends_history

    after_actions(session, dict(danach=['blaettern']))
    observed = {}
    for item in session['staged'].probe_options:
        observed.setdefault(item['art'], []).append(sends_history(item['offset'], item['probe_only'], item['history']))
    seen = sorted(observed)
    observed.setdefault('Probe S-c', [sends_history(0, True, True)])
    observed.setdefault('Begriffe', [sends_history(0, False, False), sends_history(100, False, False)])
    observed.setdefault('weitere Seiten', [sends_history(100, False, True)])
    return dict(orig_keyword={kind: all(values) if all(values) or not any(values) else None
                              for kind, values in observed.items()}, beobachtet=seen)


def load_metrics(record):
    return {'suchlast_wartezeit_je_art_ms': {
        kind: record.get(f'{short}_wartezeit_ms') for kind, short in search_load.KINDS.items()},
        search_load.COUNT_START: record.get(search_load.COUNT_START)}


def load_event(events, step, problems):
    """``suchlast_ereignis`` (Punkt 15): ein Eintrag je Suchstart, sobald alle Anfragen fertig sind; nur
    Zahlen je Art, keine Suchwörter und Pfade."""
    from .search.search_load import KINDS, QUIET_S

    def records():
        return [record for record in events.records if record.get('event') == 'suchlast'
                and not record.get('nachtrag')]

    try:
        _wait(lambda: records(), QUIET_S + 5, 'Kein Ereignis suchlast.')
    except AssertionError as error:
        problems.append(str(error))
        return dict(suchlast=0)
    found = records()
    record = found[-1]
    arts = sorted(kind for kind, short in KINDS.items() if record.get(f'{short}_anzahl'))
    values = dict(suchlast=len(found), suchlast_arten=arts,
                  suchlast_anzahl={kind: record.get(f'{short}_anzahl') for kind, short in KINDS.items()},
                  suchlast_gleichzeitig=record.get('gleichzeitig_hoechstens'),
                  suchlast_wartezeit_ms=record.get('wartezeit_ms'), suchlast_abgebrochen=record.get('abgebrochen'))
    values.update(load_metrics(record))
    if len(found) != 1:
        problems.append(f'{len(found)} Einträge suchlast für einen Suchstart')
    missing = [kind for kind in step.get('arten', ()) if kind not in arts]
    if missing:
        problems.append(f'suchlast ohne Arten {missing}: {arts}')
    if any(values['suchlast_wartezeit_je_art_ms'][kind] is None for kind in arts):
        problems.append('Wartezeit je Anfrageart fehlt')
    if 'Zählung' in arts and values['zaehlung_start_nach_erster_seite_ms'] is None:
        problems.append('Startzeit der Zählung fehlt')
    if step.get('ohne_suchwoerter'):
        text = repr(record)
        leaked = [word for word in step['tippen'].split() if word in text]
        if leaked or '/erfunden/' in text:
            problems.append(f'suchlast enthält Suchwörter oder Pfade: {leaked}')
    return values


def doc_id_case(step):
    """``fundstelle_doc_id`` (Punkt 0): Abruf der Fundstelle mit gestelltem Transport (keine NAS)."""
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
    client = DsmClient(transport, session=Session('testlauf', 4102444800), clock=lambda: 100)
    hit = SearchHit(name='a.txt', share_path='/a.txt', nas_path='/volume1/a.txt', is_dir=False, doc_id=step['doc_id'])
    client.highlight(hit, 'wort')
    sent = json.loads(transport.requests[-1]['doc_id'])
    values = dict(fall='fundstelle_doc_id', doc_id=step['doc_id'], gesendet=sent,
                  gesendet_als_zahl=type(sent) is int)
    if values['gesendet_als_zahl'] != step.get('gesendet_als_zahl', True):
        raise AssertionError(f'doc_id gesendet als {type(sent).__name__}: {values}')
    return values


# echt_schreibweisen_inhalt ------------------------------------------------------------------------------
def real_step(runner, step):
    """``echt_schreibweisen_inhalt`` (echter Weg): Suche, S-d und S-e an der NAS (nur lesend). Dateien über
    S-e, Satz über der Liste, kein Fehler 1600, Abschnitt höchstens ``hoechstens_ms_nach_erster_seite`` nach
    der ersten Seite; bei ``hauptsuche_unveraendert`` Vergleich der ersten Seite ohne Schreibweisen und
    Wartezeit je Seite des Nachladens auf einen Platz."""
    from PySide6.QtCore import Qt

    window = runner.window
    flow = window.search_flow_part
    related = flow.related
    field = window.search_input
    problems = []
    stall_ms = step.get('kein_haenger_ueber_ms', STALL_MS)
    saved_text = field.text()
    saved_sort = (window.proxy.inner.sortColumn(), window.table.horizontalHeader().sortIndicatorOrder())
    names = {'ui_stall', 'search_retry', 'failure', 'nas_slot_wait', 'content_spellings', 'name_spellings',
             'search_request', 'task_start', 'task_finish'}

    def run(spellings):
        related.name_spellings_enabled = spellings
        _wait(lambda: not flow.search_running(), 60, 'Suche aus dem Schritt davor läuft noch.')
        field.clear()
        field.setText(step['tippen'])
        before = related.content_spelling_state()['runs']
        started = perf_counter()
        flow.start_search()
        state = related.typed_state()
        _wait(lambda: state.get('first_page_at') is not None, 60, 'Die erste Seite kommt nicht.')
        first_page = state['first_page_at']
        load = search_load.current()
        _wait(lambda: flow.search_progress.first_visible_page_at is not None or not flow.search_running(), 60,
              'Die erste Seite erscheint nicht in der Liste.')
        page = flow.search_progress.first_search_request
        first = [(hit.account_id, hit.share_path, hit.name) for hit, _ in window.model.rows[:page['size']]
                 if not hit.spelling]
        entry = None
        if spellings and related.content_spelling_state()['words']:
            _wait(lambda: related.content_spelling_state()['runs'] > before, 30, 'S-e startet nicht.')
            entry = related.content_spelling_state()['log'][-1]
            _wait(lambda: entry['ergebnis'] is not None, 90, 'S-e endet nicht.')
        if spellings:
            _wait(lambda: flow.search_progress.count_state != 'pending', 90, 'Die Zählung endet nicht.')
        wait_ms(100)
        values = dict(erste_seite=first, eintrag=entry, erste_seite_at=first_page,
                      suche_beginn=started, suche_ende=perf_counter(),
                      zeilen=[(hit.name, hit.spelling_source, hit.spelling) for hit, _ in window.model.rows],
                      hinweis=window.name_spelling_hint.text() if window.name_spelling_hint.isVisible() else '',
                      abschnitte=headers(window), fusszeile=window.count_presentation().summary(),
                      suchlast=load.report_values() if load is not None else {})
        if spellings and step.get('bild'):
            values['bild'] = _picture(runner, window, 'echt-schreibweisen-inhalt')
        flow.cancel_search()
        return values

    with _TimedEvents(names) as events:
        try:
            if step.get('sortierung', 'relevanz') == 'relevanz':
                window.table.sortByColumn(-1, Qt.SortOrder.AscendingOrder)
            without = run(False) if step.get('hauptsuche_unveraendert') else None
            if without is not None:
                _wait(lambda: not flow.search_running(), 60, 'Vergleichslauf endet nicht.')
                wait_ms(500)
            mark = len(events.records)
            found = run(True)
        finally:
            related.__dict__.pop('name_spellings_enabled', None)
            flow.cancel_search()
            field.setText(saved_text)
            window.table.sortByColumn(*saved_sort)
    entry = found['eintrag'] or {}
    records = events.records[mark:]
    retries, _ = split_1600(events.records, mark)
    after_ms = round((entry['ende'] - found['erste_seite_at']) * 1000) if entry.get('ende') else None
    pages = page_slot_waits(records, found['suche_beginn'], found['suche_ende'])
    page_max = max((item['wartezeit_ms'] for item in pages), default=0)
    content = [name for name, source, _ in found['zeilen'] if source == 'inhalt']
    stalls = [record.get('elapsed_ms') for record in records if record.get('event') == 'ui_stall'
              and float(record.get('elapsed_ms') or 0) > stall_ms]
    values = dict(tippen=step['tippen'], normal=sum(not spelling for _, _, spelling in found['zeilen']),
                  inhalt=content[:20], anfragen=entry.get('anfragen', []), ergebnis=entry.get('ergebnis'),
                  woerterbuch=entry.get('woerterbuch'), abschnitt_nach_ms=after_ms, hinweis=found['hinweis'],
                  abschnitte=found['abschnitte'], fusszeile=found['fusszeile'], fehler_1600=len(retries),
                  platz_wartezeit_seiten_ms=pages, platz_wartezeit_seite_hoechstens_ms=page_max,
                  ui_stall_ms=stalls, suchlast=[dict(found['suchlast'], event='suchlast')] if found['suchlast'] else [])
    values.update(load_metrics(found['suchlast']))
    if found.get('bild'):
        values['bild'] = found['bild']
    missing = [name for name in step.get('dateien', ()) if name not in content]
    if missing:
        problems.append(f'Nicht über S-e gefunden: {missing}; gefunden {content[:10]}')
    if 'normal' in step and values['normal'] != step['normal']:
        problems.append(f'normal {values["normal"]} statt {step["normal"]}')
    if step.get('hinweis') and not values['hinweis']:
        problems.append('Satz über der Liste fehlt')
    if step.get('fehler_1600') is False and retries:
        problems.append(f'Fehler 1600: {len(retries)}')
    limit = step.get('hoechstens_ms_nach_erster_seite')
    if limit and (after_ms is None or after_ms > limit):
        problems.append(f'Abschnitt {after_ms} ms nach der ersten Seite (höchstens {limit} ms)')
    grenze = step.get('platz_wartezeit_seite_hoechstens_ms', PAGE_SLOT_WAIT_MS)
    if page_max > grenze:
        problems.append(f'Seite des Nachladens wartet {page_max} ms auf einen Platz (höchstens {grenze} ms)')
    if stalls:
        problems.append(f'ui_stall über {stall_ms} ms: {stalls}')
    if without is not None:
        values['hauptsuche_gleich'] = sorted(without['erste_seite']) == sorted(found['erste_seite'])
        if not values['hauptsuche_gleich']:
            problems.append('Normale Suche liefert mit Schreibweisen andere Treffer als ohne')
    if problems:
        raise AssertionError('; '.join(problems) + f': {values}')
    return values


# Prüfplan ------------------------------------------------------------------------------------------------
HISTORY_KINDS = ('erste Seite', 'weitere Seiten', 'Probe S-c', 'S-d', 'S-e A', 'S-e B', 'Begriffe')
LOAD_KINDS = tuple(search_load.KINDS)


def validate_step(step, require, text):
    """Plan 0520: Schritte ``schreibweisen_inhalt_varianten``, ``…_annahme``, ``schreibweisen_inhalt`` und
    ``echt_schreibweisen_inhalt``."""
    from .testlauf_schreibweisen import AFTER_ACTIONS, SORTINGS

    action = step['aktion']

    def flag(key):
        require(key not in step or type(step[key]) is bool, f'{action}: {key} ist wahr oder falsch.')

    def number(key, maximum=100000):
        require(key not in step or (type(step[key]) is int and 0 <= step[key] <= maximum),
                f'{action}: {key} ist eine ganze Zahl von 0 bis {maximum}.')

    def words(key, allowed=None):
        value = step.get(key, [])
        require(isinstance(value, list) and len(value) <= 20 and all(
            isinstance(item, str) and item.strip() and len(item) <= 200 and (allowed is None or item in allowed)
            for item in value), f'{action}: {key} ist eine Liste von Wörtern'
                                + (f' aus {", ".join(allowed)}.' if allowed else '.'))

    def counts(key):
        value = step.get(key, {})
        require(isinstance(value, dict) and len(value) <= 20 and all(
            isinstance(name, str) and name.strip() and type(amount) is int and 0 <= amount <= 1000
            for name, amount in value.items()), f'{action}: {key} ist {{Name: Zahl}}.')

    if action == 'schreibweisen_inhalt_varianten':
        require(('wort' in step) != ('suche' in step), f'{action} benötigt wort oder suche.')
        if 'wort' in step:
            text('wort')
            for key in ('enthaelt', 'enthaelt_nicht', 'grundformen'):
                words(key)
            flag('ohne_woerterbuch')
        else:
            text('suche')
            require(len(step['suche']) <= 200, f'{action}: suche ist zu lang.')
            words('woerter')
        return
    if action == 'schreibweisen_inhalt_annahme':
        text('wort')
        require(isinstance(step.get('fundstelle'), str) and len(step['fundstelle']) <= 500,
                f'{action}: fundstelle ist Text.')
        require(type(step.get('angenommen')) is bool, f'{action} benötigt angenommen (wahr/falsch).')
        if 'art' in step:
            text('art')
        return
    number('kein_haenger_ueber_ms')
    if action == 'schreibweisen_inhalt' and step.get('fall') == 'fundstelle_doc_id':
        require(isinstance(step.get('doc_id'), str) and step['doc_id'].isdigit(), f'{action}: doc_id aus Ziffern.')
        flag('gesendet_als_zahl')
        return
    text('tippen')
    require(len(step['tippen']) <= 200, f'{action}: tippen ist zu lang.')
    if 'sortierung' in step:
        require(step['sortierung'] in SORTINGS, f'{action}: sortierung aus {", ".join(SORTINGS)}.')
    for key in ('normal', 'abschnitt_zahl', 'zaehlung', 'anfragen_size', 'anfragen_je_wort', 'in_zweiter_anfrage',
                'b_treffer', 'anfragen_a_mindestens', 'zeichen_je_anfrage_hoechstens', 'schon_normal',
                'schon_dateiname', 'inhalt_treffer', 'inhalt_angenommen', 'inhalt_dauer_ms', 'angezeigt',
                'angezeigt_danach', 'waehlen', 'anfragen_inhalt', 'weitere_anfragen_inhalt', 'nach_ms',
                'gesendet_nach_neuer_suche', 'indicate_mit_feld', 'inhalt_ohne_ausschnitt', 'angenommen',
                'abrufe_hoechstens', 'hoechstens_ms_nach_erster_seite',
                'platz_wartezeit_seite_hoechstens_ms'):
        number(key)
    for key in ('bild', 'eigene_query_id', 'start_nach_erster_seite', 'nach_schreibweisen_dateiname', 'je_konto',
                'fusszeile_mindestens', 'auswahl_bleibt', 'meinten_sie', 'leerzustand', 'meinten_sie_waehrenddessen',
                'fundstelle_markiert', 'abschnitte', 'zurueck_relevanz', 'trefferfilter_abschnitt', 'abschnitt',
                'einstellung', 'verworfen', 'ohne_suchwoerter', 'meldung', 'annahme_im_arbeiter', 'hinweis',
                'fehler_1600', 'hauptsuche_unveraendert', 'bericht_dauer'):
        if action == 'schreibweisen_inhalt' and key == 'hinweis':
            continue
        flag(key)
    for key in ('abschnitt_titel', 'abschnitt_zahl_text', 'zeile', 'abschnitt_titel_trefferfilter', 'modus',
                'zweite_anfrage_enthaelt', 'trefferfilter_waehrenddessen', 'leer_text_waehrenddessen', 'satz',
                'waehrenddessen_tippen', 'neue_suche', 'ereignis', 'inhaltsuche_wirft'):
        if key in step:
            text(key)
    if action == 'echt_schreibweisen_inhalt':
        words('dateien')
        return
    require(step.get('fall') in CASES, f'{action} benötigt fall aus {", ".join(CASES)}.')
    require('hinweis' not in step or isinstance(step['hinweis'], str), f'{action}: hinweis ist ein Satz.')
    require(step.get('suchbereich', 'name') in ('name', 'inhalt'), f'{action}: suchbereich ist name oder inhalt.')
    for key in ('inhalt', 'dateiname', 'trefferfilter'):
        counts(key)
    for key in ('haken', 'haken_danach', 'unterzeilen', 'fundstelle_liefert'):
        words(key)
    words('danach', AFTER_ACTIONS)
    words('arten', LOAD_KINDS)
    words('mit_orig_keyword', HISTORY_KINDS)
    words('ohne_orig_keyword', HISTORY_KINDS)
