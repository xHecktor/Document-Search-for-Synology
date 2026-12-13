"""Teil S-c: Testlauf-Aktionen für Plan 0481 „Wie getippt nehmen“ (Entwurf suchwoerter-0452e H,
Legende 1 und 7; mit Treffern kein Band, Entscheidung 02.12.).

``wie_getippt_angebot`` und ``wie_getippt_schutz`` arbeiten wie Plan 0480 mit erzeugtem Wörterbuch
(„rechung“ → „Rechnung“ eindeutig), mit einem gestellten Suchdienst, der je Wort „liefert“ oder
„liefert nicht“ meldet (keine Anfrage an die NAS), und mit einem Begriffsspeicher im
Testlauf-Ordner (keine Spuren in eigenen Wörtern und gemerkten Begriffen des Anwenders). ``echt_wie_getippt``
stellt nur die Ersetzung; Suche und Proben gehen an die NAS (nur lesend).
"""
import re
from contextlib import contextmanager
from dataclasses import replace
from functools import partial
from time import perf_counter

from .testlauf_echter_weg import _Events, _picture, _wait
from .testlauf_suchwoerter import PAGE, PagedSearch, close_menu, finish, line, link_of, meant_session, open_menu, type_slowly
from .testlauf_wait import wait_ms

WORD = re.compile(r'[^\s()"]+')
_wait_for_completion = partial(_wait, seconds=30)


class ProbeSearch(PagedSearch):
    """Gestellter Dienst für S-c: eine Suche liefert, wenn eines ihrer Wörter in ``liefert`` steht.
    Proben (``size=1``) werden mit ``query_id`` und Zeit festgehalten; ``wirft`` lässt Proben mit
    diesem Wort scheitern, ``dauer_ms`` hält jede Probe an. ``normal_hits`` liefert für die normale
    Suche immer so viele Treffer (Fall ``trefferfilter_vorrang``)."""

    def __init__(self, real, *, liefert=(), wirft='', dauer_ms=0, normal_hits=None, hits=3):
        import threading

        super().__init__(real, hits=hits)
        self.base_hits = hits
        self.liefert = set(liefert)
        self.wirft = wirft
        self.dauer_ms = dauer_ms
        self.normal_hits = normal_hits
        self.probes = []
        self.variant_searches = []  # Runde A, Punkt 3: Schreibweisen (``s…``, S-d/S-e), keine Proben
        self.pages = []
        self.lock = threading.Lock()

    def search(self, keyword, mode, offset, event, **options):
        from .errors import SearchError, UserCancelled
        from .search.models import SearchHit, SearchPage
        from .search.service import SearchResults

        words = set(WORD.findall(keyword)) - {'OR', 'AND', 'NOT'}
        delivered = bool(words & self.liefert)
        if options.get('probe_only'):
            record = dict(suchtext=keyword, query_id=options.get('query_id'), size=1, beginn=perf_counter())
            # Runde A, Punkt 3: Proben aus S-c haben ``p…`` (``search_typed.py``); die Variantensuchen der
            # Schreibweisen (``s…``, ``search_name_spellings.py``) fragen ebenfalls nur eine Seite ab.
            with self.lock:
                (self.probes if is_probe(record['query_id']) else self.variant_searches).append(record)
            if self.dauer_ms and event is not None and event.wait(self.dauer_ms / 1000):
                raise UserCancelled()
            if self.wirft and self.wirft in words:
                record.update(fehler=True, ende=perf_counter())
                raise SearchError('Gestellter Fehler der Probe.')
            record.update(liefert=delivered, ende=perf_counter())
            hits = (SearchHit(name='Probe.pdf', share_path='/erfunden/probe.pdf', nas_path='/erfunden/probe.pdf',
                              is_dir=False, extension='pdf', doc_id='probe'),) if delivered else ()
            return SearchResults(SearchPage(hits, len(hits), 0, 1), (None,) * len(hits), keyword, mode)
        # Auftrag 44 S: Zahl je Abfrage übergeben. Über ``self.hits`` allein lieferte unter Last eine neue Suche
        # die Treffer einer gleichzeitig laufenden älteren (``test_wie_getippt_sc``, „noch 3 Treffer“).
        total = self.normal_hits if self.normal_hits is not None else self.base_hits if delivered else 0
        self.hits = total  # für die gestellte Zählung (``indicate``)
        record = dict(suchtext=keyword, offset=offset, query_id=options.get('query_id'), beginn=perf_counter())
        result = super().search(keyword, mode, offset, event, _hits=total, **options)
        record['ende'] = perf_counter()
        with self.lock:
            self.pages.append(record)
        return result


def is_probe(query_id):
    """Abfrage einer Probe aus S-c (``search_typed.py``: ``'p' + token``)."""
    return str(query_id or '').startswith('p')


@contextmanager
def typed_session(runner, name, *, liefert=(), wirft='', dauer_ms=0, normal_hits=None, hits=3):
    """Wie ``meant_session`` (Plan 0480), dazu der gestellte Dienst für Proben und ein eigener
    Begriffsspeicher im Testlauf-Ordner; danach alles zurück."""
    from .search.related_terms import TermsStore
    from .testlauf_runde_0460g import _stage_search

    with meant_session(runner, hits=hits) as session:
        flow, related = session['flow'], session['related']
        runtime = flow.runtime
        staged = ProbeSearch(session['staged'].real, liefert=liefert, wirft=wirft, dauer_ms=dauer_ms,
                             normal_hits=normal_hits, hits=hits)
        _stage_search(runtime, staged)
        # Plan 0481 prüft S-c; der gestellte Dienst hielte Anfragen von S-e (Plan 0520) für Proben.
        runtime.config = replace(runtime.config, content_spellings=False)
        path = runner.directory / f'begriffe-{name}.json'
        if path.exists():
            path.unlink()
        saved_store = runtime.related
        runtime.related = TermsStore(path)
        reset_typed(related)
        session.update(staged=staged, store_path=path)
        try:
            yield session
        finally:
            related.cancel_typed_probes()
            reset_typed(related)
            runtime.related = saved_store


@contextmanager
def probes_switched(related, enabled):
    """Runde S-c2: Proben über ``typed_probes_enabled`` (``search_typed.py``) an oder aus; danach der
    alte Wert (auch der Wert der Klasse, wenn die Instanz keinen eigenen hatte)."""
    missing = object()
    saved = related.__dict__.get('typed_probes_enabled', missing)
    related.typed_probes_enabled = enabled
    try:
        yield
    finally:
        if saved is missing:
            related.__dict__.pop('typed_probes_enabled', None)
        else:
            related.typed_probes_enabled = saved


def reset_typed(related):
    state = related.typed_state()
    state.update(pending=None, offers=None, task=None)
    related.meant_state()['auto'].clear()


def search_with_enter(session):
    """Enter wie ein Anwender; wartet, bis die normale Suche steht und die Proben dieser Suche fertig sind."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    field, flow, related, staged = session['field'], session['flow'], session['related'], session['staged']
    before = related.typed_probe_runs()
    pages = len(staged.pages)
    QTest.keyClick(field, Qt.Key.Key_Return)
    return settle(session, before, pages)


def settle(session, before, pages, new=None, *, menu_status=''):
    """Bis die neue normale Suche ihre erste Seite hat, nicht mehr läuft und ihre Proben fertig sind.
    ``new(suchtext)`` erkennt die Seite der neuen Suche (Auftrag 44 S: unter Last kam vorher noch eine Seite
    der alten an). Ergebnis: Eintrag des Protokolls der Proben oder ``None`` (keine Proben)."""
    flow, related, staged = session['flow'], session['related'], session['staged']
    def page_matches():
        return len(staged.pages) > pages and (new is None or new(staged.pages[-1]['suchtext']))

    def search_status():
        progress = flow.search_progress
        return ('Die gestellte Suche endet nicht. '
                f'Neue Seiten={len(staged.pages) - pages}, passende Seite={page_matches()}, '
                f'Suche läuft={flow.search_running()}, lädt={progress.loading}, '
                f'Nachladen={progress.prefetch_pending}, Zählung={progress.count_state}'
                + (f'. {menu_status}' if menu_status else ''))

    _wait_for_completion(lambda: page_matches() and not flow.search_running(), message=search_status)
    wait_ms(100)
    log = related.typed_probe_log()
    if related.typed_probe_runs() > before:
        _wait_for_completion(lambda: log[-1]['ergebnis'] is not None, message='Die Proben enden nicht.')
        wait_ms(50)
        return log[-1]
    return None


def menu_view(menu):
    """Texte des Menüs in Reihenfolge (Abschnitte, Unterüberschriften, Einträge)."""
    from PySide6.QtWidgets import QLabel, QWidgetAction

    rows = []
    for action in menu.actions():
        if isinstance(action, QWidgetAction) and isinstance(action.defaultWidget(), QLabel):
            rows.append(action.defaultWidget().text())
        elif not action.isSeparator():
            rows.append(action.text())
    return rows


def click_action(menu, key):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    action = next((item for item in menu.actions() if item.data() == key), None)
    if action is None:
        raise AssertionError(f'„{key}“ fehlt im Menü: {menu_view(menu)}')
    QTest.mouseClick(menu, Qt.MouseButton.LeftButton, pos=menu.actionGeometry(action).center())
    QApplication.processEvents()


def visible_texts(window, sentence):
    """Sichtbare Beschriftungen im Fenster mit ``sentence`` (Band über der Liste wäre eine)."""
    from PySide6.QtWidgets import QLabel

    return [label.text() for label in window.findChildren(QLabel) if label.isVisible() and sentence in label.text()]


def probe_values(staged, normal_ids):
    probes = list(staged.probes)
    return dict(proben=len(probes), proben_size=sorted({probe['size'] for probe in probes}),
                schreibweisen_abfragen=len(staged.variant_searches),
                query_ids=[probe['query_id'] for probe in probes],
                eigene_query_id=len({probe['query_id'] for probe in probes}) == len(probes)
                and not ({probe['query_id'] for probe in probes} & set(normal_ids)),
                dauer_ms=[round((probe.get('ende', probe['beginn']) - probe['beginn']) * 1000, 1) for probe in probes])


def uncheck_also(session, word, typed):
    """„auch ‚…‘ mitsuchen“ im Menü am Wort abwählen; das Schließen sucht neu."""
    from .testlauf_suchwoerter import click_entry

    related, staged = session['related'], session['staged']
    before, pages = related.typed_probe_runs(), len(staged.pages)
    menu, _ = open_menu(session['bar'], word)
    key = 'term:' + typed
    # Auftrag 44 S: Das Menü baut seine Einträge nach dem Öffnen noch einmal um (Nachladen); ein gemerkter
    # Eintrag ist dann gelöscht und ein Klick kann ins Leere gehen. Den Eintrag deshalb jedes Mal neu holen,
    # erst klicken, wenn er drei Runden ruhig unter der Klickstelle liegt, und das Abwählen prüfen.
    from shiboken6 import isValid

    last = {}

    def entry():
        item = menu._checks.get(key)
        return item if item is not None and isValid(item) else None

    def steady():
        item = entry()
        if item is None:
            last.clear()
            return False
        rect = menu.actionGeometry(item)
        same = last.get('item') is item and last.get('rect') == rect and menu.actionAt(rect.center()) is item
        last.update(item=item, rect=rect, runs=last.get('runs', 0) + 1 if same else 0)
        return last['runs'] >= 3

    def checked():
        item = entry()
        return item.isChecked() if item is not None else None

    before_click, after_click = [], []
    at_close = None

    def record_close():
        nonlocal at_close
        at_close = checked()

    def menu_status():
        return (f'Häkchen vor Klick={before_click}, nach Klick={after_click}, '
                f'beim Schließen={at_close}')

    menu.aboutToHide.connect(record_close)
    try:
        try:
            for attempt in range(3):
                last.clear()
                _wait_for_completion(steady, message=f'Der Eintrag „{typed}“ liegt nicht ruhig im Menü.')
                before_click.append(checked())
                if before_click[-1] is False:
                    if not after_click:
                        raise AssertionError(f'„{typed}“ mitsuchen ist schon vor dem ersten Klick abgewählt.')
                    break
                click_entry(menu, key)
                after_click.append(checked())
                try:
                    _wait(lambda: checked() is False, 1, '')
                    break
                except AssertionError:
                    if attempt == 2:
                        raise AssertionError(f'„{typed}“ mitsuchen lässt sich nicht abwählen.') from None
        finally:
            close_menu(menu)
    except AssertionError as error:
        raise AssertionError(f'{error} {menu_status()}') from error
    if at_close is not False:
        raise AssertionError(f'„{typed}“ mitsuchen ist beim Schließen nicht abgewählt. {menu_status()}')
    folded = typed.casefold()
    return settle(session, before, pages, new=lambda text: folded not in text.casefold(), menu_status=menu_status())


# wie_getippt_angebot --------------------------------------------------------------
def offer_step(runner, step):
    """``wie_getippt_angebot`` (Abnahme S-c, Punkte 1 bis 6 und 10). Mit ``ohne_proben`` (Runde S-c2,
    nur Fall ``kein_neues_proben``) derselbe Ablauf mit ausgeschalteten Proben: kein Angebot erwartet
    und keins geprüft; ``ui_stall`` gilt wie sonst (Vergleich, ob der Hänger von den Proben kommt)."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    from .search.result_filters import ResultFilters
    from .testlauf_suchwoerter import click_entry
    from .ui.main.search_words import menu_captions

    case = step['fall']
    problems = []
    hits = 3 * PAGE if case == 'kein_neues_proben' else 3
    options = dict(liefert=step.get('liefert', ()), wirft=step.get('probe_wirft', ''),
                   dauer_ms=step.get('probe_dauer_ms', 0), hits=hits,
                   normal_hits=3 if case == 'trefferfilter_vorrang' else None)
    if case == 'probe_fehler' and not options['liefert']:
        options['liefert'] = ('rechung',)
    if case == 'text_geaendert' and not options['liefert']:
        options['liefert'] = ('rechung',)
    without_probes = bool(step.get('ohne_proben'))
    with _Events({'ui_stall', 'typed_probe'}) as events, typed_session(runner, 'angebot-' + case, **options) as session, \
            probes_switched(session['related'], not without_probes):
        window, field, related, bar, flow, staged = (session[key] for key in ('window', 'field', 'related', 'bar', 'flow', 'staged'))
        type_slowly(field, step['tippen'])
        wait_ms(700)
        values = dict(fall=case, getippt=step['tippen'])
        if without_probes:
            values['ohne_proben'] = True
        if step.get('waehle'):
            word, value = step['waehle']
            menu, _ = open_menu(bar, word)
            click_entry(menu, 'meant:' + value)
            close_menu(menu)
            values['gewaehlt'] = field.text()
        if case == 'text_geaendert':
            pages, before = len(staged.pages), related.typed_probe_runs()
            QTest.keyClick(field, Qt.Key.Key_Return)
            _wait_for_completion(lambda: staged.probes, message='Die Proben starten nicht.')
            field.setCursorPosition(len(field.text()))
            type_slowly(field, step['waehrenddessen_tippen'])
            _wait_for_completion(
                lambda: len(staged.pages) > pages and related.typed_probe_runs() > before
                and related.typed_probe_log()[-1]['ergebnis'] is not None, message='Die Proben enden nicht.')
            wait_ms(100)
            entry = related.typed_probe_log()[-1]
        else:
            entry = search_with_enter(session)
        text = field.text().strip()
        normal_ids = [page['query_id'] for page in staged.pages]
        values.update(feld=field.text(), zeile=line(bar), ergebnis=entry['ergebnis'] if entry else None,
                      **probe_values(staged, normal_ids))
        offers = related.typed_offers()
        values['angebote'] = offers
        if case in ('angebot', 'klick', 'ohne_treffer', 'trefferfilter_vorrang', 'kein_neues_proben') and not without_probes:
            if not offers:
                problems.append(f'Kein Angebot: {values}')
        if 'proben' in step and values['proben'] != step['proben']:
            problems.append(f'{values["proben"]} Proben statt {step["proben"]}')
        if step.get('proben_size') and values['proben_size'] not in ([], [step['proben_size']]):
            problems.append(f'Proben mit size {values["proben_size"]} statt {step["proben_size"]}')
        if step.get('eigene_query_id') and not values['eigene_query_id']:
            problems.append(f'Proben ohne eigene query_id: {values["query_ids"]} (normal {normal_ids})')
        if step.get('start_nach_erster_seite') and staged.probes:
            first_page = min(page['ende'] for page in staged.pages if page['offset'] == 0)
            values['start_nach_erster_seite_ms'] = round((min(probe['beginn'] for probe in staged.probes) - first_page) * 1000, 1)
            if values['start_nach_erster_seite_ms'] < 0:
                problems.append(f'Proben vor der ersten Seite: {values["start_nach_erster_seite_ms"]} ms')
        if step.get('angebot') is False and offers:
            problems.append(f'Angebot, obwohl keins erwartet: {offers}')
        if case == 'angebot':
            offer = related.typed_offer('rechung')
            sentence = offer['sentence'] if offer else ''
            item = next((item for item in values['zeile'] if item[0] == 'Rechnung'), None)
            link = link_of(bar, 'Rechnung')
            values.update(zeile_tooltip=link.toolTip() if link is not None else '', wellig=field.marks(),
                          gepunktet=field.changed_marks(), band=visible_texts(window, sentence),
                          meinten_sie=related.unclear_words(text), hinweis=window.meant_notice.texts())
            if step.get('zeile_art') and (item is None or item[1] != step['zeile_art'] or item[2] != '+1'):
                problems.append(f'Zeile: „Rechnung“ nicht {step["zeile_art"]} mit „+1“: {values["zeile"]}')
            if step.get('zeile_tooltip') and values['zeile_tooltip'] != sentence:
                problems.append(f'Tooltip {values["zeile_tooltip"]!r}')
            if step.get('feld_unveraendert') and (values['wellig'] or [(a, b, t) for a, b, t in values['gepunktet']] != [(8, 16, 'rechung')]):
                problems.append(f'Feld nicht unverändert gepunktet: {values["wellig"]}, {values["gepunktet"]}')
            if step.get('kein_band') and (values['band'] or values['hinweis']['ueber_liste'] or values['hinweis']['leer']):
                problems.append(f'Band oder Hinweis über der Liste: {values["band"]}, {values["hinweis"]}')
            if step.get('nicht_in_meinten_sie') and values['meinten_sie']:
                problems.append(f'Wort zählt als unklar für „Meinten Sie“: {values["meinten_sie"]}')
            if step.get('bild'):
                _picture(runner, bar.word_line, 'wie-getippt-zeile')
            menu, opened = open_menu(bar, 'Rechnung')
            rows = menu_view(menu)
            values.update(menue=rows, menue_oeffnen_ms=opened, menue_unterueberschriften=menu_captions(menu))
            if step.get('menue_satz') and (not values['menue_unterueberschriften']
                                           or values['menue_unterueberschriften'][0] != sentence):
                problems.append(f'Satz nicht zuerst im Menü: {values["menue_unterueberschriften"]}')
            for word, note in (step.get('menue_notizen') or {}).items():
                choice = next((a for a in menu.actions() if a.data() == 'meant:' + word), None)
                if choice is None or not choice.text().partition("\t")[2]:
                    problems.append(f'„{word}“ ohne Notiz „{note}“: {rows}')
            wanted = step.get('menue_aktion')
            if wanted:
                typed_row = next((index for index, row in enumerate(rows) if row.startswith('rechung\t')), None)
                if typed_row is None or typed_row + 1 >= len(rows) or not any(a.data() == "use_as_typed" for a in menu.actions()):
                    problems.append(f'„{wanted}“ nicht direkt unter „wie getippt“: {rows}')
            if step.get('bild'):
                _picture(runner, menu, 'wie-getippt-menue')
            close_menu(menu)
        elif case == 'klick':
            before, pages = related.typed_probe_runs(), len(staged.pages)
            menu, _ = open_menu(bar, 'Rechnung')
            click_action(menu, 'use_as_typed')
            after = settle(session, before, pages)
            values.update(feld=field.text(), markierung=bool(field.marks() or field.changed_marks()),
                          eigene_woerter=sorted(flow.runtime.related.own_words),
                          neu_gesucht=staged.pages[-1]['suchtext'], angebot_danach=bool(related.typed_offers()),
                          proben_danach=after['ergebnis'] if after else None)
            if field.text() != step['erwartet_feld']:
                problems.append(f'Feld {field.text()!r} statt {step["erwartet_feld"]!r}')
            if values['markierung'] != step.get('markierung', False):
                problems.append(f'Markierung nach dem Klick: {field.marks()}, {field.changed_marks()}')
            if step['eigenes_wort'].casefold() not in flow.runtime.related.own_words:
                problems.append(f'„{step["eigenes_wort"]}“ nicht in den eigenen Wörtern: {values["eigene_woerter"]}')
            if step.get('neu_gesucht') and len(staged.pages) <= pages:
                problems.append('Klick sucht nicht neu')
            if values['angebot_danach'] != step.get('angebot_danach', False):
                problems.append(f'Angebot nach dem Klick: {related.typed_offers()}')
            if step.get('erneut_tippen'):
                field.clear()
                type_slowly(field, step['erneut_tippen'])
                wait_ms(700)
                related.offer_replacements(final=True)
                wait_ms(100)
                again = step['erneut_tippen'].strip()
                values.update(erneut_feld=field.text(), erneut_wellig=[field.text()[a:b] for a, b in field.marks()])
                if (field.text().strip() != again) != step.get('erneut_ersetzt', False):
                    problems.append(f'Erneut getippt: {field.text()!r}')
                if bool(values['erneut_wellig']) != step.get('erneut_wellig', False):
                    problems.append(f'Erneut getippt wellig: {values["erneut_wellig"]}')
        elif case in ('ohne_treffer', 'trefferfilter_vorrang'):
            entry = uncheck_also(session, 'Rechnung', 'rechung') if step.get('mitsuchen_aus') else entry
            values.update(zweite_suche=staged.pages[-1]['suchtext'], ergebnis_zweite=entry['ergebnis'] if entry else None,
                          treffer=len(window.model.rows), angebote=related.typed_offers())
            if case == 'trefferfilter_vorrang':
                window.filters.restore(replace(window.filters.current, extensions='zzz'))
                window.proxy.set_filters(replace(window.proxy.filters, extensions='zzz'))
                flow.update_load_controls()
                related.update_meant_notice()
                wait_ms(200)
                texts = window.meant_notice.texts()
                values.update(hinweis=texts, leermeldung=window.empty_notice.text(),
                              leer_grund=window.empty_notice.property("emptyReason"))
                if texts['leer'] or texts['ueber_liste']:
                    problems.append(f'Trefferfilter haben Vorrang, kein Folgeangebot: {texts}')
                if values['leer_grund'] != 'filtered' or not values['leermeldung']:
                    problems.append(f'Meldung der Trefferfilter fehlt: {values["leermeldung"]!r}')
                window.filters.restore(ResultFilters())
                window.proxy.set_filters(ResultFilters())
                return finish(values, problems, events)
            notice = window.meant_notice
            empty = window.connection_notice.empty
            button = notice.button
            values.update(hinweis=notice.texts(), knopf=button.text() if button is not None else '',
                          knopf_hervorgehoben=bool(getattr(button, 'primary', False)),
                          satz=empty.question.text() if not empty.question.isHidden() else '',
                          zeile_ohne_treffer=line(bar))
            if values['treffer']:
                problems.append(f'Nach „mitsuchen“ aus noch {values["treffer"]} Treffer')
            offer = related.typed_offer('rechung')
            if not offer or values['satz'] != offer['sentence'] or button is None:
                problems.append(f'Leerer Bereich: {values["hinweis"]}')
            if step.get('knopf_hervorgehoben') and not values['knopf_hervorgehoben']:
                problems.append('Knopf „Wie getippt nehmen“ nicht hervorgehoben')
            if not any(item[0] == 'Rechnung' and item[1] == 'typo' for item in values['zeile_ohne_treffer']):
                problems.append(f'Markierung in der Zeile fehlt ohne Treffer: {values["zeile_ohne_treffer"]}')
            if step.get('bild'):
                _picture(runner, window.results_container if hasattr(window, 'results_container') else window,
                         'wie-getippt-ohne-treffer')
            if button is not None and step.get('weg') == 'leerer_bereich':
                before, pages = related.typed_probe_runs(), len(staged.pages)
                QTest.mouseClick(button, Qt.MouseButton.LeftButton)
                settle(session, before, pages)
                values.update(feld_nach_klick=field.text(), eigene_woerter=sorted(flow.runtime.related.own_words),
                              hinweis_nach_klick=window.meant_notice.texts(), neu_gesucht=staged.pages[-1]['suchtext'])
                if field.text().strip() != 'angebot rechung' or field.changed_marks() or field.marks():
                    problems.append(f'Klick im leeren Bereich: Feld {field.text()!r}')
                if 'rechung' not in flow.runtime.related.own_words:
                    problems.append('Klick im leeren Bereich: „rechung“ nicht in den eigenen Wörtern')
                if related.typed_offers() or values['hinweis_nach_klick']['leer']:
                    problems.append(f'Folgeangebot nach dem Klick: {values["hinweis_nach_klick"]}')
        elif case == 'probe_fehler':
            values.update(meldung=window.status.text() if window.status.isVisible() else '',
                          modal=QApplication.activeModalWidget() is not None, hinweis=window.meant_notice.texts())
            if values['ergebnis'] != 'probe_fehler':
                problems.append(f'Grund im Protokoll {values["ergebnis"]!r} statt „probe_fehler“')
            if step.get('meldung') is False and (values['modal'] or 'Probe' in values['meldung'] or values['hinweis']['leer']):
                problems.append(f'Meldung zur Probe: {values}')
        elif case == 'text_geaendert':
            values['verworfen'] = values['ergebnis'] == 'text_geaendert'
            if step.get('verworfen') and not values['verworfen']:
                problems.append(f'Ergebnis nicht verworfen: {values["ergebnis"]}')
            if any(kind == 'typo' and text == 'Rechnung' for text, kind, _ in line(bar)):
                problems.append(f'Markierung nach geändertem Text: {line(bar)}')
        elif case == 'kein_neues_proben':
            before = len(staged.probes)
            done = []
            for action in step.get('danach', []):
                if action == 'blaettern':
                    if flow.search_progress.last_results is not None and flow.search_progress.last_results.page.next_offset is not None:
                        flow.resume_loading()
                    _wait_for_completion(lambda: not flow.search_running(), message='Blättern endet nicht.')
                elif action == 'sortieren':
                    window.table.sortByColumn(0, Qt.SortOrder.DescendingOrder)
                    wait_ms(100)
                    window.table.sortByColumn(0, Qt.SortOrder.AscendingOrder)
                elif action == 'trefferfilter':
                    window.filters.restore(ResultFilters(extensions='pdf'))
                    window.proxy.set_filters(ResultFilters(extensions='pdf'))
                    wait_ms(100)
                    window.filters.restore(ResultFilters())
                    window.proxy.set_filters(ResultFilters())
                wait_ms(200)
                done.append(action)
            values.update(danach=done, seiten=len(staged.pages), weitere_proben=len(staged.probes) - before,
                          angebot_bleibt=bool(related.typed_offers()))
            if values['weitere_proben'] != step.get('weitere_proben', 0):
                problems.append(f'{values["weitere_proben"]} weitere Proben nach {done}')
        values['protokoll'] = [record.get('reason') for record in events.records
                               if record.get('event') == 'typed_probe' and record.get('state') == 'end']
        return finish(values, problems, events)


# wie_getippt_schutz -----------------------------------------------------------------
def protect_step(runner, step):
    """``wie_getippt_schutz`` (Abnahme S-c, Punkt 7): je Weg mit Neustart (neu geladener
    Begriffsspeicher, leere Zustände); dauerhaft geschützt nach „Auswahl … merken“ mit „wie getippt“,
    „nicht mehr als Fehler markieren“ und „Wie getippt nehmen“; „wie getippt“ allein gilt nur für
    diese Suche."""
    from .search.related_terms import TermsStore
    from .testlauf_suchwoerter import click_entry

    way = step['weg']
    typed = step['tippen']
    word = typed.strip()
    problems = []
    with _Events({'ui_stall'}) as events, typed_session(runner, 'schutz-' + way, liefert=('rechung',)) as session:
        window, field, related, bar, flow, staged = (session[key] for key in ('window', 'field', 'related', 'bar', 'flow', 'staged'))
        type_slowly(field, typed)
        _wait_for_completion(lambda: field.text().strip() == 'Rechnung',
                             message=lambda: f'„{word}“ wird nicht ersetzt: {field.text()!r}')
        values = dict(weg=way, vorher=field.text())
        if way == 'angebot':
            search_with_enter(session)
            if not related.typed_offers():
                raise AssertionError(f'Kein Angebot: {line(bar)}')
            menu, _ = open_menu(bar, 'Rechnung')
            click_action(menu, 'use_as_typed')
            wait_ms(200)
        else:
            menu, _ = open_menu(bar, 'Rechnung')
            click_entry(menu, 'meant:' + word)
            wait_ms(100)
            if way == 'auswahl_merken':
                click_entry(menu, 'remember:' + word)
            elif way == 'nicht_als_fehler':
                click_entry(menu, 'own:' + word)
            close_menu(menu)
        values['nach_weg'] = field.text()
        _wait_for_completion(lambda: not flow.search_running(), message='Suche endet nicht.')
        if step.get('neustart', True):
            # Neustart: Begriffsspeicher neu von der Platte, Zustände der Suche leer.
            flow.runtime.related = TermsStore(session['store_path'])
            related.word_results().clear()
            for key in ('as_typed', 'replaced', 'reverted', 'auto'):
                related.meant_state()[key].clear()
            reset_typed(related)
            bar.word_terms, bar.word_info = ('', ()), ('', {})
        field.clear()
        field.set_changed_marks([])
        type_slowly(field, typed)
        _wait_for_completion(
            lambda: related.word_result(word) is not None or word.casefold() in flow.runtime.related.own_words,
            message=f'Prüfung von „{word}“ fehlt.')
        wait_ms(300)
        related.offer_replacements(final=True)
        wait_ms(100)
        query = flow.prepared_query()
        values.update(feld=field.text(), zeile=line(bar), wellig=[field.text()[a:b] for a, b in field.marks()],
                      suchanfrage=query.search_text, eigene_woerter=sorted(flow.runtime.related.own_words))
        replaced = field.text().strip() != word
        values['ersetzt'] = replaced
        if replaced != step['ersetzt']:
            problems.append(f'Nach Neustart {"ersetzt" if replaced else "nicht ersetzt"}: {field.text()!r}')
        if 'wellig' in step and bool(values['wellig']) != step['wellig']:
            problems.append(f'Wellenlinie nach Neustart: {values["wellig"]}')
        if not step['ersetzt']:
            # Feld, Zeile und Suchanfrage gleich: nur das Getippte.
            if values['zeile'] != [(word, 'plain', '')] or query.search_text != word:
                problems.append(f'Zeile oder Suchanfrage weichen ab: {values["zeile"]}, {query.search_text!r}')
        _picture(runner, bar, f'wie-getippt-schutz-{way}')
        return finish(values, problems, events)


# echt_wie_getippt -------------------------------------------------------------------
PAGE_SLOT_WAIT_MS = 500  # Abnahme S-c, Punkt 10 (gelockert nach Testlauf 0481, 02.12.)


class _TimedEvents(_Events):
    """Wie ``_Events``, dazu die Ankunftszeit je Ereignis (``zeit``, ``perf_counter``): Diagnose-Ereignisse
    tragen keine Zeit, die Wartezeit auf einen Platz muss aber der Zeit der Proben zugeordnet werden."""

    def listen(self, record):
        if record.get('event') in self.names:
            record['zeit'] = perf_counter()
            self.records.append(record)


def split_1600(records, mark):
    """Runde S-c1 (1): Fehler 1600 (``search_retry`` und ``failure`` mit ``code`` 1600) des Laufs mit
    Proben und des Vergleichslaufs ohne Proben. Zum Vergleichslauf gehört alles vor ``mark`` und alles,
    was ein dort gestarteter Auftrag (``task_start`` vor ``mark``) danach noch meldet."""
    earlier = {record.get('request') for record in records[:mark]
               if record.get('event') == 'task_start' and record.get('request') is not None}
    own, comparison = [], []
    for index, record in enumerate(records):
        if record.get('event') not in ('search_retry', 'failure') or record.get('code') != 1600:
            continue
        (comparison if index < mark or record.get('request') in earlier else own).append(record)
    return own, comparison


def page_slot_waits(records, begin, end):
    """Runde S-c1 (2): Wartezeit auf einen Platz (``nas_slot_wait``) je Seite des Nachladens (Auftrag
    der Art ``fetch``), soweit die Wartezeit in die Zeit der Proben (``begin`` bis ``end``) fällt; eine
    Seite mit mehreren Wartezeiten (Wiederholung) zählt mit deren Summe. Nur Aufträge, deren
    ``task_start`` in ``records`` liegt."""
    kinds = {record['request']: record.get('kind') for record in records
             if record.get('event') == 'task_start' and record.get('request') is not None}
    pages = {}
    for record in records:
        if record.get('event') != 'nas_slot_wait' or kinds.get(record.get('request')) != 'fetch':
            continue
        elapsed = float(record.get('elapsed_ms') or 0)
        stop = record.get('zeit')
        if stop is None or stop < begin or stop - elapsed / 1000 > end:
            continue
        pages[record['request']] = pages.get(record['request'], 0) + elapsed
    return [dict(request=request, wartezeit_ms=round(total, 1)) for request, total in pages.items()]


def real_step(runner, step):
    """``echt_wie_getippt`` (Abnahme S-c, Punkte 9 und 10): Ersetzung gestellt, Suche und Proben an
    die NAS (nur lesend). Vergleich der ersten Seite mit und ohne Proben, kein Fehler 1600, Angebot
    höchstens ``angebot_hoechstens_ms`` nach der ersten Seite; Dauer und ``query_id`` je Probe,
    Wartezeit auf einen Platz je Verbindung. Runde S-c1: Fehler 1600 zählen nur im Lauf mit Proben
    (normale Suche und Proben), die des Vergleichslaufs stehen ungewertet in ``fehler_1600_vergleich``;
    eine Seite des Nachladens wartet, solange Proben laufen, höchstens ``PAGE_SLOT_WAIT_MS`` auf einen
    Platz."""
    window = runner.window
    flow = window.search_flow_part
    related = flow.related
    field = window.search_input
    typed, fix = step['wort'], step['korrektur_gestellt']
    problems = []
    saved_text = field.text()
    names = {'ui_stall', 'search_retry', 'failure', 'nas_slot_wait', 'typed_probe', 'search_request', 'task_start'}

    def run(probes):
        related.typed_probes_enabled = probes
        _wait(lambda: not flow.search_running(), 60, 'Suche aus dem Schritt davor läuft noch.')
        field.clear()
        field.setText(fix)
        field.set_changed_marks([(0, len(fix), typed)])
        related.meant_state()['auto'].add(typed.casefold())
        before = related.typed_probe_runs()
        started = perf_counter()
        flow.start_search()
        state = related.typed_state()
        _wait(lambda: state.get('first_page_at') is not None, 60, 'Die erste Seite kommt nicht.')
        _wait(lambda: flow.search_progress.first_visible_page_at is not None or not flow.search_running(), 60,
              'Die erste Seite erscheint nicht in der Liste.')
        page = flow.search_progress.first_search_request
        first = [(hit.account_id, hit.share_path, hit.name) for hit, _ in window.model.rows[:page['size']]]
        entry = None
        if probes:
            _wait(lambda: related.typed_probe_runs() > before and related.typed_probe_log()[-1]['ergebnis'] is not None,
                  30, 'Die Proben enden nicht.')
            entry = related.typed_probe_log()[-1]
        values = dict(erste_seite=first, query_id=page['query_id'], suchtext=page['query'].search_text,
                      bis_erste_seite_ms=round((state['first_page_at'] - started) * 1000), eintrag=entry,
                      angebot=bool(related.typed_offer(typed)), zeile=line(window.search_bar))
        flow.cancel_search()  # weiteres Nachladen gehört nicht zum Schritt
        return values

    with _TimedEvents(names) as events:
        try:
            without = run(False) if step.get('hauptsuche_unveraendert') else None
            mark = len(events.records)
            with_probes = run(True)
        finally:
            related.__dict__.pop('typed_probes_enabled', None)
            flow.cancel_search()
            related.meant_state()['auto'].discard(typed.casefold())
            field.set_changed_marks([])
            field.setText(saved_text)
    entry = with_probes['eintrag'] or {}
    probes = [dict(art=kind, query_id=item.get(kind, {}).get('query_id'), dauer_ms=item.get(kind, {}).get('dauer_ms'),
                   liefert=item.get(kind, {}).get('liefert'), fehler=item.get(kind, {}).get('fehler'))
              for item in entry.get('proben', []) for kind in ('getippt', 'korrektur')]
    records = events.records[mark:]
    retries, comparison = split_1600(events.records, mark)
    waits = [record.get('elapsed_ms') for record in records if record.get('event') == 'nas_slot_wait']
    offer_ms = round((entry['ende'] - entry['beginn']) * 1000) if entry.get('ende') else None
    pages = page_slot_waits(records, entry['beginn'], entry['ende']) if entry.get('ende') else []
    page_max = max((page['wartezeit_ms'] for page in pages), default=0)
    values = dict(wort=typed, korrektur_gestellt=fix, suchtext=with_probes['suchtext'], query_id=with_probes['query_id'],
                  proben=probes, ergebnis=entry.get('ergebnis'), angebot=with_probes['angebot'], angebot_nach_ms=offer_ms,
                  fehler_1600=len(retries), fehler_1600_vergleich=len(comparison), platz_wartezeit_ms=waits,
                  platz_wartezeit_seiten_ms=pages, platz_wartezeit_seite_hoechstens_ms=page_max,
                  platz_wartezeit_grenze_ms=PAGE_SLOT_WAIT_MS, zeile=with_probes['zeile'],
                  anfragen=sum(record.get('event') == 'search_request' for record in records))
    if with_probes['angebot'] != step['angebot']:
        problems.append(f'Angebot {with_probes["angebot"]} statt {step["angebot"]} ({entry.get("ergebnis")})')
    if step.get('fehler_1600') is False and retries:
        problems.append(f'Fehler 1600 im Lauf mit Proben: {len(retries)}')
    if page_max > PAGE_SLOT_WAIT_MS:
        problems.append(f'Seite des Nachladens wartet während der Proben {page_max} ms auf einen Platz '
                        f'(höchstens {PAGE_SLOT_WAIT_MS} ms)')
    if any(probe['query_id'] == with_probes['query_id'] for probe in probes):
        problems.append('Probe mit der query_id der normalen Suche')
    if step.get('angebot') and step.get('angebot_hoechstens_ms') and (offer_ms is None or offer_ms > step['angebot_hoechstens_ms']):
        problems.append(f'Angebot {offer_ms} ms nach der ersten Seite')
    if without is not None:
        values['ohne_proben'] = dict(query_id=without['query_id'], bis_erste_seite_ms=without['bis_erste_seite_ms'],
                                     treffer_erste_seite=len(without['erste_seite']))
        values['hauptsuche_gleich'] = sorted(without['erste_seite']) == sorted(with_probes['erste_seite'])
        if not values['hauptsuche_gleich']:
            problems.append('Normale Suche liefert mit Proben andere Treffer als ohne')
    return finish(values, problems, events)


# operator_rueckgaengig --------------------------------------------------------------
def operator_undo_step(runner, step):
    """``operator_rueckgaengig`` (Runde S-c3, 2): je Befehl aus dem Menü des Suchfelds („Ausschließen
    (NOT)“, „Alternative hinzufügen (OR)“, „Als Phrase“, „Wortanfang (*)“) am Wort ``wort`` in ``text``
    (seit Auftrag 44 Nacharbeit 5 heißen die ersten beiden „Ausschließen“ und „Alternative hinzufügen“):
    Text nach dem Befehl, nach Strg+Z (``strg_z_ein_schritt``: wieder genau ``text``) und nach Strg+Y
    (``strg_y``: wieder der Text nach dem Befehl); Auswahl des Platzhalters wie bisher."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from .ui.search_bar import SearchBarTexts

    problems = []
    text, word = step['text'], step['wort']
    commands = []
    # Auftrag 44 Nacharbeit (5): Beschriftung ohne „(NOT)“/„(OR)“, Funktionsform; Plan 0481 nennt die alten.
    commands_by_name = {
        "Ausschließen (NOT)": "exclude", "Alternative hinzufügen (OR)": "alternative",
        "Als Phrase": "phrase", "Wortanfang (*)": "prefix",
    }
    term = SearchBarTexts.tr('term', 'placeholder for an alternative word')
    with _Events({'ui_stall'}) as events, meant_session(runner) as session:
        field = session['field']
        for label in step['befehle']:
            field.setText(text)  # Ausgangslage ohne Verlauf (setText leert ihn)
            field.setFocus()
            field.setCursorPosition(text.index(word) + 1)
            command = commands_by_name[label]
            action = next((item for item in field.operator_actions() if item.data() == command), None)
            if action is None or not action.isEnabled():
                problems.append(f'Befehl „{label}“ fehlt oder ist aus')
                continue
            action.trigger()
            wait_ms(50)
            after, selected = field.text(), field.selectedText()
            QTest.keyClick(field, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
            wait_ms(50)
            undone = field.text()
            QTest.keyClick(field, Qt.Key.Key_Y, Qt.KeyboardModifier.ControlModifier)
            wait_ms(50)
            redone = field.text()
            entry = dict(befehl=label, danach=after, auswahl=selected, strg_z=undone, strg_y=redone)
            commands.append(entry)
            if after == text:
                problems.append(f'„{label}“ ändert den Text nicht')
            if label == 'Alternative hinzufügen (OR)' and selected != term:
                problems.append(f'„{label}“: Platzhalter nicht ausgewählt ({selected!r})')
            if step.get('strg_z_ein_schritt', True) and undone != text:
                problems.append(f'„{label}“: Strg+Z ergibt {undone!r} statt {text!r}')
            if step.get('strg_y', True) and redone != after:
                problems.append(f'„{label}“: Strg+Y ergibt {redone!r} statt {after!r}')
        field.setText('')
        values = dict(text=text, wort=word, befehle=commands)
        return finish(values, problems, events)
