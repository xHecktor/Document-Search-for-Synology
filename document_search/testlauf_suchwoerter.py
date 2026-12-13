"""Teil S-b: Testlauf-Aktionen für Plan 0480 (Entwurf suchwoerter-0452e, suchknopf-0453b).

Alle Schritte arbeiten mit einem erzeugten Wörterbuch (``testlauf_vocabulary.fixture`` mit
``MEANT_WORDS``: „reifn“ hat mehrere Korrekturen, „rechung“ genau eine), mit einem gestellten
Suchdienst (keine Anfrage an die NAS) und ohne Spuren in den Einstellungen des Anwenders: der Suchverlauf
schreibt während des Schritts nur in den Speicher, Begriffsspeicher und eigene Wörter bleiben
unverändert. Getippt wird wie ein Anwender (Taste für Taste), gewählt mit der Maus im offenen Menü.
Je Schritt im Bericht ``ui_stall_ms`` (Hänger über 100 ms beim Tippen, Öffnen und Wählen).
"""
from contextlib import contextmanager, nullcontext
from dataclasses import replace
from time import monotonic, perf_counter

from .testlauf_echter_weg import _Events, _picture, _wait
from .testlauf_wait import wait_ms

STALL_MS = 100  # Abnahme S-b, Punkt 9
PAGE = 50


class PagedSearch:
    """Gestellter Suchdienst: ``hits`` erfundene Treffer je Suche, seitenweise; ``hold`` hält jede
    Seite ab der zweiten an, bis ``release`` gesetzt ist. Alles andere fehlt (keine NAS)."""

    def __init__(self, real, *, hits=0, hold=False, count_hold=False):
        import threading

        self.real = real
        self.hits = hits
        self.requests = []
        self.release = threading.Event()
        if not hold:
            self.release.set()
        # Runde S-b3 (4): gestellte Zählung (keine NAS); ``count_hold`` hält sie an, bis freigegeben.
        self.count_release = threading.Event()
        if not count_hold:
            self.count_release.set()

    def indicate(self, query, event):
        from .errors import UserCancelled
        from .search.counts import NativeCounts

        while not self.count_release.is_set():
            if event is not None and event.is_set():
                raise UserCancelled()
            self.count_release.wait(.02)
        return NativeCounts(self.hits, 0, 0, 0, 0)

    def __getattr__(self, name):
        from .testlauf_runde_0460g import NAS_REQUESTS

        if name in NAS_REQUESTS:
            raise AttributeError(name)
        return getattr(self.real, name)

    def search(self, keyword, mode, offset, event, **options):
        from .errors import UserCancelled
        from .search.models import SearchHit, SearchPage
        from .search.service import SearchResults

        if options.get('probe_only'):
            # Teil S-c: Proben „Wie getippt nehmen“ sind kein Suchauftrag des Schritts (liefern nichts).
            self.__dict__.setdefault('probes', []).append(keyword)
            return SearchResults(SearchPage((), 0, offset, 1), (), keyword, mode)
        # Auftrag 44 S: Trefferzahl je Abfrage (``_hits``), nicht über ``self.hits`` zwischen gleichzeitigen Suchen.
        total = options.pop('_hits', self.hits)
        self.requests.append((keyword, offset))
        while offset and not self.release.is_set():
            if event is not None and event.is_set():
                raise UserCancelled()
            self.release.wait(.02)
        size = min(options.get('size') or PAGE, PAGE)
        count = max(0, min(size, total - offset))
        hits = tuple(SearchHit(name=f'Erfunden {offset + index + 1:04d}.pdf', share_path=f'/erfunden/{offset + index + 1}.pdf',
                               nas_path=f'/erfunden/{offset + index + 1}.pdf', is_dir=False, extension='pdf',
                               doc_id=f'erfunden-{offset + index + 1}') for index in range(count))
        return SearchResults(SearchPage(hits, total, offset, size), (None,) * len(hits), keyword, mode)


@contextmanager
def meant_session(runner, *, hits=0, hold=False, ready=True, count_hold=False):
    """Erzeugtes Wörterbuch, gestellter Suchdienst, Verlauf nur im Speicher; danach alles zurück."""
    from .testlauf_runde_0460g import _restore_text, _stage_search, _unstage_search
    from .testlauf_vocabulary import MEANT_WORDS, fixture
    from .ui.latency import testlauf_work

    window = runner.window
    flow = window.search_flow_part
    runtime = flow.runtime
    bar = window.search_bar
    field = window.search_input
    history = flow.controls.search_history
    state = flow.controls.search_state
    saved = dict(dictionary=runtime.dictionary, config=runtime.config, service=runtime.service,
                 expand=bar.expand_check.isChecked(), text=field.text(), active=state.active,
                 nas=flow.controls.nas_filters.base, terms=bar.word_terms, info=bar.word_info,
                 auto_rejected=getattr(bar, 'auto_rejected', None))
    _wait(lambda: not flow.search_running(), 60, 'Suche aus dem Schritt davor läuft noch.')
    with testlauf_work():
        dictionary = fixture(runner.directory / ('synthetisches-woertermenue-sb' if ready else 'synthetisch-vorlaeufig'),
                             extra=MEANT_WORDS)
    dictionary.sources_ready = True
    if not ready:
        dictionary.spelling_engines = {}
        dictionary.wordlist_states = {'de': dict(sprache='de-de', zustand='baut', prozent=40.0, groesse=0,
                                                 meldung='', dauer_s=None, pfad='', voll=True),
                                      'en': dict(sprache='en-us', zustand='wartet', prozent=0.0, groesse=0,
                                                 meldung='', dauer_s=None, pfad='', voll=True)}
    staged = PagedSearch(saved['service'], hits=hits, hold=hold, count_hold=count_hold)
    recorded = []
    history.add_query = lambda query, *args, **kwargs: recorded.append(query) or None
    history.set_count = lambda *args, **kwargs: None
    related = flow.related
    try:
        runtime.dictionary = dictionary
        runtime.config = replace(runtime.config, spelling_enabled=True, suggest_few=False, include_drive_shared=False)
        _stage_search(runtime, staged)
        state.active = None
        related.word_results().clear()
        related.meant_state()['as_typed'].clear()
        related.meant_state()['reverted'].clear()
        related.meant_state()['replaced'].clear()
        # Restoring the field blocks textChanged, so clearing an already empty field cannot reset old choices.
        bar.word_terms, bar.word_info = ('', ()), ('', {})
        bar.auto_rejected = set()
        if not bar.expand_check.isChecked():
            bar.expand_check.setChecked(True)
        field.clear()
        field.set_changed_marks([])
        field.setFocus()
        yield dict(window=window, flow=flow, related=related, bar=bar, field=field, staged=staged,
                   recorded=recorded, dictionary=dictionary)
    finally:
        staged.release.set()
        staged.count_release.set()
        for name in ('add_query', 'set_count'):
            history.__dict__.pop(name, None)
        flow.cancel_search()
        related.word_results().clear()
        related.meant_state()['as_typed'].clear()
        related.meant_state()['reverted'].clear()
        related.meant_state()['replaced'].clear()
        _unstage_search(runtime, saved['service'])
        dictionary.spelling_engines = {}
        runtime.dictionary, runtime.config = saved['dictionary'], saved['config']
        flow.controls.nas_filters.restore(saved['nas'])
        bar.expand_check.setChecked(saved['expand'])
        field.set_changed_marks([])
        _restore_text(field, saved['text'])
        bar.word_terms, bar.word_info = saved['terms'], saved['info']
        if saved['auto_rejected'] is None:
            bar.__dict__.pop('auto_rejected', None)
        else:
            bar.auto_rejected = saved['auto_rejected']
        state.active = saved['active']
        related.clear_spelling()


def type_slowly(field, text, pause=20):
    from .testlauf_rechtschreibung import type_text

    for char in text:
        type_text(field, char)
        wait_ms(pause)


def link_of(bar, text):
    from .ui.main.search_words import word_links

    return next((link for link in word_links(bar) if link.text_value() == text), None)


def line(bar):
    from .ui.main.search_words import word_links

    return [(link.text_value(), link.kind, getattr(link, '_extra', '')) for link in word_links(bar)]


def open_menu(bar, text):
    """Menü eines Wortes der Zeile öffnen (Klick wie ein Anwender); ``(Menü, ms bis offen)``."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    _wait(lambda: link_of(bar, text) is not None, 5, lambda: f'„{text}“ fehlt in der Zeile: {line(bar)}')
    link = link_of(bar, text)
    started = perf_counter()
    QTest.mouseClick(link, Qt.MouseButton.LeftButton, pos=link.rect().center())
    menu = link.menu
    _wait(lambda: menu is not None and menu.isVisible(), 3, f'Das Menü von „{text}“ geht nicht auf.')
    QApplication.processEvents()
    return menu, round((perf_counter() - started) * 1000, 1)


def click_entry(menu, key):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    action = menu._checks.get(key) or next((item for item in menu.actions() if item.data() == key), None)
    if action is None:
        raise AssertionError(f'Eintrag {key} fehlt im Menü: {[item.text() for item in menu.actions()]}')
    QTest.mouseClick(menu, Qt.MouseButton.LeftButton, pos=menu.actionGeometry(action).center())
    QApplication.processEvents()


def close_menu(menu):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    if menu.isVisible():
        QTest.keyClick(menu, Qt.Key.Key_Escape)
    _wait(lambda: not menu.isVisible(), 3, 'Das Menü schließt nicht.')
    wait_ms(50)


def stalls(events, *, stall_ms=STALL_MS):
    return [record.get('elapsed_ms') for record in events.records if record.get('event') == 'ui_stall'
            and record.get('quelle') != 'testlauf' and (record.get('elapsed_ms') or 0) > stall_ms]


def finish(values, problems, events, *, stall_ms=STALL_MS):
    values['ui_stall_ms'] = stalls(events, stall_ms=stall_ms)
    if values['ui_stall_ms']:
        problems.append(f'ui_stall über {stall_ms} ms: {values["ui_stall_ms"]}')
    if problems:
        raise AssertionError('; '.join(problems) + f': {values}')
    return values


# Punkt 1: Ersetzen im Feld --------------------------------------------------
def replace_step(runner, step):
    """``suchwoerter_ersetzen`` (Abnahme S-b, Punkt 1; Entwurf 0452e A, Legende 1)."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from .ui.kit import SearchField

    problems = []
    with _Events({'ui_stall'}) as events, meant_session(runner) as session:
        field, related, bar = session['field'], session['related'], session['bar']
        typed = step['tippen']
        values = dict(getippt=typed)
        if step.get('enter_sofort'):
            # Enter direkt nach dem letzten Buchstaben: höchstens 400 ms warten.
            type_slowly(field, typed, pause=5)
            started = monotonic()
            QTest.keyClick(field, Qt.Key.Key_Return)
            _wait(lambda: related.meant_state()['enter'] is not None, 3, 'Enter startet keine Suche.')
            enter = dict(related.meant_state()['enter'])
            _wait(lambda: session['staged'].requests, 3, 'Kein Suchauftrag nach Enter.')
            values.update(enter=enter, gewartet_ms=enter['gewartet_ms'], feld=field.text(),
                          gesucht=session['staged'].requests[-1][0], bis_suche_ms=round((monotonic() - started) * 1000))
            limit = step.get('enter_wartet_hoechstens_ms', 400)
            if enter['gewartet_ms'] > limit + 50:
                problems.append(f'Enter wartete {enter["gewartet_ms"]} ms (höchstens {limit})')
            if enter['fertig'] and field.text().strip() != 'Rechnung':
                problems.append(f'Prüfung fertig, aber nicht ersetzt: {field.text()!r}')
            if not enter['fertig'] and field.marks() == []:
                problems.append('Prüfung nicht fertig: Korrektur muss angeboten (wellig) sein')
            return finish(values, problems, events)
        type_slowly(field, typed)
        if step.get('cursor_im_wort_unveraendert'):
            _wait(lambda: related.word_result(typed.strip()) is not None, 5, f'Prüfung von „{typed}“ fehlt.')
            wait_ms(100)
            values['feld_mit_cursor'] = field.text()
            if field.text() != typed:
                problems.append(f'Wort mit dem Cursor ersetzt: {field.text()!r}')
            if step.get('fokus_weg_ersetzt'):
                session['bar'].search_button.setFocus() if hasattr(session['bar'], 'search_button') else field.clearFocus()
                field.clearFocus()
                _wait(lambda: field.text() != typed, 3, 'Fokus weg: das letzte Wort wird nicht ersetzt.')
                values['feld_fokus_weg'] = field.text()
                if field.text() != 'Rechnung':
                    problems.append(f'Fokus weg: {field.text()!r} statt „Rechnung“')
            return finish(values, problems, events)
        expected = step.get('erwartet_feld')
        _wait(lambda: field.text() == expected, 5, lambda: f'Feld {field.text()!r} statt {expected!r}; Zeile {line(bar)}')
        values.update(feld=field.text(), zeile=line(bar), wellig=[field.text()[a:b] for a, b in field.marks()],
                      gepunktet=[(field.text()[a:b], typed_word) for a, b, typed_word in field.changed_marks()],
                      cursor=field.cursorPosition())
        if sorted(values['wellig']) != sorted(step.get('unklar', [])):
            problems.append(f'wellig {values["wellig"]} statt {step.get("unklar")}')
        wanted = [(new, old) for old, new in step.get('ersetzt', [])]
        if values['gepunktet'] != wanted:
            problems.append(f'gepunktet {values["gepunktet"]} statt {wanted}')
        tips = [SearchField.changed_tip(typed_word) for _, _, typed_word in field.changed_marks()]
        values['tooltip'] = tips
        if step.get('cursor_bleibt') and field.cursorPosition() != len(field.text()):
            problems.append(f'Cursor bei {field.cursorPosition()} statt am Ende')
        _picture(runner, field, 'suchwoerter-feld')
        back = {}
        for way in step.get('zurueck', []):
            if way == 'ruecktaste':
                QTest.keyClick(field, Qt.Key.Key_Backspace)
            else:
                QTest.keyClick(field, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
            wait_ms(50)
            back[way] = field.text()
            restored = all(old in field.text().split() for old, _ in step.get('ersetzt', []))
            if not restored:
                problems.append(f'{way}: Getipptes nicht zurück ({field.text()!r})')
            if step.get('nach_zurueck_wellig'):
                values.setdefault('nach_zurueck', {})[way] = after = reverted_state(field, related, bar, step)
                if not after['wellig'] or after['art'] != 'typo':
                    problems.append(f'{way}: zurückgeholtes Wort nicht wellig mit Menü: {after}')
                if after['gewaehlt'] != after['wort']:
                    problems.append(f'{way}: unter „Gemeint“ ist nicht „wie getippt“ vorgewählt: {after}')
                if not after['nicht_erneut_ersetzt']:
                    problems.append(f'{way}: zurückgeholtes Wort wurde noch einmal ersetzt: {after}')
            # Neu tippen für den nächsten Weg (leeres Feld: nichts gilt mehr als entschieden).
            field.clear()
            type_slowly(field, typed)
            _wait(lambda: field.text() == expected, 5, lambda: f'Erneut getippt: {field.text()!r} statt {expected!r}')
        values['zurueck'] = back
        return finish(values, problems, events)


def reverted_state(field, related, bar, step):
    """Runde S-b3 (2): nach Rücktaste oder Strg+Z bleibt das Wort wellig, mit Menü in „Gesucht wird“,
    „wie getippt“ vorgewählt, und wird nicht noch einmal von selbst ersetzt."""
    word = step['ersetzt'][0][0]
    field.setCursorPosition(len(field.text()))
    related.offer_replacements(final=True)  # wie Fokus weg oder Suchen: auch dann nicht neu ersetzen
    wait_ms(100)
    text = field.text()
    spans = [text[a:b] for a, b in field.marks()]
    item = next(((value, kind) for value, kind, _ in line(bar) if value == word), (None, None))
    menu, _ = open_menu(bar, word)
    chosen = next((str(action.data())[6:] for action in menu.actions()
                   if action.isCheckable() and str(action.data()).startswith('meant:') and action.isChecked()), '')
    close_menu(menu)
    return dict(wort=word, feld=text, wellig=word in spans, art=item[1], gewaehlt=chosen,
                nicht_erneut_ersetzt=word in field.text().split())


# Punkt 2: „Gemeint“ -----------------------------------------------------------
def meant_step(runner, step):
    """``suchwoerter_gemeint`` (Abnahme S-b, Punkt 2; Entwurf 0452e B, D, E, Legende 2, 4, 5)."""
    from .ui.main.search_words import menu_sections

    problems = []
    with _Events({'ui_stall'}) as events, meant_session(runner) as session:
        field, related, bar = session['field'], session['related'], session['bar']
        type_slowly(field, step['tippen'])
        wait_ms(700)
        word = step['wort']
        menu, opened = open_menu(bar, word)
        values = dict(wort=word, oeffnen_ms=opened, gemeint=[str(key)[6:] for key in menu.state() if str(key).startswith('meant:')])
        choice = step['waehle']
        if choice == 'wie_getippt':
            choice = menu._meant['typed']
        if step.get('haken_des_vorigen_fallen_weg'):
            # erst ein anderes Wort wählen und dessen Begriff anhaken; nach dem Wechsel fehlt der Haken
            other = next(value for value in values['gemeint'] if value not in (choice, menu._meant['typed']))
            click_entry(menu, 'meant:' + other)
            _wait(lambda: any(str(key).startswith('term:') and str(key)[5:] != menu._meant['typed'] for key in menu.state()),
                  3, f'Ähnliche Begriffe zu „{other}“ fehlen im Menü.')
            first_term = next(str(key) for key in menu.state() if str(key).startswith('term:') and str(key)[5:] != menu._meant['typed'])
            click_entry(menu, first_term)
            values['vorher'] = dict(gewaehlt=other, angehakt=first_term[5:])
        started = perf_counter()
        click_entry(menu, 'meant:' + choice)
        values['wechsel_ms'] = round((perf_counter() - started) * 1000, 1)
        values['menue_offen'] = menu.isVisible()
        values['feld'] = field.text()
        if field.text() != step['erwartet_feld']:
            problems.append(f'Feld {field.text()!r} statt {step["erwartet_feld"]!r}')
        if not menu.isVisible():
            problems.append('Menü nach der Wahl geschlossen (Klick lässt es offen)')
        if step.get('aehnliche_zu'):
            heading = f'Ähnliche Begriffe zu „{step["aehnliche_zu"]}“'
            _wait(lambda: any(a.data() == ("word_related", step["aehnliche_zu"]) for a in menu.actions()) and any(str(key).startswith('term:') and str(key)[5:] != menu._meant['typed']
                                                                 for key in menu.state()), 5,
                  lambda: f'{heading} fehlt: {menu_sections(menu)}')
            values['abschnitte'] = menu_sections(menu)
        if step.get('haken_des_vorigen_fallen_weg') and ('term:' + values['vorher']['angehakt']) in menu.state():
            problems.append(f'Haken „{values["vorher"]["angehakt"]}“ des vorher gewählten Wortes ist noch da')
        _picture(runner, menu, 'suchwoerter-gemeint')
        close_menu(menu)
        values['zeile'] = line(bar)
        if step.get('markierung') is False:
            values['markierungen'] = dict(wellig=field.marks(), gepunktet=field.changed_marks())
            if field.marks() or field.changed_marks():
                problems.append(f'„wie getippt“: keine Markierung erwartet: {values["markierungen"]}')
        if step.get('kein_erneutes_ersetzen'):
            related.offer_replacements(final=True)
            field.clearFocus()
            wait_ms(100)
            values['feld_danach'] = field.text()
            if field.text() != step['erwartet_feld']:
                problems.append(f'Erneut ersetzt: {field.text()!r}')
        return finish(values, problems, events)


# Punkt 3: Menü -----------------------------------------------------------------
def menu_step(runner, step):
    """``suchwoerter_menue`` (Abnahme S-b, Punkte 3 und 10; Entwurf 0452e C, Legende 3)."""
    from .ui.main.search_words import menu_captions, menu_sections

    problems = []
    with _Events({'ui_stall'}) as events, meant_session(runner) as session:
        field, related, bar, window = session['field'], session['related'], session['bar'], session['window']
        type_slowly(field, step['tippen'])
        word = step['wort']
        _wait(lambda: link_of(bar, word) is not None, 5, lambda: f'„{word}“ fehlt in der Zeile: {line(bar)}')
        wait_ms(700)  # Planung der ähnlichen Begriffe abwarten
        times = []
        for _ in range(8):
            menu, opened = open_menu(bar, word)
            times.append(opened)
            close_menu(menu)
        menu, opened = open_menu(bar, word)
        rest = sorted(times[1:]) or [0]
        values = dict(erstes_oeffnen_ms=times[0], median_ms=rest[len(rest) // 2], abschnitte=menu_sections(menu),
                      unterueberschriften=menu_captions(menu))
        terms = [str(key)[5:] for key in menu.state() if str(key).startswith('term:') and str(key)[5:] != menu._meant['typed']]
        groups = related.related_groups(word) or []
        synonyms = [term for term in terms if any(term in group for _, group, category in groups if category == 'synonym')]
        translations = [term for term in terms if any(term in group for _, group, category in groups if category == 'translation')]
        values.update(begriffe=terms, woerterbuch=synonyms, uebersetzungen=translations)
        if step.get('nur_erste_bedeutung'):
            first = next((group for _, group, category in groups if category == 'synonym'), [])
            if not set(synonyms) <= set(first) or len(synonyms) > 4 or len(translations) > 2:
                problems.append(f'Nicht nur die erste Bedeutung (höchstens 4 und 2): {synonyms}, {translations}')
        if step.get('plus_zaehlt'):
            click_entry(menu, 'term:' + synonyms[0])
            close_menu(menu)
            link = link_of(bar, word)
            values['plus'] = getattr(link, '_extra', '')
            if values['plus'] != '+2':
                problems.append(f'„+n“ zählt alles Zusätzliche („mitsuchen“ und Begriff): {values["plus"]!r} statt „+2“')
            menu, _ = open_menu(bar, word)
        if step.get('weitere_oeffnet_fenster'):
            more = next((action for action in menu.actions() if action.data() == 'more_terms'), None)
            if more is None or more.menu() is not None:
                problems.append('„Weitere Begriffe und Bedeutungen …“ fehlt oder ist ein Untermenü')
            else:
                more.trigger()
                menu.hide()
                dialog = getattr(window, '_terms_dialog', None)
                _wait(lambda: dialog is not None or getattr(window, '_terms_dialog', None) is not None, 3,
                      'Das Fenster „Ähnliche Begriffe“ geht nicht auf.')
                dialog = getattr(window, '_terms_dialog', None)
                values['fenster'] = dict(offen=dialog.isVisible(), wort=getattr(dialog, 'current_word', ''))
                if not dialog.isVisible():
                    problems.append('Das Fenster „Ähnliche Begriffe“ ist nicht sichtbar')
                dialog.close()
        if menu.isVisible():
            close_menu(menu)
        if values['erstes_oeffnen_ms'] > step.get('erstes_oeffnen_hoechstens_ms', 350):
            problems.append(f'erstes Öffnen {values["erstes_oeffnen_ms"]} ms')
        if values['median_ms'] > step.get('median_hoechstens_ms', 100):
            problems.append(f'Öffnen Median {values["median_ms"]} ms')
        return finish(values, problems, events)


# Runde S-b3 (3): Begriffsfenster hält das Wort -----------------------------------------
def terms_window_step(runner, step):
    """``begriffe_fenster``: „Weitere Begriffe und Bedeutungen …“ öffnet das Fenster mit dem Wort links
    gewählt (ohne Rücksicht auf Groß- und Kleinschreibung, Filter bei Bedarf „Alle“); Auffrischen
    (``dictionary_changed``, Änderung im Begriffsspeicher) hält es. Andere Wörter gelten als bearbeitet
    (nur im Speicher; ``save`` schreibt in diesem Schritt nichts)."""
    from PySide6.QtCore import Qt

    problems = []
    with _Events({'ui_stall'}) as events, meant_session(runner) as session:
        window, field, bar, flow = session['window'], session['field'], session['bar'], session['flow']
        store = flow.runtime.related
        word = step['wort']
        owner = flow.controls.dialog_parent
        earlier = owner.__dict__.get('_terms_dialog')
        owner._terms_dialog = None  # frisches Fenster mit dem erzeugten Wörterbuch
        edited = {value.casefold(): dict(word=value, added=['Testlauf-Begriff'], excluded=[])
                  for value in step.get('andere_bearbeitet', [])}
        saved = {key: store.entries.get(key) for key in edited}
        store.save = lambda *, notify=True: store.changed.emit() if notify else None
        dialog = None
        try:
            store.entries.update(edited)
            type_slowly(field, word + ' ')
            _wait(lambda: link_of(bar, word) is not None, 5, lambda: f'„{word}“ fehlt in der Zeile: {line(bar)}')
            wait_ms(700)  # Planung der ähnlichen Begriffe abwarten
            menu, _ = open_menu(bar, word)
            more = next((action for action in menu.actions() if action.data() == 'more_terms'), None)
            if more is None:
                raise AssertionError(f'„Weitere Begriffe und Bedeutungen …“ fehlt: {[a.text() for a in menu.actions()]}')
            more.trigger()
            menu.hide()
            _wait(lambda: getattr(owner, '_terms_dialog', None) is not None, 3, 'Das Fenster „Ähnliche Begriffe“ geht nicht auf.')
            dialog = owner._terms_dialog
            _wait(lambda: dialog.model.rowCount() > 0, 10, 'Die Wortliste des Fensters lädt nicht.')
            wait_ms(200)

            def selected():
                current = dialog.list.currentIndex()
                return dict(rechts=dialog.current_word, links=current.data(Qt.ItemDataRole.UserRole) if current.isValid() else '',
                            filter=dialog.filter.currentIndex(), suchtext=dialog.search.text())

            values = dict(wort=word, bearbeitet=sorted(edited), wort_bearbeitet=word.casefold() in store.entries,
                          geoeffnet=selected())
            if not values['wort_bearbeitet'] and values['geoeffnet']['filter'] != 0:
                problems.append(f'„{word}“ steht nicht unter „Bearbeitet“: Filter muss „Alle“ sein ({values["geoeffnet"]})')
            flow.dictionary_changed.emit()
            wait_ms(200)
            values['nach_dictionary_changed'] = selected()
            store.changed.emit()
            wait_ms(200)
            values['nach_speicher'] = selected()
            for name in ('geoeffnet', 'nach_dictionary_changed', 'nach_speicher'):
                state = values[name]
                if state['rechts'].casefold() != word.casefold() or str(state['links']).casefold() != word.casefold():
                    problems.append(f'{name}: „{word}“ nicht gewählt: {state}')
            if step.get('bleibt_gewaehlt', True) and any(value.casefold() in (str(values[name]['links']).casefold(), values[name]['rechts'].casefold())
                                                         for value in edited for name in ('geoeffnet', 'nach_dictionary_changed', 'nach_speicher')):
                problems.append(f'Fenster springt zu einem anderen Wort: {values}')
            _picture(runner, dialog, 'begriffe-fenster')
            return finish(values, problems, events)
        finally:
            store.__dict__.pop('save', None)
            for key, entry in saved.items():
                if entry is None:
                    store.entries.pop(key, None)
                else:
                    store.entries[key] = entry
            if dialog is not None:
                dialog.close()
                dialog.deleteLater()
            owner._terms_dialog = earlier
            store.changed.emit()


@contextmanager
def own_terms(runner, name):
    """Eigener Begriffsspeicher im Testlauf-Ordner (keine Spuren in den gemerkten Begriffen des Anwenders); danach
    der alte Speicher."""
    from .search.related_terms import TermsStore

    runtime = runner.window.search_flow_part.runtime
    path = runner.directory / f'begriffe-{name}.json'
    if path.exists():
        path.unlink()
    saved = runtime.related
    runtime.related = TermsStore(path)
    try:
        yield runtime.related
    finally:
        runtime.related = saved


# Punkt 4: „Meinten Sie“ -----------------------------------------------------------
def meant_notice_step(runner, step):
    """``meinten_sie`` (Abnahme S-b, Punkt 4; Entwurf 0452g, ersetzt 0452e F und G).

    Runde S-c3 (1): ``nach_wie_getippt`` wählt vor der Suche im Menü am Wort ``waehle`` (Wort, Wahl;
    „wie getippt“); bei 0 Treffern bietet „Meinten Sie“ das Wort trotzdem an, die Zeile bleibt ohne
    Wellenlinie (``zeile_wellig``). ``nach_gemerkt``: das Wort ist dauerhaft „wie getippt“ gemerkt
    (eigener Begriffsspeicher im Testlauf-Ordner); dann kein „Meinten Sie“ (``meinten_sie: false``)."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from .search.result_filters import ResultFilters

    case = step['fall']
    problems = []
    hits = 0 if case == 'ohne_treffer' else 3
    variant = 'nach_wie_getippt' if step.get('nach_wie_getippt') else 'nach_gemerkt' if step.get('nach_gemerkt') else ''
    with _Events({'ui_stall'}) as events, meant_session(runner, hits=hits) as session, \
            (own_terms(runner, 'meinten-sie-' + variant) if variant else nullcontext()) as store:
        window, field, related, flow = session['window'], session['field'], session['related'], session['flow']
        bar = session['bar']
        word = step['suche'].split()[0]
        if variant == 'nach_gemerkt':
            store.choose(word, word, True, notify=False, save=False)
        type_slowly(field, step['suche'])
        wait_ms(700)
        clicks = []
        if step.get('waehle'):
            chosen, value = step['waehle']
            menu, _ = open_menu(bar, chosen)
            # Abnahme S-d, Punkt 0: ein Klick auf das vorgewählte „wie getippt“ entscheidet
            # (``CheckMenu.choice_confirmed``); kein Umweg über die Korrektur mehr.
            click_entry(menu, 'meant:' + value)
            clicks.append(value)
            close_menu(menu)
            wait_ms(100)
        QTest.keyClick(field, Qt.Key.Key_Return)
        _wait(lambda: session['staged'].requests and not flow.search_running(), 10, 'Die gestellte Suche endet nicht.')
        if case == 'trefferfilter_vorrang':
            window.filters.restore(replace(window.filters.current, extensions='zzz'))
            window.proxy.set_filters(replace(window.proxy.filters, extensions='zzz'))
            flow.update_load_controls()
        wait_ms(200)
        notice = window.meant_notice
        texts = notice.texts()
        values = dict(fall=case, suche=step['suche'], hinweis=texts, leermeldung=window.empty_notice.text(),
                      anfragen=len(session['staged'].requests))
        if variant:
            text = field.text()
            values.update(variante=variant, wellig=[text[a:b] for a, b in field.marks()], zeile=line(bar),
                          suchanfrage=session['staged'].requests[-1][0], gewaehlt=clicks)
            curly = word in values['wellig'] or any(item[0] == word and item[1] == 'typo' for item in values['zeile'])
            values['zeile_wellig'] = curly
            if step.get('zeile_wellig') is False and curly:
                problems.append(f'„{word}“ nach der Wahl wellig: {values["wellig"]}, {values["zeile"]}')
        if variant and step.get('meinten_sie') is False:
            # Runde S-c3 (1): dauerhaft Geschütztes bietet „Meinten Sie“ nicht an.
            values['knopf'] = notice.button.text() if notice.button is not None else ''
            if texts['leer'] or values['knopf']:
                problems.append(f'„Meinten Sie“ für dauerhaft gemerktes „{word}“: {texts}')
            if values['zeile_wellig']:
                problems.append(f'„{word}“ wellig, obwohl gemerkt: {values["zeile"]}')
            _picture(runner, window.results_container if hasattr(window, 'results_container') else window,
                     'meinten-sie-' + variant)
            return finish(values, problems, events)
        if case == 'mit_treffern':
            # Entwurf 0452g: mit Treffern kein Hinweis; das Wort ist im Feld und in der Zeile wellig.
            text = field.text()
            values.update(wellig=[text[a:b] for a, b in field.marks()], zeile=line(session['bar']))
            if step.get('kein_hinweis', True) and (texts['ueber_liste'] or texts['leer']):
                problems.append(f'Mit Treffern kein „Meinten Sie“: {texts}')
            if 'reifn' not in values['wellig'] or ('reifn', 'typo', '') not in values['zeile']:
                problems.append(f'„reifn“ nicht wellig in Feld und Zeile: {values}')
        elif case == 'ohne_treffer':
            empty = window.connection_notice.empty
            button = notice.button
            values.update(knopf=button.text() if button is not None else '',
                          knopf_baustein=type(button).__name__ if button is not None else '',
                          knopf_hervorgehoben=bool(getattr(button, 'primary', False)),
                          frage=empty.question.text() if not empty.question.isHidden() else '',
                          anmerkung=empty.note.text() if not empty.note.isHidden() else '')
            if (not notice.key or notice.key[0] != 'leer'
                    or not values['frage'] or not values['anmerkung']):
                problems.append(f'Folgeangebot im leeren Bereich nach 0452g erwartet: {values}')
            wanted = step.get('knopf', 'Reifen')
            if values['knopf'] != wanted or values['knopf_baustein'] != 'Button':
                problems.append(f'Knopf {values["knopf"]!r} ({values["knopf_baustein"]}) statt „{wanted}“')
            # Teil S-c (8): Knopf hervorgehoben (0452g G); Bild vor dem Klick (Testlauf 0480, 20:46).
            if step.get('knopf_hervorgehoben') and not values['knopf_hervorgehoben']:
                problems.append('Knopf in „Meinten Sie“ nicht hervorgehoben (primary)')
            if step.get('bild_vor_klick', not variant):
                _picture(runner, window.results_container if hasattr(window, 'results_container') else window,
                         'meinten-sie-' + (variant or 'ohne_treffer') + '-vor-klick')
            if button is not None:
                before = len(session['staged'].requests)
                QTest.mouseClick(button, Qt.MouseButton.LeftButton)
                _wait(lambda: len(session['staged'].requests) > before, 5, 'Klick auf den Knopf sucht nicht neu.')
                values.update(feld=field.text(), neu_gesucht=session['staged'].requests[-1][0])
                if wanted not in field.text():
                    problems.append(f'Klick wählt nicht „{wanted}“: {field.text()!r}')
        else:
            if texts['ueber_liste'] or texts['leer']:
                problems.append(f'Trefferfilter haben Vorrang, kein „Meinten Sie“: {texts}')
            if not values['leermeldung'] or not window.model.rows or window.proxy.visible_hits:
                problems.append(f'Meldung der Trefferfilter fehlt: {values["leermeldung"]!r}')
            window.filters.restore(ResultFilters())
            window.proxy.set_filters(ResultFilters())
        if case != 'ohne_treffer':
            _picture(runner, window.results_container if hasattr(window, 'results_container') else window, 'meinten-sie-' + case)
        return finish(values, problems, events)


# Punkt 5: Einrichtung ------------------------------------------------------------
def setup_hint_step(runner, step):
    """``rechtschreibung_einrichtung`` (Abnahme S-b, Punkt 5; Entwurf 0452e I, Legende 8)."""
    from .ui.main.search_words import menu_captions

    problems = []
    with _Events({'ui_stall'}) as events, meant_session(runner, ready=False) as session:
        field, related, bar = session['field'], session['related'], session['bar']
        typed = step['tippen']
        type_slowly(field, typed)
        word = typed.strip()
        _wait(lambda: related.word_result(word) is not None, 5, f'Prüfung von „{word}“ fehlt.')
        wait_ms(200)
        result = related.word_result(word)
        menu, _ = open_menu(bar, word)
        captions = menu_captions(menu)
        values = dict(feld=field.text(), weg=result.get('way'), vorschlaege=list(result.get('candidates', ())),
                      von_selbst=result.get('unique'), wellig=[field.text()[a:b] for a, b in field.marks()],
                      unterueberschriften=captions)
        _picture(runner, menu, 'rechtschreibung-einrichtung')
        provisional = any(a.data() == 'spelling_setup' for a in menu.actions())
        close_menu(menu)
        if field.text() != typed:
            problems.append(f'Vor dem Aufbau wird nichts ersetzt: {field.text()!r}')
        if result.get('way') != 'vorlaeufig' or not result.get('candidates'):
            problems.append(f'Vorläufige Vorschläge von Hunspell erwartet: {result}')
        if word not in values['wellig']:
            problems.append(f'Eindeutiger Fall bleibt wellig: {values["wellig"]}')
        if not provisional:
            problems.append(f'Hinweis im Menü fehlt: {captions}')
        return finish(values, problems, events)


# Punkt 6: Suchfilter als Chips -------------------------------------------------------
def chips_step(runner, step):
    """``suchfilter_chips`` (Abnahme S-b, Punkt 6; Entwurf 0452e J, K, Legende 9)."""
    from .search.nas_query import NasQuery

    problems = []
    width = int(step['breite'])
    with _Events({'ui_stall'}) as events, meant_session(runner) as session:
        window, field, bar, flow = session['window'], session['field'], session['bar'], session['flow']
        old_size = window.size()
        try:
            filters = NasQuery(kind='files', extensions='pdf')
            flow.controls.nas_filters.restore(filters)
            window.resize(width, max(old_size.height(), 700))
            type_slowly(field, 'qy zor reifn rechung ')
            _wait(lambda: link_of(bar, 'Rechnung') is not None, 5, lambda: f'Zeile: {line(bar)}')
            wait_ms(300)
            chips = [chip for chip in window.chip_bar.chips if chip.isVisible()]
            words = [link for link in bar.word_line.links()]
            cut = [link.text_value() for link in words if link.width() < link.sizeHint().width() - 1]
            hidden = [link.text_value() for link in words if not link.isVisible()]
            scope = bar.word_line.scope
            values = dict(breite=window.width(), chips=[chip.base_text for chip in chips], woerter=[link.text_value() for link in words],
                          abgeschnitten=cut, unsichtbar=hidden, rest_sichtbar=scope.isVisible(),
                          tooltip=bar.word_line.label.toolTip())
            if len(chips) != int(step.get('filter', 2)):
                problems.append(f'{len(chips)} Chips sichtbar statt {step.get("filter", 2)}')
            if cut or hidden:
                problems.append(f'Wörter nicht vollständig sichtbar: {cut or hidden}')
            if not scope.isVisible() and not values['tooltip']:
                problems.append('Gedämpfter Teil weder sichtbar noch im Tooltip von „Gesucht wird:“')
            _picture(runner, window, f'suchfilter-chips-{width}')
        finally:
            window.resize(old_size)
        return finish(values, problems, events)


# Punkt 7: Suchknopf und Nachladen ----------------------------------------------------
def paging_step(runner, step):
    """``suchknopf_nachladen`` (Abnahme S-b, Punkt 7; Entwurf suchknopf-0453b A bis E)."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    problems = []
    with _Events({'ui_stall'}) as events, meant_session(runner, hits=3 * PAGE, hold=True, count_hold=True) as session:
        window, field, flow, staged = session['window'], session['field'], session['flow'], session['staged']
        button, status, footer = window.search_button, window.status, window.total
        type_slowly(field, 'rechnung')
        QTest.keyClick(field, Qt.Key.Key_Return)
        _wait(lambda: window.model.rows, 10, 'Erste Seite kommt nicht.')
        wait_ms(200)
        values = dict(waehrend=dict(knopf=button.text(), zeile_unter_suchleiste=status.text() if status.isVisible() else '',
                                    fusszeile=footer.text(), fortschritt=window.progress.isVisible(),
                                    details_x=details_x(window), details_abstand_rechts=details_gap_right(window)))
        if window.search_bar.search_button_mode() != 'cancel':
            problems.append(f'Während des Nachladens heißt der Knopf {button.text()!r}')
        if values['waehrend']['zeile_unter_suchleiste']:
            problems.append(f'Zeile unter der Suchleiste: {values["waehrend"]["zeile_unter_suchleiste"]!r}')
        if not flow.search_progress.loading or not window.model.rows:
            problems.append(f'Fußzeile ohne „Weitere Treffer werden geladen …“: {footer.text()!r}')
        # Runde S-b3 (4): solange gezählt wird „wird gezählt …“, nicht „Dateizahl unbekannt“.
        counting = step.get('zaehltext_waehrend', 'wird gezählt')
        summary = window.result_status.summary
        values['zaehlung'] = dict(zustand=flow.search_progress.count_state, fusszeile=summary.text())
        if not window.result_status.summary.presentation.counting:
            problems.append(f'Während der Zählung „{counting}“ erwartet: {values["zaehlung"]}')
        session['staged'].count_release.set()
        _wait(lambda: flow.search_progress.count_state != 'pending', 5, 'Die gestellte Zählung endet nicht.')
        wait_ms(150)
        values['zaehlung'].update(danach=summary.text(), zustand_danach=flow.search_progress.count_state)
        # Auftrag 44 Runde 2 (1): „Details“ an zwei Zeitpunkten des Ladens mit verschiedenem Zustandstext.
        values['details_x_laden'] = [values['waehrend']['details_x'], details_x(window)]
        if values['zaehlung']['fusszeile'] != values['zaehlung']['danach'] and len(set(values['details_x_laden'])) != 1:
            problems.append(f'„Details“ rückt beim Laden mit dem Zustandstext: {values["details_x_laden"]}')
        if window.result_status.summary.presentation.native_file is None or window.result_status.summary.presentation.counting:
            problems.append(f'Nach der Zählung keine Zahl: {values["zaehlung"]}')
        # Text ändern: „Suche aktualisieren“
        type_slowly(field, ' x')
        wait_ms(400)
        values['geaendert'] = button.text()
        if window.search_bar.search_button_mode() != 'update':
            problems.append(f'Geänderter Text: Knopf {button.text()!r}')
        for _ in range(2):
            QTest.keyClick(field, Qt.Key.Key_Backspace)
        wait_ms(400)
        # Abbrechen während des Nachladens
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        wait_ms(200)
        values['angehalten'] = dict(knopf=button.text(), fusszeile=footer.text(), fortsetzen=window.more_button.isVisible(),
                                    meldung=status.text() if status.isVisible() else '', details_x=details_x(window),
                                    details_abstand_rechts=details_gap_right(window))
        if not flow.search_progress.load_halted or not window.more_button.isVisible():
            problems.append(f'Nach „Abbrechen“: „Laden angehalten“ und „Alle laden“ erwartet: {values["angehalten"]}')
        if window.connection_notice.aborted:
            problems.append('„Suche abgebrochen …“ trotz geladener Treffer')
        # „Alle laden“ bis fertig (Abnahme L, Entwurf laden-speicher-0530 B)
        staged.release.set()
        QTest.mouseClick(window.more_button, Qt.MouseButton.LeftButton)
        _wait(lambda: not flow.search_running(), 15, 'Nachladen endet nicht.')
        wait_ms(200)
        values['fertig'] = dict(knopf=button.text(), fusszeile=footer.text(), fortschritt=window.progress.isVisible(),
                                fortsetzen=window.more_button.isVisible(), treffer=len(window.model.rows),
                                details_x=details_x(window), details_abstand_rechts=details_gap_right(window))
        if window.progress.isVisible() or window.more_button.isVisible():
            problems.append(f'Fertig: kein Fortschritt, kein Knopf: {values["fertig"]}')
        # Auftrag 44 Runde 2 (1): rechts neben „Details“ der Leistenabstand, in jedem Zustand.
        from .ui.kit import tokens
        gaps = {state: values[state]['details_abstand_rechts'] for state in ('waehrend', 'angehalten', 'fertig')}
        if any(gap is not None and gap != tokens.SPACE_S for gap in gaps.values()):
            problems.append(f'Abstand rechts von „Details“ nicht {tokens.SPACE_S} px: {gaps}')
        # Runde S-b1 (2): Seiten ohne Pause; größte Lücke im GUI-Thread und Zeichenzeit nach Zeilenzahl.
        values['schnell'] = fast_pages(window, flow, staged, field, pages=FAST_PAGES)
        if values['schnell']['groesste_luecke_ms'] > STALL_MS:
            problems.append(f'{FAST_PAGES} Seiten ohne Pause: Lücke im GUI-Thread {values["schnell"]["groesste_luecke_ms"]} ms')
        if values['schnell']['neuzeichnungen'] > values['schnell']['dauer_ms'] / 100 + 2:
            problems.append(f'Neuzeichnungen beim Nachladen nicht gebündelt: {values["schnell"]}')
        # Runde S-b2: 200 gegen 2.000 Zeilen (bei 20 ist der sichtbare Bereich nicht voll).
        values['zeichnen_ms'] = paint_by_rows(window, flow, staged, field, rows=(200, 2000))
        if values['zeichnen_ms']['2000'] > values['zeichnen_ms']['200'] + 10:
            problems.append(f'Zeichnen wächst mit der Zeilenzahl: {values["zeichnen_ms"]}')
        # Abbrechen vor der ersten Seite: „Suche abgebrochen“
        staged.release.clear()
        staged.hits = 0
        field.clear()
        type_slowly(field, 'urlaub')
        flow.related.offer_replacements(final=True)
        flow.start_search()
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        wait_ms(200)
        values['vor_erster_seite'] = status.text() if status.isVisible() else ''
        staged.release.set()
        return finish(values, problems, events)


FAST_PAGES = 20


def details_x(window):
    """x-Lage von „Details“ im Fenster (Auftrag 44 Nacharbeit 12)."""
    from PySide6.QtCore import QPoint

    return window.result_status.details_button.mapTo(window, QPoint(0, 0)).x()


def details_gap_right(window):
    """Runde 2 (1): px vom rechten Rand von „Details“ bis zum nächsten sichtbaren Element rechts in derselben
    Zeile der Fußzeile (Ladeknöpfe, sonst Ordner/„Downloads“ …); ``None``, wenn rechts nichts steht."""
    from PySide6.QtCore import QPoint
    from PySide6.QtWidgets import QWidget

    footer = window.status_footer
    details = window.result_status.details_button
    right = details.mapTo(footer, QPoint(details.width(), 0)).x()
    top, bottom = details.mapTo(footer, QPoint(0, 0)).y(), details.mapTo(footer, QPoint(0, details.height())).y()
    lefts = []
    for widget in (*window.result_status.side_widgets(), *footer.controls.findChildren(QWidget)):
        if widget.parentWidget() not in (window.result_status, footer.controls) or not widget.isVisible():
            continue
        x, y = widget.mapTo(footer, QPoint(0, 0)).x(), widget.mapTo(footer, QPoint(0, 0)).y()
        if x >= right and y < bottom and y + widget.height() > top and widget.width() > 0:
            lefts.append(x)
    return min(lefts) - right if lefts else None


def _paged_search(window, flow, staged, field, hits):
    staged.release.set()
    staged.hits = hits
    _wait(lambda: not flow.search_running(), 15, 'Suche davor endet nicht.')
    field.clear()
    field.setText('urlaub')
    flow.related.offer_replacements(final=True)
    flow.start_search()


def fast_pages(window, flow, staged, field, *, pages):
    """Gestellter Dienst liefert ``pages`` Seiten ohne Pause: größte Lücke im GUI-Thread (Herzschlag
    alle 2 ms), Zahl der Neuzeichnungen der Liste und Dauer."""
    from time import perf_counter

    from PySide6.QtCore import QEvent, QObject, QTimer

    beats, paints = [], []

    class Paints(QObject):
        def eventFilter(self, _receiver, event):
            if event.type() == QEvent.Type.Paint:
                paints.append(perf_counter())
            return False

    viewport = window.table.viewport()
    counter = Paints()
    viewport.installEventFilter(counter)
    heartbeat = QTimer()
    heartbeat.setInterval(2)
    heartbeat.timeout.connect(lambda: beats.append(perf_counter()))
    try:
        heartbeat.start()
        started = perf_counter()
        _paged_search(window, flow, staged, field, pages * PAGE)
        _wait(lambda: not flow.search_running(), 30, 'Nachladen ohne Pause endet nicht.')
        ended = perf_counter()
        wait_ms(150)
    finally:
        heartbeat.stop()
        viewport.removeEventFilter(counter)
    gaps = [(later - earlier) * 1000 for earlier, later in zip(beats, beats[1:])]
    return dict(seiten=pages, treffer=len(window.model.rows), dauer_ms=round((ended - started) * 1000),
                groesste_luecke_ms=round(max(gaps, default=0), 1),
                neuzeichnungen=sum(1 for moment in paints if started <= moment <= ended))


def paint_ms(view, repeat=7):
    """Median der Zeit für ein vollständiges Neuzeichnen des sichtbaren Bereichs der Liste."""
    from statistics import median
    from time import perf_counter

    from .ui.latency import testlauf_work

    viewport = view.viewport()
    times = []
    # Runde S-b2 (1): die Messung zeichnet mehrmals synchron neu; das ist Arbeit des Testlaufs, kein Hänger.
    with testlauf_work():
        viewport.repaint()
        for _ in range(repeat):
            started = perf_counter()
            viewport.repaint()
            times.append((perf_counter() - started) * 1000)
    return round(median(times), 2)


def paint_by_rows(window, flow, staged, field, *, rows):
    """Zeichenzeit der Liste je Zeilenzahl (``{"200": ms, "2000": ms}``); sie hängt nur vom sichtbaren
    Bereich ab, nicht von der Zahl der geladenen Zeilen."""
    result = {}
    for count in rows:
        _paged_search(window, flow, staged, field, count)
        _wait(lambda: not flow.search_running(), 30, f'Suche mit {count} Treffern endet nicht.')
        wait_ms(150)
        result[str(count)] = paint_ms(window.table)
        result[f'zeilen_{count}'] = window.table.model().rowCount()
    return result


# Punkt 8: gemerkter Text ----------------------------------------------------------
def remembered_text_step(runner, step):
    """``gemerkte_suche_text`` (Abnahme S-b, Punkt 8): gespeichert und „Zuletzt gesucht“ steht der Text
    des Feldes (das Gemeinte) samt Zusätzen. Verlauf nur im Speicher."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from .search.nas_query import NasQuery

    problems = []
    with _Events({'ui_stall'}) as events, meant_session(runner) as session:
        field, flow, recorded = session['field'], session['flow'], session['recorded']
        type_slowly(field, step['tippen'])
        wait_ms(700)
        QTest.keyClick(field, Qt.Key.Key_Return)
        _wait(lambda: recorded and session['staged'].requests and not flow.search_running(), 10, 'Die Suche endet nicht.')
        query = recorded[-1]
        saved = NasQuery.from_dict(query.to_dict())
        values = dict(feld=field.text().strip(), verlauf_text=query.text, zusaetze=[[word, list(terms)] for word, terms in query.word_terms],
                      gesucht=query.search_text, gespeichert_text=saved.text,
                      gespeichert_zusaetze=[[word, list(terms)] for word, terms in saved.word_terms])
        if query.text != field.text().strip():
            problems.append(f'„Zuletzt gesucht“: {query.text!r} statt Feld {field.text().strip()!r}')
        if not query.word_terms or saved.word_terms != query.word_terms or saved.text != query.text:
            problems.append(f'Zusätze fehlen oder gehen beim Speichern verloren: {values}')
        if 'rechung' not in query.search_text:
            problems.append(f'Das Getippte wird nicht mitgesucht: {query.search_text}')
        return finish(values, problems, events)
