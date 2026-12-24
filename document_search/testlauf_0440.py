"""Read-only acceptance checks for the account and Photos changes."""

from contextlib import nullcontext
from dataclasses import replace
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from .auth.credentials import CredentialVault, legacy_namespace
from .config.accounts import Account
from .config.settings import Config, SettingsStore
from .search.models import SearchHit


class _SyntheticCredentials:
    def __init__(self):
        self.values = {}

    def lock(self, *_args, **_kwargs):
        return nullcontext()

    def read(self, target):
        return self.values.get(target)

    def write(self, target, value):
        self.values[target] = value

    def delete(self, target):
        self.values.pop(target, None)


def account_data_step():
    start = perf_counter()
    with TemporaryDirectory() as temp:
        root = Path(temp)
        store = SettingsStore(root / 'settings.json')
        store.path.write_text(json.dumps({
            'dsm_url': 'https://nas.example.invalid', 'username': 'synthetic-main',
            'download_directory': str(root / 'downloads'),
        }), encoding='utf-8')
        books = {'search-history.json': '[]', 'saved-searches.json': '{}'}
        for name, content in books.items():
            (root / name).write_text(content, encoding='utf-8')
        config = store.load()
        if config.main_account_id != config.account_id or config.active_account_id != config.main_account_id:
            raise AssertionError('Das Bestandskonto wurde nicht zum Hauptkonto.')
        for name, content in books.items():
            if (store.account_data(config) / name).read_text(encoding='utf-8') != content:
                raise AssertionError('Die Bestandsdaten wurden nicht übernommen.')
        other = Account.from_config(Config(dsm_url=config.dsm_url, username='synthetic-other'),
                                    used=(config.accounts[0].color,))
        secondary = replace(config, accounts=(*config.accounts, other)).for_account(other.id)
        store.save(secondary)
        if store.load().account_id != config.main_account_id or store.account_data(secondary).exists():
            raise AssertionError('Hauptkonto und getrennte Ablage stimmen nicht.')
        payload = {'SYNOMDFSName': 'synthetic.jpg', 'SYNOMDSharePath': '/home/synthetic.jpg'}
        a = SearchHit.from_payload(payload, account_username=config.username)
        b = SearchHit.from_payload(payload, account_username=other.username)
        real = SearchHit.from_payload(dict(payload, SYNOMDPath='/volume1/homes/main/synthetic.jpg'))
        if a.file_identity == b.file_identity or real.file_identity != '/volume1/homes/main/synthetic.jpg':
            raise AssertionError('Der absolute NAS-Pfad identifiziert den Treffer nicht eindeutig.')
        credentials = _SyntheticCredentials()
        vault = CredentialVault(credentials, config.dsm_url, config.username)
        old = legacy_namespace(config.dsm_url, config.username) + '/password'
        credentials.write(old, 'temporary-verification-value')
        if vault.migrate_legacy() != 1 or vault.password() != 'temporary-verification-value' or credentials.read(old):
            raise AssertionError('Die Anmeldeinformation konnte nicht sicher übernommen werden.')
    return {'konten': 2, 'uebernommene_dateien': len(books), 'dauer_ms': (perf_counter() - start) * 1000}


def account_sessions_step():
    """Drive the real session and transport logic against generated responses."""
    from concurrent.futures import ThreadPoolExecutor
    from contextlib import contextmanager, nullcontext
    import io
    from threading import Barrier, Event, Lock
    from types import SimpleNamespace

    from .api.client import SEARCH_API
    from .api.transport import HttpsTransport
    from .auth.session import Session
    from .errors import AuthenticationError, SessionExpired
    from .search.search_load import SearchLoad
    from .search.service import DocumentService

    start = perf_counter()
    store = _SyntheticCredentials()
    primary = Config(dsm_url='https://sessions.example.invalid', username='synthetic-main')
    secondary = replace(primary, username='synthetic-other')
    attempts = []

    def denied(*args, **kwargs):
        attempts.append(1)
        raise AuthenticationError(400)

    def client(_session):
        return SimpleNamespace(login=denied, transport=SimpleNamespace())

    a = DocumentService(primary, store=store, client_factory=client)
    b = DocumentService(secondary, store=store, client_factory=client)
    a.vault().save_session(Session('synthetic-primary-sid', 900))
    b.vault().save_session(Session('synthetic-secondary-sid', 900))
    b.vault().save_device('synthetic-device', 'synthetic-token')
    b.vault().remember_password('synthetic-value')
    abort = Event()
    try:
        b.login('synthetic-value', None, abort)
    except AuthenticationError:
        pass
    session = b.vault().session()
    for previous in (session, None):
        try:
            b.sessions().recover(previous, abort)
        except SessionExpired:
            pass
    if len(attempts) != 1 or a.vault().session().sid != 'synthetic-primary-sid':
        raise AssertionError('Ein fehlgeschlagenes Konto wurde erneut angemeldet oder ein anderes Konto beeinflusst.')

    lock = Lock()
    ready = Barrier(6)
    four = Event()
    fifth = Event()
    finish = Event()
    active = peak = 0

    @contextmanager
    def response(_request, *, timeout):
        nonlocal active, peak
        with lock:
            active += 1
            peak = max(active, peak)
            if active == 4:
                four.set()
            elif active > 4:
                fifth.set()
        try:
            if not finish.wait(3):
                raise AssertionError('Die synthetischen Anfragen konnten nicht beendet werden.')
            yield io.BytesIO(b'{"success":true,"data":{}}')
        finally:
            with lock:
                active -= 1

    transports = [HttpsTransport(primary.dsm_url + (':5001' if i % 2 else '')) for i in range(6)]
    for transport in transports:
        transport._opener = SimpleNamespace(open=response)

    load = SearchLoad(emit=lambda *_args, **_values: None, quiet_s=0)

    def send(transport, api):
        ready.wait(timeout=3)
        with load.request('Seite') if api == SEARCH_API else nullcontext():
            return transport.post({'api': api})

    with ThreadPoolExecutor(max_workers=6) as pool:
        futures = [pool.submit(send, transport, SEARCH_API if i == 0 else 'SYNO.API.Info')
                   for i, transport in enumerate(transports)]
        try:
            if not four.wait(3) or fifth.wait(.05):
                raise AssertionError('Das gemeinsame NAS-Anfragelimit von vier wurde verletzt.')
        finally:
            finish.set()
        for future in futures:
            future.result()
    return {'anmeldeversuche': len(attempts), 'gleichzeitige_anfragen': peak,
            'dauer_ms': (perf_counter() - start) * 1000}


def account_bindings_step():
    from contextlib import closing
    import sqlite3

    from .drive.account_bindings import Bindings, drive_database, smb_evidence

    start = perf_counter()
    with TemporaryDirectory() as temp:
        path = Path(temp) / 'sys.sqlite'
        with closing(sqlite3.connect(path)) as database:
            database.executescript("""
                CREATE TABLE connection_table (
                    id, server_name, server_ip, host_name, server_port, username, linked, status,
                    private_key_pem, session, proxy_password
                );
                CREATE TABLE session_table (
                    conn_id, share_name, remote_path, sync_folder, is_shared_with_me, session_type
                );
                INSERT INTO connection_table VALUES
                    (1, 'synthetic-nas', '192.0.2.5', '', 443, 'peer', 1, 0, NULL, NULL, NULL),
                    (2, 'synthetic-nas', '192.0.2.5', '', 443, 'peer', 1, 0, NULL, NULL, NULL),
                    (3, 'other-nas', '192.0.2.6', '', 443, 'foreign', 1, 0, NULL, NULL, NULL);
                INSERT INTO session_table VALUES
                    (1, 'docs', '/', 'folder1', 0, 1),
                    (2, 'music', '/', 'folder2', 0, 1),
                    (3, 'foreign', '/', 'folder3', 0, 1);
            """)
        aliases = {'synthetic-nas'}
        drive, tasks, names = drive_database(path, aliases)
        remote = (r'\\synthetic-nas\docs', r'\\192.0.2.5\music', r'\\other-nas\foreign')
        credentials = (('Domain:target=synthetic-nas', r'synthetic-nas\peer'),
                       ('Domain:target=192.0.2.5', 'other-peer'),
                       ('Domain:target=other-nas', 'foreign'))
        smb = smb_evidence(remote, credentials, aliases | names)
        if drive != 'peer' or smb != {'synthetic-nas': 'peer', '192.0.2.5': 'other-peer'} or len(tasks) != 2:
            raise AssertionError('Die erzeugten Windows-Bindungen wurden nicht zusammengeführt.')
        active = smb_evidence(remote, credentials, aliases | names,
                              active_users=(('192.0.2.5', 'connected-peer'),))
        if active.get('192.0.2.5') != 'connected-peer':
            raise AssertionError('Der Benutzer der aktiven SMB-Sitzung geht vor gespeicherten Anmeldedaten.')
        empty_drive, _, _ = drive_database(path.with_name('absent.sqlite'), aliases)
        from .drive.account_bindings import AccountBindingTexts

        missing = Bindings(empty_drive, smb_evidence(remote, (), aliases))
        if missing.description().count(AccountBindingTexts.tr("not detected")) != 2 or path.with_name('absent.sqlite').exists():
            raise AssertionError('Fehlende Bindungen werden nicht als „nicht erkannt“ angezeigt.')
        with closing(sqlite3.connect(path)) as database:
            database.execute('BEGIN EXCLUSIVE')
            if drive_database(path, aliases)[0]:
                raise AssertionError('Eine gesperrte Datenbank muss die Erkennung verschieben.')
            database.rollback()
        if drive_database(path, aliases)[0] != drive:
            raise AssertionError('Bindung nach Freigabe der Datenbank nicht erkannt.')
    return {'drive_aufgaben': len(tasks), 'smb_ziele': len(smb), 'dauer_ms': (perf_counter() - start) * 1000}


def account_routes_step():
    from threading import Event

    from .drive.paths import PathMapping, PathResolver
    from .errors import ConfigurationError
    from .search.service import DocumentService

    start = perf_counter()
    config = Config(dsm_url='https://route.example.invalid', username='synthetic')
    drive = PathMapping('/docs', 'C:/Drive')
    smb = PathMapping('/docs', r'\\synthetic-nas\docs')
    hit = SearchHit('sample.pdf', '/docs/sample.pdf', '/volume1/docs/sample.pdf', False)
    allowed = {True, False}
    present = {drive.candidate(hit.share_path), smb.candidate(hit.share_path)}
    resolver = PathResolver((drive,), (smb,), exists=present.__contains__,
                            canonicalize=lambda path: path, allow_mapping=lambda local, _mapping: local in allowed)
    service = DocumentService(config, resolver=resolver)
    service._verify_bindings = True
    hit = service.own_hit(hit)
    if not service.file_route(hit).content_available:
        raise AssertionError('Der lokale Drive-Weg hat keinen Vorrang.')
    present.remove(drive.candidate(hit.share_path))
    if not service.file_route(hit).smb_verified:
        raise AssertionError('SMB wurde nach Wegfall von Drive nicht gewählt.')
    allowed.clear()
    service.remote_file = lambda *_args, **_kwargs: 'synthetic-download.pdf'
    if not service.obtain_file(hit, Event()).content_available:
        raise AssertionError('Der HTTPS-Rückfall lieferte keine heruntergeladene Kopie.')
    service.folder_access = lambda *_args: {'writable': False}
    try:
        service.require_write_folder('/docs', Event())
    except ConfigurationError:
        pass
    else:
        raise AssertionError('Fehlendes NAS-Schreibrecht muss die Aktion stoppen.')
    from types import SimpleNamespace
    from .drive.account_writes import write_checker
    from .ocr.queue import OcrQueue

    source = 'C:/Drive/sample.pdf'
    second_resolver = PathResolver((drive,), (), allow_mapping=lambda local, mapping: local and mapping == drive)
    second = DocumentService(replace(config, username='other', local_mappings=(drive,)),
                             resolver=second_resolver)
    checks = []
    second.folder_access = lambda path, _event: checks.append(path) or {'writable': True}
    runtime = SimpleNamespace(service=service, service_for_account={config.account_id: service,
                              second.account_id: second}.__getitem__)
    write = write_checker(runtime, config.account_id, accounts=(second.account_id,))
    with TemporaryDirectory() as folder:
        queue = OcrQueue(Path(folder) / 'audit.sqlite')
        queue.save({'account_id': config.account_id}, [(source, {'origin': {
            'account_id': second.account_id, 'share_path': '/docs/sample.pdf',
        }})])
        _, entries = queue.load()
        write(source, 'C:/Drive/OCR', Event(), entries[0][1]['origin'])
    if checks != ['/docs/OCR']:
        raise AssertionError('OCR muss den tatsächlichen NAS-Zielordner mit dem gespeicherten Trefferkonto prüfen.')
    return {'gepruefte_wege': 3, 'schreibrecht_abgelehnt': True, 'ocr_zielpruefungen': len(checks),
            'ocr_kontobindung_fortgesetzt': True, 'dauer_ms': (perf_counter() - start) * 1000}


def account_browser_step():
    from .drive.browser_profiles import plan_browser

    start = perf_counter()
    first = Config(dsm_url='https://browser.example.invalid', username='synthetic').with_account_settings()
    second = Account.from_config(replace(first, username='other'), name='Zweites Testkonto')
    config = replace(first, accounts=(*first.accounts, second))
    selected = config.for_account(second.id)
    url = 'https://browser.example.invalid/?test=1'
    profiles = Path('Synthetische-Profile')
    commands = {}
    for kind, executable in (('chrome', 'chrome.exe'), ('edge', 'msedge.exe'), ('firefox', 'firefox.exe')):
        available = {kind: executable}
        primary = plan_browser(replace(config, dsm_browser=kind), url, profiles, available=available)
        other = plan_browser(replace(selected, dsm_browser=kind), url, profiles, available=available)
        if primary.arguments == other.arguments or primary.create:
            raise AssertionError('Das Standardprofil und das Trefferprofil wurden nicht getrennt.')
        if kind == 'firefox' and ('-CreateProfile' not in other.create or '-no-remote' not in other.arguments):
            raise AssertionError('Firefox benötigt Profilanlage und einen getrennten Aufruf.')
        commands[kind] = {
            'standardprofil': list(primary.arguments),
            'trefferprofil': list(other.arguments),
            'profilanlage': list(other.create),
        }
    missing = plan_browser(replace(selected, dsm_browser='edge'), url, profiles, available={})
    if missing.arguments or not missing.notice:
        raise AssertionError('Ein fehlender Browser muss mit Hinweis auf den Windows-Standard zurückfallen.')
    return {'browser_aufrufe': commands, 'ersatzhinweis': bool(missing.notice),
            'dauer_ms': (perf_counter() - start) * 1000}


def account_switch_step(runner):
    window = runner.window
    config = window.config.with_account_settings()
    runner.extra['anzahl_konten'] = len(config.accounts)
    if len(config.accounts) < 2:
        runner.active['uebersprungen'] = True
        runner.extra['grund'] = 'Voraussetzung fehlt: zweites NAS-Konto'
        return
    previous = config.account_id
    target = next(account for account in config.accounts if account.id != previous)
    paths = window.search_history.path, window.saved_store.path
    try:
        if not window.account_controls.switch(target.id):
            raise AssertionError('Das zweite Konto ließ sich nicht aktivieren.')
        switched = window.config.account_id == target.id
        isolated = all(before != after for before, after in zip(
            paths, (window.search_history.path, window.saved_store.path)
        ))
        marker = window.account_controls.button.account == target.color
        runner.extra.update(konto_gewechselt=switched, getrennte_ablage=isolated,
                            konto_farbpunkt=marker)
        if not (switched and isolated and marker):
            raise AssertionError('Kontowechsel muss Ablage und sichtbare Kontoanzeige umstellen.')
    finally:
        window.account_controls.switch(previous)


def account_search_step():
    from threading import Barrier, Event

    from .drive.api import DriveResult, to_hit
    from .search.account_search import AccountSearch
    from .search.counts import NativeCounts
    from .search.models import SearchPage
    from .search.result_filters import ResultFilters
    from .search.service import SearchResults
    from .ui.results_model import ResultsModel

    started = perf_counter()
    config = Config(dsm_url='https://nas.example.invalid', username='synthetic-a').with_account_settings()
    first = config.accounts[0]
    second = Account.from_config(replace(config, username='synthetic-b'), name='Konto B')
    both = Barrier(2, timeout=5)
    calls = {first.id: [], second.id: []}

    class SyntheticService:
        def __init__(self, account):
            self.account = account
            self.private = '/volume1/homes/' + account.username + '/Drive/'

        def search(self, keyword, mode, offset, _event, *, size, **kwargs):
            calls[self.account.id].append(offset)
            if offset < 2:
                both.wait()
            rows = (
                SearchHit('Probe.jpg', '/home/Drive/Probe.jpg', self.private + 'Probe.jpg', False),
                SearchHit('Gemeinsam.jpg', '/photo/Gemeinsam.jpg', '/volume1/photo/Gemeinsam.jpg', False),
            )[offset:offset + size]
            return SearchResults(SearchPage(rows, 99, offset, size), (None,) * len(rows), keyword, mode)

        def indicate(self, _query, _event):
            return NativeCounts(2, 0, 0, 2, 0)

        def drive_search(self, _query, _event, *, directory, stop=None):
            mine = self.account == first
            photo = to_hit({
                'file_id': '123', 'name': 'Probe.jpg', 'type': 'file',
                'display_path': ('/mydrive/' if mine else '/shared-with-me/') + 'Probe.jpg',
                'path': '/Drive/Probe.jpg', 'owner': {'name': first.username},
                'team_folder_id': None,
            })
            return True, DriveResult((photo,)), ()

        def drive_rows(self, hits):
            return [(hit, None) for hit in hits]

    service = AccountSearch((account, SyntheticService(account)) for account in (first, second))
    model = ResultsModel()
    cancelled = Event()
    offset = 0
    for serial in range(1, 4):
        result = service.search('Probe', 'name', offset, cancelled, size=2, filters=None,
                                query_id='synthetic', query_serial=serial)
        model.append(result)
        offset = result.page.next_offset
    _, _, _, drive = service.drive_search(None, cancelled, {})
    model.append_rows(drive)
    ids = {first.id, second.id}
    rows = [hit for hit, _ in model.rows]
    shared = [hit for hit in rows if {item[0] for item in hit.visible_accounts} == ids]
    documents = service.indicate(None, cancelled).file
    deduplicated = documents - sum(max(0, len(hit.universal_accounts) - 1) for hit in rows)
    filtered = sum(ResultFilters(account_id=second.id).matches(hit, None) for hit in rows)
    if (offset, list(calls.values()), len(rows), len(shared), deduplicated, filtered) != (
            None, [[0, 1, 2], [0, 1, 2]], 3, 2, 3, 3):
        raise AssertionError('Kontensuche muss nachladen, zusammenführen und nach Sichtbarkeit filtern.')
    return {'konten': 2, 'seiten_je_konto': 3, 'nativ_gemeldet': documents,
            'zusammengefuehrt': len(shared), 'eindeutige_dateien': deduplicated,
            'treffer_kontofilter': filtered, 'dauer_ms': round((perf_counter() - started) * 1000, 1)}


def account_live_search_step(runner, text):
    from threading import Event

    from .search.account_search import AccountSearch
    from .search.nas_query import NasQuery
    from .ui.results_model import ResultsModel

    runner.report.remember_private_inputs(text)
    runtime = runner.window._runtime
    accounts = runtime.config.with_account_settings().accounts
    if len(accounts) < 2 or not text:
        runner.active['uebersprungen'] = True
        missing = 'zweites NAS-Konto' if len(accounts) < 2 else 'Suchtext für die gemeinsame Testdatei'
        runner.extra['grund'] = 'Voraussetzung fehlt: ' + missing
        return
    started = perf_counter()
    search = AccountSearch((item, runtime.service_for_account(item.id)) for item in accounts)
    query = NasQuery(text=text, mode='all')
    from secrets import token_hex

    page = search.search(text, query.mode, 0, Event(), size=100, filters=query,
                         query_id=token_hex(8), query_serial=1)
    model = ResultsModel()
    model.append(page)
    shared = sum(len(hit.visible_accounts) > 1 for hit, _ in model.rows)
    runner.extra.update(konten=len(accounts), zusammengefuehrt=shared, treffer=len(model.rows),
                        dauer_ms=round((perf_counter() - started) * 1000, 1))
    if not shared:
        raise AssertionError('Die gemeinsame Testdatei wurde nicht aus mehreren Konten zusammengeführt.')


def account_report_step():
    from .config.accounts import account_abbreviation
    from .testlauf_report import RecordedTransport, RunReport

    config = Config(dsm_url='https://nas.example.invalid', username='synthetic-user').with_account_settings()
    account = Account.from_config(config, name='Synthetische Kontoanzeige')
    report = RunReport()
    report.remember_accounts((account,))
    photo = SearchHit('Testbild-privat.png', '/photo/Testbild-privat.png',
                      '/volume1/photo/Testbild-privat.png', False, account_id=account.id)
    report.remember_secondary_hits(((photo, None),), 'main')
    transport = RecordedTransport(None, report, account_id=account.id, secondary=True)
    call, _ = transport.begin({'api': 'SYNO.Finder.FileIndexing.Search', 'method': 'search',
                               'keyword': json.dumps(photo.name), 'size': '1'})
    result = report.clean({'aufruf': call, 'anzeige': f'{account.name} · {account.username} · {photo.nas_path}'})
    serialized = json.dumps(result)
    if any(value in serialized for value in (account.name, account.username, photo.name, account.id)):
        raise AssertionError('Fremdkontodaten stehen im Bericht.')
    if result['aufruf'].get('konto') != account_abbreviation(account.id) or 'suchausdruck' in call:
        raise AssertionError('Der API-Bericht benötigt ein Kürzel und technische Messwerte.')
    return {'kontokuerzel': 1, 'geschwaerzte_werte': 3, 'nas_aufrufe': 0}


def diagnostic_rollover_step():
    """Check appending during a Windows sharing violation and eventual rotation."""
    from contextlib import redirect_stderr
    from io import StringIO
    import logging
    import os

    from .diagnostics import DiagnosticFileHandler

    with TemporaryDirectory() as directory:
        path = Path(directory) / 'diagnostics.log'
        path.write_text('Vor der Sperre\n', encoding='utf-8')
        handler = DiagnosticFileHandler(path, maxBytes=1, backupCount=1, encoding='utf-8', delay=True)
        if os.name != 'nt':
            rotate = handler.rotate

            def locked_rotate(*_paths):
                raise PermissionError('Synthetische Windows-Dateisperre')

            handler.rotate = locked_rotate
        stderr = StringIO()
        try:
            with redirect_stderr(stderr), path.open(encoding='utf-8'):
                for text in ('Während der Sperre 1', 'Während der Sperre 2'):
                    handler.handle(logging.makeLogRecord({'msg': text}))
            if handler.retry_rollover_at <= 0:
                raise AssertionError('Die Dateisperre hat den Protokollwechsel nicht verhindert.')
            if os.name != 'nt':
                handler.rotate = rotate
            handler.retry_rollover_at = 0
            with redirect_stderr(stderr):
                handler.handle(logging.makeLogRecord({'msg': 'Nach der Sperre'}))
        finally:
            handler.close()
        before = path.with_suffix('.log.1').read_text(encoding='utf-8').splitlines()
        after = path.read_text(encoding='utf-8').splitlines()
        if before != ['Vor der Sperre', 'Während der Sperre 1', 'Während der Sperre 2'] or after != ['Nach der Sperre']:
            raise AssertionError('Beim gesperrten Protokollwechsel gingen Einträge verloren.')
        if stderr.getvalue():
            raise AssertionError('Der Protokollwechsel schrieb einen Fehler in die Konsole.')
    return {'eintraege': 4, 'wechsel_nach_freigabe': True, 'windows_dateisperre': os.name == 'nt'}
