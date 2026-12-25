"""Test-run steps for a canceled search, sorting, the assignment hint and empty sections (plan 0620, synthetic).

For the duration of the measurement the steps replace the search service of the window with generated answers (no NAS
calls, no real names) and afterwards restore service, settings, sorting and list. Used as by hand: search button,
click on the column header.
"""
from contextlib import contextmanager
from time import monotonic

from .test_run_addendum_n import _FakeService, _synthetic_search, _wait


class _RowsService(_FakeService):
    """Universal Search with fixed results; ``hold`` keeps the first page until it is canceled."""

    def __init__(self, original, *, hits=(), hold=False, **options):
        super().__init__(original, **options)
        self.hits = tuple(hits)
        self.hold = hold
        self.started = False

    def search(self, keyword, mode, offset, event, **_options):
        from .search.models import SearchPage
        from .search.service import SearchResults

        self.searches += 1
        self.started = True
        deadline = monotonic() + 10
        while self.hold and not event.is_set() and monotonic() < deadline:
            event.wait(0.01)
        rows = self.hits if offset == 0 else ()
        return SearchResults(SearchPage(rows, len(self.hits), offset, 20), tuple(None for _ in rows), keyword, mode)


def _hit(name, *, source='universal', spelling=''):
    from .search.models import SearchHit

    return SearchHit(name, f'/Synthetisch/{name}', f'/Synthetisch/{name}', False, 'pdf', 1, '1',
                     doc_id=f'k44:{name}', source=source, spelling=spelling,
                     spelling_source='name' if spelling else '')


def _heads(window):
    from .ui.results_model import SECTION_ROLE

    proxy = window.proxy
    return [proxy.index(row, 0).data(SECTION_ROLE) for row in proxy.header_positions]


@contextmanager
def _sections(window, enabled=True):
    saved = window.drive.sections_override
    try:
        window.drive.set_sections_preference(enabled, save=False)
        yield
    finally:
        window.drive.sections_override = saved
        window.drive.update_sections()


def aborted_empty_step(runner):
    """Cancel a search before the first page with the search button; the empty area says "Search canceled"."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    window = runner.window
    service = _RowsService(window.service, hits=(_hit('k44_abbruch.pdf'),), hold=True)
    with _synthetic_search(window, service, drive=False) as (flow, _events):
        window.model.clear()
        started = monotonic()
        QTest.mouseClick(window.search_button, Qt.MouseButton.LeftButton)
        _wait(lambda: service.started, 5, lambda: 'The first page was not requested.')
        if window.search_bar.search_button_mode() != 'cancel':
            raise AssertionError(f'Search button during the search: {window.search_button.text()!r}')
        QTest.mouseClick(window.search_button, Qt.MouseButton.LeftButton)
        _wait(lambda: not flow.search_running() and not window.jobs, 10,
              lambda: f'Search not finished: running={flow.search_running()}, jobs={len(window.jobs)}')
        elapsed = round((monotonic() - started) * 1000, 2)
        notice = window.connection_notice
        title, text = notice.empty.title.text(), notice.empty.text.text()
        page = notice.body_stack.currentWidget() is notice.empty_scroll
        values = {'title': title, 'text': text, 'empty_area': page, 'results': len(window.model.rows),
                  'button': window.search_button.text(), 'duration_ms': elapsed}
        if not page or not notice.aborted or not text or window.model.rows:
            raise AssertionError(f'Empty area after canceling: {values}')
        return {'cancellation_empty': values}


def third_click_step(runner):
    """Three clicks on the header "Filename": ascending, descending, relevance with sections."""
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    from .ui.results_model import SPELLING_SECTION

    window = runner.window
    table, header = window.table, window.table.horizontalHeader()
    saved_sort = (header.sortIndicatorSection(), header.sortIndicatorOrder())
    saved_rows = list(window.model.rows)
    states = []
    try:
        window.model.clear()
        window.model.append_rows([(_hit(name, spelling=spelling), None) for name, spelling in
                                  (('k44_b.pdf', ''), ('k44_a.pdf', ''), ('k44_c_variante.pdf', 'c variante'))])
        window.proxy.set_spellings(True)
        table.sortByColumn(-1, Qt.SortOrder.AscendingOrder)
        if table.isColumnHidden(0):
            raise AssertionError('The column “Filename” is hidden.')
        menu = window.sort_menu
        for _ in range(3):
            x = header.sectionViewportPosition(0) + header.sectionSize(0) // 2
            QTest.mouseClick(header.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(x, header.height() // 2))
            column = header.sortIndicatorSection()
            states.append({
                'column': column, 'descending': header.sortIndicatorOrder() == Qt.SortOrder.DescendingOrder and column >= 0,
                'section_spellings': SPELLING_SECTION in _heads(window),
                'menu': next((action.text() for action in menu.columns.values() if action.isChecked()), ''),
                'menu_column': next((key for key, action in menu.columns.items() if action.isChecked()), None),
            })
        expected = [(0, False, False, 0), (0, True, False, 0), (-1, False, True, 5)]
        seen = [(s['column'], s['descending'], s['section_spellings'], s['menu_column']) for s in states]
        if seen != expected:
            raise AssertionError(f'Sorting after three clicks: {states}')
        return {'third_click': states}
    finally:
        window.model.clear()
        window.proxy.set_spellings(False)
        if saved_rows:
            window.model.append_rows(saved_rows)
        table.sortByColumn(*saved_sort)


def mapping_hint_step(runner):
    """Hint without a local assignment for the share "photo" (path check, synthetic path)."""
    from .drive.paths import PathResolver, PathsTexts
    from .errors import ConfigurationError
    from .i18n import in_german

    try:
        PathResolver([], exists=lambda _path: False).validated('/photo/Synthetisch/k44_bild.jpg')
    except ConfigurationError as error:
        # The plan compares the German text, whatever the interface language is.
        text = in_german(lambda error=error: str(error), PathsTexts)
    else:
        raise AssertionError('Without a mapping the path check must report a hint.')
    if 'Freigabe „photo“' not in text or 'Speicherorte' not in text or 'Synology-Drive' in text:
        raise AssertionError(f'Hint without a mapping: {text!r}')
    return {'notice_mapping': text}


def empty_section_step(runner):
    """Search with 0 Drive results; "Shared with me" does not appear as an empty section."""
    from .drive.api import DriveResult

    window = runner.window
    service = _RowsService(window.service, hits=(_hit('k44_eigen.pdf'),), drive_result=DriveResult())
    with _synthetic_search(window, service, drive=True) as (flow, _events), _sections(window):
        window.model.clear()
        started = monotonic()
        flow.start_search()
        _wait(lambda: not flow.search_running() and not window.drive.running and not window.jobs, 10,
              lambda: f'Search not finished: running={flow.search_running()}, Drive={window.drive.running}')
        elapsed = round((monotonic() - started) * 1000, 2)
        heads = _heads(window)
        status = dict(window.proxy.section_status)
        drive_rows = sum(hit.source == 'drive' for hit, _ in window.model.rows)
        values = {'sections': heads, 'drive_state': status.get('drive', ''), 'drive_results': drive_rows,
                  'duration_ms': elapsed}
        if heads != ['universal'] or drive_rows:
            raise AssertionError(f'Sections after a search with Drive 0: {values}')
        window.model.clear()
        return {'empty_section': values}


STEPS = {
    'k_cancellation_empty': aborted_empty_step,
    'k_third_click': third_click_step,
    'k_notice_mapping': mapping_hint_step,
    'k_empty_section': empty_section_step,
}


def run_step(runner, action):
    return STEPS[action](runner)
