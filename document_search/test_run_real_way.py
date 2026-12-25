"""Test-run actions for plan 0460 (the real way of a user).

The actions go through the interface like a user (buttons, key presses, clicks) with the user's real accounts and
data, **read-only**: they connect, disconnect and save nothing. Each step stores a picture of only the affected
window or menu in the test-run folder.
"""
from .test_run_wait import wait_ms  # instead of QTest.qWait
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
    """Picture of only this window or menu; the filename holds the step number."""
    from .ui.latency import test_run_work

    number = getattr(getattr(runner, 'report', None), 'step_number', 0) or 0
    filename = f'{number:02d}-{name}.png'
    with test_run_work():
        if not widget.grab().save(str(runner.directory / filename)):
            raise OSError('The picture could not be saved.')
    return filename


class _Events:
    """Diagnostic events during a step (only names and allowed fields)."""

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


WAYS = ('search_button', 'suggestion_list_enter', 'enter_before_sign_in')


def _overlap(entries):
    """Highest number of checks running at the same time (at most 1 with one lane).

    Counted by start and end in the thread (``run``); waiting time in the lane does not count."""
    spans = [entry['run'] for entry in entries if entry.get('run')]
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
    """``real_search_words``: type a word, take the way given by the parameter, then open the menu of the word.

    Rule: if ``spelling_result`` reports "suggestion", the correction is in the menu.
    """
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    from .ui.kit import ChoiceLink
    from .ui.main.search_words import menu_captions, menu_section_ids, menu_sections

    window = runner.window
    flow = window.search_flow_part
    bar = window.search_bar
    word, way, similar = step['word'], step['way'], bool(step['similar'])
    # Time rule and the demand for a suggestion only with ``time_rule`` (default true).
    time_rule = bool(step.get('time_rule', True))
    # Without the user's setting and dictionaries no check ran, and the step was green all the same.
    runtime = flow.runtime
    dictionary = runtime.dictionary
    if dictionary is None or not runtime.config.spelling_enabled:
        raise AssertionError('The spelling check is off in the test run (dictionary missing or the setting “Spelling” is off).')
    if getattr(dictionary, 'background', False):
        _wait(lambda: dictionary.sources_ready, 120, 'The dictionaries do not finish loading.')
    # Record the state of the dictionaries (folder, languages, warm-up).
    from .search.hunspell import loaded as hunspell_loaded

    related = flow.related
    warm_started = monotonic()
    # The step no longer waits for the warm-up; the state is only written to the report.
    selection = related.warm_selection() if hasattr(related, 'warm_selection') else tuple(dictionary.spelling)
    dictionary_state = dict(
        dictionary_folder=_home_relative(getattr(dictionary, 'vocabulary_directory', '')),
        test_run_folder=_inside(getattr(dictionary, 'vocabulary_directory', None), runner.directory),
        found=list(getattr(dictionary, 'found_spelling', ()) or [item.language for item in dictionary.spelling]),
        chosen=[item.language for item in selection],
        prepared=[item.language for item in dictionary.spelling if hunspell_loaded(item)],
        word_lists=related.wordlist_report() if hasattr(related, 'wordlist_report') else {},
        warmed=list(getattr(dictionary, 'warmed_spelling', ())),
        warm_up=related.warm_report() if hasattr(related, 'warm_report') else {},
        warm_up_wait_ms=round((monotonic() - warm_started) * 1000))
    # A remembered result from an earlier step would skip the check.
    flow.related.spelling_results().clear()
    query_bar = getattr(window, 'query_bar_part', None)
    if query_bar is not None:
        query_bar.spelling_suggestions = ('', ())  # "Did you mean" of the typing list fresh as well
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
            # Type like a user (word, space, next word); each finished word is checked.
            QTest.keyClicks(window.search_input, word)
            related.meant_state()['enter'] = None
            if way == 'search_button':
                wait_ms(1500)  # Pause like a user (mouse to the button); the last word counts as finished after 600 ms
                search_started = perf_counter()
                QTest.mouseClick(window.search_button, Qt.MouseButton.LeftButton)
            elif way == 'suggestion_list_enter':
                # The typing list no longer shows "Did you mean"; Enter after a pause like a user.
                wait_ms(1500)
                runner.extra['suggestion_list_open'] = popup.isVisible()
                search_started = perf_counter()
                QTest.keyClick(window.search_input, Qt.Key.Key_Return)
            else:  # enter_before_sign_in: Enter right after the last letter
                search_started = perf_counter()
                QTest.keyClick(window.search_input, Qt.Key.Key_Return)

            _wait(lambda: related.meant_state().get('enter') is not None, 5,
                  lambda: f'The search does not start ({way}).')
            enter = related.meant_state()['enter']
            enter_rule = dict(waited_ms=enter.get('waited_ms'), done=enter.get('done'),
                              is_open=list(enter.get('open') or ()),
                              key_press_until_start_ms=round((enter['started'] - search_started) * 1000, 1))
            search_started = enter['started']
            progress = flow.search_progress

            def first_page():
                # Wait only for the first result page, not for loading the rest (in 0460f "rechnung" with more than
                # 1,000 results was stopped after 60 s).
                shown = getattr(progress, 'first_visible_page_at', None)
                return (shown is not None and shown >= typed_at) or not flow.search_running()

            def settled():
                task = flow.related.spelling_task
                return (first_page() and not flow.related.spelling_pending
                        and (task is None or task.finished_event.is_set()))

            _wait(settled, 60, lambda: f'The first result page or the spelling check does not arrive ({way}).')
            first_page_ms = (round((progress.first_visible_page_at - typed_at) * 1000)
                             if getattr(progress, 'first_visible_page_at', None) and progress.first_visible_page_at >= typed_at
                             else None)
            if similar:
                # Only when the similar terms for the text are planned.
                text = window.search_input.text().strip()
                _wait(lambda: getattr(related, 'word_variants', ('', ()))[0] == text, 30,
                      f'Similar terms for “{text}” are not planned.')
            wait_ms(200)
            QApplication.processEvents()
            # Measure building the line (menus are created only when they are opened).
            line_started = perf_counter()
            related.show_spelling()
            line_ms = round((perf_counter() - line_started) * 1000, 1)
            QApplication.processEvents()
            words = [link for link in links() if link.property('wordMenu')]  # words with a menu (4 letters or more)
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
                # Typed word from the menu (a replaced word already stands in the field as meant).
                context = getattr(menu, '_meant', None) or {}
                meant = [(str(action.data())[6:], action.isChecked()) for action in menu.actions()
                         if action.isCheckable() and str(action.data()).startswith('meant:')]
                menus.append(dict(word=key, typed=context.get('typed', typed_word), in_field=typed_word,
                                  shown=link.text_value(), kind=link.kind, typo=link.kind == 'typo',
                                  sections=sections, section_ids=menu_section_ids(menu),
                                  subheadings=menu_captions(menu), tick=checks,
                                  meant=[value for value, _ in meant],
                                  meant_chosen=next((value for value, on in meant if on), '')))
                if similar:
                    menus[-1].update(_similar_terms(related, link))
                if menus[-1]['meant'] and not picture:
                    menu.popup(link.mapToGlobal(link.rect().bottomLeft()))
                    QApplication.processEvents()
                    picture = _picture(runner, menu, 'search-words-menu')
                    menu.hide()
            if not picture and words:
                menu = words[-1].menu
                menu.popup(words[-1].mapToGlobal(words[-1].rect().bottomLeft()))
                QApplication.processEvents()
                picture = _picture(runner, menu, 'search-words-menu')
                menu.hide()
        finally:
            if bar.expand_check.isChecked() != expanded:
                bar.expand_check.click()
    reasons = [record.get('reason') for record in events.records if record.get('event') == 'spelling_result']
    routes = [dict(reason=record.get('reason'), ms=record.get('elapsed_ms'), languages=record.get('route_details', ''))
              for record in events.records if record.get('event') == 'spelling_result']
    workers = [record.get('elapsed_ms') for record in events.records if record.get('event') == 'spelling_worker']
    stalls = [record for record in events.records if record.get('event') == 'ui_stall'
              and record.get('source') != 'test_run']
    line_stalls = [record.get('elapsed_ms') for record in stalls
                   if any(name in str(record.get('frames', '')) for name in LINE_FRAMES)]
    result = dict(way=way, similar=similar, searched=window.search_input.text(), events=[reason for reason in reasons],
                  time_per_language=routes, checks_ms=workers, **dictionary_state, menus=menus, picture=picture,
                  line_build_ms=line_ms, ui_stall_ms=[record.get('elapsed_ms') for record in stalls],
                  ui_stall_line_ms=line_stalls, time_rule=time_rule, first_page_ms=first_page_ms,
                  search_still_running=flow.search_running(), enter_rule=enter_rule)
    # Per word: trigger, duration, result and time relative to the start of the search (ms).
    per_word = []
    for entry in related.word_log()[log_start:]:
        ended = entry.get('ended')
        per_word.append(dict(word=entry['word'], trigger=entry['trigger'],
                             duration_ms=entry['duration_ms'], reason=entry['reason'],
                             suggestions=entry['suggestions'],
                             start_ms=round((entry['started'] - search_started) * 1000),
                             end_ms=round((ended - search_started) * 1000) if ended else None))
    result['words'] = per_word
    # Checks run one after another in one lane; the report names stalls (ui_stall_ms) and the time until the last
    # suggestion, from the first key press and relative to the start of the search.
    proposals = [entry for entry in related.word_log()[log_start:] if entry.get('reason') == 'suggestion' and entry.get('ended')]
    last_end = max((entry['ended'] for entry in proposals), default=None)
    result['last_suggestion_ms'] = round((last_end - typed_at) * 1000) if last_end else None
    result['last_suggestion_after_search_start_ms'] = round((last_end - search_started) * 1000) if last_end else None
    result['checks_parallel'] = _overlap(related.word_log()[log_start:])
    last = word.split()[-1].casefold() if word.split() else ''
    late = []
    for entry in per_word:
        if entry['reason'] != 'suggestion':
            continue
        if (way == 'enter_before_sign_in' and entry['word'].casefold() == last
                and enter_rule is not None and not enter_rule['done']):
            # The Enter rule searched as typed after 400 ms: the suggestion is in the menu at most 2 s later.
            if entry['end_ms'] is None or entry['end_ms'] > 2000:
                late.append(f"{entry['word']} only {entry['end_ms']} ms after the start of the search")
        elif entry['end_ms'] is None or entry['end_ms'] > 0:
            late.append(f"{entry['word']} only {entry['end_ms']} ms after the start of the search (trigger {entry['trigger']})")
    result['too_late'] = late
    if late and time_rule:
        raise AssertionError(f'The suggestion is not available before searching: {"; ".join(late)}: {result}')
    # Always: nothing wrong checked by itself (a partial result never), and the menu is laid out as expected.
    wrong = _auto_checked_wrongly(related, menus)
    if wrong:
        raise AssertionError(f'Checked automatically without a clear suggestion: {"; ".join(wrong)}: {result}')
    layout = _menu_layout_problems(menus, similar)
    if layout:
        raise AssertionError(f'The menu structure is not as designed: {"; ".join(layout)}: {result}')
    if not reasons:
        raise AssertionError(f'No spelling check ran for “{word}” (no spelling_result): {result}')
    if line_stalls:
        raise AssertionError(f'UI stall while building the line “Searching for:” ({line_stalls} ms): {result}')
    problems = [problem for menu in menus for problem in menu.get('problems', ())]
    if problems:
        raise AssertionError(f'Similar terms: {"; ".join(problems)}: {result}')
    if similar:
        _compare_similar_terms(runner, word, menus, result)
    # Correctly spelled words ("rechnung") report "known", no correction.
    known = all(reason in ('known', 'own_word') for reason in reasons)
    result['spelled_correctly'] = known
    if known:
        if any(menu['meant'] for menu in menus):
            raise AssertionError(f'“{word}” is known, but the menu shows “Did you mean”: {result}')
        return result
    if 'suggestion' not in reasons:
        if not time_rule:
            # Known spelling cases ("invioce") without a suggestion are no error.
            result['without_suggestion'] = True
            return result
        # Misspelled words in the plan need a suggestion.
        raise AssertionError(f'The check reports no suggestion for “{word}”: {result}')
    if not any(menu['meant'] for menu in menus):
        raise AssertionError(f'spelling_result reports a suggestion, but no menu shows “Did you mean”: {result}')
    return result


LINE_FRAMES = ('search_words', 'render_words', 'set_words')


def _auto_checked_wrongly(related, menus):
    """Replaced by itself (meant ≠ typed) only with an unambiguous suggestion."""
    wrong = []
    for menu in menus:
        typed = str(menu.get('typed') or '')
        meant = str(menu.get('meant_chosen') or '')
        checked = [meant] if meant and meant.casefold() != typed.casefold() else []
        if not checked:
            continue
        found = related.word_result(typed) if typed and hasattr(related, 'word_result') else None
        unique = bool(found and found.get('unique') and found.get('reason') == 'suggestion')
        if not unique:
            reason = found.get('reason') if found else 'without a check'
            wrong.append(f'“{typed}”: {checked} ({reason})')
    return wrong


def _menu_layout_problems(menus, similar):
    """The section "Search for “…”" (below it "Did you mean" as a subheading if there are suggestions), then "Similar terms"
    exactly when "Similar terms" is on."""
    problems = []
    for menu in menus:
        sections = list(menu.get('sections', ()))
        expected = ["word_search", "word_related"] if similar else ["word_search"]
        if menu.get("section_ids") != expected:
            problems.append(f'“{menu.get("typed")}”: {sections}')
    return problems


def _menu_parts(menu):
    """Sections of the word menu with their terms: ``[(section, [(subheading, term)])]``."""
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
    """Similar terms of the chosen word (the menu shows only the first meaning; the planned groups are compared)."""
    from .ui.main.search_words import menu_captions

    menu = link.menu
    # The menu shows only the first meaning; "More terms and meanings …" opens the window. The planned groups of the
    # chosen word are compared.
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
        problems.append(f'duplicate headings {doubled}')
    titles = [title for title, _, _ in groups]
    if len(titles) != len(set(titles)):
        problems.append(f'duplicate groups {titles}')
    listed = {term.casefold() for _, terms, _ in groups for term in terms}
    if forms & ({term.casefold() for term in shown} | listed):
        problems.append(f'word forms under “Related terms”: {sorted(forms & ({term.casefold() for term in shown} | listed))}')
    return dict(similar_basis=related.planned_spelling(base), similar_heading=heading,
                similar_shown=shown, similar_groups=[dict(title=title, terms=list(terms))
                                                            for title, terms, _ in groups],
                similar_all=sorted({term for _, terms, _ in groups for term in terms}, key=str.casefold),
                problems=problems)


def _compare_similar_terms(runner, word, menus, result):
    """Same basis, same terms, whether typed ("rechnung") or reached through a correction ("rechung")."""
    seen = getattr(runner, 'similar_terms_seen', None)
    if seen is None:
        seen = {}
        runner.similar_terms_seen = seen
    differences = []
    for menu in menus:
        base = menu.get('similar_basis')
        if not base or not menu.get('similar_all'):
            continue
        key = base.casefold()
        terms = menu['similar_all']
        earlier = seen.get(key)
        if earlier is None:
            seen[key] = (word, base, terms)
            continue
        other, other_base, other_terms = earlier
        if other_terms != terms or other_base != base:
            missing = sorted(set(other_terms) - set(terms), key=str.casefold)
            extra = sorted(set(terms) - set(other_terms), key=str.casefold)
            differences.append(f'“{base}” by “{word}” differs from “{other_base}” by “{other}” (missing: {missing},'
                               f' additional: {extra})')
    result['similar_comparison'] = differences or 'equal'
    if differences:
        raise AssertionError(f'Similar terms differ by way: {"; ".join(differences)}: {result}')


def internal_messages():
    """Texts of ``ConfigurationError`` from ``drive/paths.py`` (check messages, never shown in the window)."""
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
    """Visible button of the current page (not hidden or foreign buttons with the same caption)."""
    from .ui.kit import Button

    visible = [button for button in widget.findChildren(Button) if button.text() == text and button.isVisible()]
    if not visible:
        hidden = sum(button.text() == text for button in widget.findChildren(Button))
        raise AssertionError(f'No visible button “{text}” on the storage locations page ({hidden} hidden).')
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
    """Record mouse events and ``clicked`` at the button (clicked once did not arrive)."""
    return _button_events_class()(received)


def _reachable(button):
    """Scroll the button into the visible part and check that a click on its center hits it.

    ``QTest.mouseClick`` delivers through the window to the position; if the button lies outside the visible part of
    a scroll area, another widget gets the click."""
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
    return ok, f'childAt(center {center.x()},{center.y()}) = {_describe(hit)}' + ('' if ok else ' (not the button)')


def _describe(widget):
    """Short description of a window or button for the report (no user data)."""
    if widget is None:
        return 'none'
    names = []
    current = widget
    while current is not None and len(names) < 6:
        names.append(type(current).__name__ + (f'#{current.objectName()}' if current.objectName() else ''))
        current = current.parentWidget()
    title = widget.windowTitle() if widget.isWindow() else ''
    return ' < '.join(names) + (f' “{title}”' if title else '') + ('' if widget.isVisible() else ' (hidden)')


class _ModalInspection:
    """Measures the next modal window ``kind`` inside its event loop.

    In a real test run the measurement registers through ``runner.dialog_inspector`` before the click;
    ``TestRunner.handle_dialog`` then calls it at every tick and leaves the window open until it returns a result
    (``waits``). Without ``handle_dialog`` (unit tests) an own timer polls the active modal window."""
    waits = True

    def __init__(self, runner, kind, measure, seconds):
        from PySide6.QtCore import QTimer

        self.runner, self.kind, self.measure, self.seconds = runner, kind, measure, seconds
        self.state = {'started': monotonic(), 'result': None, 'error': None}
        self.timer = None
        if hasattr(runner, 'dialog_timer'):
            runner.dialog_inspector = self
            self.state['way'] = 'dialog_inspector'
        else:
            self.timer = QTimer()
            self.timer.setInterval(50)
            self.timer.timeout.connect(self.poll)
            self.timer.start()
            self.state['way'] = 'own_tick_ms'

    def __call__(self, dialog):
        if not isinstance(dialog, self.kind):
            self.state['error'] = AssertionError(
                f'Instead of {self.kind.__name__}, {_describe(dialog)} appears; button: {self.state.get("button", "?")}')
            return False
        try:
            result = self.measure(dialog, monotonic() - self.state['started'] > self.seconds)
        except Exception as error:  # on a measurement error the window is closed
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
            f'{self.kind.__name__} does not open. Clicked: {self.state.get("button", "?")}; received by the button: '
            f'{", ".join(self.state.get("events", ())) or "nothing"}; sign-in: {self.state["way"]}; active modal'
            f' window: {_describe(QApplication.activeModalWidget())}')


def network_step(runner, step):
    """``real_network``: for each account "Manage network shares …" or "Add …" of the storage locations page,
    read-only. Rules: no drives from connections of another account, tree and state do not contradict each other,
    no text from ``ConfigurationError``."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QLabel

    from .drive.windows_shares import server_of
    from .ui.mapping_dialog import MappingDialog
    from .ui.network_shares_dialog import NetworkSharesDialog

    window = runner.window
    which = step['window']
    kind = NetworkSharesDialog if which == 'network_shares' else MappingDialog
    # The button caption in the interface language.
    from .ui.settings_storage_accounts import StorageAccountsTexts
    from .ui.storage_mappings import StorageMappingsTexts
    label = (StorageAccountsTexts.tr("Manage network shares …") if which == 'network_shares'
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
                  'The storage locations page is not built.')
            settings.tabs.set_page('storage')
            choice = settings.storage_accounts.choice
            index = choice.findData(account.id)
            if index < 0:
                continue
            choice.setCurrentIndex(index)
            wait_ms(200)

            def measure(dialog, late):
                # Measure only after DeferredContents has built the content (an earlier access to content fields
                # forces the build before the connections are queried) …
                if not dialog.__dict__.get('_build_complete', True) and not late:
                    return None
                tree = dialog.tree
                if kind is NetworkSharesDialog:
                    loading = dialog.pending is not None or dialog.access_pending is not None
                else:
                    # … and for the storage location only after _network_rows is loaded from the query.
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
                values = dict(account=account.name, tree=items, state=states, foreign_server=sorted(foreign),
                              connections_loaded=getattr(dialog, 'connections_checked', None),
                              path_chosen=bool(dialog.prefix.text()) if kind is MappingDialog else None,
                              wait_ms=round((monotonic() - inspection.state['started']) * 1000),
                              picture=_picture(runner, dialog, f'real-{which}-{len(results) + 1}'),
                              incomplete=bool(late))
                if kind is NetworkSharesDialog:
                    model = dialog.address.model()
                    values['addresses'] = [(dialog.address.itemText(i), model.item(i).isEnabled())
                                          for i in range(dialog.address.count())]
                    # Real connections with the state text (without paths).
                    values['connections'] = [dict(drive=row.local or '', state=dialog.windows_text(row)[1],
                                                   at_start=bool(dialog.connection_mapping(row)) or any(
                                                       tuple(entry) == (row.remote.rstrip('\\'), (row.local or '').upper())
                                                       for entry in dialog.autostart_entries()))
                                              for row in rows]
                page = settings.storage_accounts.access_table
                values['sign_ins'] = [tuple(page.item(r, c).text() for c in range(page.columnCount()))
                                         for r in range(page.rowCount())]
                # "getrennt" no longer exists as a state; buttons without a path.
                words = [text for _, text in items] + states + [text for row in values['sign_ins'] for text in row[3:]]
                if any('split' in text for text in words):
                    problems.append(f'{account.name}: “split” instead of “not connected”: {words}')
                from PySide6.QtWidgets import QAbstractButton
                paths = [button.text() for button in dialog.findChildren(QAbstractButton)
                         if button.isVisible() and '\\' in button.text()]
                if paths:
                    problems.append(f'{account.name}: path in the button: {paths}')
                # If connections of another account exist (home comparison of the window or the page), the list of
                # foreign servers must not be empty.
                page_owners = next((value for key, value in settings.storage_accounts.smb_owners.items()
                                    if key.rstrip('/') == account.dsm_url.rstrip('/')), {})
                known = {**page_owners, **(getattr(dialog, 'owners', None) or {})}
                connected = {server_of(row.remote) for row in rows if row.connected}
                others = sorted(server for server, owner in known.items()
                                if owner and owner != account.id and server in connected)
                values['connections_of_other_accounts'] = others
                if others and not foreign:
                    problems.append(f'{account.name}: foreign_server is empty although there are {len(others)}'
                                    ' connection(s) of another account')
                # Rule: no drive from a connection of another account.
                letters = {row.local.casefold() for row in rows if row.local and server_of(row.remote) in foreign}
                for path, text in items:
                    # Drive letters in the text, whatever the interface language.
                    if any(shown.casefold() in letters for shown in re.findall(r'\b[A-Za-z]:', text)):
                        problems.append(f'{account.name}: {path} shows {text} from a connection of another account')
                # No folder that comes only from a foreign connection.
                known_paths = getattr(tree, 'known_paths', None)
                if known_paths is not None:
                    foreign_only = sorted({'/' + '/'.join(row.remote.strip('\\').split('\\')[1:])
                                           for row in rows if server_of(row.remote) in foreign}
                                          - {path for path, _ in items if str(path).casefold() in known_paths})
                    stale = [path for path in foreign_only if any(str(item).casefold() == path.casefold() for item, _ in items)]
                    values['foreign_folders_in_tree'] = len(stale)
                    if stale:
                        problems.append(f'{account.name}: {len(stale)} folders from connections of another account in the tree')
                # Rule: tree and state do not contradict each other (chosen folder).
                current = tree.currentItem()
                if current is not None and states:
                    # States instead of German words (tree state role, status line state).
                    from .ui.nas_folder_tree import NasFolderTreeTexts
                    connected_tree = (current.text(1) not in ('–', NasFolderTreeTexts.tr("checking …"), '')
                                      and not current.text(1).endswith(NasFolderTreeTexts.tr("not connected")))
                    word = states[1] if kind is NetworkSharesDialog else states[0]
                    line = dialog.status if kind is NetworkSharesDialog else dialog.connection_state
                    connected_state = line.state in ('ready', 'warning') and (
                        kind is NetworkSharesDialog or line.state == 'ready')
                    if connected_tree != connected_state:
                        problems.append(f'{account.name}: tree “{current.text(1)}” contradicts “{word}”')
                # Rule: no text from ConfigurationError.
                for text in texts:
                    if any(message in text for message in internal):
                        problems.append(f'{account.name}: internal check message in the window: {text}')
                return values

            _wait(lambda: any(button.text() == label and button.isVisible()
                              for button in settings.findChildren(type(settings.network_shares_button))), 30,
                  f'Button “{label}” does not become visible on the storage locations page.')
            button = _button(settings, label)
            reachable, hit = _reachable(button)
            inspection = _ModalInspection(runner, kind, measure, 30)
            state = inspection.state
            state['button'] = f'{_describe(button)}; {hit}'
            if not reachable:
                inspection.stop()
                raise AssertionError(f'Button “{label}” cannot be clicked: {state["button"]}')
            received = state['events'] = []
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
            state['result']['click'] = f'{state["button"]}; angekommen: {", ".join(received) or "nothing"}'

            results.append(state['result'])
        finally:
            settings.reject()
            window.finish_settings(settings, settings.result())
            getattr(runner, 'surface_dialogs', set()).discard(settings)
            QApplication.processEvents()
    values = dict(window=which, accounts=results)
    if problems:
        raise AssertionError('; '.join(problems))
    return values


MAP_READY_SECONDS = 60
PLACE_SECONDS = 30  # search for a suitable checkbox under "Places"


def _screen_picture(runner, widget, name):
    """Picture through ``QScreen.grabWindow`` in the rectangle of the widget (WebView2 stays empty with
    ``widget.grab()``). Without a screen picture (offscreen) it falls back to ``widget.grab()``."""
    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QGuiApplication

    from .ui.latency import test_run_work

    number = getattr(getattr(runner, 'report', None), 'step_number', 0) or 0
    filename = f'{number:02d}-{name}.png'
    screen = widget.screen() or QGuiApplication.primaryScreen()
    origin = widget.mapToGlobal(QPoint(0, 0))
    area = screen.geometry() if screen is not None else None
    with test_run_work():
        pixmap = (screen.grabWindow(0, origin.x() - area.x(), origin.y() - area.y(), widget.width(), widget.height())
                  if screen is not None else None)
        source = 'screen'
        if pixmap is None or pixmap.isNull():
            pixmap, source = widget.grab(), 'widget'
        if not pixmap.save(str(runner.directory / filename)):
            raise OSError('The picture could not be saved.')
    return filename, source


def _map_labels(view):
    """Texts of emptyLabel and loadingLabel through JavaScript (only with a loaded map)."""
    view.web_labels = None
    view.run('photoMap.labels()', 'labels')
    try:
        _wait(lambda: view.web_labels is not None, 5, '')
    except AssertionError:
        return None
    return dict(view.web_labels)


def _click_link(link):
    """Real click on the text of a ``kit.Link`` (it reacts through ``linkActivated``, so only on the link text, not
    in the middle of a wide field)."""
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
    """Make the place checkboxes visible like a user: section "Photos" → group "Places" → collapsed places.

    Returns the state (without place names), so that a failure shows where the checkboxes are."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    from .ui.photo_filters import ensure_photo_groups

    section = panel.photos_section
    clicks = []
    if getattr(section, 'collapsible', False) and not section.expanded and section.toggle.isVisible():
        QTest.mouseClick(section.toggle, Qt.MouseButton.LeftButton)
        clicks.append('photos')
    # The groups are created when first expanded; for the report without a click (hidden).
    ensure_photo_groups(panel)
    QApplication.processEvents()
    place_group, places = panel.photo_facets['photo_places']
    body = places.parentWidget()
    if place_group.isVisible() and (not place_group.is_expanded() or not body.isVisible()):
        if place_group.arrow.isVisible():
            QTest.mouseClick(place_group.arrow, Qt.MouseButton.LeftButton)
        else:
            place_group.set_expanded(True)
        clicks.append('places')
    for key, row in list(places.rows.items()):
        if row.isVisible() and row.arrow.isVisible() and key not in places.expanded:
            QTest.mouseClick(row.arrow, Qt.MouseButton.LeftButton)
            clicks.append('place')
    QApplication.processEvents()
    config = getattr(panel.window(), 'config', None)
    return dict(photos_hidden=section.isHidden(), photos_open=bool(getattr(section, 'expanded', True)),
                places_group_visible=place_group.isVisible(), places_group_open=place_group.is_expanded(),
                places_content_visible=body.isVisible() if body is not None else None,
                places_setting=getattr(config, 'photos_show_places', None),
                places_counter=len(getattr(panel, 'photo_counts', {}).get('photo_places', {}) or {}),
                places_rows=len(places.rows), places_rows_visible=sum(row.isVisible() for row in places.rows.values()),
                clicks=clicks)


def _map_case(runner, view, panel, box, name, position, problems):
    """Set a tag checkbox by click, measure the map, clear the checkbox again."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from .search.result_filters import unlocated_photo

    window = runner.window
    box.ensurePolished()
    QTest.mouseClick(box, Qt.MouseButton.LeftButton, pos=box.rect().center())
    try:
        _wait(lambda: not window.filter_timer.isActive() and not view.timer.isActive(), 10,
              'The result filters or the map do not update.')
        wait_ms(200)
        hits = _visible_hits(window)
        located = sum(1 for hit in hits if _located(hit))
        unlocated = sum(1 for hit in hits if unlocated_photo(hit))
        origin = {}
        for hit in hits:
            if unlocated_photo(hit):
                key = 'photos' if hit.from_photos else 'file_search'
                origin[key] = origin.get(key, 0) + 1
        state = view.web_state_values()
        values = dict(tag_position=position, visible_results=len(hits), map_points=len(view.points),
                      without_place=view.without_location, photo_results=located + unlocated, without_place_origin=origin,
                      notice_no_photos_with_place=bool(state.get('empty')),
                      loading_display=list(view.progress), original_total=window._search_progress.original_total,
                      notices_map=_map_labels(view),
                      picture_sidebar=_picture(runner, panel, f'real-map-sidebar-{name}'))
        values['picture_map'], values['picture_source'] = _screen_picture(runner, view.surface, f'real-map-{name}')
        label = 'Place with located photos' if name == 'with_place' else 'Tag without a location'
        if len(view.points) + view.without_location != located + unlocated:
            problems.append(f'{label}: map points plus “without location” differ from the filtered photo results')
        loaded, total = view.progress
        if total is not None and total != loaded:
            problems.append(f'{label}: the loading indicator “{loaded} of {total}” does not use a real total')
        if values['notices_map'] is None:
            problems.append(f'{label}: the map does not report the texts of its hints')
        if name == 'without_place':
            # The map reports whether its hint is shown; its text follows the interface language.
            shown = (values['notices_map'] or {}).get('empty_shown') is True
            if view.points or not values['notice_no_photos_with_place'] or not view.without_location \
                    or not shown:
                problems.append(f'{label}: expected 0 points and the hint “No photos with a place …”')
            return values
        if not view.points:
            problems.append(f'{label}: no map points although results have a location')
            return values
        view.reply('events', [{'type': 'fit'}])
        view.bounds = None
        view.run('photoMap.bounds()', 'bounds')
        try:
            _wait(lambda: view.bounds is not None, 5, '')
        except AssertionError:
            problems.append(f'{label}: the map reports no visible area after “Show all”')
            return values
        south, west, north, east = view.bounds
        outside = [point for point in view.points
                   if not (south <= point['lat'] <= north and (point['lon'] - west) % 360 <= east - west)]
        values['outside_after_show_all'] = len(outside)
        if outside:
            problems.append(f'{label}: {len(outside)} points are outside the visible area after “Show all”')
        return values
    finally:
        if box.isChecked():
            QTest.mouseClick(box, Qt.MouseButton.LeftButton, pos=box.rect().center())
            _wait(lambda: not window.filter_timer.isActive() and not view.timer.isActive(), 10,
                  'The result filters cannot be reset.')


def map_step(runner, step):
    """``real_map``: search, map view, tag checkbox by click.

    Case "with_place": the first tag whose results have at least one photo with a place (red if there is none); map
    points plus "without place" = filtered photo results, after "Show all" every point lies in the visible part. Case
    "without_place" (if there is one): 0 points and the hint "No photos with a place …". Only with a loaded map; the
    loading indicator does not use ``original_total``. No tag names in the report.
    """
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    from .photos.metadata import PLACE_SEPARATOR

    window = runner.window
    flow = window.search_flow_part
    panel = window.filters
    initial = window.tiles.mode
    # The step once searched for five words because the field was not empty. So first close the list, clear the
    # field and the reported words (SearchField.clear, reset_words), then type; the searched text is in the report.
    field = window.search_input
    # If the search of the previous step is still running, the step checks exactly this way: new text in the field →
    # the button says "Search" (or "Update search"/"Search again") → a click searches for the new text. No waiting
    # for the previous search.
    running_before = flow.search_running()
    window.completer.popup().hide()
    field.clear()
    field.reset_words()
    field.setFocus()
    QTest.keyClicks(field, step['search'])
    if field.text() != step['search']:
        raise AssertionError(f'Search field not empty before the search: {field.text()!r} instead of '
                             f'{step["search"]!r}.')
    button = window.search_button
    if flow.search_running():
        # The caption follows the state ``dirty`` (250 ms after typing).
        _wait(lambda: window.search_bar.search_button_mode() != 'cancel', 2,
              lambda: f'Search running, text changed, but the button is still named “{button.text()}” after 2 s.')
    caption, loading_at_click = button.text(), flow.search_running()
    if window.search_bar.search_button_mode() not in {'search', 'update'}:
        raise AssertionError(f'Button before the click “{caption}” instead of “Search” (search was running: '
                             f'{loading_at_click}).')
    QTest.mouseClick(button, Qt.MouseButton.LeftButton)
    _wait(lambda: not flow.search_running(), 300, 'The search does not end.')
    active = window.search_state.active
    searched = dict(search_field=field.text(), searched=active.query.text if active is not None else None,
                    search_text=active.query.search_text if active is not None else None,
                    button=caption, previous_search_ran=running_before, loaded_while_click=loading_at_click,
                    canceled=bool(flow.search_progress.search_aborted))
    if searched['searched'] != step['search'] or searched['canceled']:
        raise AssertionError(f'The text from the plan was not searched: {searched}.')
    views = window.batch.views
    index = views.findData('map')
    if index < 0:
        return dict(**searched, skipped=True, reason='No map view available.')
    box = None
    with _Events({'photo_map_load'}) as loads:
        views.setCurrentIndex(index)
        QApplication.processEvents()
        view = window.tiles.photo_map
        # Measure only with a loaded map (photo_map_load "ready"), otherwise red.
        _wait(lambda: view.ready, MAP_READY_SECONDS,
              lambda: f'Map not loaded after {MAP_READY_SECONDS} s (photo_map_load: '
                      f'{", ".join(str(record.get("state")) for record in loads.records) or "no event"}; hint: “'
                      f'{view.notice.text()}”).')
    try:
        if panel.photos_section.isHidden():
            return dict(**searched, skipped=True, reason='No photos in the results.')
        panel.photos_section.set_expanded(True)
        group, choices = panel.photo_facets['photo_tags']
        if not group.is_expanded():
            QTest.mouseClick(group.arrow, Qt.MouseButton.LeftButton)
        try:
            _wait(lambda: any(box.isVisible() for box in choices.checkboxes.values()), 5, '')
        except AssertionError:
            pass
        # Take the tags from the result rows, not only from the 6 visible checkboxes; if the wanted tag is behind
        # "more", the step expands it by click (no tag names in the report).
        rows = _visible_hits(window)
        order = [key for key in (*choices.entries, *getattr(choices, '_remaining', ())) if key in choices.available]
        # Case "without place" through a tag, case "with place" through a checkbox under "Places".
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
                  'The tag checkbox does not appear even after “more”.')
        if without_location is not None:
            without_location = without_location[0], choices.checkboxes[without_location[1]]
        place_group, places = panel.photo_facets['photo_places']
        found = {}

        def place_with_location():
            # First open the section "Photos", the group "Places" and collapsed parent places by click, then check
            # the visible checkboxes (otherwise 0 places were checked).
            found['state'] = _reveal_places(panel)
            visible = [(key, row) for key, row in places.rows.items() if row.isVisible() and row.checkbox.isEnabled()]
            for position, (key, row) in enumerate(visible, 1):
                matching = [hit for hit in rows if any(place == key or place.startswith(key + PLACE_SEPARATOR)
                                                       for place in (hit.photo_places or ()))]
                if any(_located(hit) for hit in matching):
                    found['value'] = position, row.checkbox
                    return True
            found['checked'] = len(visible)
            return False

        _wait(place_with_location, PLACE_SECONDS,
              lambda: 'No checkbox under “Places” whose results contain a photo with a location ('
                      f'{found.get("checked", 0)} places checked, {PLACE_SECONDS} s; state: {found.get("state")};'
                      f' results with place names: {sum(bool(hit.photo_places) for hit in rows)}, of these with'
                      f' coordinates: {sum(bool(hit.photo_places) and _located(hit) for hit in rows)}; picture: '
                      f'{_picture(runner, panel, "real-map-places-missing")}).')
        with_location = found['value']
        cases = [('with_place', with_location)] + ([('without_place', without_location)] if without_location else [])
        values = dict(**searched, map_loaded=view.ready, tags_checked=len(order), places_checked=found.get('checked'),
                      places_state=found.get('state'),
                      further_expanded=bool(expanded), cases={})
        problems = []
        for name, (position, checkbox) in cases:
            box = checkbox
            values['cases'][name] = _map_case(runner, view, panel, checkbox, name, position, problems)
            box = None
        if without_location is None:
            values['cases']['without_place'] = 'no tag without a place in the results'
        if problems:
            raise AssertionError('; '.join(problems) + f': {values}')
        return values
    finally:
        if box is not None and box.isChecked():
            QTest.mouseClick(box, Qt.MouseButton.LeftButton, pos=box.rect().center())
            _wait(lambda: not window.filter_timer.isActive(), 10, 'The result filters cannot be reset.')
        window.set_result_view(initial, save=False)


def _route_languages(details):
    """Languages from ``route_details`` ("de-de=1.20 ms, fr-fr=0.40 ms")."""
    return [part.split('=')[0].strip() for part in str(details or '').split(',') if '=' in part]


def spelling_languages_step(runner, step):
    """``spellcheck_languages``: deselect a language in memory only, type a word; ``route_details`` of the check
    does not contain this language. Nothing is saved.

    ``de`` works too: for the duration of the step the other languages found are then the document languages, and
    their main language is checked instead of German."""
    from PySide6.QtTest import QTest

    from .search.document_languages import DocumentLanguages, base_code

    window = runner.window
    flow = window.search_flow_part
    runtime = flow.runtime
    dictionary = runtime.dictionary
    off = step['deselected'].casefold()
    word = step.get('word', 'Rechung')
    if dictionary is None or not runtime.config.spelling_enabled:
        raise AssertionError('The spelling check is off in the test run (dictionary missing or the setting “Spelling” is off).')
    if getattr(dictionary, 'background', False):
        _wait(lambda: dictionary.sources_ready, 120, 'The dictionaries do not finish loading.')
    previous = dictionary.document_languages
    found = sorted({language.split('-')[0] for language in
                    (getattr(dictionary, 'found_spelling', ()) or [item.language for item in dictionary.spelling])})
    languages = DocumentLanguages.of(dictionary)
    prepared = {base_code(item.language) for item in dictionary.spelling}
    chosen = tuple(code for code in sorted(prepared) if code != off and languages.selected(code))
    if not chosen:
        raise AssertionError(f'Without “{off}” no language with a dictionary is left (found: {", ".join(found) or "none"}).')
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

            _wait(done, 30, f'No spelling check ran for “{word}”.')
        window.search_input.clear()
    finally:
        dictionary.document_languages = previous
        flow.related.spelling_results().clear()
    checked = sorted({language for record in events.records for language in _route_languages(record.get('route_details'))})
    values = dict(deselected=off, languages=list(chosen), expected=main, found=found, checked=checked,
                  reasons=[record.get('reason') for record in events.records])
    if any(language.split('-')[0] == off for language in checked):
        raise AssertionError(f'The cleared language “{off}” was checked anyway: {values}')
    if not any(language.split('-')[0] == main for language in checked):
        raise AssertionError(f'“{main}” is missing in the check: {values}')
    return values
