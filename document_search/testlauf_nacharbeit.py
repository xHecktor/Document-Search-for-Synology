"""Read-only acceptance scenarios for 0.40.1, with data made in the report folder."""
from contextlib import closing, contextmanager
from dataclasses import replace
from pathlib import Path
from threading import Event
from types import SimpleNamespace

from PySide6.QtCore import QItemSelectionModel, QSettings, Qt
from PySide6.QtWidgets import QApplication

from .drive.paths import Availability, ResolvedPath
from .search.models import SearchHit
from .ui.latency import testlauf_work
from .ui.settings_pages import SettingsLanguageTexts

CASES = frozenset({'verfuegbarkeit', 'groessengrenzen', 'zwischenspeicher', 'pdf_ordner',
                   'ocr_fortsetzen', 'abbyy_zustaende', 'programme'})
FOLLOWUP_CASES = frozenset({'netzlage_tcp', 'suchverlauf_alt', 'vorschau_ohne_endung', 'ocr_rechenleistung'})
FILE_CASES = frozenset({'groessengrenzen', 'zwischenspeicher', 'voller_zwischenspeicher', 'downloads'})


def run_case(runner, case):
    actions = {
        'verfuegbarkeit': availability_case, 'groessengrenzen': limits_case,
        'zwischenspeicher': cache_case, 'pdf_ordner': audit_folder_case,
        'ocr_fortsetzen': recovery_case, 'abbyy_zustaende': abbyy_case,
        'programme': programs_case, 'voller_zwischenspeicher': full_cache_case,
        'downloads': downloads_case, 'netzlage_tcp': network_case,
        'suchverlauf_alt': history_case, 'vorschau_ohne_endung': text_preview_case,
        'ocr_rechenleistung': capacity_case,
    }
    root = runner.directory.resolve() / f'nacharbeit-{runner.report.step_number:03d}'
    if root.exists():
        import shutil
        import os, stat

        def writable(function, path, _):
            os.chmod(path, stat.S_IWRITE)
            function(path)
        shutil.rmtree(root, onexc=writable)  # leftovers of earlier runs with another step number
    root.mkdir()
    with testlauf_work():
        actions[case](runner, root)


def availability_case(runner, root):
    window = runner.window
    model, panel, proxy = window.model, window.filters, window.proxy
    saved = model.rows[:]
    filters = panel.values()
    predicate = proxy.nas_predicate
    hit = SearchHit('Synthetischer Platzhalter.txt', '/Synthetisch/Platzhalter.txt', '', False, extension='txt')
    placeholder = ResolvedPath(str(root / hit.name), True, Availability.ONLINE, drive_mapping=True)
    local = replace(placeholder, availability=Availability.LOCAL)

    def set_filters(values):
        panel.restore(values)
        window.filter_timer.stop()
        window.commit_filters()

    def visible():
        return proxy.inner.rowCount() == 1

    def measure(state):
        return dict(filter_zustand=state, sichtbar=visible(),
                    zaehler=int(panel.availability.numbers['online'].text()),
                    angezeigte_treffer=proxy.inner.rowCount())

    try:
        proxy.set_nas_predicate(None)
        model.clear()
        model.append_rows([(hit, placeholder)])
        set_filters(replace(filters.__class__(), availability='online'))
        box = panel.availability.checkboxes['online']
        if not visible():
            raise AssertionError('The synthetic online result is hidden before the change.')
        window.files.update_path(hit, local)
        window.refresh_facets()
        before = measure('teilweise' if box.checkState() == Qt.CheckState.PartiallyChecked else 'falsch')
        before['tooltip'] = box.toolTip()
        box.click()
        window.filter_timer.stop()
        window.commit_filters()
        after = measure('an' if box.checkState() == Qt.CheckState.Checked else 'falsch')
        runner.extra.update(sichtbar_nach_wechsel=before['sichtbar'], filter_zustand=before['filter_zustand'],
                            nach_wechsel=before, nach_klick=after)
        if (not before['sichtbar'] or before['filter_zustand'] != 'teilweise' or before['zaehler'] != 0
                or after['sichtbar'] or after['filter_zustand'] != 'an'):
            raise AssertionError('The storage state must update the counter, but the filter only after a click.')
    finally:
        model.clear()
        model.append_rows(saved)
        proxy.set_nas_predicate(predicate)
        set_filters(filters)


def limits_case(runner, root):
    from .config.settings import Config, FILE_LIMIT_DEFAULTS
    from .errors import ConfigurationError
    from .search.service import DocumentService
    from .ui.kit import Button, MatrixForm

    window = runner.window
    settings = window.prepare_settings('files')
    runner.surface_dialogs.add(settings)
    try:
        matrix = settings.findChild(MatrixForm)
        if matrix is None:
            raise AssertionError('The table of size limits is missing.')
        settings.open_online_external_mb.set_limit(1)
        settings.preview_online_external_mb.set_limit(5)
        if settings.preview_online_external_mb.limit() != 1:
            raise AssertionError('The preview limit can rise above the limit for opening.')
        rules_before = (settings.download_cache_mb.limit(), settings.download_keep_days.currentData(),
                        settings.doubleclick_action.currentData())
        restore = next(button for button in settings.findChildren(Button)
                       if button.text() == SettingsLanguageTexts.tr('Restore default'))
        restore.click()
        rules_after = (settings.download_cache_mb.limit(), settings.download_keep_days.currentData(),
                       settings.doubleclick_action.currentData())
        fields = {key: getattr(settings, key).limit() for key in FILE_LIMIT_DEFAULTS}
        if fields != FILE_LIMIT_DEFAULTS or rules_after != rules_before:
            raise AssertionError('Restore default must reset only the table of size limits.')
        if settings.download_keep_days.findText(SettingsLanguageTexts.tr('Never')) < 0:
            raise AssertionError('The retention period “Never” is missing.')
        runner.extra['groessengrenzen'] = fields
    finally:
        settings.reject()
        window.finish_settings(settings, settings.result())
        runner.surface_dialogs.discard(settings)

    path = root / 'Synthetisch.pdf'
    with path.open('wb') as document:
        document.truncate(2_600_000)
    hit = SearchHit(path.name, '/Synthetisch/' + path.name, '', False, size=path.stat().st_size)
    service = DocumentService(Config())
    service.cached_file = lambda *_: None

    def unexpected(*args, **kwargs):
        raise AssertionError('File content was requested above the preview limit.')
    service.remote_file = unexpected
    rows = {
        'lokal': ResolvedPath(str(path), True, Availability.LOCAL),
        'smb': ResolvedPath(str(path), False, Availability.REMOTE, smb_verified=True),
        'nur_online': ResolvedPath(str(path), True, Availability.ONLINE, drive_mapping=True),
        'nur_nas': None,
    }

    def preview(route, selected):
        def validated(_):
            if route is None:
                raise ConfigurationError('Synthetisch ohne lokale Zuordnung.')
            return route, None
        service.resolver = SimpleNamespace(validated=validated)
        return service.preview(selected, Event())

    previous = window.network_location.latency
    try:
        window.network_location.set_latency(80)
        previews = {key: preview(route, hit).online for key, route in rows.items() if key != 'lokal'}
        # A small local document uses the same setting at either network location.
        local = root / 'Synthetisch.txt'
        local.write_text('Synthetischer Text', encoding='utf-8')
        previews['lokal'] = preview(ResolvedPath(str(local), True, Availability.LOCAL),
                                    replace(hit, name=local.name, size=local.stat().st_size)).online
        if previews != {'smb': True, 'nur_online': True, 'nur_nas': True, 'lokal': False}:
            raise AssertionError('The limits for remote connections must restrict SMB and Online only.')
        service.network_home = True
        service.config = replace(service.config, open_download_confirm_mb=0)
        stopped = preview(None, replace(hit, size=400_000)).online
        runner.extra.update(vorschaugrenzen=previews, heimnetz_oeffnen_0=stopped,
                            verbindungsknopf=window.connection_button.text())
        if not stopped:
            raise AssertionError('Opening at 0 MB must block the automatic preview too.')
    finally:
        window.network_location.set_latency(previous)


def network_case(runner, root):
    import socket
    from .ui.main.connection import connection_presentation
    from .ui.network_location import measure_latency

    window = runner.window
    connection = window.connection
    location = window.network_location
    original, previous = connection.presentation, location.latency
    address = ('192.0.2.1', 5001)
    endpoints = []
    connected = []

    def resolve(host, port, *, type):
        endpoints.append((host, port, type))
        return [(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, '', address)]

    @contextmanager
    def factory(*_):
        yield SimpleNamespace(settimeout=lambda _: None, connect=connected.append)

    def measure(samples):
        clock = iter(t for i, value in enumerate(samples) for t in (i, i + value / 1000))
        return measure_latency('https://synthetisch.invalid:5001', Event(), resolve=resolve,
                               socket_factory=factory, clock=lambda: next(clock))

    try:
        connection.presentation = connection_presentation('connected')
        texts = []
        states = []
        scopes = []
        location.home = None
        unknown_tooltip = None
        samples = (None, measure((40, 90, 12, 35, 60)), measure((28, 29, 33, 40, 31)),
                   measure((35, 41, 50, 38, 36)), measure((22, 25, 21, 24, 23)))
        for sample in samples:
            location.set_latency(sample)
            texts.append(window.connection_button.text())
            states.append(window.connection_button.state)
            scopes.append(location.home)
            if sample is None:
                unknown_tooltip = window.connection_button.toolTip()
        tooltip = window.connection_button.toolTip()
        if scopes != [None, True, True, False, False] or not tooltip or not unknown_tooltip:
            raise AssertionError('The connection button does not show the measured network location correctly'
                                 ' (thresholds 25/30/20 ms).')
        if states != ['ready'] * len(samples):
            raise AssertionError('The connection dot must be green for both network locations.')
        if connected != [address] * 20 or endpoints != [('synthetisch.invalid', 5001, socket.SOCK_STREAM)] * 4:
            raise AssertionError('The TCP measurement does not use the configured host and port.')
        quiet, started = location.quiet, location.started
        task = location.task
        try:
            location.quiet = False
            location.probe()
            delayed = location.task is task
        finally:
            location.quiet = quiet
        if not delayed:
            raise AssertionError('The first measurement must wait until the start has settled.')
        runner.extra.update(verbindungsknopf=texts, tooltip=tooltip, tooltip_unbekannt=unknown_tooltip,
                            tcp_verbindungen=len(connected), erste_messung_verschoben=delayed,
                            latency_ms=round(location.latency, 1))
    finally:
        connection.presentation = original
        location.home = None
        location.set_latency(previous)


def history_case(runner, root):
    import json
    from PySide6.QtTest import QTest
    from .search.criteria_migration import unified
    from .search.nas_query import NasQuery
    from .search.result_filters import ResultFilters

    window = runner.window
    history = window.search_history
    original_path, enabled, config = history.path, history.enabled, window.config
    original = dict(schema=2, nas_query=window.prepared_query().to_dict(),
                    result_filters=window.filters.values().to_dict(),
                    options={'include_drive_shared': window.drive.include_shared})
    stored_query = NasQuery(text='Synthetischer Altverlauf', extensions='pdf')
    snapshot = dict(schema=2, nas_query=stored_query.to_dict(),
                    result_filters={'extensions': 'd, oc'}, options={'include_drive_shared': False},
                    created_at='2026-11-18T10:00:00+00:00')
    start = window.search_flow_part.start_search
    starts = []
    try:
        window.config = replace(config, history_enabled=True)
        history.enabled = True
        history.path = root / 'verlauf.json'
        history.path.write_text(json.dumps({'schema': 2, 'entries': [snapshot]}), encoding='utf-8')
        window.search_flow_part.start_search = lambda: starts.append(window.search_input.text())
        window.search_input.clear()
        window.open_search_history()
        QApplication.processEvents()
        popup = window.completer.popup()
        QTest.keyClicks(window.search_input, 'Synthetisch')
        window.refresh_suggestions(history_only=True)
        popup.setCurrentIndex(window.completer.completionModel().index(0, 0))
        QTest.keyClick(window.search_input, Qt.Key.Key_Return)
        if starts != ['Synthetisch'] or window.prepared_query().criteria() != NasQuery.from_dict(original['nas_query']).criteria():
            raise AssertionError('Enter in the search field took over the history entry.')
        window.open_search_history()
        window.accept_suggestion(window.completer.completionModel().index(0, 0))
        from dataclasses import replace as _with
        # Without a visible button "Similar terms" the history loads with expand=True.
        expected = unified(stored_query)
        if not getattr(window.config, 'related_button_visible', True):
            expected = _with(expected, expand=True)
        if window.filters.values() != ResultFilters() or window.prepared_query() != expected:
            raise AssertionError('The history must keep the NAS filter and clean up old result filters.')
        runner.extra.update(suchtext=window.search_input.text(), nas_endung='pdf',
                            trefferfilter_bereinigt=True, enter_uebernommen=starts)
    finally:
        window.search_flow_part.start_search = start
        history.path = original_path
        window.load_history_entry(original)
        history.enabled = enabled
        window.config = config


def text_preview_case(runner, root):
    from .config.settings import Config
    from .preview.reader import MAX_TEXT, text_prefix_notice
    from .search.service import DocumentService

    path = root / 'Synthetischer Text ohne Endung'
    path.write_bytes(b'Synthetischer Text\n' * 130_000)
    service = DocumentService(Config(preview_local_mb=0, preview_smb_external_mb=0))
    hit = SearchHit(path.name, '/Synthetisch/' + path.name, '', False, size=path.stat().st_size)
    data = {}
    for local in (True, False):
        route = ResolvedPath(str(path), local, Availability.LOCAL if local else Availability.REMOTE)
        service.resolver = SimpleNamespace(validated=lambda _: (route, None))
        preview = service.preview(hit, Event())
        if preview.kind != 'text' or len(preview.content) != MAX_TEXT or preview.notice != text_prefix_notice(hit.size):
            raise AssertionError('The start of the file is missing in the local or SMB preview.')
        data['lokal' if local else 'smb'] = preview.notice
    path.write_bytes(b'\0' + b'Binaer')
    from .preview.reader import ReaderTexts

    binary = service.preview(replace(hit, size=path.stat().st_size), Event())
    if binary.kind != 'message' or binary.online or binary.content != ReaderTexts.tr("No preview for this file type"):
        raise AssertionError('A binary file without an extension must show the hint about the file type.')
    runner.extra.update(vorschauen=data, binaer=binary.content)


def full_cache_case(runner, root):
    from .downloads import DownloadStore
    from .ui.open_confirmation import confirm_remote_open

    store = DownloadStore(root / 'ablage', max_mb=1, days=None)
    store.fetch('drive', 'synthetisch', 'Alt.txt', 1_000_000, '1',
                lambda path: path.write_bytes(b'x' * 1_000_000), Event())
    hit = SearchHit('Synthetisch.txt', '/Synthetisch/Neu.txt', '', False, size=104_000_000)
    room = store.capacity(hit.size)
    answer = confirm_remote_open(runner.window, (hit,), hit.size, space=room, file_station=False)
    runner.extra.update(antwort=answer, belegt_bytes=room.used, dateien=len(store.entries(verify=False)))
    if answer != 'cancel' or not runner.extra.get('oeffnen_abgebrochen') or len(store.entries(verify=False)) != 1:
        raise AssertionError('The shared question must allow canceling before the download.')


def cache_case(runner, root):
    from .config.settings import Config
    from .downloads import DownloadStore
    from .ui.download_history import DownloadHistory, DownloadHistoryTexts

    window = runner.window
    settings = window.prepare_settings('files')
    runner.surface_dialogs.add(settings)
    try:
        settings.show()
        settings.open_download_cache.click()
        actual = window.download_history
        if actual is None or not actual.isVisible() or actual.windowTitle() != DownloadHistoryTexts.tr("Cache"):
            raise AssertionError('“Show files …” does not open the cache.')
        actual.close()
        menu = window.application_menus[0]
        menu.aboutToShow.emit()
        entries = [item.text() for item in menu.actions()]
        if not {'downloads', 'download_cache'} <= {item.data() for item in menu.actions()}:
            raise AssertionError('Downloads or cache are missing in the File menu.')
    finally:
        settings.reject()
        window.finish_settings(settings, settings.result())
        runner.surface_dialogs.discard(settings)

    config = Config(dsm_url='https://nas.invalid', username='synthetisch', download_cache_mb=1)
    day = 86400
    store = DownloadStore(root / 'ablage', max_mb=1, days=None, clock=lambda: 100 * day)
    for name, age in (('Heute.txt', 0), ('Gestern.txt', 1), ('Alt.txt', 20)):
        store.clock = lambda age=age: (100 - age) * day
        store.fetch('drive', name, name, 4, '1', lambda path: path.write_bytes(b'test'), Event())
    store.clock = lambda: 100 * day
    service = SimpleNamespace(config=config, storage=lambda: store)
    dialog = DownloadHistory(window, runtime=SimpleNamespace(config=config, service=service),
                             model=SimpleNamespace(rows=()), files=None,
                             action=lambda _, run, ready: ready(run(Event())))
    runner.surface_dialogs.add(dialog)
    try:
        dialog.show()
        QApplication.processEvents()
        normal = dialog.table.height()
        dialog.showMaximized()
        QApplication.processEvents()
        if not dialog.windowFlags() & Qt.WindowType.WindowMaximizeButtonHint or dialog.table.height() < normal:
            raise AssertionError('The table must grow with the cache window, which can be maximized.')
        before = dialog.usage.text()
        menu = [action.text() for action in dialog.delete_menu.actions()]
        # Each entry names the space used afterwards, in any interface language.
        from .ui.download_history import DownloadHistoryTexts
        afterwards = DownloadHistoryTexts.tr('%1 (afterwards %2)').split('%2')[0].split('(')[-1].strip()
        if len(menu) != 5 or any(afterwards not in text for text in menu):
            raise AssertionError('The Delete menu needs five entries with the usage afterwards.')
        dialog.table.selectRow(1)
        dialog.delete_menu.actions()[0].trigger()
        dialog.delete_menu.actions()[1].trigger()
        after = [row['name'] for row in dialog.rows]
        runner.extra.update(dateimenue=entries, loeschen=menu, vorher=before, danach=dialog.usage.text(),
                            dateien=after, fuellbalken=dialog.progress.value(), maximierbar=True)
        if after != ['Heute.txt'] or store.disk_usage() != 4:
            raise AssertionError('Selection and retention period deleted the wrong files.')
    finally:
        dialog.close()
        runner.surface_dialogs.discard(dialog)
        dialog.deleteLater()


def downloads_case(runner, root):
    from .errors import UserCancelled
    from .transfer_progress import report

    window = runner.window
    downloads = window.transfers
    manager = downloads.manager
    target = root / 'Synthetisch.txt'
    target.write_bytes(b'test')
    def running(cancelled):
        report('downloading', 2, 4)
        cancelled.wait(8)
        raise UserCancelled()

    base = ('testlauf-0410', str(root))
    active, finished = manager.add((
        (base + ('aktiv',), 'Laufend.txt', 'drive', running, 4, 'app_cache'),
        (base + ('fertig',), target.name, 'drive', lambda _: target, 4),
    ), group=-1)
    downloads.show()

    measurements = {}
    def check():
        if not measurements:
            rows = {row.identifier: row for row in manager.snapshots()}
            if rows[active].state != 'downloading' or rows[finished].state != 'completed':
                return False
            downloads.refresh()
            table = downloads.table
            initial = table.height()
            downloads.dialog.showMaximized()
            QApplication.processEvents()
            labels = [table.horizontalHeaderItem(i).text() for i in range(table.columnCount())]
            actions = [table.item(i, 3).text() for i in range(table.rowCount())]
            maximized = bool(downloads.dialog.windowFlags() & Qt.WindowType.WindowMaximizeButtonHint)
            try:
                if len(labels) != 4 or not all(labels) or not downloads.cancel_all.isVisible():
                    raise AssertionError('Columns or “Cancel all” are missing in the download window.')
                if not all(actions) or not maximized or table.height() < initial:
                    raise AssertionError('Download actions or maximizing are missing.')
            except AssertionError:
                manager.cancel(active)
                downloads.dialog.close()
                raise
            row_number = next(i for i, row in enumerate(downloads.display_rows) if row.identifier == active)
            downloads.row_action(table.model().index(row_number, 3))
            measurements.update(spalten=labels, aktionen=actions, maximierbar=maximized)
            return False
        if manager.busy:
            return False
        downloads.refresh()
        if downloads.cancel_all.isVisible():
            raise AssertionError('“Cancel all” must be hidden after completion.')
        downloads.dialog.close()
        downloads.show()
        retained = any(row.identifier in (active, finished) for row in downloads.display_rows)
        downloads.dialog.close()
        if retained:
            raise AssertionError('Completed and canceled downloads must disappear on closing.')
        runner.extra.update(measurements, bereinigt=True)
        return True

    runner.wait_for(check, 10)


@contextmanager
def audit(runner, root):
    from .ui.pdf_audit_dialog import PdfAuditDialog

    settings = QSettings(str(root / 'layout.ini'), QSettings.Format.IniFormat)
    dialog = PdfAuditDialog(root / 'audit.sqlite', settings, config=runner.window.config)
    runner.surface_dialogs.add(dialog)
    try:
        yield dialog
    finally:
        dialog.close()
        runner.surface_dialogs.discard(dialog)
        dialog.deleteLater()


def audit_folder_case(runner, root):
    from .pdf_audit.analyzer import PdfResult
    from .ui.pdf_audit_marks import FILE_COLUMN

    paths = [str(root / f'Synthetisch {i}.pdf') for i in (1, 2)]
    with audit(runner, root) as dialog:
        dialog.filters.choose('status', 'all')
        for path in paths:
            dialog.model.add(PdfResult(path, 'text', pages=1))
        table = dialog.table
        table.setCurrentIndex(dialog.proxy.index(0, FILE_COLUMN))
        for row in range(dialog.proxy.rowCount()):
            table.selectionModel().select(dialog.proxy.index(row, FILE_COLUMN),
                                          QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows)
        dialog.show_details()
        start = len(runner.action_events)
        dialog.open_folder.click()
        menu = dialog.result_context_menu()
        from .ui.pdf_audit_results import AuditResultTexts
        # The menu entry is found by its translated caption, in any interface language.
        caption = AuditResultTexts.tr("Open containing folder")
        next(action for action in menu.actions() if action.text() == caption).trigger()
        actions = runner.action_events[start:]
        runner.extra['oeffnungen'] = actions
        expected = sorted(runner.report.clean(paths))
        if (len(actions) != 2 or any(action['art'] != 'explorer' or sorted(action['ziel']) != expected
                                     or action['ausgefuehrt'] for action in actions)):
            raise AssertionError('Both PDF folder actions must pass both files to Explorer.')


def recovery_case(runner, root):
    from .ocr.engine import OcrResult
    from .ocr.progress import file_progress, page_progress
    from .pdf_audit.cache import AuditCache

    pending = str(root / 'Offen.pdf')
    finished = str(root / 'Fertig.pdf')
    temporary = root / ('.sds-ocr-' + '1'*32 + '.tmp')
    protected = root / ('Fertig.pdf.pre-ocr-' + '2'*32 + '.bak')
    temporary.write_bytes(b'Synthetischer Zwischenstand')
    protected.write_bytes(b'Synthetische Sicherung')
    with audit(runner, root) as dialog:
        queue = dialog.auditOcr.queue
        queue.save(dict(config={}, allow_smb=False, mode='auto', replace_source=False,
                        skipped=0, roots=[str(root)]), [(finished, {}), (pending, {})])
        queue.finish(finished)
        with closing(AuditCache(dialog.cache_path)) as cache:
            cache.save_ocr(OcrResult(finished, backup=str(protected)))
        dialog.ocr_recovery.refresh()
        recovery = dialog.ocr_recovery
        _, entries = queue.load()
        dialog.receive_ocr(1, 2, None)
        dialog.status.setText(file_progress(2, 2, page_progress(3, 4, False)))
        runner.extra.update(dateifortschritt=dialog.status.text(),
                            gesamtfortschritt=dialog.progress.format(),
                            verarbeitete_dateien=dialog.progress.value(), dateien_gesamt=dialog.progress.maximum())
        # The parts come from the progress functions, so the check holds in every UI language.
        if (file_progress(2, 2, '') not in dialog.status.text()
                or page_progress(3, 4, False) not in dialog.status.text()
                or dialog.progress.value() != 1 or dialog.progress.maximum() != 2):
            raise AssertionError('The internal OCR must show the file, page and total progress.')
        runner.extra.update(ocr_fortsetzen=recovery.resume.text(), offene_dateien=recovery.pending,
                            verwerfen=not recovery.discard.isHidden(), aufraeumen=not recovery.clean.isHidden(),
                            zwischendateien=[str(item.path) for item in recovery.files])
        if (len(entries) != 1 or entries[0][0] != pending or recovery.pending != 1
                or recovery.resume.isHidden() or recovery.discard.isHidden() or recovery.clean.isHidden()
                or [item.path for item in recovery.files] != [temporary] or not protected.is_file()):
            raise AssertionError('OCR resuming or the protection of the backup differs.')


def abbyy_case(runner, root):
    from .ocr.exchange import ExchangeStore
    from .pdf_audit.analyzer import PdfResult

    incoming, outgoing = root / 'Eingang', root / 'Rückgabe'
    incoming.mkdir()
    outgoing.mkdir()
    results = []
    for name in ('Wartet', 'Arbeitet', 'Zurück', 'Fehler'):
        path = root / f'{name}.pdf'
        path.write_bytes(b'Synthetisches Original')
        results.append(PdfResult(str(path), 'none', pages=1))
    event = Event()

    def analyzer(path, event):
        return PdfResult(str(path), 'text' if Path(path).parent == outgoing else 'none', pages=1)

    with audit(runner, root) as dialog, closing(ExchangeStore(dialog.exchange.store_path)) as store:
        job = store.export(results, incoming, event, result_directory=outgoing, abbyy=True, analyzer=analyzer)
        for name in ('Arbeitet', 'Zurück', 'Fehler'):
            (incoming / f'{name}.pdf').unlink()
        (outgoing / 'Zurück.pdf').write_bytes(b'Synthetisches Ergebnis')
        (outgoing / 'Hot Folder Log Beispiel.txt').write_text('Fehler: Fehler.pdf · Synthetischer ABBYY-Befund', encoding='utf-8')
        rows = store.inspect(job['id'], event, analyzer=analyzer)
        dialog.exchange.show_rows(rows)
        table = dialog.exchange.table
        states = {table.item(row, 0).text(): table.item(row, 2).text() for row in range(table.rowCount())}
        # Row states are compared; the displayed words stay in the report only.
        statuses = {row.name: row.status for row in (*dialog.exchange.completed_rows, *dialog.exchange.rows)}
        runner.extra.update(abbyy_zustaende=states, abbyy_kennungen=statuses,
                            fortschritt=dialog.exchange.abbyy_progress.format(),
                            jetzt_pruefen=dialog.exchange.check_now.text())
        if (set(statuses.values()) != {'waiting', 'processing', 'ready', 'error'} or len(set(states.values())) != 4
                or dialog.exchange.abbyy_progress.value() != 1 or dialog.exchange.abbyy_progress.maximum() != 4
                or not dialog.exchange.check_now.isEnabled()):
            raise AssertionError('ABBYY must show four states and the return progress.')


def programs_case(runner, root):
    from .testlauf_setup import setup_data
    from .tool_states import status
    from .ui.setup_assistant import SetupAssistant
    from .ui.setup_programs import SETUP_ORDER

    window = runner.window
    updates = window.tool_updates
    originals = {key: updates.states[key] for key in SETUP_ORDER}
    for key, info in originals.items():
        updates.states[key] = replace(info, installed=True, **status('present'))
    try:
        dialog = SetupAssistant(window, step=3, inspect_only=True)
        try:
            runner.extra.update(setup_data(dialog))
            if (runner.extra['schritt_zustaende']['Programme'] != 'fertig'
                    or any(item['installationskaestchen'] for item in runner.extra['programme'])):
                raise AssertionError('Existing programs need a completed step without an installation checkbox.')
        finally:
            dialog.close()
    finally:
        updates.states.update(originals)


def capacity_case(runner, root):
    """Settings → Computing power: values of the PC, recommendation, memory needed, duration."""
    from .ocr.capacity import recommended
    from .ui.settings_processing import SettingsProcessingTexts
    window = runner.window
    settings = window.prepare_settings('processing')
    runner.surface_dialogs.add(settings)
    try:
        cores, memory = settings.ocr_system
        combo = settings.ocr_parallel
        first = combo.itemText(0)
        # Texts as the page writes them, in the interface language.
        expected = SettingsProcessingTexts.tr("Automatic (recommended: %1)").replace('%1', str(recommended(cores, memory)))
        system = SettingsProcessingTexts.tr("%n core(s) · %1 GB memory", '', cores).replace('%1', str(round(memory / 1024))) if cores and memory else ''
        runner.extra.update(kerne=cores, arbeitsspeicher_mb=memory, empfehlung=first,
                            dauer=settings.ocr_duration.text(), pc=settings.ocr_system_label.text())
        if not cores or not memory or settings.ocr_system_label.text() != system:
            raise AssertionError('Cores or memory were not determined.')
        if first != expected or combo.count() != max(cores, 1) + 1:
            raise AssertionError(f'The choice of simultaneous pages differs: {first}, {combo.count()} entries.')
        combo.setCurrentIndex(combo.findData(1))
        one_page = SettingsProcessingTexts.tr("%n page(s) at a time, needs about %1 GB memory.", '', 1).split('%1')[0]
        if not settings.ocr_parallel_help.text().startswith(one_page):
            raise AssertionError('The memory requirement does not follow the choice.')
        duration = SettingsProcessingTexts.tr("about %1 s per page · 100 pages %2 (%3)").split('%1')[1].split('%2')[0]
        if duration not in settings.ocr_duration.text():
            raise AssertionError('The estimated duration is missing.')
    finally:
        settings.reject()
        window.finish_settings(settings, settings.result())
        runner.surface_dialogs.discard(settings)
