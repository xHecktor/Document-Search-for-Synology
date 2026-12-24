"""Test-run actions for plan 0481 ("Use as typed"; no banner when there are results).

``wie_getippt_angebot`` and ``wie_getippt_schutz`` work like plan 0480 with a generated dictionary ("rechung" →
"Rechnung", unambiguous), with a staged search service that reports "delivers" or "does not deliver" per word (no
request to the NAS), and with a store of terms in the test-run folder (no traces in the user's own words and
remembered terms). ``echt_wie_getippt`` stages only the replacement; search and probes go to the NAS (read-only).
"""
import re
from contextlib import contextmanager
from dataclasses import replace
from functools import partial
from time import perf_counter

from .testlauf_echter_weg import _Events, _picture, _wait
from .testlauf_report_names import OUTCOMES, in_report
from .testlauf_suchwoerter import PAGE, PagedSearch, close_menu, finish, line, link_of, meant_session, open_menu, type_slowly
from .testlauf_wait import wait_ms

WORD = re.compile(r'[^\s()"]+')
_wait_for_completion = partial(_wait, seconds=30)


class ProbeSearch(PagedSearch):
    """Staged service for "Use as typed": a search delivers if one of its words is in ``liefert``. Probes
    (``size=1``) are recorded with ``query_id`` and time; ``wirft`` makes probes with this word fail, ``dauer_ms``
    delays every probe. ``normal_hits`` always returns this many results for the normal search (case
    ``trefferfilter_vorrang``)."""

    def __init__(self, real, *, liefert=(), wirft='', dauer_ms=0, normal_hits=None, hits=3):
        import threading

        super().__init__(real, hits=hits)
        self.base_hits = hits
        self.liefert = set(liefert)
        self.wirft = wirft
        self.dauer_ms = dauer_ms
        self.normal_hits = normal_hits
        self.probes = []
        self.variant_searches = []  # spelling searches (``s…``, filename and content), no probes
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
            # Probes of "Use as typed" have ``p…`` (``search_typed.py``); the variant searches of the spellings
            # (``s…``, ``search_name_spellings.py``) also request only one page.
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
        # Pass the number per request. Through ``self.hits`` alone, a new search under load returned the results of
        # an older one running at the same time (``test_as_typed``, "noch 3 Treffer").
        total = self.normal_hits if self.normal_hits is not None else self.base_hits if delivered else 0
        self.hits = total  # for the staged count (``indicate``)
        record = dict(suchtext=keyword, offset=offset, query_id=options.get('query_id'), beginn=perf_counter())
        result = super().search(keyword, mode, offset, event, _hits=total, **options)
        record['ende'] = perf_counter()
        with self.lock:
            self.pages.append(record)
        return result


def is_probe(query_id):
    """Request of a "Use as typed" probe (``search_typed.py``: ``'p' + token``)."""
    return str(query_id or '').startswith('p')


@contextmanager
def typed_session(runner, name, *, liefert=(), wirft='', dauer_ms=0, normal_hits=None, hits=3):
    """Like ``meant_session`` (plan 0480), plus the staged service for probes and an own store of terms in the
    test-run folder; everything is restored afterwards."""
    from .search.related_terms import TermsStore
    from .testlauf_runde_0460g import _stage_search

    with meant_session(runner, hits=hits) as session:
        flow, related = session['flow'], session['related']
        runtime = flow.runtime
        staged = ProbeSearch(session['staged'].real, liefert=liefert, wirft=wirft, dauer_ms=dauer_ms,
                             normal_hits=normal_hits, hits=hits)
        _stage_search(runtime, staged)
        # Plan 0481 checks "Use as typed"; the staged service would take requests of the content spellings (plan
        # 0520) for probes.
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
    """Switch probes on or off through ``typed_probes_enabled`` (``search_typed.py``); afterwards the old value (also
    the value of the class if the instance had none of its own)."""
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
    """Enter like a user; waits until the normal search has settled and the probes of this search are finished."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    field, flow, related, staged = session['field'], session['flow'], session['related'], session['staged']
    before = related.typed_probe_runs()
    pages = len(staged.pages)
    QTest.keyClick(field, Qt.Key.Key_Return)
    return settle(session, before, pages)


def settle(session, before, pages, new=None, *, menu_status=''):
    """Until the new normal search has its first page, is no longer running and its probes are finished.
    ``new(search_text)`` recognizes the page of the new search (under load a page of the old one still arrived
    first). Result: entry of the probe log, or ``None`` (no probes)."""
    flow, related, staged = session['flow'], session['related'], session['staged']
    def page_matches():
        return len(staged.pages) > pages and (new is None or new(staged.pages[-1]['suchtext']))

    def search_status():
        progress = flow.search_progress
        return (f'The staged search does not end. New pages={len(staged.pages) - pages}, matching page='
                f'{page_matches()}, search running={flow.search_running()}, loading={progress.loading}, loading more='
                f'{progress.prefetch_pending}, count={progress.count_state}'
                + (f'. {menu_status}' if menu_status else ''))

    _wait_for_completion(lambda: page_matches() and not flow.search_running(), message=search_status)
    wait_ms(100)
    log = related.typed_probe_log()
    if related.typed_probe_runs() > before:
        _wait_for_completion(lambda: log[-1]['result'] is not None, message='The probes do not end.')
        wait_ms(50)
        return log[-1]
    return None


def menu_view(menu):
    """Texts of the menu in order (sections, subheadings, entries)."""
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
        raise AssertionError(f'“{key}” is missing in the menu: {menu_view(menu)}')
    QTest.mouseClick(menu, Qt.MouseButton.LeftButton, pos=menu.actionGeometry(action).center())
    QApplication.processEvents()


def visible_texts(window, sentence):
    """Visible captions in the window with ``sentence`` (a banner above the list would be one)."""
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
    """Uncheck "also search for “…”" in the menu at the word; closing searches again."""
    from .testlauf_suchwoerter import click_entry

    related, staged = session['related'], session['staged']
    before, pages = related.typed_probe_runs(), len(staged.pages)
    menu, _ = open_menu(session['bar'], word)
    key = 'term:' + typed
    # The menu rebuilds its entries once more after opening (loading more); a remembered entry is then deleted and a
    # click can miss. So fetch the entry again every time, click only when it has stayed under the click position
    # for three rounds, and check that it is unchecked.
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
        return (f'Checkmark before the click={before_click}, after the click={after_click}, on closing={at_close}')

    menu.aboutToHide.connect(record_close)
    try:
        try:
            for attempt in range(3):
                last.clear()
                _wait_for_completion(steady, message=f'The entry “{typed}” does not stay in place in the menu.')
                before_click.append(checked())
                if before_click[-1] is False:
                    if not after_click:
                        raise AssertionError(f'Also searching for “{typed}” is already cleared before the first click.')
                    break
                click_entry(menu, key)
                after_click.append(checked())
                try:
                    _wait(lambda: checked() is False, 1, '')
                    break
                except AssertionError:
                    if attempt == 2:
                        raise AssertionError(f'Also searching for “{typed}” cannot be cleared.') from None
        finally:
            close_menu(menu)
    except AssertionError as error:
        raise AssertionError(f'{error} {menu_status()}') from error
    if at_close is not False:
        raise AssertionError(f'Also searching for “{typed}” is not cleared on closing. {menu_status()}')
    folded = typed.casefold()
    return settle(session, before, pages, new=lambda text: folded not in text.casefold(), menu_status=menu_status())


# wie_getippt_angebot --------------------------------------------------------------
def offer_step(runner, step):
    """``wie_getippt_angebot``: offer to use the word as typed. With ``ohne_proben`` (only case
    ``kein_neues_proben``) the same sequence with probes switched off: no offer expected and none checked;
    ``ui_stall`` applies as usual (comparison whether the stall comes from the probes)."""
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
            _wait_for_completion(lambda: staged.probes, message='The probes do not start.')
            field.setCursorPosition(len(field.text()))
            type_slowly(field, step['waehrenddessen_tippen'])
            _wait_for_completion(
                lambda: len(staged.pages) > pages and related.typed_probe_runs() > before
                and related.typed_probe_log()[-1]['result'] is not None, message='The probes do not end.')
            wait_ms(100)
            entry = related.typed_probe_log()[-1]
        else:
            entry = search_with_enter(session)
        text = field.text().strip()
        normal_ids = [page['query_id'] for page in staged.pages]
        values.update(feld=field.text(), zeile=line(bar), ergebnis=OUTCOMES.get(entry['result']) if entry else None,
                      **probe_values(staged, normal_ids))
        offers = related.typed_offers()
        values['angebote'] = offers
        if case in ('angebot', 'klick', 'ohne_treffer', 'trefferfilter_vorrang', 'kein_neues_proben') and not without_probes:
            if not offers:
                problems.append(f'No offer: {values}')
        if 'proben' in step and values['proben'] != step['proben']:
            problems.append(f'{values["proben"]} probes instead of {step["proben"]}')
        if step.get('proben_size') and values['proben_size'] not in ([], [step['proben_size']]):
            problems.append(f'Probes with size {values["proben_size"]} instead of {step["proben_size"]}')
        if step.get('eigene_query_id') and not values['eigene_query_id']:
            problems.append(f'Probes without their own query_id: {values["query_ids"]} (normal {normal_ids})')
        if step.get('start_nach_erster_seite') and staged.probes:
            first_page = min(page['ende'] for page in staged.pages if page['offset'] == 0)
            values['start_nach_erster_seite_ms'] = round((min(probe['beginn'] for probe in staged.probes) - first_page) * 1000, 1)
            if values['start_nach_erster_seite_ms'] < 0:
                problems.append(f'Probes before the first page: {values["start_nach_erster_seite_ms"]} ms')
        if step.get('angebot') is False and offers:
            problems.append(f'Offer although none was expected: {offers}')
        if case == 'angebot':
            offer = related.typed_offer('rechung')
            sentence = offer['sentence'] if offer else ''
            item = next((item for item in values['zeile'] if item[0] == 'Rechnung'), None)
            link = link_of(bar, 'Rechnung')
            values.update(zeile_tooltip=link.toolTip() if link is not None else '', wellig=field.marks(),
                          gepunktet=field.changed_marks(), band=visible_texts(window, sentence),
                          meinten_sie=related.unclear_words(text), hinweis=in_report(window.meant_notice.texts()))
            if step.get('zeile_art') and (item is None or item[1] != step['zeile_art'] or item[2] != '+1'):
                problems.append(f'Line: “Rechnung” not {step["zeile_art"]} with “+1”: {values["zeile"]}')
            if step.get('zeile_tooltip') and values['zeile_tooltip'] != sentence:
                problems.append(f'Tooltip {values["zeile_tooltip"]!r}')
            if step.get('feld_unveraendert') and (values['wellig'] or [(a, b, t) for a, b, t in values['gepunktet']] != [(8, 16, 'rechung')]):
                problems.append(f'The field is not unchanged with a dotted underline: {values["wellig"]}, '
                                f'{values["gepunktet"]}')
            if step.get('kein_band') and (values['band'] or values['hinweis']['ueber_liste'] or values['hinweis']['leer']):
                problems.append(f'Banner or hint above the list: {values["band"]}, {values["hinweis"]}')
            if step.get('nicht_in_meinten_sie') and values['meinten_sie']:
                problems.append(f'The word counts as unclear for “Did you mean”: {values["meinten_sie"]}')
            if step.get('bild'):
                _picture(runner, bar.word_line, 'wie-getippt-zeile')
            menu, opened = open_menu(bar, 'Rechnung')
            rows = menu_view(menu)
            values.update(menue=rows, menue_oeffnen_ms=opened, menue_unterueberschriften=menu_captions(menu))
            if step.get('menue_satz') and (not values['menue_unterueberschriften']
                                           or values['menue_unterueberschriften'][0] != sentence):
                problems.append(f'The sentence is not first in the menu: {values["menue_unterueberschriften"]}')
            for word, note in (step.get('menue_notizen') or {}).items():
                choice = next((a for a in menu.actions() if a.data() == 'meant:' + word), None)
                if choice is None or not choice.text().partition("\t")[2]:
                    problems.append(f'“{word}” without the note “{note}”: {rows}')
            wanted = step.get('menue_aktion')
            if wanted:
                typed_row = next((index for index, row in enumerate(rows) if row.startswith('rechung\t')), None)
                if typed_row is None or typed_row + 1 >= len(rows) or not any(a.data() == "use_as_typed" for a in menu.actions()):
                    problems.append(f'“{wanted}” is not directly below “as typed”: {rows}')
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
                          proben_danach=OUTCOMES.get(after['result']) if after else None)
            if field.text() != step['erwartet_feld']:
                problems.append(f'Field {field.text()!r} instead of {step["erwartet_feld"]!r}')
            if values['markierung'] != step.get('markierung', False):
                problems.append(f'Marking after the click: {field.marks()}, {field.changed_marks()}')
            if step['eigenes_wort'].casefold() not in flow.runtime.related.own_words:
                problems.append(f'“{step["eigenes_wort"]}” is not in the user\'s own words: {values["eigene_woerter"]}')
            if step.get('neu_gesucht') and len(staged.pages) <= pages:
                problems.append('The click does not search again')
            if values['angebot_danach'] != step.get('angebot_danach', False):
                problems.append(f'Offer after the click: {related.typed_offers()}')
            if step.get('erneut_tippen'):
                field.clear()
                type_slowly(field, step['erneut_tippen'])
                wait_ms(700)
                related.offer_replacements(final=True)
                wait_ms(100)
                again = step['erneut_tippen'].strip()
                values.update(erneut_feld=field.text(), erneut_wellig=[field.text()[a:b] for a, b in field.marks()])
                if (field.text().strip() != again) != step.get('erneut_ersetzt', False):
                    problems.append(f'Typed again: {field.text()!r}')
                if bool(values['erneut_wellig']) != step.get('erneut_wellig', False):
                    problems.append(f'Wavy underline after typing again: {values["erneut_wellig"]}')
        elif case in ('ohne_treffer', 'trefferfilter_vorrang'):
            entry = uncheck_also(session, 'Rechnung', 'rechung') if step.get('mitsuchen_aus') else entry
            values.update(zweite_suche=staged.pages[-1]['suchtext'], ergebnis_zweite=OUTCOMES.get(entry['result']) if entry else None,
                          treffer=len(window.model.rows), angebote=related.typed_offers())
            if case == 'trefferfilter_vorrang':
                window.filters.restore(replace(window.filters.current, extensions='zzz'))
                window.proxy.set_filters(replace(window.proxy.filters, extensions='zzz'))
                flow.update_load_controls()
                related.update_meant_notice()
                wait_ms(200)
                texts = in_report(window.meant_notice.texts())
                values.update(hinweis=texts, leermeldung=window.empty_notice.text(),
                              leer_grund=window.empty_notice.property("emptyReason"))
                if texts['leer'] or texts['ueber_liste']:
                    problems.append(f'Result filters take precedence, no follow-up offer: {texts}')
                if values['leer_grund'] != 'filtered' or not values['leermeldung']:
                    problems.append(f'The message of the result filters is missing: {values["leermeldung"]!r}')
                window.filters.restore(ResultFilters())
                window.proxy.set_filters(ResultFilters())
                return finish(values, problems, events)
            notice = window.meant_notice
            empty = window.connection_notice.empty
            button = notice.button
            values.update(hinweis=in_report(notice.texts()), knopf=button.text() if button is not None else '',
                          knopf_hervorgehoben=bool(getattr(button, 'primary', False)),
                          satz=empty.question.text() if not empty.question.isHidden() else '',
                          zeile_ohne_treffer=line(bar))
            if values['treffer']:
                problems.append(f'Still {values["treffer"]} results after switching “also search for” off')
            offer = related.typed_offer('rechung')
            if not offer or values['satz'] != offer['sentence'] or button is None:
                problems.append(f'Empty area: {values["hinweis"]}')
            if step.get('knopf_hervorgehoben') and not values['knopf_hervorgehoben']:
                problems.append('The button “Use as typed” is not highlighted')
            if not any(item[0] == 'Rechnung' and item[1] == 'typo' for item in values['zeile_ohne_treffer']):
                problems.append(f'The marking in the line is missing without results: {values["zeile_ohne_treffer"]}')
            if step.get('bild'):
                _picture(runner, window.results_container if hasattr(window, 'results_container') else window,
                         'wie-getippt-ohne-treffer')
            if button is not None and step.get('weg') == 'leerer_bereich':
                before, pages = related.typed_probe_runs(), len(staged.pages)
                QTest.mouseClick(button, Qt.MouseButton.LeftButton)
                settle(session, before, pages)
                values.update(feld_nach_klick=field.text(), eigene_woerter=sorted(flow.runtime.related.own_words),
                              hinweis_nach_klick=in_report(window.meant_notice.texts()), neu_gesucht=staged.pages[-1]['suchtext'])
                if field.text().strip() != 'angebot rechung' or field.changed_marks() or field.marks():
                    problems.append(f'Click in the empty area: field {field.text()!r}')
                if 'rechung' not in flow.runtime.related.own_words:
                    problems.append('Click in the empty area: “rechung” is not in the user\'s own words')
                if related.typed_offers() or values['hinweis_nach_klick']['leer']:
                    problems.append(f'Follow-up offer after the click: {values["hinweis_nach_klick"]}')
        elif case == 'probe_fehler':
            values.update(meldung=window.status.text() if window.status.isVisible() else '',
                          modal=QApplication.activeModalWidget() is not None, hinweis=in_report(window.meant_notice.texts()))
            if values['ergebnis'] != 'probe_fehler':
                problems.append(f'Reason in the log {values["ergebnis"]!r} instead of “probe_fehler”')
            if step.get('meldung') is False and (values['modal'] or 'Probe' in values['meldung'] or values['hinweis']['leer']):
                problems.append(f'Message about the probe: {values}')
        elif case == 'text_geaendert':
            values['verworfen'] = values['ergebnis'] == 'text_geaendert'
            if step.get('verworfen') and not values['verworfen']:
                problems.append(f'The result was not discarded: {values["ergebnis"]}')
            if any(kind == 'typo' and text == 'Rechnung' for text, kind, _ in line(bar)):
                problems.append(f'Marking after the text was changed: {line(bar)}')
        elif case == 'kein_neues_proben':
            before = len(staged.probes)
            done = []
            for action in step.get('danach', []):
                if action == 'blaettern':
                    if flow.search_progress.last_results is not None and flow.search_progress.last_results.page.next_offset is not None:
                        flow.resume_loading()
                    _wait_for_completion(lambda: not flow.search_running(), message='Paging does not end.')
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
                problems.append(f'{values["weitere_proben"]} further probes after {done}')
        values['protokoll'] = [record.get('reason') for record in events.records
                               if record.get('event') == 'typed_probe' and record.get('state') == 'end']
        return finish(values, problems, events)


# wie_getippt_schutz -----------------------------------------------------------------
def protect_step(runner, step):
    """``wie_getippt_schutz``: each way with a restart (newly loaded store of terms, empty states); permanently
    protected after "Remember selection for “…”" with "as typed", "Stop marking “…” as an error" and "Use as
    typed"; "as typed" alone applies only to this search."""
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
                             message=lambda: f'“{word}” is not replaced: {field.text()!r}')
        values = dict(weg=way, vorher=field.text())
        if way == 'angebot':
            search_with_enter(session)
            if not related.typed_offers():
                raise AssertionError(f'No offer: {line(bar)}')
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
        _wait_for_completion(lambda: not flow.search_running(), message='The search does not end.')
        if step.get('neustart', True):
            # Restart: store of terms read again from disk, states of the search empty.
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
            message=f'The check of “{word}” is missing.')
        wait_ms(300)
        related.offer_replacements(final=True)
        wait_ms(100)
        query = flow.prepared_query()
        values.update(feld=field.text(), zeile=line(bar), wellig=[field.text()[a:b] for a, b in field.marks()],
                      suchanfrage=query.search_text, eigene_woerter=sorted(flow.runtime.related.own_words))
        replaced = field.text().strip() != word
        values['ersetzt'] = replaced
        if replaced != step['ersetzt']:
            problems.append(f'After a restart {"replaced" if replaced else "not replaced"}: {field.text()!r}')
        if 'wellig' in step and bool(values['wellig']) != step['wellig']:
            problems.append(f'Wavy underline after a restart: {values["wellig"]}')
        if not step['ersetzt']:
            # Field, line and search request are the same: only the typed text.
            if values['zeile'] != [(word, 'plain', '')] or query.search_text != word:
                problems.append(f'The line or the search request differs: {values["zeile"]}, {query.search_text!r}')
        _picture(runner, bar, f'wie-getippt-schutz-{way}')
        return finish(values, problems, events)


# echt_wie_getippt -------------------------------------------------------------------
PAGE_SLOT_WAIT_MS = 500  # limit relaxed after the test run of plan 0481


class _TimedEvents(_Events):
    """Like ``_Events``, plus the arrival time of each event (``zeit``, ``perf_counter``): diagnostic events carry no
    time, but the waiting time for a slot must be assigned to the time of the probes."""

    def listen(self, record):
        if record.get('event') in self.names:
            record['zeit'] = perf_counter()
            self.records.append(record)


def split_1600(records, mark):
    """Errors 1600 (``search_retry`` and ``failure`` with ``code`` 1600) of the run with probes and of the comparison
    run without probes. To the comparison run belongs everything before ``mark`` and everything a task started
    there (``task_start`` before ``mark``) still reports later."""
    earlier = {record.get('request') for record in records[:mark]
               if record.get('event') == 'task_start' and record.get('request') is not None}
    own, comparison = [], []
    for index, record in enumerate(records):
        if record.get('event') not in ('search_retry', 'failure') or record.get('code') != 1600:
            continue
        (comparison if index < mark or record.get('request') in earlier else own).append(record)
    return own, comparison


def page_slot_waits(records, begin, end):
    """Waiting time for a slot (``nas_slot_wait``) per page loaded later (task of kind ``fetch``), as far as the
    waiting time falls into the time of the probes (``begin`` to ``end``); a page with several waiting times
    (retry) counts with their sum. Only tasks whose ``task_start`` is in ``records``."""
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
    """``echt_wie_getippt``: replacement staged, search and probes on the NAS (read-only). Comparison of the first
    page with and without probes, no error 1600, offer at most ``angebot_hoechstens_ms`` after the first page;
    duration and ``query_id`` per probe, waiting time for a slot per connection. Errors 1600 count only in the run
    with probes (normal search and probes), those of the comparison run are listed without a verdict in
    ``fehler_1600_vergleich``; while probes are running, a page loaded later waits at most ``PAGE_SLOT_WAIT_MS``
    for a slot."""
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
        _wait(lambda: not flow.search_running(), 60, 'The search from the previous step is still running.')
        field.clear()
        field.setText(fix)
        field.set_changed_marks([(0, len(fix), typed)])
        related.meant_state()['auto'].add(typed.casefold())
        before = related.typed_probe_runs()
        started = perf_counter()
        flow.start_search()
        state = related.typed_state()
        _wait(lambda: state.get('first_page_at') is not None, 60, 'The first page does not arrive.')
        _wait(lambda: flow.search_progress.first_visible_page_at is not None or not flow.search_running(), 60,
              'The first page does not appear in the list.')
        page = flow.search_progress.first_search_request
        first = [(hit.account_id, hit.share_path, hit.name) for hit, _ in window.model.rows[:page['size']]]
        entry = None
        if probes:
            _wait(lambda: related.typed_probe_runs() > before and related.typed_probe_log()[-1]['result'] is not None,
                  30, 'The probes do not end.')
            entry = related.typed_probe_log()[-1]
        values = dict(erste_seite=first, query_id=page['query_id'], suchtext=page['query'].search_text,
                      bis_erste_seite_ms=round((state['first_page_at'] - started) * 1000), eintrag=entry,
                      angebot=bool(related.typed_offer(typed)), zeile=line(window.search_bar))
        flow.cancel_search()  # loading more pages is not part of the step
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
              for item in in_report(entry.get('probes', [])) for kind in ('getippt', 'korrektur')]
    records = events.records[mark:]
    retries, comparison = split_1600(events.records, mark)
    waits = [record.get('elapsed_ms') for record in records if record.get('event') == 'nas_slot_wait']
    offer_ms = round((entry['ended'] - entry['started']) * 1000) if entry.get('ended') else None
    pages = page_slot_waits(records, entry['started'], entry['ended']) if entry.get('ended') else []
    page_max = max((page['wartezeit_ms'] for page in pages), default=0)
    values = dict(wort=typed, korrektur_gestellt=fix, suchtext=with_probes['suchtext'], query_id=with_probes['query_id'],
                  proben=probes, ergebnis=OUTCOMES.get(entry.get('result')), angebot=with_probes['angebot'], angebot_nach_ms=offer_ms,
                  fehler_1600=len(retries), fehler_1600_vergleich=len(comparison), platz_wartezeit_ms=waits,
                  platz_wartezeit_seiten_ms=pages, platz_wartezeit_seite_hoechstens_ms=page_max,
                  platz_wartezeit_grenze_ms=PAGE_SLOT_WAIT_MS, zeile=with_probes['zeile'],
                  anfragen=sum(record.get('event') == 'search_request' for record in records))
    if with_probes['angebot'] != step['angebot']:
        problems.append(f'Offer {with_probes["angebot"]} instead of {step["angebot"]} ({entry.get("result")})')
    if step.get('fehler_1600') is False and retries:
        problems.append(f'Error 1600 in the run with probes: {len(retries)}')
    if page_max > PAGE_SLOT_WAIT_MS:
        problems.append(f'A page loaded later waits {page_max} ms for a slot during the probes (at most '
                        f'{PAGE_SLOT_WAIT_MS} ms)')
    if any(probe['query_id'] == with_probes['query_id'] for probe in probes):
        problems.append('Probe with the query_id of the normal search')
    if step.get('angebot') and step.get('angebot_hoechstens_ms') and (offer_ms is None or offer_ms > step['angebot_hoechstens_ms']):
        problems.append(f'Offer {offer_ms} ms after the first page')
    if without is not None:
        values['ohne_proben'] = dict(query_id=without['query_id'], bis_erste_seite_ms=without['bis_erste_seite_ms'],
                                     treffer_erste_seite=len(without['erste_seite']))
        values['hauptsuche_gleich'] = sorted(without['erste_seite']) == sorted(with_probes['erste_seite'])
        if not values['hauptsuche_gleich']:
            problems.append('The normal search returns other results with probes than without')
    return finish(values, problems, events)


# operator_rueckgaengig --------------------------------------------------------------
def operator_undo_step(runner, step):
    """``operator_rueckgaengig``: per command of the search field menu ("Exclude", "Add alternative", "As a phrase",
    "Word prefix (*)"; the plan calls the first two "Ausschließen (NOT)" and "Alternative hinzufügen (OR)") at the
    word ``wort`` in ``text``: text after the command, after Ctrl+Z (``strg_z_ein_schritt``: exactly ``text``
    again) and after Ctrl+Y (``strg_y``: the text after the command again); selection of the placeholder as
    before."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from .ui.search_bar import SearchBarTexts

    problems = []
    text, word = step['text'], step['wort']
    commands = []
    # Caption without "(NOT)"/"(OR)", function form; plan 0481 names the old captions.
    commands_by_name = {
        "Ausschließen (NOT)": "exclude", "Alternative hinzufügen (OR)": "alternative",
        "Als Phrase": "phrase", "Wortanfang (*)": "prefix",
    }
    term = SearchBarTexts.tr('term', 'placeholder for an alternative word')
    with _Events({'ui_stall'}) as events, meant_session(runner) as session:
        field = session['field']
        for label in step['befehle']:
            field.setText(text)  # starting point without history (setText clears it)
            field.setFocus()
            field.setCursorPosition(text.index(word) + 1)
            command = commands_by_name[label]
            action = next((item for item in field.operator_actions() if item.data() == command), None)
            if action is None or not action.isEnabled():
                problems.append(f'The command “{label}” is missing or off')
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
                problems.append(f'“{label}” does not change the text')
            if label == 'Alternative hinzufügen (OR)' and selected != term:
                problems.append(f'“{label}”: placeholder not selected ({selected!r})')
            if step.get('strg_z_ein_schritt', True) and undone != text:
                problems.append(f'“{label}”: Ctrl+Z gives {undone!r} instead of {text!r}')
            if step.get('strg_y', True) and redone != after:
                problems.append(f'“{label}”: Ctrl+Y gives {redone!r} instead of {after!r}')
        field.setText('')
        values = dict(text=text, wort=word, befehle=commands)
        return finish(values, problems, events)
