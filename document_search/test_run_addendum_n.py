"""Test-run steps for simultaneous searches, failures of a source and deviating shares.

For the duration of the measurement the steps replace the search service of the window with generated answers (no NAS
calls, no real names) and afterwards restore service, settings and input.
"""
from .test_run_wait import wait_ms  # instead of QTest.qWait
from contextlib import contextmanager
from dataclasses import replace
from time import monotonic, sleep


class _FakeService:
    """Generated answers for Universal Search, Drive and Photos."""

    drive_available = True

    # Only local parts of the real service (storage, settings); everything with NAS access (count, Photos index,
    # sessions) is missing on purpose.
    LOCAL = frozenset({'storage', 'config', 'resolver'})

    def __init__(self, original=None, *, search_error=None, drive_result=None, photos_delay=0.0, photos_hits=()):
        self.original = original
        self.search_error = search_error
        self.drive_result = drive_result
        self.photos_delay = photos_delay
        self.photos_hits = photos_hits
        self.searches = 0
        self.photos_calls = 0

    def __getattr__(self, name):
        if name in self.LOCAL and self.original is not None:
            return getattr(self.original, name)
        raise AttributeError(name)

    def search(self, keyword, mode, offset, event, **_options):
        from .search.models import SearchPage
        from .search.service import SearchResults

        self.searches += 1
        if self.search_error is not None:
            raise self.search_error
        return SearchResults(SearchPage((), 0, offset, 20), (), keyword, mode)

    def photos_search(self, query, cancelled):
        self.photos_calls += 1
        deadline = monotonic() + self.photos_delay
        while monotonic() < deadline and not cancelled.is_set():
            sleep(0.01)
        return tuple((hit, None) for hit in self.photos_hits), True, ()

    def drive_search(self, query, cancelled, *, directory=None, progress=None, stop=None):
        from .drive.api import DriveResult

        return True, self.drive_result or DriveResult(), ()

    def drive_rows(self, hits):
        return ()


@contextmanager
def _synthetic_search(window, service, *, drive):
    """Swap service and settings; afterwards the window is unchanged."""
    flow = window.search_flow_part
    runtime = flow.runtime
    saved = (runtime.service, runtime.config, runtime.search_all_accounts,
             window.search_input.text(), window.mode.currentIndex(), window.search_bar.expand_check.isChecked())
    events = []

    def listen(record):
        if record.get('event') in {'photos_result', 'search_retry'}:
            events.append(record)

    from . import diagnostics

    diagnostics.add_listener(listen)
    try:
        runtime.service = service
        runtime.config = replace(runtime.config, include_drive_shared=drive, spelling_enabled=False)
        runtime.search_all_accounts = False
        window.search_bar.expand_check.setChecked(True)
        window.mode.setCurrentIndex(window.mode.findData('all'))
        window.search_input.setText('urlaub')
        yield flow, events
    finally:
        diagnostics.remove_listener(listen)
        if flow.search_running():
            flow.cancel_search()
        runtime.service, runtime.config, runtime.search_all_accounts = saved[:3]
        window.search_input.setText(saved[3])
        window.mode.setCurrentIndex(saved[4])
        window.search_bar.expand_check.setChecked(saved[5])


def _wait(predicate, seconds, message):
    from PySide6.QtTest import QTest

    deadline = monotonic() + seconds
    while not predicate():
        if monotonic() >= deadline:
            raise AssertionError(message())
        wait_ms(10)


def photos_two_searches_step(runner):
    """Two searches shortly after each other; the Photos result of the second one is used, the search finishes."""
    from .search.models import SearchHit

    window = runner.window
    hit = replace(SearchHit('urlaub_synthetisch.jpg', '/photo/Synthetisch/urlaub_synthetisch.jpg',
                            '/photo/Synthetisch/urlaub_synthetisch.jpg', False, 'jpg', source='photos'),
                  from_photos=True)
    service = _FakeService(window.service, photos_delay=0.3, photos_hits=(hit,))
    with _synthetic_search(window, service, drive=False) as (flow, events):
        progress = flow.search_progress
        started = monotonic()
        flow.start_search()
        first = progress.photos_id
        _wait(lambda: service.photos_calls >= 1, 5, lambda: 'The first Photos search did not start.')
        flow.start_search()
        second = progress.photos_id
        if first is None or second is None or first == second:
            raise AssertionError(f'Expected two Photos jobs: {first}, {second}')

        def report():
            return (f'Search not finished: running={flow.search_running()}, photos={progress.photos_status!r}, job='
                    f'{progress.photos_id}, events={events}')

        _wait(lambda: not flow.search_running() and progress.photos_outcome != 'running', 10, report)
        elapsed = round((monotonic() - started) * 1000, 2)
        applied = [record for record in events if record.get('event') == 'photos_result' and record.get('outcome') == 'applied']
        photos = sum(row_hit.source == 'photos' for row_hit, _ in window.model.rows)
        if progress.photos_outcome != 'complete' or photos != 1 or not applied:
            raise AssertionError(f'The Photos result of the second search must be taken over: {report()}, photos={photos}')
        if applied[-1].get('count') != 1 or applied[-1].get('complete') is not True or applied[-1].get('errors') != 0:
            raise AssertionError(f'photos_result without complete fields: {applied[-1]}')
        window.model.clear()
        return {'photos_status': progress.photos_status, 'photos_results': photos, 'search_done': True,
                'photos_result': [record.get('outcome') for record in events if record.get('event') == 'photos_result'],
                'duration_ms': elapsed}


def universal_failure_step(runner):
    """Universal Search fails (1600), Drive reports a timeout; the search finishes with a hint."""
    from .drive.api import DriveResult
    from .errors import ApiError

    window = runner.window
    drive = DriveResult((), False, 'Zeitüberschreitung bei der DSM-Abfrage (Timeout: 20 Sekunden).', None, 'timeout')
    service = _FakeService(window.service, search_error=ApiError(1600), drive_result=drive)
    with _synthetic_search(window, service, drive=True) as (flow, _events):
        progress = flow.search_progress
        started = monotonic()
        flow.start_search()

        def report():
            return (f'Search not finished: running={flow.search_running()}, Drive={window.drive.running}/'
                    f'{window.drive.outcome}, error={progress.universal_error!r}, status={window.status.text()!r}')

        _wait(lambda: service.searches and not flow.search_running(), 10, report)
        elapsed = round((monotonic() - started) * 1000, 2)
        section = window.proxy.section_status.get('universal', '')
        button = window.more_button
        if not section or '1600' not in progress.universal_error:
            raise AssertionError(f'Section row without a hint about error 1600: {section!r}')
        if button.property('loadCommand') != 'retry' or not button.isEnabled():
            raise AssertionError(f'“Retry” is missing: {button.text()!r}, active={button.isEnabled()}')
        if window.drive.outcome != 'limited' or 'Zeitüberschreitung' not in window.drive.status:
            raise AssertionError(f'Drive must end as limited with a timeout: {window.drive.outcome}, {window.drive.status}')
        if '1600' not in progress.universal_error:
            raise AssertionError(f'Status line without a hint: {window.status.text()!r}')
        values = {'search_done': True, 'section_universal': section, 'button': button.text(),
                  'drive': window.drive.outcome, 'notice': window.status.text(), 'duration_ms': elapsed}
        window.model.clear()
        return values


def smb_deviations_step():
    """Account mapping with differences between Windows and File Station (#recycle, @eaDir, a missing folder)."""
    from threading import Event

    from . import diagnostics
    from .drive.smb_owner import resolve_owners

    homes = {'account-a': ['dokumente', 'fotos', 'musik', 'rechnungen', 'vorlagen'],
             'account-b': ['projekte'], 'account-c': ['archiv', 'dokumente', 'fotos', 'musik', 'rechnungen', 'filme']}

    class Service:
        def __init__(self, account):
            self.account = account

        def folders(self, path, cancelled, offset=0):
            return {'folders': [{'path': '/home/' + name} for name in homes[self.account]], 'next_offset': None}

    windows = {
        # System folders and a share without read permission differ; "vorlagen" is missing.
        'nas.example.invalid': frozenset({'#recycle', '@eadir', 'dokumente', 'fotos', 'musik', 'rechnungen'}),
        '192.0.2.10': frozenset({'#recycle', 'projekte'}),
        'nas-alias.example.invalid': frozenset({'other'}),
    }
    events = []

    def listen(record):
        if record.get('event') == 'smb_owner':
            events.append(record)

    diagnostics.add_listener(listen)
    try:
        two = {key: Service(key) for key in ('account-a', 'account-b')}
        owners = resolve_owners(windows, two, Event(), list_windows=lambda server, cancelled: windows.get(server))
        close = resolve_owners({'nas.example.invalid': windows['nas.example.invalid']},
                               {key: Service(key) for key in ('account-a', 'account-c')}, Event(),
                               list_windows=lambda server, cancelled: windows.get(server))
    finally:
        diagnostics.remove_listener(listen)
    expected = {'nas.example.invalid': 'account-a', '192.0.2.10': 'account-b', 'nas-alias.example.invalid': None}
    if owners != expected:
        raise AssertionError(f'Owner with differences detected wrongly: {owners}')
    if close != {'nas.example.invalid': None}:
        raise AssertionError(f'Two similar accounts (distance below 0.2) must not give an owner: {close}')
    fields = {'match', 'accounts', 'overlap', 'windows_count', 'nas_count', 'outcome'}
    missing = [sorted(fields - record.keys()) for record in events if fields - record.keys()]
    if len(events) != 4 or missing:
        raise AssertionError(f'smb_owner without diagnostic fields: {missing or events}')
    first = next(record for record in events if record['match'] == 'account' and record['windows_count'] == 4)
    if first['overlap'] != 0.8 or first['nas_count'] != 5:
        raise AssertionError(f'The match was measured wrongly: {first}')
    return {'owner': {'deviating': 'account-a', 'second_account': 'account-b', 'unknown': 1, 'tight': None},
            'agreement': first['overlap'], 'events': len(events)}
