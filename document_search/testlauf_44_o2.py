"""Read O2 operator assistance from the active widgets."""

from html import unescape
import re

from .search.expression import MAX_TEXT
from .ui.search_help import operator_languages_note, operator_note

KEYS = {
    'operatoren_hilfe': {'muster', 'platzhalter'},
    'operatoren_argument': {'suchtext', 'cursor', 'funktion', 'fett'},
    'operatoren_fehler': {'suchtext', 'meldung', 'bereich', 'hinweis'},
    'operatoren_formel': {'suchtext', 'formel', 'woerter'},
    'operatoren_umbruch': {'suchtext', 'gekuerzt'},
    'operatoren_paar': {'suchtext', 'cursor', 'paar', 'alte_operatoren'},
    'operatoren_platzhalter': {'suchtext', 'platzhalter', 'formel', 'woerter'},
}
LINE = {'operatoren_formel', 'operatoren_umbruch', 'operatoren_paar', 'operatoren_platzhalter'}


def _ranges(value, text, *, pairs=False):
    return (isinstance(value, list) and (not pairs or len(value) in (0, 2))
            and all(isinstance(item, list) and len(item) == 2 and all(type(edge) is int for edge in item)
                    and 0 <= item[0] < item[1] <= len(text) for item in value))


def validate_line(step, require):
    action, text = step['aktion'], step.get('suchtext')
    require(isinstance(text, str) and 0 < len(text) <= MAX_TEXT, f'{action} benötigt einen Suchtext.')
    if action == 'operatoren_umbruch':
        require(type(step.get('gekuerzt')) is bool, 'operatoren_umbruch benötigt gekuerzt (true oder false).')
        return
    if action == 'operatoren_paar':
        cursor = step.get('cursor')
        require(type(cursor) is int and 0 <= cursor <= len(text), 'operatoren_paar benötigt einen Cursor im Suchtext.')
        require(_ranges(step.get('paar'), text, pairs=True),
                'operatoren_paar benötigt paar als zwei Zeichenbereiche oder eine leere Liste.')
        require('alte_operatoren' not in step or _ranges(step['alte_operatoren'], text),
                'operatoren_paar: alte_operatoren sind Zeichenbereiche im Suchtext.')
        return
    if action == 'operatoren_platzhalter':
        require(_ranges(step.get('platzhalter'), text) and bool(step['platzhalter']),
                'operatoren_platzhalter benötigt die Zeichenbereiche der Platzhalter.')
    require(isinstance(step.get('formel'), str) and len(step['formel']) <= MAX_TEXT * 2,
            f'{action} benötigt die erwartete Formel (leer, wenn nichts gesucht wird).')
    words = step.get('woerter', [])
    require(isinstance(words, list) and all(isinstance(word, str) and word for word in words),
            f'{action}: woerter ist eine Liste anklickbarer Wörter.')


def validate(step, require):
    if step['aktion'] in LINE:
        validate_line(step, require)
        return
    if step['aktion'] == 'operatoren_fehler':
        text, message, span = step.get('suchtext'), step.get('meldung'), step.get('bereich')
        require(isinstance(text, str) and 0 < len(text) <= MAX_TEXT,
                'operatoren_fehler benötigt einen Suchtext.')
        if 'hinweis' in step:
            # Auftrag 44 Nacharbeit (4): grüner Hinweis („Klammer ergänzt“) statt Fehler, nicht abgeschickt.
            require(isinstance(step['hinweis'], str) and 0 < len(step['hinweis']) <= 120
                    and 'meldung' not in step and 'bereich' not in step,
                    'operatoren_fehler: hinweis ohne meldung und bereich.')
            return
        require(isinstance(message, str) and 0 < len(message) <= 500,
                'operatoren_fehler benötigt den erwarteten Meldungstext.')
        require(isinstance(span, list) and len(span) == 2 and all(type(value) is int for value in span)
                and 0 <= span[0] < span[1] <= len(text),
                'operatoren_fehler benötigt einen Zeichenbereich im Suchtext.')
        return
    if step['aktion'] == 'operatoren_argument':
        text, cursor = step.get('suchtext'), step.get('cursor')
        require(isinstance(text, str) and len(text) <= MAX_TEXT and type(cursor) is int and 0 <= cursor <= len(text),
                'operatoren_argument benötigt Suchtext und einen Cursor im Suchtext.')
        require(all(isinstance(step.get(key), str) and len(step[key]) <= 120 for key in ('funktion', 'fett')),
                'operatoren_argument benötigt die erwartete Funktion und das fett gezeigte Argument.')
        return
    examples = step.get('muster')
    require(isinstance(examples, list) and bool(examples)
            and all(isinstance(value, str) and 0 < len(value) <= 120 for value in examples),
            'operatoren_hilfe benötigt die erwarteten Muster.')
    # Auftrag 44 Runde 2 (4): Bereiche der eingefügten Platzhalter im leeren Feld nach „+“ der ersten Zeile.
    require('platzhalter' not in step or _ranges(step['platzhalter'], 'x' * MAX_TEXT),
            'operatoren_hilfe: platzhalter sind Zeichenbereiche im Feld nach dem Einfügen.')


def shown_patterns(patterns):
    """The plan names the German examples of the help; the help shows them in the interface language.

    Each German example maps to the example of the same row (task 43 D1); others stay as given.
    """
    from .i18n import in_german
    from .search.expression import OPERATOR_LANGUAGES
    from .ui.search_help import SearchHelpTexts, rows

    german = [row[0] for row in in_german(lambda: rows(OPERATOR_LANGUAGES['de']), SearchHelpTexts)]
    shown = [row[0] for row in rows()]
    return [shown[german.index(pattern)] if pattern in german else pattern for pattern in patterns]


def shown_spans(spans):
    """Placeholder spans of the plan measure the German placeholder of the first help row ("Begriff");
    the same span over the placeholder in the interface language is expected (task 43 D1)."""
    from .i18n import in_german
    from .ui.search_help import SearchHelpTexts, rows

    german, shown = len(in_german(rows, SearchHelpTexts)[0][4]), len(rows()[0][4])
    return [[start, shown if start == 0 and end == german else end] for start, end in spans]


def action(runner, step):
    if step['aktion'] in LINE:
        line_step(runner, step)
        return
    if step['aktion'] == 'operatoren_fehler':
        error_step(runner, step)
        return
    if step['aktion'] == 'operatoren_argument':
        argument_step(runner, step)
        return
    window = runner.window
    help_popup = window.search_help_popup()
    opened = not help_popup.isVisible()
    if opened:
        window.search_help()
    try:
        note = help_popup.operator_note.text()
        languages = help_popup.operator_languages_note.text()
        patterns = [row['code'].text() for row in help_popup.help_rows if row['code'].isVisibleTo(help_popup)]
        buttons = [pattern for pattern, button in help_popup.insert_buttons if button.isVisibleTo(help_popup)]
        runner.extra.update(sichtbar=help_popup.isVisible(), muster=patterns, einfuegen=buttons, hinweis=note, funktionssprachen=languages)
        expected = shown_patterns(step['muster'])
        if (not help_popup.isVisible() or not all(pattern in buttons for pattern in expected)
                or note != operator_note() or languages != operator_languages_note()):
            raise AssertionError('Die Suchhilfe zeigt die Funktionsmuster oder den Hinweis zur alten Schreibweise nicht.')
    finally:
        if opened:
            help_popup.hide()
    if 'platzhalter' in step:
        inserted_step(runner, step)


def inserted_step(runner, step):
    """Runde 2 (4): „+“ der ersten Zeile („Begriff“) ins leere Feld; der eingefügte Begriff gilt wie beim
    Kontextmenü als Platzhalter. Meldet Feldtext und Platzhalterbereiche; Feld danach wie vorher."""
    from .testlauf_44_v import kept_field

    window = runner.window
    help_popup = window.search_help_popup()
    with kept_field(window) as field:
        field.setText('')
        if not help_popup.isVisible():
            window.search_help()
        pattern, button = help_popup.insert_buttons[0]
        button.click()
        text, spans = field.text(), [list(span) for span in field.inserted_spans()]
        help_popup.hide()
    runner.extra.update(eingefuegt=pattern, feld=text, platzhalter=spans)
    if spans != shown_spans(step['platzhalter']):
        raise AssertionError(f'Nach „+“ bei {pattern} stehen die Platzhalter bei {spans}, '
                             f'erwartet {step["platzhalter"]}.')


def error_step(runner, step):
    """Auftrag 44 Nacharbeit (3, 4, 9): tippen ohne Meldung und ohne Markierung; erst Enter zeigt den Fehler
    rot in „Gesucht wird“, markiert die Stelle, leert die Trefferliste („nicht gesucht“), keine Wörter als
    Links; Suchleiste und Filterzeile bleiben stehen. Mit ``hinweis`` (z. B. „Klammer ergänzt“): grüner
    Hinweis am Ende der Formel, kein Fehler, nicht abgeschickt."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from .testlauf_44_v import _finish, front, geometry, kept_field, moved, type_into, typing_pause, visible_words
    from .testlauf_wait import wait_ms

    window = runner.window
    bar = window.search_bar
    line = bar.word_line
    with kept_field(window) as field:
        front(window)
        before = geometry(window)
        type_into(window, step['suchtext'])
        typing_pause(window)
        items = line.visible_items()
        notice = window.slow_query_notice
        typed = dict(fehler=[item['text'] for item in items if item['kind'] == 'error'],
                     hinweise=[item['text'] for item in items if item['kind'] == 'notice'],
                     markierungen=[list(span) for span in field.highlights('error')],
                     leer=line.empty.text() if line.empty.isVisibleTo(line) else '',
                     zeile_unter_suchleiste=notice.text() if notice.isVisible() else '',
                     geometrie=geometry(window))
        values = dict(vor_dem_abschicken=typed, geometrie_vorher=before)
        problems = []
        if typed['fehler'] or typed['markierungen'] or typed['zeile_unter_suchleiste']:
            problems.append(f'Meldung oder Markierung vor dem Abschicken: {typed}')
        if 'hinweis' in step:
            values.update(hinweis=typed['hinweise'], formel=line.full_text())
            if not items or items[-1] != {'text': step['hinweis'], 'kind': 'notice'}:
                problems.append(f'Hinweis {step["hinweis"]!r} nicht als letzter grüner Eintrag: {items}')
            if moved(before, typed['geometrie']):
                problems.append('Suchleiste oder Filterzeile verschiebt sich')
            _finish(runner, values, problems, 'operatoren_fehler')
            return
        if field.popup_state()['liste']:
            QTest.keyClick(field, Qt.Key.Key_Escape)
        QTest.keyClick(field, Qt.Key.Key_Return)
        for _ in range(100):
            if bar.shown_errors():
                break
            wait_ms(20)
        items = line.visible_items()
        errors = [item['text'] for item in items if item['kind'] == 'error']
        marks = [list(span) for span in field.highlights('error')]
        header = window.results_heading.pane_header.detail.text()
        # Auftrag 44 O2 (3): Fehlerbereich als ``error``; ``wellig`` bleibt den Tippfehlern.
        values.update(meldung=' '.join(errors), arten=[item['kind'] for item in items], markierungen=marks,
                      wellig=[list(span) for span in field.marks()], ergebnisse=header,
                      zeilen=window.model.rowCount(), woerter=visible_words(line),
                      zeile_unter_suchleiste=notice.text() if notice.isVisible() else '',
                      geometrie_nachher=geometry(window))
        if step['meldung'] not in values['meldung'] or step['bereich'] not in marks or not bar.syntax_blocked:
            problems.append('Meldung, Fehlerbereich oder Ergebniszustand nicht wie erwartet')
        if values['zeilen'] or values['woerter'] or values['zeile_unter_suchleiste']:
            problems.append('Treffer, Wörter als Links oder Zeile unter der Suchleiste nach dem Fehler')
        if moved(before, typed['geometrie'], values['geometrie_nachher']):
            problems.append('Suchleiste oder Filterzeile verschiebt sich')
        _finish(runner, values, problems, 'operatoren_fehler')


def bring_to_front(window, timeout_ms=1000):
    """Fenster nach vorn holen und höchstens ``timeout_ms`` warten, bis es aktiv ist."""
    from PySide6.QtCore import QDeadlineTimer, QEventLoop
    from PySide6.QtWidgets import QApplication

    if window.isActiveWindow():
        return True
    window.raise_()
    window.activateWindow()
    deadline = QDeadlineTimer(timeout_ms)
    while not window.isActiveWindow() and not deadline.hasExpired():
        QApplication.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 20)
    return window.isActiveWindow()


def argument_step(runner, step):
    """Auftrag 44 Nacharbeit (1, 9): Text Taste für Taste, Cursor mit ←; Hinweis im schwebenden Kästchen
    (``popup_state``), Suchleiste und Filterzeile bleiben stehen."""
    from .testlauf_44_v import front, geometry, kept_field, moved, type_into

    window = runner.window
    with kept_field(window) as field:
        # Der Hinweis erscheint nur bei aktivem App-Fenster; die Aktion holt es nach vorn.
        active = bring_to_front(window)
        runner.extra['aktiv'] = active
        if not active:
            raise AssertionError('App-Fenster nicht im Vordergrund.')
        before = geometry(window)
        type_into(window, step['suchtext'], step['cursor'])
        front(window)
        state = field.popup_state()
        shown = field.hint() if state['hinweis'] else ''
        active = re.search(r'<b>(.*?)</b>', shown)
        function = unescape(re.sub(r'<[^>]+>', '', shown).partition('(')[0])
        bold = unescape(active[1]) if active else ''
        runner.extra.update(sichtbar=bool(state['hinweis']), funktion=function, fett=bold, hinweis=state['hinweis'],
                            liste=state['liste'], lage=state['lage'], geometrie_vorher=before,
                            geometrie_mit_hinweis=geometry(window))
        if (function, bold) != (step['funktion'], step['fett']):
            raise AssertionError('Die Suchleiste zeigt die Funktion oder das aktuelle Argument nicht wie erwartet.')
        if moved(before, runner.extra['geometrie_mit_hinweis']):
            raise AssertionError('Suchleiste oder Filterzeile verschiebt sich mit dem Hinweis.')


def show_text(window, text, cursor=None):
    """Text ins Suchfeld, Zeile „Gesucht wird“ ohne Wartezeit aufbauen (wie nach der Tipp-Pause)."""
    from PySide6.QtWidgets import QApplication

    field, bar = window.search_input, window.search_bar
    field.setFocus()
    field.setText(text)
    if cursor is not None:
        field.setCursorPosition(len(text[:cursor].encode('utf-16-le')) // 2)
    bar.timer.stop()
    bar.timer.timeout.emit()
    related = getattr(getattr(window, 'search_flow_part', None), 'related', None)
    if related is not None and hasattr(related, 'show_spelling'):
        related.show_spelling()
    else:
        bar.word_text = text.strip()
        bar.render_words()
    QApplication.processEvents()


def line_values(window):
    line, field = window.search_bar.word_line, window.search_input
    items = line.visible_items()
    step = max(1, line.minimumSizeHint().height())
    return {
        'formel': line.full_text(),
        'sichtbar': [item['text'] for item in items],
        'woerter': [link.text_value() for link in line.links() if link.isVisibleTo(line)],
        'gekuerzt': line.elided(),
        'zeilen': -(-line.heightForWidth(max(line.width(), 1)) // step),
        'tooltip': formula_tooltip(line, window.search_bar.word_scope_full),
        'platzhalter': [list(span) for span in field.highlights('placeholder')],
        'alte_operatoren': [list(span) for span in field.highlights('operator')],
        'paar': [list(span) for span in field.highlights('pair')],
    }


def formula_tooltip(line, fixed):
    """Formel-Teil des Zeilen-Tooltips: ohne den festen Tooltip ``fixed`` (``set_tooltip``, voller Umfang)."""
    tip = line.toolTip()
    if fixed and tip.endswith(fixed):
        tip = tip[:-len(fixed)].rstrip('\n')
    return tip


def line_step(runner, step):
    from PySide6.QtWidgets import QApplication
    from .testlauf_44_o1 import measure

    window = runner.window
    field = window.search_input
    old_text, old_cursor, old_focus = field.text(), field.cursorPosition(), QApplication.focusWidget()
    action = step['aktion']
    try:
        show_text(window, step['suchtext'], step.get('cursor'))
        values = line_values(window)
        if action == 'operatoren_platzhalter':
            measured = measure(dict(suchtext=step['suchtext']))
            values.update(anfrage=measured['anfrage'], gesucht=measured['woerter'], fehler=measured['fehler'])
        runner.extra.update(values)
        problems = []
        if action in ('operatoren_formel', 'operatoren_platzhalter'):
            if values['formel'] != step['formel'] and not (step['formel'] == '' and not values['sichtbar']):
                problems.append('Formel')
            if 'woerter' in step and values['woerter'] != step['woerter']:
                problems.append('anklickbare Wörter')
        if action == 'operatoren_umbruch':
            if values['gekuerzt'] != step['gekuerzt'] or values['zeilen'] > 2:
                problems.append('Umbruch auf höchstens zwei Zeilen')
            if values['gekuerzt'] and values['tooltip'] != values['formel']:
                problems.append('Tooltip mit der ganzen Formel')
        if action == 'operatoren_paar':
            if values['paar'] != step['paar']:
                problems.append('Zeichenpaar')
            if 'alte_operatoren' in step and values['alte_operatoren'] != step['alte_operatoren']:
                problems.append('alte Operatoren')
        if action == 'operatoren_platzhalter':
            if values['platzhalter'] != step['platzhalter']:
                problems.append('Platzhaltermarkierung')
            placeholders = {step['suchtext'][a:b] for a, b in step['platzhalter']}
            if placeholders & set(values['gesucht']) or any(p in values['sichtbar'] for p in placeholders):
                problems.append('Platzhalter werden mitgesucht')
        if problems:
            raise AssertionError(f'{action}: {", ".join(problems)} weicht vom Prüfplan ab (Formel {values["formel"]!r}).')
    finally:
        field.setText(old_text)
        field.setCursorPosition(old_cursor)
        if old_focus is not None:
            old_focus.setFocus()
        else:
            field.clearFocus()
