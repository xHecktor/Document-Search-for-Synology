"""Test-run actions for the search line with operators and for the filter of the terms window.

Real way with keys (``type_text``, arrow keys, Enter, Tab, right-click), measured values from the widget tree. Shared
with ``testlauf_44_o2`` (``operatoren_argument``, ``operatoren_fehler``).
"""

from contextlib import contextmanager
from time import perf_counter

KEYS = {
    'operatoren_namensliste': {'suchtext', 'liste', 'waehlen', 'danach'},
    'operatoren_kontextmenue': {'suchtext', 'cursor', 'eintrag', 'text', 'platzhalter', 'gesucht'},
    'operatoren_umfang': {'suchtext', 'modus', 'sichtbar', 'angezeigt', 'tooltip'},
    'begriffe_filter': {'suchwort', 'rang', 'je_taste_hoechstens_ms', 'oeffnen_hoechstens_ms'},
}
ENTRIES = ('alternative', 'ausschliessen')
MODES = ('all', 'name', 'content')
CHOICES = ('', 'enter', 'tab')
KEY_MS = 100
OPEN_MS = 100


def _text(value, limit=200):
    return isinstance(value, str) and 0 < len(value) <= limit


def _ranges(value, text):
    return (isinstance(value, list)
            and all(isinstance(item, list) and len(item) == 2 and all(type(edge) is int for edge in item)
                    and 0 <= item[0] < item[1] <= len(text) for item in value))


def validate(step, require):
    action = step['aktion']
    if action == 'begriffe_filter':
        require(_text(step.get('suchwort'), 80), 'begriffe_filter needs a search word.')
        require(type(step.get('rang', 1)) is int and step.get('rang', 1) >= 1, 'begriffe_filter: rang from 1.')
        for key in ('je_taste_hoechstens_ms', 'oeffnen_hoechstens_ms'):
            require(type(step.get(key, 1)) in (int, float) and step.get(key, 1) > 0, f'begriffe_filter: {key} > 0.')
        return
    text = step.get('suchtext')
    require(_text(text), f'{action} needs a search text.')
    if action == 'operatoren_namensliste':
        names = step.get('liste')
        require(isinstance(names, list) and all(_text(name, 40) for name in names),
                'operatoren_namensliste needs the expected list (empty if none appears).')
        require(step.get('waehlen', '') in CHOICES, 'operatoren_namensliste: waehlen is "", "enter" or "tab".')
        require('danach' not in step or (step.get('waehlen') and isinstance(step['danach'], str)),
                'operatoren_namensliste: danach only with waehlen.')
        require(not step.get('waehlen') or bool(names), 'operatoren_namensliste: waehlen needs a list.')
    elif action == 'operatoren_kontextmenue':
        cursor = step.get('cursor')
        require(type(cursor) is int and 0 <= cursor <= len(text), 'operatoren_kontextmenue needs a cursor.')
        require(step.get('eintrag') in ENTRIES, 'operatoren_kontextmenue: eintrag is alternative or ausschliessen.')
        require('text' not in step or isinstance(step['text'], str), 'operatoren_kontextmenue: text is the text of'
                                                                     ' the field.')
        require('gesucht' not in step or isinstance(step['gesucht'], str),
                'operatoren_kontextmenue: gesucht is the text searched for.')
        require('platzhalter' not in step or _ranges(step['platzhalter'], step.get('text', '')),
                'operatoren_kontextmenue: platzhalter are character ranges in the text of the field (text).')
    elif action == 'operatoren_umfang':
        require(step.get('modus', 'all') in MODES, 'operatoren_umfang: modus is all, name or content.')
        require(type(step.get('sichtbar')) is bool, 'operatoren_umfang needs sichtbar (true or false).')
        for key in ('angezeigt', 'tooltip'):
            require(key not in step or _text(step[key]), f'operatoren_umfang: {key} is a piece of text.')


def action(runner, step):
    steps = {'operatoren_namensliste': names_step, 'operatoren_kontextmenue': menu_step,
             'operatoren_umfang': scope_step, 'begriffe_filter': terms_step}
    steps[step['aktion']](runner, step)


# Shared helpers -------------------------------------------------------------------------------------
def geometry(window):
    """Position and height of the search bar and the filter row in the window."""
    from PySide6.QtCore import QPoint

    values = {}
    for name, widget in (('suchleiste', window.search_bar), ('filterzeile', window.chip_bar)):
        values[name] = {'y': widget.mapTo(window, QPoint(0, 0)).y(), 'hoehe': widget.height(),
                        'sichtbar': widget.isVisible()}
    return values


def settle():
    from PySide6.QtWidgets import QApplication

    for _ in range(3):
        QApplication.processEvents()


def front(window):
    from .testlauf_44_o2 import bring_to_front

    if not bring_to_front(window):
        raise AssertionError('The app window is not in the foreground.')


def type_into(window, text, cursor=None):
    """Clear the field with Ctrl+A and Del, type the text key by key, move the cursor to ``cursor`` with ←."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from .testlauf_rechtschreibung import type_text

    field = window.search_input
    front(window)
    field.setFocus()
    QTest.keyClick(field, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
    QTest.keyClick(field, Qt.Key.Key_Delete)
    if field.popup_state()['sichtbar']:
        QTest.keyClick(field, Qt.Key.Key_Escape)
    type_text(field, text)
    if cursor is not None:
        for _ in range(len(text) - cursor):
            QTest.keyClick(field, Qt.Key.Key_Left)
    settle()


def typing_pause(window, timeout_ms=3000):
    """Wait as after a pause in typing: until the timer of the search bar has run out."""
    from .testlauf_wait import wait_ms

    bar = window.search_bar
    started = perf_counter()
    while bar.timer.isActive() and (perf_counter() - started) * 1000 < timeout_ms:
        wait_ms(10)
    wait_ms(30)


@contextmanager
def kept_field(window):
    """Field text, cursor and focus after the action are the same as before."""
    from PySide6.QtWidgets import QApplication

    field = window.search_input
    old_text, old_cursor, old_focus = field.text(), field.cursorPosition(), QApplication.focusWidget()
    try:
        yield field
    finally:
        if field.popup_state()['sichtbar']:
            field.dismiss_popup()
        field.setText(old_text)
        field.setCursorPosition(old_cursor)
        if old_focus is not None:
            old_focus.setFocus()
        else:
            field.clearFocus()


def visible_words(line):
    return [link.text_value() for link in line.links() if link.isVisibleTo(line)]


def moved(before, *after):
    return any(values != before for values in after)


def _finish(runner, values, problems, action):
    runner.extra.update(values)
    if problems:
        raise AssertionError(f'{action}: {"; ".join(problems)}')


# operatoren_namensliste --------------------------------------------------------------------------------
def names_step(runner, step):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    window = runner.window
    with kept_field(window) as field:
        front(window)
        before = geometry(window)
        type_into(window, step['suchtext'])
        state = field.popup_state()
        values = dict(liste=state['liste'], gewaehlt=state['gewaehlt'], lage=state['lage'],
                      geometrie_vorher=before, geometrie_mit_liste=geometry(window))
        problems = []
        if state['liste'] != step['liste']:
            problems.append(f'List {state["liste"]} instead of {step["liste"]}')
        if moved(before, values['geometrie_mit_liste']):
            problems.append('The search bar or the filter row moves with the list')
        choice = step.get('waehlen', '')
        if choice and state['liste']:
            QTest.keyClick(field, Qt.Key.Key_Return if choice == 'enter' else Qt.Key.Key_Tab)
            settle()
            after = field.popup_state()
            values.update(danach=field.text(), hinweis=after['hinweis'], liste_danach=after['liste'],
                          fokus_im_feld=QApplication.focusWidget() is field, suche_gestartet=bool(window.search_flow_part.search_running()),
                          geometrie_danach=geometry(window))
            if 'danach' in step and field.text() != step['danach']:
                problems.append(f'Field after the choice {field.text()!r} instead of {step["danach"]!r}')
            if not values['fokus_im_feld']:
                problems.append('The focus leaves the search field')
            if values['suche_gestartet']:
                problems.append('Enter in the list starts a search')
            if moved(before, values['geometrie_danach']):
                problems.append('The search bar or the filter row moves with the hint')
        _finish(runner, values, problems, 'operatoren_namensliste')


# operatoren_kontextmenue -------------------------------------------------------------------------------
def _menu_label(entry):
    from .ui.search_bar import SearchBarTexts

    return SearchBarTexts.tr('Add alternative') if entry == 'alternative' else SearchBarTexts.tr('Exclude')


def choose_from_context_menu(field, label, timeout_ms=2000):
    """Right-click at the cursor position, highlight the entry in the open menu and choose it with Enter. Returns the
    captions of the menu (empty if no menu appeared)."""
    from PySide6.QtCore import QTimer, Qt
    from PySide6.QtGui import QContextMenuEvent
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QMenu

    from .testlauf_wait import wait_ms

    found = {'eintraege': [], 'fertig': False}
    timer = QTimer()
    timer.setInterval(20)
    started = perf_counter()

    def pick():
        menu = QApplication.activePopupWidget()
        if not isinstance(menu, QMenu):
            if (perf_counter() - started) * 1000 > timeout_ms:
                timer.stop()
                found['fertig'] = True
            return
        timer.stop()
        found['eintraege'] = [action.text() for action in menu.actions() if action.text()]
        chosen = next((action for action in menu.actions() if action.text() == label and action.isEnabled()), None)
        if chosen is None:
            menu.close()
        else:
            menu.setActiveAction(chosen)
            QTest.keyClick(menu, Qt.Key.Key_Return)
        found['fertig'] = True

    timer.timeout.connect(pick)
    timer.start()
    point = field.cursorRect().center()
    QApplication.sendEvent(field, QContextMenuEvent(QContextMenuEvent.Reason.Mouse, point, field.mapToGlobal(point)))
    while not found['fertig'] and (perf_counter() - started) * 1000 < timeout_ms + 500:
        wait_ms(20)
    timer.stop()
    settle()
    return found['eintraege']


def menu_step(runner, step):
    from .testlauf_44_o1 import measure

    window = runner.window
    bar = window.search_bar
    with kept_field(window) as field:
        type_into(window, step['suchtext'], step['cursor'])
        label = _menu_label(step['eintrag'])
        entries = choose_from_context_menu(field, label)
        searched = bar.search_text()
        values = dict(eintraege=entries, text=field.text(), auswahl=field.selectedText(),
                      platzhalter=[list(span) for span in field.inserted_spans()],
                      markiert=[list(span) for span in field.highlights('placeholder')],
                      gesucht=searched, gesucht_woerter=measure(dict(suchtext=searched))['woerter'] if searched else [])
        problems = []
        if label not in entries:
            problems.append(f'Entry {label!r} is missing in the menu: {entries}')
        if any('(OR)' in entry or '(NOT)' in entry for entry in entries):
            problems.append('Label with “(OR)” or “(NOT)”')
        if 'text' in step and values['text'] != step['text']:
            problems.append(f'Field {values["text"]!r} instead of {step["text"]!r}')
        if 'platzhalter' in step and values['platzhalter'] != step['platzhalter']:
            problems.append(f'Placeholder {values["platzhalter"]} instead of {step["platzhalter"]}')
        if not all(span in values['markiert'] for span in values['platzhalter']):
            problems.append('Placeholder not marked')
        if values['platzhalter'] and values['auswahl'] != field.text()[slice(*values['platzhalter'][0])]:
            problems.append('Placeholder not selected after the insertion')
        if 'gesucht' in step and searched != step['gesucht']:
            problems.append(f'searched for {searched!r} instead of {step["gesucht"]!r}')
        placeholders = {values['text'][start:end] for start, end in values['platzhalter']}
        if placeholders & set(values['gesucht_woerter']):
            problems.append('The placeholder is included in the search')
        _finish(runner, values, problems, 'operatoren_kontextmenue')


# operatoren_umfang -------------------------------------------------------------------------------------
def shown_tooltip(widget):
    """Tooltip event as when the mouse rests; displayed text (empty if none appears)."""
    from PySide6.QtCore import QEvent, QPoint
    from PySide6.QtGui import QHelpEvent
    from PySide6.QtWidgets import QApplication, QToolTip

    point = QPoint(2, max(1, widget.height() // 2))
    QApplication.sendEvent(widget, QHelpEvent(QEvent.Type.ToolTip, point, widget.mapToGlobal(point)))
    settle()
    text = QToolTip.text() if QToolTip.isVisible() else ''
    QToolTip.hideText()
    return text


def scope_step(runner, step):
    window = runner.window
    bar = window.search_bar
    line = bar.word_line
    mode = bar.mode
    old_mode = mode.currentIndex()
    try:
        with kept_field(window):
            wanted = step.get('modus', 'all')
            if mode.currentData() != wanted:
                mode.setCurrentIndex(mode.findData(wanted))
            type_into(window, step['suchtext'])
            typing_pause(window)
            state = line.scope_state()
            values = dict(umfang=state, tooltip_text=line.tooltip(), tooltip_angezeigt=shown_tooltip(line.label),
                          zeile_breite=line.width(), umfang_breite=state['lage']['breite'] if state['sichtbar'] else 0,
                          modus=mode.currentData(), voreinstellung=bar.default_mode)
            problems = []
            if state['sichtbar'] != step['sichtbar']:
                problems.append(f'Scope visible {state["sichtbar"]} instead of {step["sichtbar"]} ({state["text"]!r})')
            if 'angezeigt' in step and step['angezeigt'] not in state['text']:
                problems.append(f'Scope {state["text"]!r} without {step["angezeigt"]!r}')
            if 'Schreibweisen im' in state['text']:
                # Spellings only in the tooltip, in the line at most "without spellings".
                problems.append(f'Spellings in the line: {state["text"]!r}')
            if not values['tooltip_angezeigt']:
                problems.append('No tooltip over “Searching for:”')
            if 'tooltip' in step and step['tooltip'] not in values['tooltip_angezeigt']:
                problems.append(f'Tooltip without {step["tooltip"]!r}: {values["tooltip_angezeigt"]!r}')
            _finish(runner, values, problems, 'operatoren_umfang')
    finally:
        if mode.currentIndex() != old_mode:
            mode.setCurrentIndex(old_mode)


# begriffe_filter ---------------------------------------------------------------------------------------
def terms_step(runner, step):
    """Open the window "Manage similar terms" (stall: largest gap of a 5 ms heartbeat from opening until the word
    list is there), type the search word key by key (per key: the key press and the bundled filter run after it),
    rank of the exactly equal word."""
    from PySide6.QtCore import QTimer

    from .testlauf_44_b import _window
    from .testlauf_rechtschreibung import type_text
    from .testlauf_wait import wait_ms

    beats = [perf_counter()]
    heart = QTimer()
    heart.setInterval(5)
    heart.timeout.connect(lambda: beats.append(perf_counter()))
    heart.start()
    with _window(runner, 'begriffe-filter') as (_store, dialog):
        started = perf_counter()
        while (dialog.model.rowCount() == 0 or getattr(dialog, '_pending_index', None) is not None) \
                and perf_counter() - started < 60:
            wait_ms(10)
        wait_ms(300)
        heart.stop()
        beats.append(perf_counter())
        stall = round(max(later - earlier for earlier, later in zip(beats, beats[1:])) * 1000, 1)
        words = len(dialog.model.rows)  # the list shows rows in batches
        dialog.raise_()
        dialog.activateWindow()
        dialog.search.setFocus()
        per_key, filters = [], []
        # Garbage collection runs (generation 2) while typing, in ms.
        import gc
        collections, started_gc = [], []

        def collected(phase, info):
            if info.get('generation') == 2:
                if phase == 'start':
                    started_gc.append(perf_counter())
                elif started_gc:
                    collections.append(round((perf_counter() - started_gc.pop()) * 1000, 1))
        gc.callbacks.append(collected)
        try:
            for char in step['suchwort']:
                key_started = perf_counter()
                type_text(dialog.search, char)
                pressed = (perf_counter() - key_started) * 1000
                count = len(dialog.filter_times)
                limit = perf_counter()
                while dialog.filter_timer.isActive() and perf_counter() - limit < 2:
                    wait_ms(5)
                filtered = dialog.filter_times[-1] if len(dialog.filter_times) > count else 0.0
                filters.append(filtered)
                per_key.append(round(pressed + filtered, 1))
            # The word on the right loads after the pause in typing (``select_timer``), measured separately.
            selected = len(getattr(dialog, 'select_times', ()))
            limit = perf_counter()
            while getattr(dialog, 'select_timer', None) is not None and dialog.select_timer.isActive() \
                    and perf_counter() - limit < 2:
                wait_ms(5)
            choice = dialog.select_times[-1] if len(getattr(dialog, 'select_times', ())) > selected else 0.0
        finally:
            gc.callbacks.remove(collected)
        rows = dialog.model.rows
        needle = step['suchwort'].casefold()
        rank = next((index for index, word in enumerate(rows, 1) if word.casefold() == needle), None)
        values = dict(woerter=words, haenger_oeffnen_ms=stall, je_taste_ms=per_key, filter_ms=filters,
                      auswahl_ms=choice, speicherbereinigung_ms=collections, rang=rank, erste=list(rows[:5]),
                      treffer=len(rows), feld=dialog.search.text(), gewaehlt=dialog.current_word)
    problems = []
    if stall > step.get('oeffnen_hoechstens_ms', OPEN_MS):
        problems.append(f'Stall when opening {stall} ms')
    if per_key and max(per_key) > step.get('je_taste_hoechstens_ms', KEY_MS):
        problems.append(f'Key press to filter {max(per_key)} ms')
    if values['feld'] != step['suchwort']:
        # The field lost characters while typing (foreign words were added).
        problems.append(f'Filter field {values["feld"]!r} instead of {step["suchwort"]!r}')
    if rank != step.get('rang', 1):
        problems.append(f'“{step["suchwort"]}” at rank {rank} instead of {step.get("rang", 1)} (first: '
                        f'{values["erste"]})')
    _finish(runner, values, problems, 'begriffe_filter')
