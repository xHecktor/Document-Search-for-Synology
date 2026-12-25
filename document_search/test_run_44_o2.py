"""Read operator assistance from the active widgets."""

from html import unescape
import re

from .search.expression import MAX_TEXT
from .ui.search_help import operator_languages_note, operator_note

KEYS = {
    'operators_help': {'pattern', 'wildcard'},
    'operators_argument': {'search_text', 'cursor', 'function', 'bold'},
    'operators_error': {'search_text', 'message', 'area', 'notice'},
    'operators_formula': {'search_text', 'formula', 'words'},
    'operators_wrap': {'search_text', 'shortened'},
    'operators_pair': {'search_text', 'cursor', 'pair', 'old_operators'},
    'operators_wildcard': {'search_text', 'wildcard', 'formula', 'words'},
}
LINE = {'operators_formula', 'operators_wrap', 'operators_pair', 'operators_wildcard'}


def _ranges(value, text, *, pairs=False):
    return (isinstance(value, list) and (not pairs or len(value) in (0, 2))
            and all(isinstance(item, list) and len(item) == 2 and all(type(edge) is int for edge in item)
                    and 0 <= item[0] < item[1] <= len(text) for item in value))


def validate_line(step, require):
    action, text = step['action'], step.get('search_text')
    require(isinstance(text, str) and 0 < len(text) <= MAX_TEXT, f'{action} needs a search text.')
    if action == 'operators_wrap':
        require(type(step.get('shortened')) is bool, 'operators_wrap needs shortened (true or false).')
        return
    if action == 'operators_pair':
        cursor = step.get('cursor')
        require(type(cursor) is int and 0 <= cursor <= len(text), 'operators_pair needs a cursor in the search text.')
        require(_ranges(step.get('pair'), text, pairs=True),
                'operators_pair needs pair as two character ranges or an empty list.')
        require('old_operators' not in step or _ranges(step['old_operators'], text),
                'operators_pair: old_operators are character ranges in the search text.')
        return
    if action == 'operators_wildcard':
        require(_ranges(step.get('wildcard'), text) and bool(step['wildcard']),
                'operators_wildcard needs the character ranges of the placeholders.')
    require(isinstance(step.get('formula'), str) and len(step['formula']) <= MAX_TEXT * 2,
            f'{action} needs the expected formula (empty if nothing is searched).')
    words = step.get('words', [])
    require(isinstance(words, list) and all(isinstance(word, str) and word for word in words),
            f'{action}: words is a list of clickable words.')


def validate(step, require):
    if step['action'] in LINE:
        validate_line(step, require)
        return
    if step['action'] == 'operators_error':
        text, message, span = step.get('search_text'), step.get('message'), step.get('area')
        require(isinstance(text, str) and 0 < len(text) <= MAX_TEXT,
                'operators_error needs a search text.')
        if 'notice' in step:
            # Green hint ("Closing parenthesis added") instead of an error, not submitted.
            require(isinstance(step['notice'], str) and 0 < len(step['notice']) <= 120
                    and 'message' not in step and 'area' not in step,
                    'operators_error: notice without message and area.')
            return
        require(isinstance(message, str) and 0 < len(message) <= 500,
                'operators_error needs the expected message text.')
        require(isinstance(span, list) and len(span) == 2 and all(type(value) is int for value in span)
                and 0 <= span[0] < span[1] <= len(text),
                'operators_error needs a character range in the search text.')
        return
    if step['action'] == 'operators_argument':
        text, cursor = step.get('search_text'), step.get('cursor')
        require(isinstance(text, str) and len(text) <= MAX_TEXT and type(cursor) is int and 0 <= cursor <= len(text),
                'operators_argument needs a search text and a cursor in the search text.')
        require(all(isinstance(step.get(key), str) and len(step[key]) <= 120 for key in ('function', 'bold')),
                'operators_argument needs the expected function and the argument shown in bold.')
        return
    examples = step.get('pattern')
    require(isinstance(examples, list) and bool(examples)
            and all(isinstance(value, str) and 0 < len(value) <= 120 for value in examples),
            'operators_help needs the expected patterns.')
    # Ranges of the inserted placeholders in the empty field after "+" of the first row.
    require('wildcard' not in step or _ranges(step['wildcard'], 'x' * MAX_TEXT),
            'operators_help: wildcard are character ranges in the field after the insertion.')


def shown_patterns(patterns):
    """The plan names the German examples of the help; the help shows them in the interface language.

    Each German example maps to the example of the same row; others stay as given.
    """
    from .i18n import in_german
    from .search.expression import OPERATOR_LANGUAGES
    from .ui.search_help import SearchHelpTexts, rows

    german = [row[0] for row in in_german(lambda: rows(OPERATOR_LANGUAGES['de']), SearchHelpTexts)]
    shown = [row[0] for row in rows()]
    return [shown[german.index(pattern)] if pattern in german else pattern for pattern in patterns]


def shown_spans(spans):
    """Placeholder spans of the plan measure the German placeholder of the first help row ("Begriff"); the same span
    over the placeholder in the interface language is expected."""
    from .i18n import in_german
    from .ui.search_help import SearchHelpTexts, rows

    german, shown = len(in_german(rows, SearchHelpTexts)[0][4]), len(rows()[0][4])
    return [[start, shown if start == 0 and end == german else end] for start, end in spans]


def action(runner, step):
    if step['action'] in LINE:
        line_step(runner, step)
        return
    if step['action'] == 'operators_error':
        error_step(runner, step)
        return
    if step['action'] == 'operators_argument':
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
        runner.extra.update(visible=help_popup.isVisible(), pattern=patterns, paste=buttons, notice=note, function_languages=languages)
        expected = shown_patterns(step['pattern'])
        if (not help_popup.isVisible() or not all(pattern in buttons for pattern in expected)
                or note != operator_note() or languages != operator_languages_note()):
            raise AssertionError('The search help does not show the function patterns or the hint about the old notation.')
    finally:
        if opened:
            help_popup.hide()
    if 'wildcard' in step:
        inserted_step(runner, step)


def inserted_step(runner, step):
    """"+" of the first row ("Term") into the empty field; the inserted term counts as a placeholder, as in the
    context menu. Reports field text and placeholder ranges; afterwards the field is as before."""
    from .test_run_44_v import kept_field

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
    runner.extra.update(pasted=pattern, field=text, wildcard=spans)
    if spans != shown_spans(step['wildcard']):
        raise AssertionError(f'After “+” at {pattern} the placeholders are at {spans}, expected {step["wildcard"]}.')


def error_step(runner, step):
    """Typing without a message and without marking; only Enter shows the error in red in "Searching for", marks the
    place, empties the result list ("not searched"), no words as links; search bar and filter row stay in place.
    With ``notice`` (e.g. "Closing parenthesis added"): green hint at the end of the formula, no error, not
    submitted."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from .test_run_44_v import _finish, front, geometry, kept_field, moved, type_into, typing_pause, visible_words
    from .test_run_wait import wait_ms

    window = runner.window
    bar = window.search_bar
    line = bar.word_line
    with kept_field(window) as field:
        front(window)
        before = geometry(window)
        type_into(window, step['search_text'])
        typing_pause(window)
        items = line.visible_items()
        notice = window.slow_query_notice
        typed = dict(error=[item['text'] for item in items if item['kind'] == 'error'],
                     notices=[item['text'] for item in items if item['kind'] == 'notice'],
                     markings=[list(span) for span in field.highlights('error')],
                     empty=line.empty.text() if line.empty.isVisibleTo(line) else '',
                     line_under_search_bar=notice.text() if notice.isVisible() else '',
                     geometry=geometry(window))
        values = dict(before_submitting=typed, geometry_before=before)
        problems = []
        if typed['error'] or typed['markings'] or typed['line_under_search_bar']:
            problems.append(f'Message or marking before the search is sent: {typed}')
        if 'notice' in step:
            values.update(notice=typed['notices'], formula=line.full_text())
            if not items or items[-1] != {'text': step['notice'], 'kind': 'notice'}:
                problems.append(f'Hint {step["notice"]!r} is not the last green entry: {items}')
            if moved(before, typed['geometry']):
                problems.append('The search bar or the filter row moves')
            _finish(runner, values, problems, 'operators_error')
            return
        if field.popup_state()['list']:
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
        # Error range as ``error``; ``wavy`` remains for typing errors.
        values.update(message=' '.join(errors), kinds=[item['kind'] for item in items], markings=marks,
                      wavy=[list(span) for span in field.marks()], results=header,
                      rows=window.model.rowCount(), words=visible_words(line),
                      line_under_search_bar=notice.text() if notice.isVisible() else '',
                      geometry_after=geometry(window))
        if step['message'] not in values['message'] or step['area'] not in marks or not bar.syntax_blocked:
            problems.append('Message, error range or result state not as expected')
        if values['rows'] or values['words'] or values['line_under_search_bar']:
            problems.append('Results, words as links or the line below the search bar after the error')
        if moved(before, typed['geometry'], values['geometry_after']):
            problems.append('The search bar or the filter row moves')
        _finish(runner, values, problems, 'operators_error')


def bring_to_front(window, timeout_ms=1000):
    """Bring the window to the front and wait at most ``timeout_ms`` until it is active."""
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
    """Text key by key, cursor with ←; hint in the floating box (``popup_state``), search bar and filter row stay in
    place."""
    from .test_run_44_v import front, geometry, kept_field, moved, type_into

    window = runner.window
    with kept_field(window) as field:
        # The hint appears only while the app window is active; the action brings it to the front.
        active = bring_to_front(window)
        runner.extra['active'] = active
        if not active:
            raise AssertionError('The app window is not in the foreground.')
        before = geometry(window)
        type_into(window, step['search_text'], step['cursor'])
        front(window)
        state = field.popup_state()
        shown = field.hint() if state['notice'] else ''
        active = re.search(r'<b>(.*?)</b>', shown)
        function = unescape(re.sub(r'<[^>]+>', '', shown).partition('(')[0])
        bold = unescape(active[1]) if active else ''
        runner.extra.update(visible=bool(state['notice']), function=function, bold=bold, notice=state['notice'],
                            list=state['list'], position=state['position'], geometry_before=before,
                            geometry_with_notice=geometry(window))
        if (function, bold) != (step['function'], step['bold']):
            raise AssertionError('The search bar does not show the function or the current argument as expected.')
        if moved(before, runner.extra['geometry_with_notice']):
            raise AssertionError('The search bar or the filter row moves with the hint.')


def show_text(window, text, cursor=None):
    """Put text into the search field and build the line "Searching for" without waiting (as after the pause in
    typing)."""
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
        'formula': line.full_text(),
        'visible': [item['text'] for item in items],
        'words': [link.text_value() for link in line.links() if link.isVisibleTo(line)],
        'shortened': line.elided(),
        'rows': -(-line.heightForWidth(max(line.width(), 1)) // step),
        'tooltip': formula_tooltip(line, window.search_bar.word_scope_full),
        'wildcard': [list(span) for span in field.highlights('placeholder')],
        'old_operators': [list(span) for span in field.highlights('operator')],
        'pair': [list(span) for span in field.highlights('pair')],
    }


def formula_tooltip(line, fixed):
    """Formula part of the line tooltip: without the fixed tooltip ``fixed`` (``set_tooltip``, full scope)."""
    tip = line.toolTip()
    if fixed and tip.endswith(fixed):
        tip = tip[:-len(fixed)].rstrip('\n')
    return tip


def line_step(runner, step):
    from PySide6.QtWidgets import QApplication
    from .test_run_44_o1 import measure

    window = runner.window
    field = window.search_input
    old_text, old_cursor, old_focus = field.text(), field.cursorPosition(), QApplication.focusWidget()
    action = step['action']
    try:
        show_text(window, step['search_text'], step.get('cursor'))
        values = line_values(window)
        if action == 'operators_wildcard':
            measured = measure(dict(search_text=step['search_text']))
            values.update(request=measured['request'], searched=measured['words'], error=measured['error'])
        runner.extra.update(values)
        problems = []
        if action in ('operators_formula', 'operators_wildcard'):
            if values['formula'] != step['formula'] and not (step['formula'] == '' and not values['visible']):
                problems.append('formula')
            if 'words' in step and values['words'] != step['words']:
                problems.append('clickable words')
        if action == 'operators_wrap':
            if values['shortened'] != step['shortened'] or values['rows'] > 2:
                problems.append('wrapping to at most two lines')
            if values['shortened'] and values['tooltip'] != values['formula']:
                problems.append('tooltip with the full formula')
        if action == 'operators_pair':
            if values['pair'] != step['pair']:
                problems.append('character pair')
            if 'old_operators' in step and values['old_operators'] != step['old_operators']:
                problems.append('old operators')
        if action == 'operators_wildcard':
            if values['wildcard'] != step['wildcard']:
                problems.append('placeholder marking')
            placeholders = {step['search_text'][a:b] for a, b in step['wildcard']}
            if placeholders & set(values['searched']) or any(p in values['visible'] for p in placeholders):
                problems.append('placeholders are included in the search')
        if problems:
            raise AssertionError(f'{action}: {", ".join(problems)} differs from the test plan (formula {values["formula"]!r}).')
    finally:
        field.setText(old_text)
        field.setCursorPosition(old_cursor)
        if old_focus is not None:
            old_focus.setFocus()
        else:
            field.clearFocus()
