"""Test-run actions for the search line with operators and for the filter of the terms window.

Real way with keys (``type_text``, arrow keys, Enter, Tab, right-click), measured values from the widget tree. Shared
with ``test_run_44_o2`` (``operators_argument``, ``operators_error``).
"""

from contextlib import contextmanager
from time import perf_counter

KEYS = {
    'operators_name_list': {'search_text', 'list', 'choose', 'afterwards'},
    'operators_context_menu': {'search_text', 'cursor', 'entry', 'text', 'wildcard', 'searched'},
    'operators_scope': {'search_text', 'mode', 'visible', 'shown', 'tooltip'},
    'terms_filter': {'search_word', 'rank', 'per_key_max_ms', 'open_max_ms'},
}
ENTRIES = ('alternative', 'exclude')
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
    action = step['action']
    if action == 'terms_filter':
        require(_text(step.get('search_word'), 80), 'terms_filter needs a search word.')
        require(type(step.get('rank', 1)) is int and step.get('rank', 1) >= 1, 'terms_filter: rang from 1.')
        for key in ('per_key_max_ms', 'open_max_ms'):
            require(type(step.get(key, 1)) in (int, float) and step.get(key, 1) > 0, f'terms_filter: {key} > 0.')
        return
    text = step.get('search_text')
    require(_text(text), f'{action} needs a search text.')
    if action == 'operators_name_list':
        names = step.get('list')
        require(isinstance(names, list) and all(_text(name, 40) for name in names),
                'operators_name_list needs the expected list (empty if none appears).')
        require(step.get('choose', '') in CHOICES, 'operators_name_list: choose is "", "enter" or "tab".')
        require('afterwards' not in step or (step.get('choose') and isinstance(step['afterwards'], str)),
                'operators_name_list: afterwards only with choose.')
        require(not step.get('choose') or bool(names), 'operators_name_list: choose needs a list.')
    elif action == 'operators_context_menu':
        cursor = step.get('cursor')
        require(type(cursor) is int and 0 <= cursor <= len(text), 'operators_context_menu needs a cursor.')
        require(step.get('entry') in ENTRIES, 'operators_context_menu: entry is alternative or exclude.')
        require('text' not in step or isinstance(step['text'], str), 'operators_context_menu: text is the text of'
                                                                     ' the field.')
        require('searched' not in step or isinstance(step['searched'], str),
                'operators_context_menu: searched is the text searched for.')
        require('wildcard' not in step or _ranges(step['wildcard'], step.get('text', '')),
                'operators_context_menu: wildcard are character ranges in the text of the field (text).')
    elif action == 'operators_scope':
        require(step.get('mode', 'all') in MODES, 'operators_scope: mode is all, name or content.')
        require(type(step.get('visible')) is bool, 'operators_scope needs visible (true or false).')
        for key in ('shown', 'tooltip'):
            require(key not in step or _text(step[key]), f'operators_scope: {key} is a piece of text.')


def action(runner, step):
    steps = {'operators_name_list': names_step, 'operators_context_menu': menu_step,
             'operators_scope': scope_step, 'terms_filter': terms_step}
    steps[step['action']](runner, step)


# Shared helpers -------------------------------------------------------------------------------------
def geometry(window):
    """Position and height of the search bar and the filter row in the window."""
    from PySide6.QtCore import QPoint

    values = {}
    for name, widget in (('search_bar', window.search_bar), ('filter_line', window.chip_bar)):
        values[name] = {'y': widget.mapTo(window, QPoint(0, 0)).y(), 'height': widget.height(),
                        'visible': widget.isVisible()}
    return values


def settle():
    from PySide6.QtWidgets import QApplication

    for _ in range(3):
        QApplication.processEvents()


def front(window):
    from .test_run_44_o2 import bring_to_front

    if not bring_to_front(window):
        raise AssertionError('The app window is not in the foreground.')


def type_into(window, text, cursor=None):
    """Clear the field with Ctrl+A and Del, type the text key by key, move the cursor to ``cursor`` with ←."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from .test_run_spellcheck import type_text

    field = window.search_input
    front(window)
    field.setFocus()
    QTest.keyClick(field, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
    QTest.keyClick(field, Qt.Key.Key_Delete)
    if field.popup_state()['visible']:
        QTest.keyClick(field, Qt.Key.Key_Escape)
    type_text(field, text)
    if cursor is not None:
        for _ in range(len(text) - cursor):
            QTest.keyClick(field, Qt.Key.Key_Left)
    settle()


def typing_pause(window, timeout_ms=3000):
    """Wait as after a pause in typing: until the timer of the search bar has run out."""
    from .test_run_wait import wait_ms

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
        if field.popup_state()['visible']:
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


# operators_name_list --------------------------------------------------------------------------------
def names_step(runner, step):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    window = runner.window
    with kept_field(window) as field:
        front(window)
        before = geometry(window)
        type_into(window, step['search_text'])
        state = field.popup_state()
        values = dict(list=state['list'], chosen=state['chosen'], position=state['position'],
                      geometry_before=before, geometry_with_list=geometry(window))
        problems = []
        if state['list'] != step['list']:
            problems.append(f'List {state["list"]} instead of {step["list"]}')
        if moved(before, values['geometry_with_list']):
            problems.append('The search bar or the filter row moves with the list')
        choice = step.get('choose', '')
        if choice and state['list']:
            QTest.keyClick(field, Qt.Key.Key_Return if choice == 'enter' else Qt.Key.Key_Tab)
            settle()
            after = field.popup_state()
            values.update(afterwards=field.text(), notice=after['notice'], list_afterwards=after['list'],
                          focus_in_field=QApplication.focusWidget() is field, search_started=bool(window.search_flow_part.search_running()),
                          geometry_afterwards=geometry(window))
            if 'afterwards' in step and field.text() != step['afterwards']:
                problems.append(f'Field after the choice {field.text()!r} instead of {step["afterwards"]!r}')
            if not values['focus_in_field']:
                problems.append('The focus leaves the search field')
            if values['search_started']:
                problems.append('Enter in the list starts a search')
            if moved(before, values['geometry_afterwards']):
                problems.append('The search bar or the filter row moves with the hint')
        _finish(runner, values, problems, 'operators_name_list')


# operators_context_menu -------------------------------------------------------------------------------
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

    from .test_run_wait import wait_ms

    found = {'entries': [], 'done': False}
    timer = QTimer()
    timer.setInterval(20)
    started = perf_counter()

    def pick():
        menu = QApplication.activePopupWidget()
        if not isinstance(menu, QMenu):
            if (perf_counter() - started) * 1000 > timeout_ms:
                timer.stop()
                found['done'] = True
            return
        timer.stop()
        found['entries'] = [action.text() for action in menu.actions() if action.text()]
        chosen = next((action for action in menu.actions() if action.text() == label and action.isEnabled()), None)
        if chosen is None:
            menu.close()
        else:
            menu.setActiveAction(chosen)
            QTest.keyClick(menu, Qt.Key.Key_Return)
        found['done'] = True

    timer.timeout.connect(pick)
    timer.start()
    point = field.cursorRect().center()
    QApplication.sendEvent(field, QContextMenuEvent(QContextMenuEvent.Reason.Mouse, point, field.mapToGlobal(point)))
    while not found['done'] and (perf_counter() - started) * 1000 < timeout_ms + 500:
        wait_ms(20)
    timer.stop()
    settle()
    return found['entries']


def menu_step(runner, step):
    from .test_run_44_o1 import measure

    window = runner.window
    bar = window.search_bar
    with kept_field(window) as field:
        type_into(window, step['search_text'], step['cursor'])
        label = _menu_label(step['entry'])
        entries = choose_from_context_menu(field, label)
        searched = bar.search_text()
        values = dict(entries=entries, text=field.text(), selection=field.selectedText(),
                      wildcard=[list(span) for span in field.inserted_spans()],
                      marked=[list(span) for span in field.highlights('placeholder')],
                      searched=searched, searched_words=measure(dict(search_text=searched))['words'] if searched else [])
        problems = []
        if label not in entries:
            problems.append(f'Entry {label!r} is missing in the menu: {entries}')
        if any('(OR)' in entry or '(NOT)' in entry for entry in entries):
            problems.append('Label with “(OR)” or “(NOT)”')
        if 'text' in step and values['text'] != step['text']:
            problems.append(f'Field {values["text"]!r} instead of {step["text"]!r}')
        if 'wildcard' in step and values['wildcard'] != step['wildcard']:
            problems.append(f'Placeholder {values["wildcard"]} instead of {step["wildcard"]}')
        if not all(span in values['marked'] for span in values['wildcard']):
            problems.append('Placeholder not marked')
        if values['wildcard'] and values['selection'] != field.text()[slice(*values['wildcard'][0])]:
            problems.append('Placeholder not selected after the insertion')
        if 'searched' in step and searched != step['searched']:
            problems.append(f'searched for {searched!r} instead of {step["searched"]!r}')
        placeholders = {values['text'][start:end] for start, end in values['wildcard']}
        if placeholders & set(values['searched_words']):
            problems.append('The placeholder is included in the search')
        _finish(runner, values, problems, 'operators_context_menu')


# operators_scope -------------------------------------------------------------------------------------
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
            wanted = step.get('mode', 'all')
            if mode.currentData() != wanted:
                mode.setCurrentIndex(mode.findData(wanted))
            type_into(window, step['search_text'])
            typing_pause(window)
            state = line.scope_state()
            values = dict(scope=state, tooltip_text=line.tooltip(), tooltip_shown=shown_tooltip(line.label),
                          line_width=line.width(), scope_width=state['position']['width'] if state['visible'] else 0,
                          mode=mode.currentData(), preset=bar.default_mode)
            problems = []
            if state['visible'] != step['visible']:
                problems.append(f'Scope visible {state["visible"]} instead of {step["visible"]} ({state["text"]!r})')
            if 'shown' in step and step['shown'] not in state['text']:
                problems.append(f'Scope {state["text"]!r} without {step["shown"]!r}')
            if 'Schreibweisen im' in state['text']:
                # Spellings only in the tooltip, in the line at most "without spellings".
                problems.append(f'Spellings in the line: {state["text"]!r}')
            if not values['tooltip_shown']:
                problems.append('No tooltip over “Searching for:”')
            if 'tooltip' in step and step['tooltip'] not in values['tooltip_shown']:
                problems.append(f'Tooltip without {step["tooltip"]!r}: {values["tooltip_shown"]!r}')
            _finish(runner, values, problems, 'operators_scope')
    finally:
        if mode.currentIndex() != old_mode:
            mode.setCurrentIndex(old_mode)


# terms_filter ---------------------------------------------------------------------------------------
def terms_step(runner, step):
    """Open the window "Manage similar terms" (stall: largest gap of a 5 ms heartbeat from opening until the word
    list is there), type the search word key by key (per key: the key press and the bundled filter run after it),
    rank of the exactly equal word."""
    from PySide6.QtCore import QTimer

    from .test_run_44_b import _window
    from .test_run_spellcheck import type_text
    from .test_run_wait import wait_ms

    beats = [perf_counter()]
    heart = QTimer()
    heart.setInterval(5)
    heart.timeout.connect(lambda: beats.append(perf_counter()))
    heart.start()
    with _window(runner, 'terms-filter') as (_store, dialog):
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
            for char in step['search_word']:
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
        needle = step['search_word'].casefold()
        rank = next((index for index, word in enumerate(rows, 1) if word.casefold() == needle), None)
        values = dict(words=words, stall_open_ms=stall, per_key_ms=per_key, filter_ms=filters,
                      selection_ms=choice, memory_cleanup_ms=collections, rank=rank, first=list(rows[:5]),
                      results=len(rows), field=dialog.search.text(), chosen=dialog.current_word)
    problems = []
    if stall > step.get('open_max_ms', OPEN_MS):
        problems.append(f'Stall when opening {stall} ms')
    if per_key and max(per_key) > step.get('per_key_max_ms', KEY_MS):
        problems.append(f'Key press to filter {max(per_key)} ms')
    if values['field'] != step['search_word']:
        # The field lost characters while typing (foreign words were added).
        problems.append(f'Filter field {values["field"]!r} instead of {step["search_word"]!r}')
    if rank != step.get('rank', 1):
        problems.append(f'“{step["search_word"]}” at rank {rank} instead of {step.get("rank", 1)} (first: '
                        f'{values["first"]})')
    _finish(runner, values, problems, 'terms_filter')
