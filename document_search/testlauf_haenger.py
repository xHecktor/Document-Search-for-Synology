"""Synthetic stalls and a measurement on the real search path."""
from collections import Counter
from contextlib import contextmanager
import ctypes
from functools import partial
import sys
import threading
from time import perf_counter, sleep

from PySide6.QtCore import QThread, QTimer, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from .testlauf_echter_weg import _Events, _wait
from .testlauf_rechtschreibung import type_text
from .testlauf_report import stall_rows
from .testlauf_validation import SORT_COLUMNS
from .testlauf_wait import wait_ms

ARTEN = ('gil', 'qt', 'python')
PROBE_TIMER = 'haenger_art_qt'
STALL_EVENTS = {'ui_stall', 'ui_startup_stall', 'ui_stall_ongoing', 'gil_wait', 'qt_ui_event', 'qt_dispatch_cycle'}
Q_B_STACKS = {
    'search_bar.py': {'sync_control_sizes', 'button_width', 'set_searching', 'set_dirty'},
    'filters.py': {'refresh_facets', 'completed'},
    'result_facet_view.py': {'set_facets'},
    'facet_choices.py': {'refresh_visibility'},
    'results_filter_proxy.py': {'lessThan', 'sort', 'sorted_source_rows', 'sorts_before', 'prepare_keys', 'for_column'},
    'results_model.py': {'sort', 'order_insertions', 'set_sections'},
}


@contextmanager
def measure_action_stalls(limit_ms, *, heartbeat_ms=None):
    """Use a shorter heartbeat gap for this step without changing production logging."""
    app = QApplication.instance()
    watch = getattr(app, 'ui_watchdog', None)
    temporary = watch is None and limit_ms is not None
    if temporary:
        from .ui.latency import StallWatchdog
        watch = app.ui_watchdog = StallWatchdog(app)
    previous = watch.stall_limit_ms if watch is not None else None
    heartbeat = None
    if watch is not None and limit_ms is not None:
        watch.beat()
        watch.stall_limit_ms = min(limit_ms, previous)
        if heartbeat_ms is not None:
            heartbeat = watch.timer.interval(), watch.timer.timerType()
            watch.timer.setTimerType(Qt.TimerType.PreciseTimer)
            watch.timer.setInterval(heartbeat_ms)
    with _Events(STALL_EVENTS) as events:
        try:
            yield events
        finally:
            if watch is not None and limit_ms is not None:
                watch.beat()
                watch.stall_limit_ms = previous
                if heartbeat is not None:
                    watch.timer.setInterval(heartbeat[0])
                    watch.timer.setTimerType(heartbeat[1])
            if temporary:
                watch.stop()
                watch.deleteLater()
                del app.ui_watchdog


def haenger_art_gil_halter(block, duration, release):
    block(duration)
    # Keep the caller on the stack until the watchdog has sampled after the native call.
    release.wait(3)


def haenger_art_python(duration):
    sleep(duration / 1000)


def haenger_art_step(runner, step):
    case, duration = step['fall'], step['dauer_ms']
    timer = QTimer(runner.window)
    timer.setSingleShot(True)
    worker = None
    release = threading.Event()
    if case == 'gil':
        # PyDLL keeps the GIL for this native call. Both APIs take an unsigned integer.
        if sys.platform == 'win32':
            block = ctypes.PyDLL('kernel32').Sleep
            block.restype = None
            units = duration
        else:
            block = ctypes.PyDLL(None).usleep
            block.restype = ctypes.c_int
            units = duration * 1000
        block.argtypes = (ctypes.c_uint,)
        worker = threading.Thread(target=haenger_art_gil_halter, args=(block, units, release), daemon=True)
        timer.timeout.connect(worker.start)
        wait_ms(1050)  # A previous gil_wait must expire before this probe.
    elif case == 'qt':
        timer.setObjectName(PROBE_TIMER)
        # partial and the Qt call are native, so the sampler sees the native event-loop boundary.
        timer.timeout.connect(partial(QThread.msleep, duration))
    else:
        timer.timeout.connect(partial(haenger_art_python, duration))

    debug = getattr(QApplication.instance(), 'event_timing', None) is not None
    if step.get('qt_ereignis'):
        runner.extra['qt_ereignis_geprueft'] = debug
    with _Events(STALL_EVENTS) as events:
        try:
            def stalls():
                return [row for row in events.records if row['event'] == 'ui_stall'
                        and row['elapsed_ms'] >= duration - 25]

            def gil_waits():
                return [row for row in events.records if row['event'] == 'gil_wait'
                        and step.get('halter_in_bericht', '') in row.get('thread_frames', '')]

            if case == 'qt':
                # Keep the native loop open through the probe so the dispatcher can
                # signal on both sides of the blocked timer before polling resumes.
                timer.setTimerType(Qt.TimerType.PreciseTimer)
                timer.start(20)
                wait_ms(duration + 100)
            else:
                timer.start(0)
            _wait(lambda: any(row.get('kind') == step['art'] for row in stalls())
                  and (case != 'gil' or gil_waits()), 4,
                  f'No matching stall of kind {step["art"]} with the expected measured values.')
            if step.get('qt_ereignis') and debug and not any(
                    row['event'] == 'qt_ui_event' and row.get('object_name') == PROBE_TIMER
                    and row['elapsed_ms'] >= duration - 25 for row in events.records):
                raise AssertionError('No qt_ui_event for the blocked Qt timer.')
            if 'rahmen_enthaelt' in step and not any(
                    row.get('kind') == step['art'] and step['rahmen_enthaelt'] in row.get('frames', '')
                    for row in stalls()):
                raise AssertionError('The expected Python function is missing in the stack.')
        finally:
            release.set()
            timer.stop()
            timer.deleteLater()
            if worker is not None and worker.ident is not None:
                worker.join()
            runner.extra.update(fall=case, dauer_ms=duration, **stall_report(events.records))


def stall_report(records):
    stalls = [row for row in records if row['event'] == 'ui_stall']
    counts = Counter(row['kind'] for row in stalls)
    return dict(haenger_nach_art={art: counts[art] for art in ARTEN},
                ui_stall=stall_rows(stalls), gil_wait=[row for row in records if row['event'] == 'gil_wait'],
                ui_startup_stall=stall_rows(row for row in records if row['event'] == 'ui_startup_stall'),
                ui_stall_ongoing=[row for row in records if row['event'] == 'ui_stall_ongoing'],
                qt_ui_event=[row for row in records if row['event'] == 'qt_ui_event'],
                qt_dispatch_cycle=[row for row in records if row['event'] == 'qt_dispatch_cycle'])


def click_menu_sort(window, name):
    menu_bar = window.application_menu_bar
    sort_menu = window.sort_menu.menu
    submenu = sort_menu.menuAction()
    view = next(menu for menu in window.application_menus if submenu in menu.actions())
    left = Qt.MouseButton.LeftButton
    QTest.mouseClick(menu_bar, left, pos=menu_bar.actionGeometry(view.menuAction()).center())
    try:
        _wait(view.isVisible, 2, 'The menu “View” does not open.')
        QTest.mouseClick(view, left, pos=view.actionGeometry(submenu).center())
        _wait(sort_menu.isVisible, 2, 'The menu “Sort by” does not open.')
        action = window.sort_menu.columns[SORT_COLUMNS[name]]
        QTest.mouseClick(sort_menu, left, pos=sort_menu.actionGeometry(action).center())
        if window.proxy.inner.sortColumn() != SORT_COLUMNS[name]:
            raise AssertionError(f'Sorting by {action.text()} had no effect.')
    finally:
        sort_menu.close()
        view.close()


def sort_load_step(runner, step):
    """Measure the regular table/proxy sort on generated, interleaved results."""
    from PySide6.QtCore import QSettings
    from .search.models import SearchHit
    from .ui.main.view import result_table
    from .ui.results_model import ResultsModel, ResultsProxy, SORT_ROLE

    model, proxy = ResultsModel(), ResultsProxy()
    proxy.setSourceModel(model)
    proxy.setSortRole(SORT_ROLE)
    table, _ = result_table(runner.window, model, proxy, QSettings(
        str(runner.directory / 'sortieren-last.ini'), QSettings.Format.IniFormat), lambda _: None)
    table.hide()
    rows = []
    for index in range(step['zeilen']):
        number = (index * 7919) % step['zeilen']
        name = f'Dokument {number:05}.pdf'
        rows.append((SearchHit(name, '/Synthetisch/' + name, '', False, size=number,
                               modified=str(1_700_000_000 + number), relevance=number,
                               variant_index=index % 3), None))
    model.append_rows(rows)

    durations = {}
    try:
        for name in step['spalten']:
            column = SORT_COLUMNS[name]
            durations[name] = values = {}
            for label, direction in (('aufsteigend', Qt.SortOrder.AscendingOrder),
                                     ('absteigend', Qt.SortOrder.DescendingOrder)):
                started = perf_counter()
                table.sortByColumn(column, direction)
                values[label] = round((perf_counter() - started) * 1000, 2)
                descending = direction == Qt.SortOrder.DescendingOrder
                expected = sorted(range(len(rows)), key=lambda row: (
                    rows[row][0].variant_index, -rows[row][0].size if descending else rows[row][0].size))
                if list(proxy.entries) != expected:
                    raise AssertionError(f'Wrong order when sorting by {name} ({label}).')
    finally:
        table.deleteLater()
        runner.extra.update(zeilen=len(rows), sortierdauer_ms=durations)
    if any(duration > step['hoechstens_ms'] for values in durations.values() for duration in values.values()):
        raise AssertionError(f'Sorting took longer than {step["hoechstens_ms"]} ms.')


def tls_context_step(runner, step):
    from io import BytesIO
    from urllib.request import HTTPSHandler
    from .api.transport import HttpsTransport

    contexts = set()
    for _ in range(step['anfragen']):
        transport = HttpsTransport('https://nas.example.invalid')
        handler = next(handler for handler in transport._opener.handlers if isinstance(handler, HTTPSHandler))
        contexts.add(handler._context)
        transport._opener.open = lambda *args, **kwargs: BytesIO(b'{"success": true}')
        if not transport.post({'api': 'SYNO.API.Info', 'method': 'query'})['success']:
            raise AssertionError('The staged HTTPS request failed.')
    runner.extra.update(anfragen=step['anfragen'], tls_kontexte=len(contexts))
    if len(contexts) > step['kontexte_hoechstens']:
        raise AssertionError(f'{len(contexts)} TLS contexts for the same CA configuration.')


def network_location_step(runner, step):
    from contextlib import nullcontext
    import socket
    from types import SimpleNamespace
    from PySide6.QtCore import QThreadPool
    from PySide6.QtWidgets import QWidget
    from .api.transport import HttpsTransport
    from .config.settings import Config
    from .ui.network_location import CONFIRM_MS, NetworkLocation, measure_latency, measure_with_activity

    url = 'https://nas.example.invalid'
    owner = QWidget()
    owner.config = Config(dsm_url=url, username='synthetic')
    owner.service = SimpleNamespace(config=owner.config)
    owner.closing = False
    owner.request_id = 0
    owner.pool = QThreadPool(owner)
    states = []
    owner.connection = SimpleNamespace(set_network_location=states.append)
    location = NetworkLocation(owner)
    location.set_latency(6)
    case = step['fall']
    try:
        if case == 'schnittstellen_langsam':
            address = ('192.0.2.2',)
            location.addresses = ('192.0.2.1',)
            workers = []

            def addresses():
                workers.append(threading.get_ident())
                sleep(step['schnittstellen_dauer_ms'] / 1000)
                return address

            location.interface_addresses = addresses
            with measure_action_stalls(step['kein_haenger_ueber_ms']) as events:
                location.check_interfaces()
                _wait(lambda: location.interface_task is None, 10, 'The interface check did not finish.')
            stalls = [row for row in events.records if row['event'] == 'ui_stall'
                      and row['elapsed_ms'] > step['kein_haenger_ueber_ms']]
            changed = location.addresses == address and states[-1] is None
            background = bool(workers and workers[0] != threading.get_ident())
            runner.extra.update(aenderung_erkannt=changed, im_arbeiter=background, haenger=stall_rows(stalls))
            if changed != step['aenderung_erkannt'] or not background or stalls:
                raise AssertionError('The interface check blocks the user interface or does not take over the change.')
            return

        resolved = [(socket.AF_INET, socket.SOCK_STREAM, 0, '', ('192.0.2.1', 443))]
        cancelled = threading.Event()
        location.task = SimpleNamespace(cancelled=cancelled)
        location.service = owner.service
        transport = HttpsTransport(url)
        request = transport.request_slot(cancelled) if step['anfragen_laufen'] else nullcontext()
        measurements, expected_connections = step['messungen_ms'], step['aufbauten_je_messung']
        readings = runner.extra['messungen'] = []
        with request:
            for number, expected_latency in enumerate(measurements, 1):
                attempts = []
                # Put the minimum last, so using too few TCP connections also changes the measured latency.
                times = iter(timestamp for i in range(expected_connections) for timestamp in
                             (i * 3, i * 3 + (expected_latency + expected_connections - 1 - i) / 1000))

                def connect(address):
                    attempts.append(address)
                    if len(attempts) > expected_connections:
                        raise AssertionError(f'Measurement {number}: too many TCP connections opened.')

                connection = SimpleNamespace(settimeout=lambda _: None, connect=connect)
                elapsed, active = measure_with_activity(url, cancelled, measure=lambda url, stop: measure_latency(
                    url, stop, resolve=lambda *args, **kwargs: resolved,
                    socket_factory=lambda *args: nullcontext(connection), clock=lambda: next(times)))
                location.measurements_completed(number, 'network_location', {url: (elapsed, active)})
                actual = {True: 'heimnetz', False: 'extern', None: 'unbekannt'}[location.home]
                wait = location.retry.interval() if location.retry.isActive() else None
                readings.append(dict(latenz_ms=round(elapsed, 2), aufbauten=len(attempts), netzlage=actual,
                                     anfragen_laufen=active, wiederholung_ms=wait))
                if len(attempts) != expected_connections or round(elapsed, 2) != round(expected_latency, 2):
                    raise AssertionError(f'Measurement {number}: the number of TCP connections opened or the minimum'
                                         ' latency differs.')
                if active != step['anfragen_laufen']:
                    raise AssertionError(f'Measurement {number}: the use of the NAS request slots differs.')
                expected_wait = CONFIRM_MS if number < len(measurements) else None
                if wait != expected_wait or (wait is not None and location.home is not True):
                    raise AssertionError(f'Measurement {number}: network location or planned repetition differs.')
                # Advance to the scheduled retry without making the synthetic plan wait five seconds.
                location.retry.stop()
        runner.extra.update(latenz_ms=round(location.latency, 2), anfragen_laufen=active, netzlage=actual)
        if actual != step['erwartet']:
            raise AssertionError('The final network location differs from the test plan.')
    finally:
        location.stop()
        owner.deleteLater()


def search_stall_failures(step, records):
    stalls = [row for row in records if row['event'] == 'ui_stall']
    over_limit = []
    import_stalls = []
    qt_stalls = []
    limit = step.get('kein_haenger_python_ueber_ms')
    qt_limits = step.get('kein_haenger_qt_an', {})
    for row in stalls:
        frames = ';'.join(row.get(key, '') for key in ('frames', 'end_frames')).split(';')
        locations = [frame.split(':', 2)[:2] for frame in frames if frame.count(':') >= 2]
        if (limit is not None and row.get('kind') == 'python' and row['elapsed_ms'] > limit
                and any(function in Q_B_STACKS.get(file, ()) for file, function in locations)):
            over_limit.append(row)
        if step.get('kein_haenger_import') and any(function == '_find_and_load' for _, function in locations):
            import_stalls.append(row)
        if row.get('kind') == 'qt' and any(
                file == 'search_presentation.py' and function in qt_limits and row['elapsed_ms'] > qt_limits[function]
                for file, function in locations):
            qt_stalls.append(row)
    return over_limit, import_stalls, qt_stalls


def echt_haenger_step(runner, step):
    window = runner.window
    flow = window.search_flow_part
    progress = flow.search_progress
    field = window.search_input
    search = step['tippen']
    sorts = []
    left = Qt.MouseButton.LeftButton
    if step['sortieren'] and window.proxy.inner.sortColumn() != SORT_COLUMNS['relevanz']:
        click_menu_sort(window, 'relevanz')
        wait_ms(100)

    limits = list(step.get('kein_haenger_qt_an', {}).values())
    if 'kein_haenger_python_ueber_ms' in step:
        limits.append(step['kein_haenger_python_ueber_ms'])
    if step.get('kein_haenger_import'):
        limits.append(100)
    limit = min(limits, default=None)
    metric = 'suchleiste_neu_gemessen'
    baseline = runner.metrics[metric]
    with measure_action_stalls(limit) as events:
        try:
            previous_generation = progress.query_generation
            window.completer.popup().hide()
            field.clear()
            field.reset_words()
            field.setFocus()
            type_text(field, search)
            if field.text() != search:
                raise AssertionError('The search text from the test plan is not in the search field.')
            _wait(lambda: window.search_bar.search_button_mode() != 'cancel', 2,
                  'The search button still shows “Cancel”.')
            QTest.mouseClick(window.search_button, left)
            _wait(lambda: progress.query_generation > previous_generation
                  and window.search_state.active is not None
                  and window.search_state.active.query.text == search, 5,
                  'The search from the test plan did not start.')

            def finished():
                if flow.search_running():
                    return False
                if (progress.search_aborted or progress.server_warning or progress.stalled_offset is not None
                        or (window.drive.enabled and window.drive.status.startswith('unvollständig'))):
                    raise AssertionError('The search was interrupted; see the search status and the API report.')
                if step['alle_seiten'] and window.more_button.isVisible() and window.more_button.isEnabled():
                    QTest.mouseClick(window.more_button, left)
                    return False
                return progress.last_results is not None

            _wait(finished, 300, 'The search did not finish loading.')
            page = progress.last_results.page
            if step['alle_seiten'] and (page.next_offset is not None or progress.expansion_waiting):
                raise AssertionError('More pages are open, but “Load all” is not available.')
            runner.extra.update(gesucht=search, treffer=len(window.model.rows), letzte_seite_ab=page.offset)
            if limit is not None:
                filters = window.filters_part
                _wait(lambda: not filters.facet_timer.isActive() and filters.filter_state.facet_id is None,
                      10, 'The result filters were not updated completely after the last page.')
            wait_ms(100)
            for name in step['sortieren']:
                click_menu_sort(window, name)
                sorts.append(name)
                wait_ms(100)
        finally:
            runner.extra['sortieren'] = sorts
            runner.extra[metric] = runner.metrics[metric] - baseline
            if step['bericht_haenger_nach_art']:
                runner.extra.update(stall_report(events.records))
    over_limit, import_stalls, qt_stalls = search_stall_failures(step, events.records)
    if limit is not None:
        runner.extra.update(python_haenger_ueber_grenze=stall_rows(over_limit),
                            import_haenger=stall_rows(import_stalls))
    if 'kein_haenger_qt_an' in step:
        runner.extra['qt_haenger_ueber_grenze'] = stall_rows(qt_stalls)
    maximum = step.get('suchleiste_neu_gemessen_hoechstens')
    if over_limit or import_stalls or qt_stalls:
        raise AssertionError(f'Python stalls above the limit at the measuring points: {len(over_limit)}, stalls'
                             f' during imports: {len(import_stalls)}, Qt stalls at the measuring points: '
                             f'{len(qt_stalls)}.')
    if maximum is not None and runner.extra[metric] > maximum:
        raise AssertionError(f'The search bar was measured again {runner.extra[metric]} time(s), at most {maximum}'
                             ' are allowed.')
