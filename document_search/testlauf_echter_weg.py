"""Testlauf-Aktionen für Plan 0460 „Echter Weg“ (Auftrag 42, Teil R, Regel 6).

Die Aktionen gehen den Weg eines Anwenders durch die Oberfläche (Knöpfe, Tastendrücke,
Klicks) mit seinen echten Konten und Daten, **nur lesend**: nichts verbinden,
trennen oder speichern. Je Schritt legen sie ein Bild nur des betroffenen
Fensters oder Menüs in den Testlauf-Ordner.
"""
from .testlauf_wait import wait_ms  # Runde nach 0461b (7): statt QTest.qWait
from .ui.main.search_words import word_links
from time import monotonic, perf_counter
import re


def _wait(predicate, seconds, message):
    from PySide6.QtTest import QTest

    deadline = monotonic() + seconds
    while not predicate():
        if monotonic() >= deadline:
            raise AssertionError(message() if callable(message) else message)
        wait_ms(20)


def _picture(runner, widget, name):
    """Bild nur dieses Fensters oder Menüs; Dateiname mit Schrittnummer."""
    from .ui.latency import testlauf_work

    number = getattr(getattr(runner, 'report', None), 'step_number', 0) or 0
    filename = f'{number:02d}-{name}.png'
    with testlauf_work():
        if not widget.grab().save(str(runner.directory / filename)):
            raise OSError('Bild konnte nicht gespeichert werden.')
    return filename


class _Events:
    """Diagnose-Ereignisse während eines Schritts (nur Namen und erlaubte Felder)."""

    def __init__(self, names):
        self.names = set(names)
        self.records = []

    def __enter__(self):
        from . import diagnostics

        diagnostics.add_listener(self.listen)
        return self

    def __exit__(self, *_):
        from . import diagnostics

        diagnostics.remove_listener(self.listen)

    def listen(self, record):
        if record.get('event') in self.names:
            self.records.append(record)


WAYS = ('suchknopf', 'tippliste_enter', 'enter_vor_anmeldung')


def _overlap(entries):
    """Höchste Zahl gleichzeitig laufender Prüfungen (mit einer Spur höchstens 1).

    Gezählt mit Beginn und Ende im Thread (``lauf``); Wartezeit in der Spur zählt nicht."""
    spans = [entry['lauf'] for entry in entries if entry.get('lauf')]
    points = sorted([(start, 1) for start, _ in spans] + [(end, -1) for _, end in spans], key=lambda item: (item[0], item[1]))
    running = peak = 0
    for _, step in points:
        running += step
        peak = max(peak, running)
    return peak


def _home_relative(path):
    from pathlib import Path

    text = str(path or '')
    home = str(Path.home())
    return '~' + text[len(home):] if text and text.startswith(home) else text


def _inside(path, folder):
    from pathlib import Path

    try:
        return path is not None and Path(path).resolve().is_relative_to(Path(folder).resolve())
    except (OSError, ValueError, TypeError):
        return False


def search_words_step(runner, step):
    """``echt_suchwoerter``: Wort tippen, Weg laut Parameter, dann Menü des Wortes öffnen.

    Regel (Teil R5): Meldet ``spelling_result`` „vorschlag“, steht die Korrektur im Menü.
    """
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    from .ui.kit import ChoiceLink
    from .ui.main.search_words import menu_captions, menu_section_ids, menu_sections

    window = runner.window
    flow = window.search_flow_part
    bar = window.search_bar
    word, way, similar = step['wort'], step['weg'], bool(step['aehnliche'])
    # Runde R-Abschluss: Zeitregel und Forderung „vorschlag“ nur mit ``zeitregel`` (Standard wahr).
    time_rule = bool(step.get('zeitregel', True))
    # 0460a: ohne Einstellung und Wörterbücher des Anwenders lief keine Prüfung, der Schritt war trotzdem grün.
    runtime = flow.runtime
    dictionary = runtime.dictionary
    if dictionary is None or not runtime.config.spelling_enabled:
        raise AssertionError('Rechtschreibprüfung ist im Testlauf aus (Wörterbuch fehlt oder Einstellung „Rechtschreibung“ aus).')
    if getattr(dictionary, 'background', False):
        _wait(lambda: dictionary.sources_ready, 120, 'Die Wörterbücher werden nicht fertig geladen.')
    # 0460b: Wörterbuchstand festhalten (Ordner, Sprachen, Vorwärmen nach Teil Q11/Q12).
    from .search.hunspell import loaded as hunspell_loaded

    related = flow.related
    warm_started = monotonic()
    # Teil R7: der Schritt wartet nicht mehr auf das Vorwärmen; der Stand steht nur im Bericht.
    selection = related.warm_selection() if hasattr(related, 'warm_selection') else tuple(dictionary.spelling)
    dictionary_state = dict(
        woerterbuchordner=_home_relative(getattr(dictionary, 'vocabulary_directory', '')),
        testlauf_ordner=_inside(getattr(dictionary, 'vocabulary_directory', None), runner.directory),
        gefunden=list(getattr(dictionary, 'found_spelling', ()) or [item.language for item in dictionary.spelling]),
        gewaehlt=[item.language for item in selection],
        vorbereitet=[item.language for item in dictionary.spelling if hunspell_loaded(item)],
        wortlisten=related.wordlist_report() if hasattr(related, 'wordlist_report') else {},
        vorgewaermt=list(getattr(dictionary, 'warmed_spelling', ())),
        vorwaermen=related.warm_report() if hasattr(related, 'warm_report') else {},
        vorwaermen_wartezeit_ms=round((monotonic() - warm_started) * 1000))
    # Gemerktes Ergebnis aus einem früheren Schritt würde die Prüfung überspringen.
    flow.related.spelling_results().clear()
    query_bar = getattr(window, 'query_bar_part', None)
    if query_bar is not None:
        query_bar.spelling_suggestions = ('', ())  # „Meinten Sie“ der Tippliste ebenso frisch
    expanded = bar.expand_check.isChecked()
    popup = window.completer.popup()

    def links():
        return word_links(bar)

    with _Events({'spelling_result', 'spelling_deferred', 'spelling_worker', 'ui_stall'}) as events:
        try:
            if bar.expand_check.isChecked() != similar:
                bar.expand_check.click()
            window.search_input.clear()
            window.search_input.setFocus()
            log_start = len(related.word_log())
            typed_at = monotonic()
            # Teil R7: tippen wie ein Anwender (Wort, Leerzeichen, nächstes Wort); geprüft wird je fertigem Wort.
            QTest.keyClicks(window.search_input, word)
            related.meant_state()['enter'] = None
            if way == 'suchknopf':
                wait_ms(1500)  # Pause wie beim Anwender (Maus zum Knopf); das letzte Wort gilt nach 600 ms als fertig
                search_started = perf_counter()
                QTest.mouseClick(window.search_button, Qt.MouseButton.LeftButton)
            elif way == 'tippliste_enter':
                # „Meinten Sie“ in der Tippliste entfällt (0452c); Enter nach einer Pause wie beim Anwender.
                wait_ms(1500)
                runner.extra['tippliste_offen'] = popup.isVisible()
                search_started = perf_counter()
                QTest.keyClick(window.search_input, Qt.Key.Key_Return)
            else:  # enter_vor_anmeldung: Enter sofort nach dem letzten Buchstaben
                search_started = perf_counter()
                QTest.keyClick(window.search_input, Qt.Key.Key_Return)

            _wait(lambda: related.meant_state().get('enter') is not None, 5,
                  lambda: f'Suche startet nicht ({way}).')
            enter = related.meant_state()['enter']
            enter_rule = dict(gewartet_ms=enter.get('gewartet_ms'), fertig=enter.get('fertig'),
                              offen=list(enter.get('offen') or ()),
                              tastendruck_bis_start_ms=round((enter['gestartet'] - search_started) * 1000, 1))
            search_started = enter['gestartet']
            progress = flow.search_progress

            def first_page():
                # Runde R-Abschluss: nur die erste Ergebnisseite abwarten, nicht das Nachladen
                # (0460f: „rechnung“ mit über 1.000 Treffern brach nach 60 s ab).
                shown = getattr(progress, 'first_visible_page_at', None)
                return (shown is not None and shown >= typed_at) or not flow.search_running()

            def settled():
                task = flow.related.spelling_task
                return (first_page() and not flow.related.spelling_pending
                        and (task is None or task.finished_event.is_set()))

            _wait(settled, 60, lambda: f'Erste Ergebnisseite oder Rechtschreibprüfung kommt nicht ({way}).')
            first_page_ms = (round((progress.first_visible_page_at - typed_at) * 1000)
                             if getattr(progress, 'first_visible_page_at', None) and progress.first_visible_page_at >= typed_at
                             else None)
            if similar:
                # Handprüfung e8358ec (6): erst wenn die ähnlichen Begriffe zum Text geplant sind.
                text = window.search_input.text().strip()
                _wait(lambda: getattr(related, 'word_variants', ('', ()))[0] == text, 30,
                      f'Ähnliche Begriffe für „{text}“ werden nicht geplant.')
            wait_ms(200)
            QApplication.processEvents()
            # Aufbau der Zeile messen (0460e, Punkt 5: Menüs erst beim Öffnen anlegen).
            line_started = perf_counter()
            related.show_spelling()
            line_ms = round((perf_counter() - line_started) * 1000, 1)
            QApplication.processEvents()
            words = [link for link in links() if link.property('wordMenu')]  # Wörter mit Menü (ab 4 Buchstaben)
            menus = []
            picture = ''
            for link in words:
                link.menu_requested.emit()
                menu = link.menu
                checks = [(action.data()[5:], action.isChecked()) for action in menu.actions()
                          if action.isCheckable() and str(action.data()).startswith('term:')]
                sections = menu_sections(menu)
                key = str(link.property('searchWord') or '')
                parts = key.split(':')
                typed_text = window.search_input.text().strip()
                typed_word = (typed_text[int(parts[1]):int(parts[2])]
                              if len(parts) >= 3 and parts[1].isdigit() and parts[2].isdigit() else '')
                # Teil S-b (0452e): getippt aus dem Menü (ein ersetztes Wort steht schon gemeint im Feld).
                context = getattr(menu, '_meant', None) or {}
                meant = [(str(action.data())[6:], action.isChecked()) for action in menu.actions()
                         if action.isCheckable() and str(action.data()).startswith('meant:')]
                menus.append(dict(wort=key, getippt=context.get('typed', typed_word), im_feld=typed_word,
                                  angezeigt=link.text_value(), art=link.kind, tippfehler=link.kind == 'typo',
                                  abschnitte=sections, abschnitt_ids=menu_section_ids(menu),
                                  unterueberschriften=menu_captions(menu), haken=checks,
                                  gemeint=[value for value, _ in meant],
                                  gemeint_gewaehlt=next((value for value, on in meant if on), '')))
                if similar:
                    menus[-1].update(_similar_terms(related, link))
                if menus[-1]['gemeint'] and not picture:
                    menu.popup(link.mapToGlobal(link.rect().bottomLeft()))
                    QApplication.processEvents()
                    picture = _picture(runner, menu, 'suchwoerter-menue')
                    menu.hide()
            if not picture and words:
                menu = words[-1].menu
                menu.popup(words[-1].mapToGlobal(words[-1].rect().bottomLeft()))
                QApplication.processEvents()
                picture = _picture(runner, menu, 'suchwoerter-menue')
                menu.hide()
        finally:
            if bar.expand_check.isChecked() != expanded:
                bar.expand_check.click()
    reasons = [record.get('reason') for record in events.records if record.get('event') == 'spelling_result']
    routes = [dict(grund=record.get('reason'), ms=record.get('elapsed_ms'), sprachen=record.get('route_details', ''))
              for record in events.records if record.get('event') == 'spelling_result']
    workers = [record.get('elapsed_ms') for record in events.records if record.get('event') == 'spelling_worker']
    stalls = [record for record in events.records if record.get('event') == 'ui_stall'
              and record.get('quelle') != 'testlauf']
    line_stalls = [record.get('elapsed_ms') for record in stalls
                   if any(name in str(record.get('frames', '')) for name in LINE_FRAMES)]
    result = dict(weg=way, aehnliche=similar, gesucht=window.search_input.text(), ereignisse=reasons,
                  zeit_je_sprache=routes, pruefungen_ms=workers, **dictionary_state, menues=menus, bild=picture,
                  zeile_aufbau_ms=line_ms, ui_stall_ms=[record.get('elapsed_ms') for record in stalls],
                  ui_stall_zeile_ms=line_stalls, zeitregel=time_rule, erste_seite_ms=first_page_ms,
                  suche_laeuft_noch=flow.search_running(), enter_regel=enter_rule)
    # Teil R7: je Wort Auslöser, Dauer, Ergebnis und Zeitpunkt relativ zum Suchstart (ms).
    per_word = []
    for entry in related.word_log()[log_start:]:
        ende = entry.get('ende')
        per_word.append(dict(wort=entry['wort'], ausloeser=entry['ausloeser'], dauer_ms=entry['dauer_ms'],
                             grund=entry['grund'], vorschlaege=entry['vorschlaege'],
                             beginn_ms=round((entry['beginn'] - search_started) * 1000),
                             ende_ms=round((ende - search_started) * 1000) if ende else None))
    result['woerter'] = per_word
    # Runde S-b2: Prüfungen laufen nacheinander in einer Spur; Bericht nennt Hänger (ui_stall_ms) und die
    # Zeit bis zum letzten Vorschlag, ab dem ersten Tastendruck und relativ zum Suchstart.
    proposals = [entry for entry in related.word_log()[log_start:] if entry.get('grund') == 'vorschlag' and entry.get('ende')]
    last_end = max((entry['ende'] for entry in proposals), default=None)
    result['letzter_vorschlag_ms'] = round((last_end - typed_at) * 1000) if last_end else None
    result['letzter_vorschlag_nach_suchstart_ms'] = round((last_end - search_started) * 1000) if last_end else None
    result['pruefungen_gleichzeitig'] = _overlap(related.word_log()[log_start:])
    last = word.split()[-1].casefold() if word.split() else ''
    late = []
    for entry in per_word:
        if entry['grund'] != 'vorschlag':
            continue
        if (way == 'enter_vor_anmeldung' and entry['wort'].casefold() == last
                and enter_rule is not None and not enter_rule['fertig']):
            # Enter-Regel hat nach 400 ms wie getippt gesucht: Vorschlag spätestens 2 s danach im Menü.
            if entry['ende_ms'] is None or entry['ende_ms'] > 2000:
                late.append(f"{entry['wort']} erst {entry['ende_ms']} ms nach dem Suchstart")
        elif entry['ende_ms'] is None or entry['ende_ms'] > 0:
            late.append(f"{entry['wort']} erst {entry['ende_ms']} ms nach dem Suchstart (Auslöser {entry['ausloeser']})")
    result['zu_spaet'] = late
    if late and time_rule:
        raise AssertionError(f'Vorschlag liegt nicht vor dem Suchen vor: {"; ".join(late)}: {result}')
    # Immer: nichts Falsches von selbst angehakt (Teilergebnis nie), Menüaufbau nach 0452c.
    wrong = _auto_checked_wrongly(related, menus)
    if wrong:
        raise AssertionError(f'Von selbst angehakt ohne eindeutigen Vorschlag: {"; ".join(wrong)}: {result}')
    layout = _menu_layout_problems(menus, similar)
    if layout:
        raise AssertionError(f'Menüaufbau nicht nach 0452c: {"; ".join(layout)}: {result}')
    if not reasons:
        raise AssertionError(f'Für „{word}“ lief keine Rechtschreibprüfung (kein spelling_result): {result}')
    if line_stalls:
        raise AssertionError(f'UI-Hänger beim Aufbau der Zeile „Gesucht wird:“ ({line_stalls} ms): {result}')
    problems = [problem for menu in menus for problem in menu.get('probleme', ())]
    if problems:
        raise AssertionError(f'Ähnliche Begriffe: {"; ".join(problems)}: {result}')
    if similar:
        _compare_similar_terms(runner, word, menus, result)
    # Handprüfung e8358ec (6): richtig geschriebene Wörter („rechnung“) melden „bekannt“, keine Korrektur.
    known = all(reason in ('bekannt', 'eigenes_wort') for reason in reasons)
    result['richtig_geschrieben'] = known
    if known:
        if any(menu['gemeint'] for menu in menus):
            raise AssertionError(f'„{word}“ ist bekannt, das Menü zeigt trotzdem „Gemeint“: {result}')
        return result
    if 'vorschlag' not in reasons:
        if not time_rule:
            # Bis Teil S: bekannte Rechtschreibfälle („invioce“) ohne Vorschlag sind kein Fehler.
            result['ohne_vorschlag'] = True
            return result
        # Falsch geschriebene Wörter im Plan brauchen einen Vorschlag.
        raise AssertionError(f'Für „{word}“ meldet die Prüfung keinen Vorschlag: {result}')
    if not any(menu['gemeint'] for menu in menus):
        raise AssertionError(f'spelling_result meldet „vorschlag“, aber kein Menü zeigt „Gemeint“: {result}')
    return result


LINE_FRAMES = ('search_words', 'render_words', 'set_words')


def _auto_checked_wrongly(related, menus):
    """Von selbst ersetzt (gemeint ≠ getippt) nur bei eindeutigem Vorschlag (Regel C; Teil S-b, 0452e)."""
    wrong = []
    for menu in menus:
        typed = str(menu.get('getippt') or '')
        meant = str(menu.get('gemeint_gewaehlt') or '')
        checked = [meant] if meant and meant.casefold() != typed.casefold() else []
        if not checked:
            continue
        found = related.word_result(typed) if typed and hasattr(related, 'word_result') else None
        unique = bool(found and found.get('unique') and found.get('reason') == 'vorschlag')
        if not unique:
            reason = found.get('reason') if found else 'ohne Prüfung'
            wrong.append(f'„{typed}“: {checked} ({reason})')
    return wrong


def _menu_layout_problems(menus, similar):
    """Entwurf 0452e: „Suche für …“ (darunter „Gemeint“ als Unterüberschrift, falls Vorschläge), dann
    „Ähnliche Begriffe …“ genau dann, wenn „Ähnliche Begriffe“ an ist."""
    problems = []
    for menu in menus:
        sections = list(menu.get('abschnitte', ()))
        expected = ["word_search", "word_related"] if similar else ["word_search"]
        if menu.get("abschnitt_ids") != expected:
            problems.append(f'„{menu.get("getippt")}“: {sections}')
    return problems


def _menu_parts(menu):
    """Abschnitte des Wortmenüs mit ihren Begriffen: ``[(Abschnitt, [(Unterüberschrift, Begriff)])]``."""
    from PySide6.QtWidgets import QLabel, QWidgetAction

    parts, caption = [], ''
    for action in menu.actions():
        widget = action.defaultWidget() if isinstance(action, QWidgetAction) else None
        if isinstance(widget, QLabel) and widget.property('kit') == 'menu-heading':
            parts.append((widget.text(), []))
            caption = ''
        elif isinstance(widget, QLabel) and widget.property('kit') == 'menu-caption':
            caption = widget.text()
        elif parts and action.isCheckable() and str(action.data()).startswith('term:'):
            parts[-1][1].append((caption, str(action.data())[5:]))
    return parts


def _similar_terms(related, link):
    """Handprüfung e8358ec (6): ähnliche Begriffe des gewählten Wortes (Teil S-b: nur die erste Bedeutung
    im Menü, verglichen werden die geplanten Gruppen)."""
    from .ui.main.search_words import menu_captions

    menu = link.menu
    # Teil S-b (0452e): nur die erste Bedeutung im Menü; „Weitere Begriffe und Bedeutungen …“ öffnet das
    # Fenster. Verglichen werden die geplanten Gruppen des gewählten Wortes.
    parts = _menu_parts(menu)
    related_action = next((action for action in menu.actions()
                           if isinstance(action.data(), (tuple, list))
                           and action.data()[0] == "word_related"), None)
    if related_action is None:
        return {}
    base = related_action.data()[1]
    heading = related_action.defaultWidget().text()
    groups = related.related_groups(base) or ()
    _, variants = getattr(related, 'word_variants', ('', ()))
    forms = {variant.related_word.casefold() for variant in variants[1:]
             if variant.is_word_form and variant.source_word.casefold() == base.casefold()}
    shown = [term for title, terms in parts if title == heading for _, term in terms]
    captions = menu_captions(menu)
    problems = []
    doubled = sorted({caption for caption in captions if captions.count(caption) > 1})
    if doubled:
        problems.append(f'doppelte Überschriften {doubled}')
    titles = [title for title, _, _ in groups]
    if len(titles) != len(set(titles)):
        problems.append(f'doppelte Gruppen {titles}')
    listed = {term.casefold() for _, terms, _ in groups for term in terms}
    if forms & ({term.casefold() for term in shown} | listed):
        problems.append(f'Wortformen unter „Ähnliche Begriffe“: {sorted(forms & ({term.casefold() for term in shown} | listed))}')
    return dict(aehnliche_grundlage=related.planned_spelling(base), aehnliche_ueberschrift=heading,
                aehnliche_gezeigt=shown, aehnliche_gruppen=[dict(titel=title, begriffe=list(terms))
                                                            for title, terms, _ in groups],
                aehnliche_alle=sorted({term for _, terms, _ in groups for term in terms}, key=str.casefold),
                probleme=problems)


def _compare_similar_terms(runner, word, menus, result):
    """Gleiche Grundlage, gleiche Begriffe – egal ob getippt („rechnung“) oder über eine Korrektur („rechung“)."""
    seen = getattr(runner, 'similar_terms_seen', None)
    if seen is None:
        seen = {}
        runner.similar_terms_seen = seen
    differences = []
    for menu in menus:
        base = menu.get('aehnliche_grundlage')
        if not base or not menu.get('aehnliche_alle'):
            continue
        key = base.casefold()
        terms = menu['aehnliche_alle']
        earlier = seen.get(key)
        if earlier is None:
            seen[key] = (word, base, terms)
            continue
        other, other_base, other_terms = earlier
        if other_terms != terms or other_base != base:
            missing = sorted(set(other_terms) - set(terms), key=str.casefold)
            extra = sorted(set(terms) - set(other_terms), key=str.casefold)
            differences.append(f'„{base}“ über „{word}“ weicht von „{other_base}“ über „{other}“ ab '
                               f'(fehlt: {missing}, zusätzlich: {extra})')
    result['aehnliche_vergleich'] = differences or 'gleich'
    if differences:
        raise AssertionError(f'Ähnliche Begriffe je Weg verschieden: {"; ".join(differences)}: {result}')


def internal_messages():
    """Texte der ``ConfigurationError`` aus ``drive/paths.py`` (Prüfmeldungen, nie im Fenster)."""
    import ast
    from pathlib import Path

    source = (Path(__file__).resolve().parent / 'drive' / 'paths.py').read_text(encoding='utf-8')
    messages = set()
    for node in ast.walk(ast.parse(source)):
        if (isinstance(node, ast.Call) and getattr(node.func, 'id', '') == 'ConfigurationError'
                and node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str)):
            messages.add(node.args[0].value)
    return messages


def _button(widget, text):
    """Sichtbarer Knopf der aktuellen Seite (0460a: versteckte oder fremde Knöpfe gleicher Beschriftung)."""
    from .ui.kit import Button

    visible = [button for button in widget.findChildren(Button) if button.text() == text and button.isVisible()]
    if not visible:
        hidden = sum(button.text() == text for button in widget.findChildren(Button))
        raise AssertionError(f'Kein sichtbarer Knopf „{text}“ auf der Seite Speicherorte ({hidden} versteckt).')
    return visible[0]


def _button_events_class():
    from PySide6.QtCore import QEvent, QObject

    class ButtonEvents(QObject):
        NAMES = {QEvent.Type.MouseButtonPress: 'press', QEvent.Type.MouseButtonRelease: 'release'}

        def __init__(self, received):
            super().__init__()
            self.received = received

        def eventFilter(self, watched, event):
            name = self.NAMES.get(event.type())
            if name:
                self.received.append(name)
            return False

    return ButtonEvents


def _ButtonEvents(received):
    """Mausereignisse und ``clicked`` am Knopf mitschreiben (0460b: clicked kam nicht an)."""
    return _button_events_class()(received)


def _reachable(button):
    """0460b: Knopf in den sichtbaren Ausschnitt holen und prüfen, dass ein Klick in seine Mitte ihn trifft.

    ``QTest.mouseClick`` liefert über das Fenster an die Stelle aus; liegt der Knopf außerhalb des
    Ausschnitts eines Bildlaufbereichs, bekommt ein anderes Widget den Klick."""
    from PySide6.QtWidgets import QApplication, QScrollArea

    parent = button.parentWidget()
    while parent is not None:
        if isinstance(parent, QScrollArea):
            parent.ensureWidgetVisible(button)
        parent = parent.parentWidget()
    QApplication.processEvents()
    top = button.window()
    center = button.mapTo(top, button.rect().center())
    hit = top.childAt(center)
    ok = hit is not None and (hit is button or button.isAncestorOf(hit))
    return ok, f'childAt(Mitte {center.x()},{center.y()}) = {_describe(hit)}' + ('' if ok else ' (nicht der Knopf)')


def _describe(widget):
    """Kurzbeschreibung eines Fensters oder Knopfes für den Bericht (keine Nutzerdaten)."""
    if widget is None:
        return 'keines'
    names = []
    current = widget
    while current is not None and len(names) < 6:
        names.append(type(current).__name__ + (f'#{current.objectName()}' if current.objectName() else ''))
        current = current.parentWidget()
    title = widget.windowTitle() if widget.isWindow() else ''
    return ' < '.join(names) + (f' „{title}“' if title else '') + ('' if widget.isVisible() else ' (versteckt)')


class _ModalInspection:
    """Misst das nächste modale Fenster ``kind`` in seiner Ereignisschleife (0460c).

    Im echten Testlauf meldet sich die Messung vor dem Klick über ``runner.dialog_inspector`` an;
    ``TestRunner.handle_dialog`` ruft sie dann bei jedem Takt auf und lässt das Fenster offen, bis
    sie ein Ergebnis liefert (``waits``). Ohne ``handle_dialog`` (Unit-Tests) fragt ein eigener
    Takt das aktive modale Fenster ab."""
    waits = True

    def __init__(self, runner, kind, measure, seconds):
        from PySide6.QtCore import QTimer

        self.runner, self.kind, self.measure, self.seconds = runner, kind, measure, seconds
        self.state = {'started': monotonic(), 'result': None, 'error': None}
        self.timer = None
        if hasattr(runner, 'dialog_timer'):
            runner.dialog_inspector = self
            self.state['weg'] = 'dialog_inspector'
        else:
            self.timer = QTimer()
            self.timer.setInterval(50)
            self.timer.timeout.connect(self.poll)
            self.timer.start()
            self.state['weg'] = 'eigener_takt'

    def __call__(self, dialog):
        if not isinstance(dialog, self.kind):
            self.state['error'] = AssertionError(
                f'Statt {self.kind.__name__} erscheint {_describe(dialog)}; Knopf: {self.state.get("knopf", "?")}')
            return False
        try:
            result = self.measure(dialog, monotonic() - self.state['started'] > self.seconds)
        except Exception as error:  # Messfehler mit dem Fenster schließen
            self.state['error'] = error
            return False
        if result is not None:
            self.state['result'] = result
        return result

    def poll(self):
        from PySide6.QtWidgets import QApplication

        dialog = QApplication.activeModalWidget()
        if dialog is None or dialog in getattr(self.runner, 'surface_dialogs', ()):
            return
        if self(dialog) is not None:
            self.timer.stop()
            dialog.reject()

    def done(self):
        return self.state['result'] is not None or self.state['error'] is not None

    def stop(self):
        if self.timer is not None:
            self.timer.stop()
        if getattr(self.runner, 'dialog_inspector', None) is self:
            self.runner.dialog_inspector = False

    def failure(self):
        from PySide6.QtWidgets import QApplication

        return AssertionError(
            f'{self.kind.__name__} öffnet nicht. Geklickt: {self.state.get("knopf", "?")}; '
            f'beim Knopf angekommen: {", ".join(self.state.get("ereignisse", ())) or "nichts"}; '
            f'Anmeldung: {self.state["weg"]}; aktives modales Fenster: {_describe(QApplication.activeModalWidget())}')


def network_step(runner, step):
    """``echt_netzwerk``: je Konto „Netzwerkfreigaben verwalten …“ bzw. „Hinzufügen …“ der Seite
    Speicherorte, nur lesend (Teil R1/R2). Regeln: keine Laufwerke aus Verbindungen eines anderen
    Kontos, Baum und Zustand widersprechen sich nicht, kein Text aus ``ConfigurationError``."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QLabel

    from .drive.windows_shares import server_of
    from .ui.mapping_dialog import MappingDialog
    from .ui.network_shares_dialog import NetworkSharesDialog

    window = runner.window
    which = step['fenster']
    kind = NetworkSharesDialog if which == 'netzwerkfreigaben' else MappingDialog
    # Task 43 D2a: the button caption in the interface language.
    from .ui.settings_storage_accounts import StorageAccountsTexts
    from .ui.storage_mappings import StorageMappingsTexts
    label = (StorageAccountsTexts.tr("Manage network shares …") if which == 'netzwerkfreigaben'
             else StorageMappingsTexts.tr("Add …"))
    internal = internal_messages()
    accounts = [item for item in window.config.with_account_settings().accounts if not item.account_disabled]
    results, problems = [], []
    for account in accounts:
        settings = window.prepare_settings('storage')
        getattr(runner, 'surface_dialogs', set()).add(settings)
        settings.show()
        try:
            _wait(lambda: settings.__dict__.get('storage_accounts') is not None, 30,
                  'Die Seite Speicherorte wird nicht aufgebaut.')
            settings.tabs.set_page('storage')
            choice = settings.storage_accounts.choice
            index = choice.findData(account.id)
            if index < 0:
                continue
            choice.setCurrentIndex(index)
            wait_ms(200)

            def measure(dialog, late):
                # 0460d: erst messen, wenn DeferredContents den Inhalt aufgebaut hat (ein Zugriff auf
                # Inhaltsfelder vorher erzwingt den Aufbau, bevor die Verbindungen abgefragt sind) …
                if not dialog.__dict__.get('_build_complete', True) and not late:
                    return None
                tree = dialog.tree
                if kind is NetworkSharesDialog:
                    loading = dialog.pending is not None or dialog.access_pending is not None
                else:
                    # … und beim Speicherort erst, wenn _network_rows aus der Abfrage geladen ist.
                    loading = dialog.connection_identifier is not None or not getattr(dialog, 'connections_checked', 1)
                if (loading or tree.pending or tree.windows_loading) and not late:
                    return None
                rows = tuple(dialog.rows if kind is NetworkSharesDialog else dialog._network_rows)
                foreign = {key.casefold(): value for key, value in
                           (dialog.foreign_users() if kind is NetworkSharesDialog else dialog.foreign()).items()}
                items = [(item.data(0, Qt.ItemDataRole.UserRole), item.text(1)) for item in tree.items()]
                states = ([line.word.text() for line in (dialog.nas_state, dialog.status, dialog.app_state)]
                          if kind is NetworkSharesDialog else [dialog.connection_state.word.text()])
                texts = [widget.text() for widget in dialog.findChildren(QLabel) if widget.isVisible()]
                values = dict(konto=account.name, baum=items, zustand=states, fremde_server=sorted(foreign),
                              verbindungen_geladen=getattr(dialog, 'connections_checked', None),
                              pfad_gewaehlt=bool(dialog.prefix.text()) if kind is MappingDialog else None,
                              wartezeit_ms=round((monotonic() - inspection.state['started']) * 1000),
                              bild=_picture(runner, dialog, f'echt-{which}-{len(results) + 1}'),
                              unvollstaendig=bool(late))
                if kind is NetworkSharesDialog:
                    model = dialog.address.model()
                    values['adressen'] = [(dialog.address.itemText(i), model.item(i).isEnabled())
                                          for i in range(dialog.address.count())]
                    # Runde nach 0460g (5): echte Verbindungen mit dem neuen Zustandstext (ohne Pfade).
                    values['verbindungen'] = [dict(laufwerk=row.local or '', zustand=dialog.windows_text(row)[1],
                                                   beim_start=bool(dialog.connection_mapping(row)) or any(
                                                       tuple(entry) == (row.remote.rstrip('\\'), (row.local or '').upper())
                                                       for entry in dialog.autostart_entries()))
                                              for row in rows]
                page = settings.storage_accounts.access_table
                values['anmeldungen'] = [tuple(page.item(r, c).text() for c in range(page.columnCount()))
                                         for r in range(page.rowCount())]
                # Runde nach 0460g (5a/5e): „getrennt“ gibt es nicht mehr; Knöpfe ohne Pfad.
                words = [text for _, text in items] + states + [text for row in values['anmeldungen'] for text in row[3:]]
                if any('getrennt' in text for text in words):
                    problems.append(f'{account.name}: „getrennt“ statt „nicht verbunden“: {words}')
                from PySide6.QtWidgets import QAbstractButton
                paths = [button.text() for button in dialog.findChildren(QAbstractButton)
                         if button.isVisible() and '\\' in button.text()]
                if paths:
                    problems.append(f'{account.name}: Pfad in Knopf: {paths}')
                # Teil R9: Bestehen Verbindungen eines anderen Kontos (Home-Abgleich des Fensters oder der
                # Seite), darf die Liste fremder Server nicht leer sein.
                page_owners = next((value for key, value in settings.storage_accounts.smb_owners.items()
                                    if key.rstrip('/') == account.dsm_url.rstrip('/')), {})
                known = {**page_owners, **(getattr(dialog, 'owners', None) or {})}
                connected = {server_of(row.remote) for row in rows if row.connected}
                others = sorted(server for server, owner in known.items()
                                if owner and owner != account.id and server in connected)
                values['verbindungen_anderer_konten'] = others
                if others and not foreign:
                    problems.append(f'{account.name}: fremde_server ist leer, obwohl {len(others)} Verbindung(en) '
                                    f'eines anderen Kontos bestehen')
                # Regel: kein Laufwerk aus einer Verbindung eines anderen Kontos.
                letters = {row.local.casefold() for row in rows if row.local and server_of(row.remote) in foreign}
                for path, text in items:
                    # Task 43 D3: drive letters in the text, whatever the interface language.
                    if any(shown.casefold() in letters for shown in re.findall(r'\b[A-Za-z]:', text)):
                        problems.append(f'{account.name}: {path} zeigt {text} aus einer Verbindung eines anderen Kontos')
                # Runde R-Abschluss (0460f, sds-test): kein Ordner, der nur aus einer fremden Verbindung stammt.
                known_paths = getattr(tree, 'known_paths', None)
                if known_paths is not None:
                    foreign_only = sorted({'/' + '/'.join(row.remote.strip('\\').split('\\')[1:])
                                           for row in rows if server_of(row.remote) in foreign}
                                          - {path for path, _ in items if str(path).casefold() in known_paths})
                    stale = [path for path in foreign_only if any(str(item).casefold() == path.casefold() for item, _ in items)]
                    values['fremde_ordner_im_baum'] = len(stale)
                    if stale:
                        problems.append(f'{account.name}: {len(stale)} Ordner aus Verbindungen eines anderen Kontos im Baum')
                # Regel: Baum und Zustand widersprechen sich nicht (gewählter Ordner).
                current = tree.currentItem()
                if current is not None and states:
                    # Task 43 D3: states instead of German words (tree state role, status line state).
                    from .ui.nas_folder_tree import NasFolderTreeTexts
                    connected_tree = (current.text(1) not in ('–', NasFolderTreeTexts.tr("checking …"), '')
                                      and not current.text(1).endswith(NasFolderTreeTexts.tr("not connected")))
                    word = states[1] if kind is NetworkSharesDialog else states[0]
                    line = dialog.status if kind is NetworkSharesDialog else dialog.connection_state
                    connected_state = line.state in ('ready', 'warning') and (
                        kind is NetworkSharesDialog or line.state == 'ready')
                    if connected_tree != connected_state:
                        problems.append(f'{account.name}: Baum „{current.text(1)}“ widerspricht „{word}“')
                # Regel: kein Text aus ConfigurationError.
                for text in texts:
                    if any(message in text for message in internal):
                        problems.append(f'{account.name}: interne Prüfmeldung im Fenster: {text}')
                return values

            _wait(lambda: any(button.text() == label and button.isVisible()
                              for button in settings.findChildren(type(settings.network_shares_button))), 30,
                  f'Knopf „{label}“ wird auf der Seite Speicherorte nicht sichtbar.')
            button = _button(settings, label)
            reachable, hit = _reachable(button)
            inspection = _ModalInspection(runner, kind, measure, 30)
            state = inspection.state
            state['knopf'] = f'{_describe(button)}; {hit}'
            if not reachable:
                inspection.stop()
                raise AssertionError(f'Knopf „{label}“ ist nicht anklickbar: {state["knopf"]}')
            received = state['ereignisse'] = []
            watcher = _ButtonEvents(received)
            button.installEventFilter(watcher)
            on_click = lambda *_: received.append('clicked')
            button.clicked.connect(on_click)
            try:
                QTest.mouseClick(button, Qt.MouseButton.LeftButton, pos=button.rect().center())
            finally:
                button.removeEventFilter(watcher)
                button.clicked.disconnect(on_click)
            try:
                _wait(inspection.done, 40, inspection.failure)
            finally:
                inspection.stop()
            if state['error'] is not None:
                raise state['error']
            state['result']['klick'] = f'{state["knopf"]}; angekommen: {", ".join(received) or "nichts"}'

            results.append(state['result'])
        finally:
            settings.reject()
            window.finish_settings(settings, settings.result())
            getattr(runner, 'surface_dialogs', set()).discard(settings)
            QApplication.processEvents()
    values = dict(fenster=which, konten=results)
    if problems:
        raise AssertionError('; '.join(problems))
    return values


MAP_READY_SECONDS = 60
PLACE_SECONDS = 30  # Teil R9: Suche nach einem passenden Kästchen unter „Orte“


def _screen_picture(runner, widget, name):
    """0460c: Bild über ``QScreen.grabWindow`` im Rechteck des Widgets (WebView2 bleibt bei
    ``widget.grab()`` leer). Ohne Bildschirmbild (offscreen) fällt es auf ``widget.grab()`` zurück."""
    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QGuiApplication

    from .ui.latency import testlauf_work

    number = getattr(getattr(runner, 'report', None), 'step_number', 0) or 0
    filename = f'{number:02d}-{name}.png'
    screen = widget.screen() or QGuiApplication.primaryScreen()
    origin = widget.mapToGlobal(QPoint(0, 0))
    area = screen.geometry() if screen is not None else None
    with testlauf_work():
        pixmap = (screen.grabWindow(0, origin.x() - area.x(), origin.y() - area.y(), widget.width(), widget.height())
                  if screen is not None else None)
        source = 'bildschirm'
        if pixmap is None or pixmap.isNull():
            pixmap, source = widget.grab(), 'widget'
        if not pixmap.save(str(runner.directory / filename)):
            raise OSError('Bild konnte nicht gespeichert werden.')
    return filename, source


def _map_labels(view):
    """0460c: Texte von emptyLabel und loadingLabel per JavaScript (nur mit geladener Karte)."""
    view.web_labels = None
    view.run('photoMap.labels()', 'labels')
    try:
        _wait(lambda: view.web_labels is not None, 5, '')
    except AssertionError:
        return None
    return dict(view.web_labels)


def _click_link(link):
    """Echter Klick auf den Text eines ``kit.Link`` (es reagiert über ``linkActivated``, also nur
    auf dem Verweistext, nicht in der Mitte eines breiten Feldes)."""
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    margins = link.contentsMargins()
    width = link.fontMetrics().horizontalAdvance(link.text_value() if hasattr(link, 'text_value') else link.text())
    x = min(link.width() - 1, margins.left() + max(1, link.indent()) + max(1, width // 2))
    QTest.mouseClick(link, Qt.MouseButton.LeftButton, pos=QPoint(x, link.height() // 2))


def _tag_box_visible(choices, value):
    box = choices.checkboxes.get(value)
    return box is not None and box.isVisible() and box.isEnabled()


def _visible_hits(window):
    from PySide6.QtCore import Qt

    hits = [window.proxy.index(row, 0).data(Qt.ItemDataRole.UserRole) for row in range(window.proxy.rowCount())]
    return [hit for hit in hits if hit is not None]


def _located(hit):
    import math

    return bool(hit.photo_coordinates) and all(math.isfinite(value) for value in hit.photo_coordinates)


def _reveal_places(panel):
    """Orte-Kästchen sichtbar machen wie ein Anwender: Abschnitt „Photos“ → Gruppe „Orte“ → zugeklappte Orte.

    Gibt den Stand zurück (ohne Ortsnamen), damit ein Fehlschlag belegt, wo die Kästchen liegen."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    from .ui.photo_filters import ensure_photo_groups

    section = panel.photos_section
    clicks = []
    if getattr(section, 'collapsible', False) and not section.expanded and section.toggle.isVisible():
        QTest.mouseClick(section.toggle, Qt.MouseButton.LeftButton)
        clicks.append('photos')
    # Runde A (7a): Die Gruppen entstehen beim ersten Aufklappen; ohne Klick (verborgen) für den Bericht.
    ensure_photo_groups(panel)
    QApplication.processEvents()
    place_group, places = panel.photo_facets['photo_places']
    body = places.parentWidget()
    if place_group.isVisible() and (not place_group.is_expanded() or not body.isVisible()):
        if place_group.arrow.isVisible():
            QTest.mouseClick(place_group.arrow, Qt.MouseButton.LeftButton)
        else:
            place_group.set_expanded(True)
        clicks.append('orte')
    for key, row in list(places.rows.items()):
        if row.isVisible() and row.arrow.isVisible() and key not in places.expanded:
            QTest.mouseClick(row.arrow, Qt.MouseButton.LeftButton)
            clicks.append('ort')
    QApplication.processEvents()
    config = getattr(panel.window(), 'config', None)
    return dict(photos_versteckt=section.isHidden(), photos_offen=bool(getattr(section, 'expanded', True)),
                orte_gruppe_sichtbar=place_group.isVisible(), orte_gruppe_offen=place_group.is_expanded(),
                orte_inhalt_sichtbar=body.isVisible() if body is not None else None,
                orte_einstellung=getattr(config, 'photos_show_places', None),
                orte_zaehler=len(getattr(panel, 'photo_counts', {}).get('photo_places', {}) or {}),
                orte_zeilen=len(places.rows), orte_zeilen_sichtbar=sum(row.isVisible() for row in places.rows.values()),
                klicks=clicks)


def _map_case(runner, view, panel, box, name, position, problems):
    """Ein Tag-Kästchen per Klick setzen, Karte messen, Kästchen wieder lösen."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from .search.result_filters import unlocated_photo

    window = runner.window
    box.ensurePolished()
    QTest.mouseClick(box, Qt.MouseButton.LeftButton, pos=box.rect().center())
    try:
        _wait(lambda: not window.filter_timer.isActive() and not view.timer.isActive(), 10,
              'Trefferfilter oder Karte aktualisieren sich nicht.')
        wait_ms(200)
        hits = _visible_hits(window)
        located = sum(1 for hit in hits if _located(hit))
        unlocated = sum(1 for hit in hits if unlocated_photo(hit))
        origin = {}
        for hit in hits:
            if unlocated_photo(hit):
                key = 'photos' if hit.from_photos else 'dateisuche'
                origin[key] = origin.get(key, 0) + 1
        state = view.web_state_values()
        values = dict(tag_position=position, sichtbare_treffer=len(hits), kartenpunkte=len(view.points),
                      ohne_ort=view.without_location, foto_treffer=located + unlocated, ohne_ort_herkunft=origin,
                      hinweis_keine_fotos_mit_ort=bool(state.get('empty')),
                      ladeanzeige=list(view.progress), original_total=window._search_progress.original_total,
                      hinweise_karte=_map_labels(view),
                      bild_seitenleiste=_picture(runner, panel, f'echt-karte-seitenleiste-{name}'))
        values['bild_karte'], values['bild_quelle'] = _screen_picture(runner, view.surface, f'echt-karte-{name}')
        label = 'Ort mit Fotos mit Ort' if name == 'mit_ort' else 'Tag ohne Ort'
        if len(view.points) + view.without_location != located + unlocated:
            problems.append(f'{label}: Kartenpunkte plus „ohne Ort“ weichen von den gefilterten Foto-Treffern ab')
        loaded, total = view.progress
        if total is not None and total != loaded:
            problems.append(f'{label}: Ladeanzeige „{loaded} von {total}“ nutzt keine echte Gesamtzahl')
        if values['hinweise_karte'] is None:
            problems.append(f'{label}: Die Karte meldet die Texte ihrer Hinweise nicht')
        if name == 'ohne_ort':
            # The map reports whether its hint is shown; its text follows the interface language.
            shown = (values['hinweise_karte'] or {}).get('empty_shown') is True
            if view.points or not values['hinweis_keine_fotos_mit_ort'] or not view.without_location \
                    or not shown:
                problems.append(f'{label}: erwartet 0 Punkte und den Hinweis „Keine Fotos mit Ort …“')
            return values
        if not view.points:
            problems.append(f'{label}: keine Kartenpunkte, obwohl Treffer einen Ort haben')
            return values
        view.reply('events', [{'type': 'fit'}])
        view.bounds = None
        view.run('photoMap.bounds()', 'bounds')
        try:
            _wait(lambda: view.bounds is not None, 5, '')
        except AssertionError:
            problems.append(f'{label}: Die Karte meldet nach „Alle zeigen“ keinen Ausschnitt')
            return values
        south, west, north, east = view.bounds
        outside = [point for point in view.points
                   if not (south <= point['lat'] <= north and (point['lon'] - west) % 360 <= east - west)]
        values['ausserhalb_nach_alle_zeigen'] = len(outside)
        if outside:
            problems.append(f'{label}: {len(outside)} Punkte liegen nach „Alle zeigen“ außerhalb des Ausschnitts')
        return values
    finally:
        if box.isChecked():
            QTest.mouseClick(box, Qt.MouseButton.LeftButton, pos=box.rect().center())
            _wait(lambda: not window.filter_timer.isActive() and not view.timer.isActive(), 10,
                  'Trefferfilter lässt sich nicht zurücksetzen.')


def map_step(runner, step):
    """``echt_karte``: Suche, Kartenansicht, Tag-Kästchen per Klick (Teil R3/R4, 0460b/c).

    Fall „mit_ort“: erstes Tag, dessen Treffer mindestens ein Foto mit Ort haben (fehlt es, rot);
    Kartenpunkte plus „ohne Ort“ = gefilterte Foto-Treffer, nach „Alle zeigen“ liegen alle Punkte
    im Ausschnitt. Fall „ohne_ort“ (wenn vorhanden): 0 Punkte und Hinweis „Keine Fotos mit Ort …“.
    Erst mit geladener Karte; die Ladeanzeige nutzt nicht ``original_total``. Keine Tag-Namen im Bericht.
    """
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    from .photos.metadata import PLACE_SEPARATOR

    window = runner.window
    flow = window.search_flow_part
    panel = window.filters
    initial = window.tiles.mode
    # Runde nach 0460g (4): 0460g suchte fünf Wörter (Feld nicht leer). Vorher Liste zu, Feld und
    # gemeldete Wörter leeren (SearchField.clear, reset_words), dann tippen; gesuchter Text im Bericht.
    field = window.search_input
    # Runde nach 0461b (1): Läuft die Suche aus dem Schritt davor noch, prüft der Schritt genau diesen
    # Weg: neuer Text im Feld → Knopf heißt „Suchen“ (bzw. „Suche aktualisieren“/„Neu suchen“) → Klick
    # sucht den neuen Text. Kein Warten auf die vorige Suche.
    running_before = flow.search_running()
    window.completer.popup().hide()
    field.clear()
    field.reset_words()
    field.setFocus()
    QTest.keyClicks(field, step['suche'])
    if field.text() != step['suche']:
        raise AssertionError(f'Suchfeld vor der Suche nicht leer: {field.text()!r} statt {step["suche"]!r}.')
    button = window.search_button
    if flow.search_running():
        # Beschriftung folgt dem Zustand ``dirty`` (250 ms nach dem Tippen).
        _wait(lambda: window.search_bar.search_button_mode() != 'cancel', 2,
              lambda: f'Suche läuft, Text geändert, Knopf heißt nach 2 s noch „{button.text()}“.')
    caption, loading_at_click = button.text(), flow.search_running()
    if window.search_bar.search_button_mode() not in {'search', 'update'}:
        raise AssertionError(f'Knopf vor dem Klick „{caption}“ statt „Suchen“ (Suche lief: {loading_at_click}).')
    QTest.mouseClick(button, Qt.MouseButton.LeftButton)
    _wait(lambda: not flow.search_running(), 300, 'Die Suche endet nicht.')
    active = window.search_state.active
    searched = dict(suchfeld=field.text(), gesucht=active.query.text if active is not None else None,
                    suchtext=active.query.search_text if active is not None else None,
                    knopf=caption, vorige_suche_lief=running_before, lud_beim_klick=loading_at_click,
                    abgebrochen=bool(flow.search_progress.search_aborted))
    if searched['gesucht'] != step['suche'] or searched['abgebrochen']:
        raise AssertionError(f'Gesucht wurde nicht der Text aus dem Plan: {searched}.')
    views = window.batch.views
    index = views.findData('map')
    if index < 0:
        return dict(**searched, uebersprungen=True, grund='Keine Kartenansicht verfügbar.')
    box = None
    with _Events({'photo_map_load'}) as loads:
        views.setCurrentIndex(index)
        QApplication.processEvents()
        view = window.tiles.photo_map
        # 0460b: erst mit geladener Karte messen (photo_map_load „ready“), sonst rot.
        _wait(lambda: view.ready, MAP_READY_SECONDS,
              lambda: f'Karte nicht geladen nach {MAP_READY_SECONDS} s (photo_map_load: '
                      f'{", ".join(str(record.get("state")) for record in loads.records) or "kein Ereignis"}; '
                      f'Hinweis: „{view.notice.text()}“).')
    try:
        if panel.photos_section.isHidden():
            return dict(**searched, uebersprungen=True, grund='Keine Fotos in den Treffern.')
        panel.photos_section.set_expanded(True)
        group, choices = panel.photo_facets['photo_tags']
        if not group.is_expanded():
            QTest.mouseClick(group.arrow, Qt.MouseButton.LeftButton)
        try:
            _wait(lambda: any(box.isVisible() for box in choices.checkboxes.values()), 5, '')
        except AssertionError:
            pass
        # 0460d: Tags aus den Ergebniszeilen bestimmen, nicht nur die 6 sichtbaren Kästchen; liegt das
        # gesuchte Tag hinter „weitere“, klappt der Schritt sie per Klick auf (keine Tag-Namen im Bericht).
        rows = _visible_hits(window)
        order = [key for key in (*choices.entries, *getattr(choices, '_remaining', ())) if key in choices.available]
        # Teil R9: Fall „ohne Ort“ über ein Tag (wie bisher), Fall „mit Ort“ über ein Kästchen unter „Orte“.
        without_location = None
        for position, value in enumerate(order, 1):
            tagged = [hit for hit in rows if value in (hit.photo_tags or ())]
            if tagged and not any(_located(hit) for hit in tagged):
                without_location = (position, value)
                break
        expanded = []
        if without_location is not None and not _tag_box_visible(choices, without_location[1]):
            if choices.more.isVisible() and not choices.more.isChecked():
                _click_link(choices.more)
                expanded.append(True)
            _wait(lambda: _tag_box_visible(choices, without_location[1]), 10,
                  'Das Tag-Kästchen erscheint auch nach „weitere“ nicht.')
        if without_location is not None:
            without_location = without_location[0], choices.checkboxes[without_location[1]]
        place_group, places = panel.photo_facets['photo_places']
        found = {}

        def place_with_location():
            # Runde R-Abschluss (0460f: „0 Orte geprüft“): Abschnitt „Photos“, Gruppe „Orte“ und zugeklappte
            # übergeordnete Orte per Klick öffnen, dann erst die sichtbaren Kästchen prüfen.
            found['stand'] = _reveal_places(panel)
            visible = [(key, row) for key, row in places.rows.items() if row.isVisible() and row.checkbox.isEnabled()]
            for position, (key, row) in enumerate(visible, 1):
                matching = [hit for hit in rows if any(place == key or place.startswith(key + PLACE_SEPARATOR)
                                                       for place in (hit.photo_places or ()))]
                if any(_located(hit) for hit in matching):
                    found['value'] = position, row.checkbox
                    return True
            found['geprueft'] = len(visible)
            return False

        _wait(place_with_location, PLACE_SECONDS,
              lambda: f'Kein Kästchen unter „Orte“, dessen Treffer ein Foto mit Ort haben '
                      f'({found.get("geprueft", 0)} Orte geprüft, {PLACE_SECONDS} s; Stand: {found.get("stand")}; '
                      f'Treffer mit Ortsnamen: {sum(bool(hit.photo_places) for hit in rows)}, '
                      f'davon mit Koordinaten: {sum(bool(hit.photo_places) and _located(hit) for hit in rows)}; '
                      f'Bild: {_picture(runner, panel, "echt-karte-orte-fehlen")}).')
        with_location = found['value']
        cases = [('mit_ort', with_location)] + ([('ohne_ort', without_location)] if without_location else [])
        values = dict(**searched, karte_geladen=view.ready, tags_geprueft=len(order), orte_geprueft=found.get('geprueft'),
                      orte_stand=found.get('stand'),
                      weitere_aufgeklappt=bool(expanded), faelle={})
        problems = []
        for name, (position, checkbox) in cases:
            box = checkbox
            values['faelle'][name] = _map_case(runner, view, panel, checkbox, name, position, problems)
            box = None
        if without_location is None:
            values['faelle']['ohne_ort'] = 'kein Tag ohne Ort in den Treffern'
        if problems:
            raise AssertionError('; '.join(problems) + f': {values}')
        return values
    finally:
        if box is not None and box.isChecked():
            QTest.mouseClick(box, Qt.MouseButton.LeftButton, pos=box.rect().center())
            _wait(lambda: not window.filter_timer.isActive(), 10, 'Trefferfilter lässt sich nicht zurücksetzen.')
        window.set_result_view(initial, save=False)


def _route_languages(details):
    """Sprachen aus ``route_details`` („de-de=1.20 ms, fr-fr=0.40 ms“)."""
    return [part.split('=')[0].strip() for part in str(details or '').split(',') if '=' in part]


def spelling_languages_step(runner, step):
    """``rechtschreibung_sprachen`` (Teil Q12): eine Sprache nur im Speicher abwählen, Wort tippen;
    ``route_details`` der Prüfung enthält diese Sprache nicht. Nichts wird gespeichert.

    Aufgabe 43 C: auch ``de``. Dann gelten für die Dauer des Schritts die übrigen gefundenen Sprachen als
    Sprachen der Dokumente; geprüft wird deren Hauptsprache statt Deutsch."""
    from PySide6.QtTest import QTest

    from .search.document_languages import DocumentLanguages, base_code

    window = runner.window
    flow = window.search_flow_part
    runtime = flow.runtime
    dictionary = runtime.dictionary
    off = step['abgewaehlt'].casefold()
    word = step.get('wort', 'Rechung')
    if dictionary is None or not runtime.config.spelling_enabled:
        raise AssertionError('Rechtschreibprüfung ist im Testlauf aus (Wörterbuch fehlt oder Einstellung „Rechtschreibung“ aus).')
    if getattr(dictionary, 'background', False):
        _wait(lambda: dictionary.sources_ready, 120, 'Die Wörterbücher werden nicht fertig geladen.')
    previous = dictionary.document_languages
    found = sorted({language.split('-')[0] for language in
                    (getattr(dictionary, 'found_spelling', ()) or [item.language for item in dictionary.spelling])})
    languages = DocumentLanguages.of(dictionary)
    prepared = {base_code(item.language) for item in dictionary.spelling}
    chosen = tuple(code for code in sorted(prepared) if code != off and languages.selected(code))
    if not chosen:
        raise AssertionError(f'Ohne „{off}“ bleibt keine Sprache mit Wörterbuch übrig (gefunden: {", ".join(found) or "keine"}).')
    dictionary.document_languages = chosen
    main = DocumentLanguages.of(dictionary).first
    try:
        flow.related.spelling_results().clear()
        with _Events({'spelling_result'}) as events:
            window.search_input.clear()
            window.search_input.setFocus()
            QTest.keyClicks(window.search_input, word)

            def done():
                task = flow.related.spelling_task
                return bool(events.records) and (task is None or task.finished_event.is_set())

            _wait(done, 30, f'Für „{word}“ lief keine Rechtschreibprüfung.')
        window.search_input.clear()
    finally:
        dictionary.document_languages = previous
        flow.related.spelling_results().clear()
    checked = sorted({language for record in events.records for language in _route_languages(record.get('route_details'))})
    values = dict(abgewaehlt=off, sprachen=list(chosen), erwartet=main, gefunden=found, geprueft=checked,
                  gruende=[record.get('reason') for record in events.records])
    if any(language.split('-')[0] == off for language in checked):
        raise AssertionError(f'Abgewählte Sprache „{off}“ wurde trotzdem geprüft: {values}')
    if not any(language.split('-')[0] == main for language in checked):
        raise AssertionError(f'„{main}“ fehlt in der Prüfung: {values}')
    return values
