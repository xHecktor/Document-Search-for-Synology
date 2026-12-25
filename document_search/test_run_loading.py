"""Loading and memory: step kinds ``loading`` and ``real_loading`` (plan 0530).

``loading`` works with a staged search service (``LoadingSearch``) that delivers invented results page by page, can
stop or fail at one point and for Drive runs through the real page loop ``DriveApi.search_pages`` with the real retry
``DriveRetry``. No request to the NAS, no traces in the user's settings: load step and memory limit apply only in
memory and are reset after the step. ``real_loading`` searches on the NAS (read-only).

The cases (``case``) are in ``CASES``; the values of each case go into the report.
"""
from __future__ import annotations

import gc
import re
import socket
import sys
import threading
import time
from contextlib import contextmanager
from dataclasses import replace
from types import SimpleNamespace

from . import diagnostics
from .test_run_real_way import _picture, _wait
from .test_run_wait import wait_ms

CASES = ('load_step_setting', 'load_step', 'cancel', 'no_scroll', 'sort_partial',
         'memory_setting', 'memory_limit', 'end_nas', 'migration', 'cancellation_connection',
         'footer_narrow', 'memory_measurement')
SORTINGS = {'relevance': 5, 'date': 4, 'name': 0, 'size': 3, 'type': 1}
BUTTONS = ('Nächste', 'Alle laden', 'Erneut versuchen')
SEARCH_TEXT = 'rechnung'
DRIVE_PAGE = 500
SETTLE_MS = 150
# Invented excerpt; three of them make about 3.4 KB per result (measured, ``result_memory``).
SNIPPET = ('Seite {page} · Die <em>Rechnung</em> {number} für die erfundene Bestellung wurde im Beispielordner '
           'abgelegt, geprüft und mit dem Vermerk „bezahlt“ versehen; Betrag, Datum und Empfänger sind frei '
           'erfunden und gehören zu keinem echten Vorgang.')


# Staged service -----------------------------------------------------------------------------------
class LoadingSearch:
    """Staged search service: ``hits`` invented results of the main search, ``terms`` results per similar term.
    ``hold_at`` stops the page from this offset on (until cancel or ``release``), ``fail_at`` makes it fail
    (``error``: "Code 1600" or timeout). ``drive_hits`` stages Drive through the real page loop; ``drive_fail_at``
    makes Drive fail from this offset on."""

    def __init__(self, real, *, hits=0, terms=None, snippets=1, hold_at=None, fail_at=None, error='',
                 repeats=0, drive_hits=0, drive_fail_at=None, name='Konto'):
        self.real = real
        self.hits = hits
        self.terms = {key.casefold(): value for key, value in (terms or {}).items()}
        self.snippets = snippets
        self.hold_at = hold_at
        self.fail_at = fail_at
        self.error = error
        self.repeats = repeats
        self.drive_hits = drive_hits
        self.drive_fail_at = drive_fail_at
        self.name = name
        self.lock = threading.Lock()
        self.requests = []
        self.failures = []
        self.drive_requests = []
        self.drive_retries = 0
        self.release = threading.Event()
        self.waiting = threading.Event()

    def __getattr__(self, name):
        from .test_run_round_0460g import NAS_REQUESTS

        if name in NAS_REQUESTS:
            raise AttributeError(name)
        return getattr(self.real, name)

    def indicate(self, query, event):
        from .search.counts import NativeCounts

        return NativeCounts(self.hits, 0, 0, 0, 0)

    def term_of(self, keyword):
        word = keyword.strip().strip('"').casefold()
        return word if word in self.terms else ''

    def hit(self, term, number):
        from .search.models import SearchHit

        label = term or SEARCH_TEXT
        name = f'{label.capitalize()} {number + 1:05d} – erfunden.pdf'
        path = f'/erfunden/{self.name}/{label}/{number % 40:02d}/{name}'
        snippets = tuple(SNIPPET.format(page=page + 1, number=number + 1) for page in range(self.snippets))
        return SearchHit(name, path, '', False, 'pdf', 1024 + number, f'2026-{number % 12 + 1:02d}-{number % 28 + 1:02d}',
                         doc_id=f'{self.name}-{label}-{number}', snippets=snippets, match_source='both')

    def search(self, keyword, mode, offset, event, *, size=None, query_id=None, query_serial=None, **options):
        from .errors import ApiError, TransportError, UserCancelled
        from .search.models import SearchPage
        from .search.service import SearchResults

        if options.get('probe_only'):
            return SearchResults(SearchPage((), 0, offset, 1), (), keyword, mode)
        term = self.term_of(keyword)
        total = self.terms[term] if term else self.hits
        with self.lock:
            self.requests.append(dict(word=term or SEARCH_TEXT, offset=offset, size=size, query_id=query_id,
                                      serial=query_serial))
        if not term and self.hold_at is not None and offset >= self.hold_at:
            self.waiting.set()
            while not self.release.is_set():
                if event is not None and event.is_set():
                    raise UserCancelled()
                self.release.wait(.02)
        if not term and self.fail_at is not None and offset >= self.fail_at:
            with self.lock:
                self.failures.append(offset)
            if '1600' in self.error:
                raise ApiError(1600)
            raise TransportError('Zeitüberschreitung bei der DSM-Abfrage (Timeout: 8 Sekunden).', kind='timeout')
        count = max(0, min(size or 100, total - offset))
        if not term and self.fail_at is not None:
            count = min(count, self.fail_at - offset)  # deliver up to this point, after that every page fails
        hits = tuple(self.hit(term, number) for number in range(offset, offset + count))
        return SearchResults(SearchPage(hits, total, offset, size or 100), (None,) * len(hits), keyword, mode)

    def drive_search(self, query, cancelled, *, directory=None, progress=None, stop=None):
        from .search.service import DriveRetry

        api = _StagedDrive(self, cancelled)
        retry = DriveRetry(api, cancelled)
        result = retry.run(lambda: api.search_pages(dict(limit=DRIVE_PAGE), method='list', progress=progress,
                                                    stop=stop))
        self.drive_retries = int(retry.used)
        return True, result, ()

    def drive_rows(self, hits):
        return tuple((hit, None) for hit in hits)


def _drive_api_class():
    from .drive.api import DriveApi

    class StagedDrive(DriveApi):
        """Real page loop (``search_pages``) with invented Drive pages instead of the NAS."""

        def __init__(self, stage, cancelled):
            super().__init__(SimpleNamespace(transport=SimpleNamespace(timeout=8)), cancelled)
            self.stage = stage

        def request(self, method, values, *, api=None, version=2):
            from .errors import TransportError

            offset, limit = values['offset'], values['limit']
            stage = self.stage
            with stage.lock:
                stage.drive_requests.append(offset)
            if stage.drive_fail_at is not None and offset >= stage.drive_fail_at:
                raise TransportError('Zeitüberschreitung bei der DSM-Abfrage (Timeout: 8 Sekunden).', kind='timeout')
            end = min(offset + limit, stage.drive_hits)
            return dict(items=[dict(file_id=f'drive-{number}', name=f'Geteilt {number + 1:05d}.pdf',
                                    display_path=f'/shared-with-me/Erfunden/Geteilt {number + 1:05d}.pdf',
                                    type='file', size=2048) for number in range(offset, end)])

    return StagedDrive


def _StagedDrive(stage, cancelled):
    return _drive_api_class()(stage, cancelled)


# Session ------------------------------------------------------------------------------------------
def _account(identifier, name):
    return SimpleNamespace(id=identifier, name=name, username='test_run', color='gray',
                           dsm_url='https://nas.test_run.invalid', account_disabled=False)


@contextmanager
def staged(runner, step, services):
    """Staged service (``services``: one service or two accounts), settings only in memory; everything is restored
    afterwards (text, sorting, window size, service, configuration)."""
    from .search.account_search import AccountSearch
    from .test_run_round_0460g import _restore_text, _stage_search, _unstage_search

    window = runner.window
    flow = window.search_flow_part
    runtime = flow.runtime
    field = window.search_input
    bar = window.search_bar
    history = flow.controls.search_history
    _wait(lambda: not flow.search_running(), 60, 'The search from the previous step is still running.')
    header = window.table.horizontalHeader()
    saved = dict(config=runtime.config, service=runtime.service, text=field.text(),
                 expand=bar.expand_check.isChecked(), size=window.size(),
                 sort=(window.proxy.inner.sortColumn(), header.sortIndicatorOrder()))
    first = services[0]
    try:
        history.add_query = lambda *args, **kwargs: None
        history.set_count = lambda *args, **kwargs: None
        runtime.config = replace(runtime.config, load_step=step.get('load_step', 0),
                                 result_memory_mb=step.get('result_memory_mb'), page_size=20, spelling_enabled=False,
                                 name_spellings=False, content_spellings=False, history_enabled=False,
                                 include_drive_shared='drive_results' in step)
        _stage_search(runtime, first)
        if len(services) > 1:
            accounts = AccountSearch(tuple((_account(f'account-{index}', service.name), service)
                                           for index, service in enumerate(services)))
            runtime.account_search = accounts
            runtime.prepare_account_search = lambda **_: setattr(runtime, 'account_search', accounts)
        if bar.expand_check.isChecked():
            bar.expand_check.setChecked(False)
        window.table.sortByColumn(-1, header.sortIndicatorOrder())
        # The invented results belong to invented accounts and have no file; a selected row must not load a preview.
        window.preview_timer.stop()
        window.preview_timer.blockSignals(True)
        yield window
    finally:
        window.preview_timer.stop()
        window.preview_timer.blockSignals(False)
        for service in services:
            service.release.set()
        for name in ('add_query', 'set_count'):
            history.__dict__.pop(name, None)
        flow.cancel_search()
        _wait(lambda: not flow.search_running(), 30, 'The staged search does not end.')
        runtime.account_search = None
        _unstage_search(runtime, saved['service'])
        runtime.config = saved['config']
        bar.expand_check.setChecked(saved['expand'])
        _restore_text(field, saved['text'])
        window.table.sortByColumn(*saved['sort'])
        window.resize(saved['size'])


def search(window, text=SEARCH_TEXT):
    window.search_input.setText(text)
    window.search_flow_part.start_search()


def settle(window, seconds=60, what='The staged search does not come to rest.'):
    """Wait until no page, count, Drive or term search is running any more (quiet for ``SETTLE_MS``)."""
    flow = window.search_flow_part
    quiet = [None]

    def calm():
        if flow.search_running() or flow.search_progress.loading or flow.related.single_inflight:
            quiet[0] = None
            return False
        quiet[0] = quiet[0] or time.monotonic()
        return time.monotonic() - quiet[0] >= SETTLE_MS / 1000

    _wait(calm, seconds, what)


def loaded(window, source=None):
    rows = window.model.rows
    if source == 'drive':
        return sum(hit.source == 'drive' for hit, _ in rows)
    return sum(hit.source != 'drive' for hit, _ in rows)


def main_search(window):
    """Results of the main search (without Drive and without results found through other spellings).

    The load step counts only these; spellings arrive as separate requests."""
    return sum(hit.source != 'drive' and not hit.spelling for hit, _ in window.model.rows)


def buttons(window):
    return [button.text() for button in (window.next_button, window.more_button) if button.isVisible()]


def footer(window):
    return window.load_state.text() if window.load_state.isVisible() else ''


def _load_command(text):
    if text.startswith("Nächste "):
        return "next"
    return {"Alle laden": "all", "Erneut versuchen": "retry"}[text]


def compare_buttons(problems, values, window, expected):
    shown = [widget.property("loadCommand") for widget in (window.next_button, window.more_button)
             if widget.isVisible()]
    values["buttons"] = buttons(window)
    if shown != [_load_command(text) for text in expected]:
        problems.append(f"Unexpected load buttons: {values['buttons']} instead of {expected}")


def compare_footer(problems, values, window, expected):
    values["footer"] = footer(window)
    shown = window.load_state.property("loadState") if window.load_state.isVisible() else ""
    if expected.startswith("unvollständig: Speichergrenze"):
        state = "memory"
    elif expected.startswith("unvollständig: die NAS"):
        state = "nas_end"
    else:
        state = {"Ladeschritt fertig": "step_complete", "Laden angehalten": "stopped", "": ""}[expected]
    if shown != state:
        problems.append(f"Unexpected load state: {values['footer']} instead of {expected}")


def click(window, text):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    button = next((button for button in (window.next_button, window.more_button)
                   if button.isVisible() and button.property("loadCommand") == _load_command(text)), None)
    if button is None:
        raise AssertionError(f'Button “{text}” is missing in the footer; visible: {buttons(window)}.')
    QTest.mouseClick(button, Qt.MouseButton.LeftButton)


def notice(window):
    label = window.search_flow_part.controls.filter_scope_notice
    if not label.isVisible():
        return None
    return re.sub(r'<[^>]+>', '', str(label.property('scope_text') or label.text())).strip()


def compare(problems, values, key, actual, expected):
    values[key] = actual
    if actual != expected:
        problems.append(f'{key}: {actual!r} instead of {expected!r}')


def finish(problems, values):
    if problems:
        error = AssertionError('; '.join(problems))
        error.values = values  # measured values also in a failed step
        raise error
    return values


def _keep_values(runner, error, **extra):
    """Values of a failed step into the report (``record_step`` after ``fail``)."""
    target = getattr(runner, 'extra', None)
    if isinstance(target, dict):
        target.update(getattr(error, 'values', {}), **extra)


# Steps --------------------------------------------------------------------------------------------
def load_step(runner, step):
    """``loading``: one case from ``CASES``."""
    case = step['case']
    handler = {'load_step_setting': setting_case, 'load_step': step_case, 'cancel': cancel_case,
               'no_scroll': scroll_case, 'sort_partial': sort_case,
               'memory_setting': memory_setting_case, 'memory_limit': memory_limit_case,
               'end_nas': nas_end_case, 'migration': migration_case, 'cancellation_connection': connection_case,
               'footer_narrow': narrow_case, 'memory_measurement': measurement_case}[case]
    try:
        values = handler(runner, step)
    except AssertionError as error:
        _keep_values(runner, error, case=case)
        raise
    values['case'] = case
    return values


def _stage(runner, step, **options):
    window = runner.window
    real = window.search_flow_part.runtime.service
    return LoadingSearch(real, hits=step.get('results', 0), terms=step.get('terms'),
                         snippets=step.get('snippets_per_result', 1), drive_hits=step.get('drive_results', 0),
                         **options)


@contextmanager
def _settings_dialog(runner, config):
    """Settings for one step; registered with the test run (no "unexpected dialog window"), afterwards closed by the
    step itself, which waits until the window is closed and deleted."""
    from PySide6.QtCore import QCoreApplication, QEvent
    from shiboken6 import isValid

    from .ui.dialogs import SettingsDialog

    dialog = SettingsDialog(config, parent=runner.window)
    dialog.tabs.set_page('search')
    known = getattr(runner, 'surface_dialogs', None)
    if known is not None:
        known.add(dialog)
    try:
        yield dialog
    finally:
        dialog.reject()
        dialog.close()
        dialog.deleteLater()
        ends = time.monotonic() + 5
        while isValid(dialog) and time.monotonic() < ends:
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            wait_ms(10)
        if known is not None:
            known.discard(dialog)
        if isValid(dialog) and dialog.isVisible():
            raise AssertionError('The settings do not close.')


def _form_rows(dialog, title):
    from .ui.kit import Form, Section

    section = next((section for section in dialog.findChildren(Section) if section.title_label.text() == title), None)
    if section is None:
        raise AssertionError(f'Section “{title}” is missing in the settings.')
    rows = [row.label.text() for form in section.findChildren(Form) for row in form.rows]
    return section, rows


def setting_case(runner, step):
    """Rows in Settings › Search › Performance, default 0."""
    from PySide6.QtWidgets import QApplication, QLabel

    from .config.settings import Config

    problems, values = [], {}
    window = runner.window
    compare(problems, values, 'load_step_default', Config().load_step, step.get('load_step_default', 0))
    with _settings_dialog(runner, window.config) as dialog:
        from .ui.settings_search import SettingsSearchTexts

        section, rows = _form_rows(dialog, SettingsSearchTexts.tr('Performance'))
        if 'rows_performance' in step:
            compare(problems, values, 'rows_performance', rows, step['rows_performance'])
        texts = {label.text() for label in dialog.findChildren(QLabel)}
        left = [text for text in step.get('no_longer', ()) if any(text in shown for shown in texts)]
        compare(problems, values, 'still_present', left, [])
        if step.get('picture'):
            section.set_expanded(True)
            dialog.resize(1000, 640)
            dialog.show()
            QApplication.processEvents()
            values['picture'] = _picture(runner, dialog, 'loading-setting')
    values['dialog_closed'] = True
    return finish(problems, values)


def step_case(runner, step):
    """Load step, pages, footer, "Next N", "Load all", terms, accounts, Drive."""
    problems, values = [], {}
    if 'accounts' in step:
        stages = [_stage(runner, dict(step, results=count), name=name) for name, count in step['accounts'].items()]
    else:
        stages = [_stage(runner, step)]
    with staged(runner, step, stages) as window:
        search(window)
        settle(window)
        if 'terms' in step:
            term = next(iter(step['terms']))
            window.search_flow_part.related.search_related_term(SEARCH_TEXT, term)
            settle(window)
            rows = [hit for hit, _ in window.model.rows if getattr(hit, 'variant_text', '') or
                    term in hit.share_path]
            values['term_loaded'] = len(rows)
            started = 0 < len(rows) < step['terms'][term]
            if 'term_started' in step:
                compare(problems, values, 'term_started', started, step['term_started'])
        before = [dict(request) for stage in stages for request in stage.requests]
        if 'pages' in step:
            compare(problems, values, 'pages', [request['size'] for request in before], step['pages'])
        # With a click but without ``loaded_afterwards``, ``loaded`` stands for the state after the click; before it
        # the load step applies.
        after_key = 'loaded' if 'click' in step and 'loaded_afterwards' not in step else 'loaded_afterwards'
        if after_key == 'loaded':
            compare(problems, values, 'loaded_before', loaded(window), step['load_step'])
        elif 'loaded' in step:
            compare(problems, values, 'loaded', loaded(window), step['loaded'])
        if 'drive_results' in step:
            compare(problems, values, 'drive_loaded', loaded(window, 'drive'), step['drive_loaded'])
        if 'click' in step:
            values['buttons_before'] = buttons(window)
            click(window, step['click'])
            settle(window, 120)
            compare(problems, values, after_key, loaded(window), step[after_key])
            if step.get('same_query_id'):
                after = [request for stage in stages for request in stage.requests][len(before):]
                ids = {request['query_id'] for request in before + after if request['word'] == SEARCH_TEXT}
                serials = [request['serial'] for request in before + after if request['word'] == SEARCH_TEXT]
                values.update(query_ids=len(ids), serials_rise=serials == sorted(serials) and
                              len(set(serials)) == len(serials), requested_after_click=len(after))
                if len(ids) != 1 or not values['serials_rise'] or not after:
                    problems.append(f'Continued with another query_id or without a new page: {values}')
                values['first_request_after_click'] = after[0]['offset'] if after else None
                if after and after[0]['offset'] != step.get('load_step'):
                    problems.append(f'“Next” continues at {after[0]["offset"]} instead of {step.get("load_step")}.')
        if 'footer' in step:
            compare_footer(problems, values, window, step['footer'])
        if 'buttons' in step:
            compare_buttons(problems, values, window, step['buttons'])
        values['requests'] = sum(len(stage.requests) for stage in stages)
        if step.get('picture'):
            values['picture'] = _picture(runner, window, 'loading-load-step')
    return finish(problems, values)


def cancel_case(runner, step):
    """"Cancel" stops ("Loading stopped"); temporary error: "Retry"."""
    problems, values = [], {}
    if 'error_temporary' in step:
        stage = _stage(runner, step, fail_at=20, error=step['error_temporary'])
    else:
        stage = _stage(runner, step, hold_at=step['cancel_after'])
    with staged(runner, step, [stage]) as window:
        search(window)
        if 'cancel_after' in step:
            _wait(lambda: stage.waiting.is_set() and loaded(window) >= step['cancel_after'], 60,
                  lambda: f'The staged search does not stop at {step["cancel_after"]} ({loaded(window)}).')
            wait_ms(50)
            window.cancel_button.trigger()
        settle(window)
        values['loaded'] = loaded(window)
        if 'footer' in step:
            compare_footer(problems, values, window, step['footer'])
        compare_buttons(problems, values, window, step['buttons'])
    return finish(problems, values)


def scroll_case(runner, step):
    """Scrolling to the end of the list loads nothing more."""
    problems, values = [], {}
    stage = _stage(runner, step)
    with staged(runner, step, [stage]) as window:
        search(window)
        settle(window)
        before = len(stage.requests)
        if step.get('scroll_to_end'):
            bar = window.table.verticalScrollBar()
            for _ in range(3):
                bar.setValue(bar.maximum())
                wait_ms(150)
        settle(window)
        compare(problems, values, 'loaded', loaded(window), step['loaded'])
        compare(problems, values, 'new_requests', len(stage.requests) - before, 0)
    return finish(problems, values)


def sort_case(runner, step):
    """Hint "Sorted: … of … results. Load all"; sorting again loads nothing more."""
    from PySide6.QtCore import Qt

    problems, values = [], {}
    stage = _stage(runner, step)
    with staged(runner, step, [stage]) as window:
        search(window)
        settle(window)
        before = len(stage.requests)
        column = SORTINGS[step['sorting']]
        window.table.sortByColumn(column if column != 5 else -1, Qt.SortOrder.DescendingOrder)
        wait_ms(SETTLE_MS)
        settle(window)
        values["notice"] = notice(window)
        scope = window.search_flow_part.controls.filter_scope_notice.property("scopeState")
        expected = step["notice"]
        if expected is None:
            if scope is not None:
                problems.append(f"Unexpected hint: {values['notice']}")
        else:
            counts = re.findall(r"\d[\d.]*", expected)
            planned = ("sorted", *(int(value.replace(".", "")) for value in counts))
            if tuple(scope or ()) != planned:
                problems.append(f"Sorting scope: {values['notice']} instead of {expected}")
        compare(problems, values, 'new_requests', len(stage.requests) - before, 0)
        if 'loaded' in step:
            compare(problems, values, 'loaded', loaded(window), step['loaded'])
        if step.get('picture'):
            values['picture'] = _picture(runner, window, 'loading-sort')
    return finish(problems, values)


def memory_setting_case(runner, step):
    """Default 25 % of the memory (at least 512 MB), "enough for about N results"."""
    from unittest.mock import patch

    from PySide6.QtTest import QTest

    from .ocr import capacity
    from .ui.settings_search import chosen_memory

    problems, values = [], {}
    window = runner.window
    cores = capacity.specs()[0]
    with patch.object(capacity, 'specs', lambda **_: (cores, step['memory_mb'])):
        with _settings_dialog(runner, replace(window.config, result_memory_mb=None)) as dialog:
            field = dialog.result_memory_mb
            compare(problems, values, 'standard_mb', field.limit(), step['standard_mb'])
            if 'display' in step:
                compare(problems, values, 'display', dialog.result_memory_hits.text(), step['display'])
            compare(problems, values, 'chosen_without_input', chosen_memory(dialog), None)
            if 'input_mb' in step:
                edit = field.lineEdit()
                edit.selectAll()
                QTest.keyClicks(edit, str(step['input_mb']))
                wait_ms(0)
                compare(problems, values, 'display_afterwards', dialog.result_memory_hits.text(), step['display_afterwards'])
                compare(problems, values, 'chosen', chosen_memory(dialog), step['input_mb'])
    return finish(problems, values)


def memory_limit_case(runner, step):
    """Memory limit reached → loading stops, footer, no buttons; the same for Drive."""
    problems, values = [], {}
    stage = _stage(runner, step)
    with staged(runner, step, [stage]) as window:
        search(window)
        settle(window, 120)
        memory = window.search_flow_part.search_progress.memory
        values.update(estimated_bytes=memory.used, limit_bytes=memory.limit_bytes)
        if 'loaded_max' in step:
            values['loaded'] = loaded(window)
            if values['loaded'] > step['loaded_max']:
                problems.append(f'{values["loaded"]} results loaded instead of at most {step["loaded_max"]}.')
            compare_footer(problems, values, window, step['footer'])
            compare_buttons(problems, values, window, step['buttons'])
        if 'drive_loaded_max' in step:
            values['drive_loaded'] = loaded(window, 'drive')
            values['drive_status'] = window.drive.status
            if values['drive_loaded'] > step['drive_loaded_max']:
                problems.append(f'Drive: {values["drive_loaded"]} instead of at most '
                                f'{step["drive_loaded_max"]}.')
            if window.drive.end_reason != 'memory':
                problems.append(f'Drive status without the memory limit: {window.drive.status!r}')
    return finish(problems, values)


def nas_end_case(runner, step):
    """If a page fails after the existing retry, loading from this source ends."""
    problems, values = [], {}
    if 'drive_results' in step:
        stage = _stage(runner, step, drive_fail_at=step['drive_fails_from'])
    else:
        stage = _stage(runner, step, fail_at=step['page_fails_from'], error=step.get('error', ''),
                       repeats=step.get('repetitions', 0))
    with staged(runner, step, [stage]) as window:
        search(window)
        settle(window, 180)
        if 'drive_results' in step:
            values['drive_loaded'] = loaded(window, 'drive')
            values["drive_footer"] = window.drive.status
            if window.drive.end_reason != "nas_end":
                problems.append(f"Drive request state: {window.drive.status}")
            compare(problems, values, 'drive_repetitions', stage.drive_retries, step.get('drive_repetitions', 1))
        else:
            values['loaded'] = loaded(window)
            # The existing retry (Universal Search 2, 5, 10 s) is in the real service; the staged service fails once
            # per request of the app. After that the app no longer asks at this point.
            compare(problems, values, 'requests_at_the_position', len(stage.failures), 1)
            values['repetitions_in_service'] = step.get('repetitions', 0)
            if 'footer' in step:
                compare_footer(problems, values, window, step['footer'])
            compare_buttons(problems, values, window, step['buttons'])
        if step.get('picture'):
            values['picture'] = _picture(runner, window, 'loading-end-nas')
    return finish(problems, values)


def migration_case(runner, step):
    """Taking over ``preload_results`` → load step; ``cache_limit`` and ``drive_max_hits`` are dropped."""
    from .config.settings import Config

    problems, values = [], {}
    config = Config.from_settings(dict(step['old']))
    compare(problems, values, 'load_step', config.load_step, step['new']['load_step'])
    written = config.to_settings()
    kept = [key for key in step.get('not_taken_over', ()) if key in written or hasattr(config, key)]
    compare(problems, values, 'taken', kept, [])
    return finish(problems, values)


class SilentServer:
    """Local server that accepts connections and never answers (no NAS)."""

    def __init__(self, hold_s):
        self.socket = socket.socket()
        self.socket.bind(('127.0.0.1', 0))
        self.socket.listen(8)
        self.socket.settimeout(.1)
        self.connections = []
        self.hold_s = hold_s
        self.stopped = threading.Event()
        self.thread = threading.Thread(target=self.run, name='test-run-silent-server', daemon=True)
        self.thread.start()

    @property
    def url(self):
        return f'https://127.0.0.1:{self.socket.getsockname()[1]}'

    def run(self):
        ends = time.monotonic() + self.hold_s
        while not self.stopped.is_set() and time.monotonic() < ends:
            try:
                connection, _ = self.socket.accept()
            except OSError:
                continue
            self.connections.append(connection)
        self.close()

    def close(self):
        self.stopped.set()
        for connection in self.connections:
            connection.close()
        self.socket.close()


def connection_case(runner, step):
    """Cancel closes the connection; closing the app does not wait for reads."""
    from .api.transport import HttpsTransport, nas_request_slots

    problems, values = [], {}
    server = SilentServer(step['request_duration_ms'] / 1000)
    try:
        transport = HttpsTransport(server.url, timeout=30)
        if step.get('close'):
            return close_case(runner, step, transport, server)
        cancelled = threading.Event()
        outcome = {}

        def read():
            try:
                with transport.response({'api': 'SYNO.test run.Stumm'}, cancelled=cancelled) as response:
                    response.read()
                outcome['result'] = 'Antwort'
            except Exception as error:  # the kind of result goes into the report
                outcome['result'] = type(error).__name__
            outcome['end'] = time.monotonic()

        thread = threading.Thread(target=read, name='test-run-cancel-request', daemon=True)
        thread.start()
        _wait(lambda: server.connections, 5, 'The request does not reach the local server.')
        wait_ms(max(0, step.get('cancel_after_ms', 500) - 50))
        aborted = time.monotonic()
        cancelled.set()
        _wait(lambda: 'end' in outcome, step['request_duration_ms'] / 1000 + 5, 'The request does not end.')
        values['back_ms'] = round((outcome['end'] - aborted) * 1000, 1)
        if values['back_ms'] > step.get('back_max_ms', 300):
            problems.append(f'Back after {values["back_ms"]} ms instead of at most {step["back_max_ms"]} ms.')
        compare(problems, values, 'result', outcome['result'], step.get('result', 'UserCancelled'))
        if 'room_free' in step:
            compare(problems, values, 'room_free', nas_request_slots(transport.base_url).snapshot()[0] == 0,
                    step['room_free'])
    finally:
        server.close()
    return finish(problems, values)


class _StandInService:
    """Service of the stand-in window: ``close_session`` signs it out and closes it (here without effect)."""

    def logout(self):
        pass

    def close(self):
        pass


def close_case(runner, step, transport, server):
    """Closing with a hanging read: ``CloseCoordinator`` with a stand-in window (the test-run window stays open);
    measured until "ready to close", a hard exit is only recorded."""
    from PySide6.QtCore import QRunnable, QThreadPool
    from PySide6.QtWidgets import QWidget

    from .ui.close_coordinator import CloseCoordinator

    problems, values = [], {}
    stand_in = QWidget()
    stand_in.transfers = SimpleNamespace(manager=SimpleNamespace(busy=False))
    stand_in.service = _StandInService()  # hashable like a real service
    stand_in.config = SimpleNamespace(logout_on_exit=False)
    stand_in.demo = True
    stand_in._runtime = None
    pool = QThreadPool(stand_in)
    outcome = {}

    class Read(QRunnable):
        def run(self):
            try:
                with transport.response({'api': 'SYNO.test run.Stumm'}) as response:
                    response.read()
                outcome['result'] = 'Antwort'
            except Exception as error:
                outcome['result'] = type(error).__name__

    exits, steps = [], []

    def listen(record):
        if record.get('event') in ('close_step', 'ui_exception'):
            steps.append(record)

    pool.start(Read())
    _wait(lambda: server.connections, 5, 'The request does not reach the local server.')
    wait_ms(100)
    started = time.monotonic()
    coordinator = CloseCoordinator(stand_in, (pool,), office_stop=lambda: None, exit_process=exits.append)
    diagnostics.add_listener(listen)
    try:
        coordinator.start()
        _wait(lambda: getattr(stand_in, '_close_ready', False) or exits, 10, 'Closing does not end.')
        values['ended_ms'] = round((time.monotonic() - started) * 1000, 1)
        values['result'] = outcome.get('result', 'läuft')
        values['steps'] = [f"{row.get('step', row['event'])}: {row.get('outcome', row.get('exception'))}"
                              for row in list(steps)]
        if values['ended_ms'] > step['ended_max_ms']:
            problems.append(f'Ended after {values["ended_ms"]} ms instead of at most {step["ended_max_ms"]} ms.')
        compare(problems, values, 'killed', bool(exits), step.get('killed', False))
        # The read ends canceled, no step fails.
        compare(problems, values, 'result', values['result'], 'UserCancelled')
        failed = [row for row in steps if row.get('outcome') == 'error' or row['event'] == 'ui_exception']
        if failed:
            problems.append(f'Step failed while closing: {values["steps"]}.')
    finally:
        diagnostics.remove_listener(listen)
        coordinator.cancel_watchdogs()
        pool.waitForDone(2000)
        stand_in.deleteLater()
    return finish(problems, values)


def gap_before_downloads(window):
    """Distance in px from the right edge of the last visible element before "Downloads" to "Downloads" (hidden
    elements keep no space; at most ``tokens.SPACE_M``)."""
    from PySide6.QtCore import QPoint

    footer = window.status_footer
    downloads = window.transfers.button
    left = downloads.mapTo(footer, QPoint(0, 0)).x()
    before = (window.result_status.details_button, window.progress, window.load_state, window.next_button,
              window.more_button, window.files.show_folder)
    rights = [widget.mapTo(footer, QPoint(widget.width(), 0)).x() for widget in before
              if widget.isVisible() and widget.mapTo(footer, QPoint(0, 0)).x() < left]
    return left - max(rights) if rights else None


def narrow_case(runner, step):
    """Footer at 900 px: buttons visible and complete, no overlap."""
    problems, values = [], {}
    stage = _stage(runner, step)
    with staged(runner, step, [stage]) as window:
        window.resize(step['window_width'], max(window.height(), 600))
        wait_ms(50)
        search(window)
        settle(window)
        wait_ms(50)
        values['window_width'] = window.width()
        visible = [widget for widget in (window.result_status.summary, window.result_status.details_button,
                                         window.progress, window.load_state, window.next_button,
                                         window.more_button, window.files.show_folder,
                                         window.transfers.button, window.network_location.button,
                                         window.account_controls.button) if widget.isVisible()]
        boxes = [(widget, widget.rect().translated(widget.mapTo(window, widget.rect().topLeft()))) for widget in visible]
        overlaps = [(type(a).__name__ + ':' + a.objectName(), type(b).__name__ + ':' + b.objectName())
                    for index, (a, box) in enumerate(boxes) for b, other in boxes[index + 1:]
                    if box.intersects(other)]
        if 'overlap' in step:
            compare(problems, values, 'overlap', bool(overlaps), step['overlap'])
            values['overlaps'] = overlaps
        shown = buttons(window)
        if 'buttons_visible' in step:
            compare(problems, values, 'buttons_visible', len(shown) == 2, step['buttons_visible'])
        cut = [button.text() for button in (window.next_button, window.more_button)
               if button.isVisible() and button.width() < button.sizeHint().width()]
        compare(problems, values, 'buttons_clipped', cut, [])
        right = window.statusBar().mapTo(window, window.statusBar().rect().topRight()).x()
        outside = [widget.objectName() or type(widget).__name__ for widget, box in boxes if box.right() > right]
        compare(problems, values, 'outside', outside, [])
        values.update(buttons=shown, footer=footer(window), footer_shortened=window.load_state.is_elided())
        from .ui.kit import tokens

        gap = gap_before_downloads(window)
        values['gap_before_downloads'] = gap
        if gap is not None and gap > tokens.SPACE_M:
            problems.append(f'Gap before “Downloads”: {gap} px (at most {tokens.SPACE_M})')
        if step.get('picture'):
            values['picture'] = _picture(runner, window, 'loading-footer-narrow')
    return finish(problems, values)


def process_memory():
    """Process memory in use in bytes (Windows: private bytes; Linux: RSS; otherwise the peak value)."""
    if sys.platform == 'win32':
        import ctypes
        from ctypes import wintypes

        class Counters(ctypes.Structure):
            _fields_ = [('cb', wintypes.DWORD), ('PageFaultCount', wintypes.DWORD),
                        ('PeakWorkingSetSize', ctypes.c_size_t), ('WorkingSetSize', ctypes.c_size_t),
                        ('QuotaPeakPagedPoolUsage', ctypes.c_size_t), ('QuotaPagedPoolUsage', ctypes.c_size_t),
                        ('QuotaPeakNonPagedPoolUsage', ctypes.c_size_t), ('QuotaNonPagedPoolUsage', ctypes.c_size_t),
                        ('PagefileUsage', ctypes.c_size_t), ('PeakPagefileUsage', ctypes.c_size_t),
                        ('PrivateUsage', ctypes.c_size_t)]

        counters = Counters()
        counters.cb = ctypes.sizeof(Counters)
        # Set the return and argument types; without them the pseudo handle (-1) of ``GetCurrentProcess`` is passed
        # as a 32-bit number. ``K32…`` is in kernel32 (Windows 7 or later).
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        kernel.GetCurrentProcess.argtypes = []
        query = getattr(kernel, 'K32GetProcessMemoryInfo', None) or ctypes.WinDLL('psapi').GetProcessMemoryInfo
        query.restype = wintypes.BOOL
        query.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
        if not query(kernel.GetCurrentProcess(), ctypes.byref(counters), counters.cb):
            raise OSError(f'GetProcessMemoryInfo failed (error {ctypes.get_last_error()}).')
        return int(counters.PrivateUsage)
    try:
        with open('/proc/self/status', encoding='ascii') as status:
            for line in status:
                if line.startswith('VmRSS:'):
                    return int(line.split()[1]) * 1024
    except OSError:
        pass
    import resource

    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return int(peak if sys.platform == 'darwin' else peak * 1024)


def measure_child(hits, snippets):
    """``main.py --memory-measurement N S``: fresh process with the main window (no display, staged service, settings
    in a temporary folder); loads N invented results with S excerpts each and writes the growth of the process
    memory and the estimate as JSON. A fresh process, because freed memory of earlier steps would otherwise be
    reused and make the growth look smaller."""
    import json
    import os
    from pathlib import Path

    try:
        values = _measure(hits, snippets)
    except BaseException as error:  # noqa: BLE001 - kind and place go into the report of the test run
        import traceback

        frames = ';'.join(f'{Path(frame.filename).name}:{frame.name}:{frame.lineno}'
                          for frame in traceback.extract_tb(error.__traceback__)[-6:])
        os.write(1, (json.dumps({'error': type(error).__name__, 'place': frames}) + '\n').encode('ascii'))
        return 1
    # Without closing (``CloseCoordinator``): the measuring process ends at once, the temporary folder is deleted.
    os.write(1, (json.dumps(values) + '\n').encode('ascii'))
    return 0


def _measure(hits, snippets):
    import tempfile
    from pathlib import Path

    from PySide6.QtWidgets import QApplication

    from .config.settings import Config, SettingsStore
    from .search.result_memory import estimate_rows
    from .ui.demo import DemoService
    from .ui.main_window import MainWindow

    app = QApplication.instance() or QApplication(['memory-measurement'])
    config = Config(page_size=20, load_step=0, history_enabled=False, spelling_enabled=False,
                    name_spellings=False, content_spellings=False, include_drive_shared=False,
                    result_memory_mb=1024 * 1024)
    with tempfile.TemporaryDirectory(prefix='memory-measurement-', ignore_cleanup_errors=True) as folder:
        service = LoadingSearch(DemoService(config), hits=hits, snippets=snippets)
        window = MainWindow(config, SettingsStore(Path(folder) / 'settings.json'), service=service,
                            service_factory=DemoService, demo=True)
        _wait(lambda: not window.jobs, 30, 'The measuring window does not come to rest.')
        wait_ms(200)
        gc.collect()
        before = process_memory()
        started = time.monotonic()
        search(window)
        settle(window, 600)
        gc.collect()
        grown = process_memory() - before
        values = dict(results=loaded(window), growth_bytes=grown, estimate_bytes=estimate_rows(window.model.rows),
                      duration_s=round(time.monotonic() - started, 1))
        window.search_flow_part.cancel_search()
        window.hide()
    app.processEvents()
    return values


def measurement_case(runner, step):
    """Growth of the process memory while loading N results against the estimate."""
    import json
    import subprocess

    from . import console_process
    from .test_run_splash import main_command

    problems = []
    completed = console_process.run(
        main_command('--memory-measurement', str(step['results']), str(step.get('snippets_per_result', 3))),
        purpose='memory_measurement', stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        encoding='utf-8', errors='replace', timeout=600)
    # Output of the measuring process (the last 20 lines each) belongs to the measured values.
    lines = (completed.stdout or '').strip().splitlines()
    result = {}
    if lines:
        try:
            result = json.loads(lines[-1])
        except ValueError:
            result = {}
    if completed.returncode or 'results' not in result:
        values = dict(returned=completed.returncode, stdout=lines[-20:],
                      stderr=(completed.stderr or '').strip().splitlines()[-20:], **result)
        problems.append(f'The measuring process ends with {completed.returncode}'
                        + (f' ({result["error"]} at {result.get("place")})' if 'error' in result else '') + '.')
        return finish(problems, values)
    values = result
    hits, grown, estimate = values['results'], values['growth_bytes'], values['estimate_bytes']
    values.update(growth_per_result=round(grown / max(1, hits)), estimate_per_result=round(estimate / max(1, hits)))
    compare(problems, values, 'loaded', hits, step['results'])
    factor = step.get('deviation_max_factor', 2)
    ratio = max(grown, 1) / max(estimate, 1)
    values['ratio'] = round(ratio, 2)
    if not 1 / factor <= ratio <= factor:
        problems.append(f'Growth of {grown} bytes and estimate of {estimate} bytes differ by more than a factor of '
                        f'{factor}.')
    return finish(problems, values)


# real_loading ---------------------------------------------------------------------------------------
def real_step(runner, step):
    """``real_loading``: on the NAS (read-only), load step only in memory; reset afterwards."""
    from PySide6.QtCore import Qt

    from .test_run_round_0460g import _restore_text

    problems, values = [], {}
    window = runner.window
    flow = window.search_flow_part
    runtime = flow.runtime
    _wait(lambda: not flow.search_running(), 60, 'The search from the previous step is still running.')
    header = window.table.horizontalHeader()
    saved = dict(config=runtime.config, text=window.search_input.text(),
                 sort=(window.proxy.inner.sortColumn(), header.sortIndicatorOrder()))
    try:
        runtime.config = replace(runtime.config, load_step=step['load_step'])
        window.table.sortByColumn(-1, header.sortIndicatorOrder())
        search(window, step['type'])
        settle(window, 900, 'The search at the NAS does not come to rest.')
        progress = flow.search_progress
        values.update(loaded=loaded(window), loaded_main_search=main_search(window), buttons=buttons(window),
                      footer=footer(window))
        if 'expected_loaded' in step:
            compare(problems, values, 'loaded_main_search', main_search(window), step['expected_loaded'])
        if step.get('without_stop'):
            compare(problems, values, 'halted', progress.step_done, False)
        steps = []
        for text in step.get('clicks', ()):
            click(window, text)
            settle(window, 900, f'After “{text}” the search does not come to rest.')
            steps.append(dict(click=text, loaded=loaded(window), loaded_main_search=main_search(window),
                              buttons=buttons(window), footer=footer(window)))
        if steps:
            values['clicks'] = steps
            first = step['clicks'][0]
            if (first.startswith('Nächste') and steps[0]['buttons']
                    and steps[0]['loaded_main_search'] != 2 * step['load_step']):
                problems.append(f'“{first}” loads up to {steps[0]["loaded_main_search"]} instead of '
                                f'{2 * step["load_step"]} in the main search.')
            if step['clicks'][-1] == 'Alle laden' and steps[-1]['buttons']:
                problems.append(f'Buttons remain after “Load all”: {steps[-1]["buttons"]}.')
        if 'sorting_afterwards' in step:
            before = len(window.model.rows)
            column = SORTINGS[step['sorting_afterwards']]
            window.table.sortByColumn(column if column != 5 else -1, Qt.SortOrder.DescendingOrder)
            settle(window, 60)
            values.update(notice=notice(window), loaded_later=len(window.model.rows) - before)
            if values['loaded_later']:
                problems.append(f'Sorting loaded {values["loaded_later"]} more results.')
        if step.get('picture'):
            values['picture'] = _picture(runner, window, 'real-loading')
    except AssertionError as error:
        _keep_values(runner, error, **values)
        raise
    finally:
        flow.cancel_search()
        runtime.config = saved['config']
        _restore_text(window.search_input, saved['text'])
        window.table.sortByColumn(*saved['sort'])
    try:
        return finish(problems, values)
    except AssertionError as error:
        _keep_values(runner, error)
        raise
