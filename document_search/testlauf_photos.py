"""Synthetic folder mapping used by the test run and isolated unit tests."""

import json
from pathlib import PurePosixPath
from threading import Event
from time import perf_counter, time

from .api.client import DsmClient
from .auth.session import Session
from .config.settings import Config
from .errors import SearchError
from .search.models import SearchHit
from .photos.api import PERSONAL, SHARED, PhotoFolders, PhotosApi, PhotosCatalog, photo_location


class SyntheticPhotos:
    def __init__(self, permission='management'):
        self.requests = []
        self.permission = permission
        self.version = 1

    def post(self, params):
        api, method = params['api'], params['method']
        self.requests.append((api, method))
        if api == 'SYNO.API.Info':
            payload = {name: {'minVersion': 1, 'maxVersion': 7, 'requestFormat': 'JSON'}
                       for name in params['query'].split(',')}
        elif api.endswith('.Setting.User'):
            payload = {'team_space_permission': self.permission}
        elif api.endswith('.Browse.Album'):
            payload = {'list': [{'id': 12, 'name': 'Probealbum', 'version': self.version, 'item_count': 2}]}
        elif api.endswith('.Sharing.Misc'):
            payload = {'list': []}
        elif 'album_id' in params:
            payload = {'list': [{'id': 19, 'owner_user_id': 0}, {'id': 500, 'owner_user_id': 7}]}
        elif api.endswith('.Browse.Diff'):
            if method == 'get_version':
                payload = {'diff_version': self.version, 'version_time': 100 + self.version}
            else:
                payload = {'item': {'delete': [19]}, 'has_next': False}
        elif api.endswith('.Browse.Folder'):
            payload = {'folder': {'id': 22 if api.startswith(SHARED) else 17, 'name': '/Album'}}
        elif api.endswith('.Search.Filter'):
            payload = {
                'general_tag': [{'id': 11, 'name': 'Synthetischer Tag'}],
                'person': [{'id': 12, 'name': 'Erfundene Person'}],
                'geocoding': [{'id': 13, 'name': 'Beispielland',
                               'children': [{'id': 14, 'name': 'Beispielstadt'}]}],
            }
        elif api.endswith('.Search.Search') and method == 'suggest':
            keyword = json.loads(params['keyword'])
            payload = {'list': [{'id': 11, 'type': 'general_tag', 'name': 'Synthetischer Tag'}]
                       if keyword in 'synthetischer tag' else []}
        elif method == 'list' and 'folder_id' not in params and 'geocoding_id' in json.loads(params.get('additional', '[]')):
            cities = ('Beispielstadt', 'Beispielstadt', 'Beispielstadt', 'Andere Stadt')
            payload = {'list': [
                {'id': identifier, 'filename': f'Bild{identifier}.jpg', 'folder_id': 22, 'time': 1700000000,
                 'additional': {'gps': {'latitude': 48.0, 'longitude': 9.0}, 'address': {'city': city}}}
                for identifier, city in enumerate(cities, 90)] + [
                {'id': 19, 'filename': 'IMG-20231114-WA0001.jpg', 'folder_id': 22, 'time': 1700300000},
            ]}
        elif method == 'list_with_filter' or 'general_tag_id' in params or 'favorite_only' in params:
            if method == 'list_with_filter' and any(json.loads(params[key]) != [identifier] for key, identifier in (
                    ('general_tag', 11), ('person', 12), ('geocoding', 14)) if key in params):
                raise AssertionError('Photos-Filterkennung wurde nicht richtig übertragen.')
            items = [{
                'id': identifier, 'filename': f'Probe.{extension}',
                'folder_id': 22 if api.startswith(SHARED) else 17,
                'time': 1700000000, 'filesize': 42, 'type': 'photo',
                'additional': {'tag': [{'id': 11, 'name': 'Synthetischer Tag'}],
                               'person': [{'id': 12, 'name': 'Erfundene Person'}],
                               'address': {'city': 'Beispielstadt'}},
            } for identifier, extension in ((1, 'jpg'), (2, 'dng'))]
            payload = {'list': items}
        elif api.endswith('.Browse.Item') and method == 'get':
            if params['version'] != '7':
                raise AssertionError('Browse.Item get benötigt für die Testdaten Version 7.')
            ids = json.loads(params['id'])
            if json.loads(params['additional']) == ['thumbnail']:
                return {'success': True, 'data': {'list': [{'id': ids[0], 'additional': {
                    'thumbnail': {'sm': 'ready', 'xl': 'ready', 'm': 'broken',
                                  'unit_id': 32, 'cache_key': 'synthetic'},
                }}]}}
            payload = {'list': [{'id': identifier, 'additional': {
                'tag': [{'id': 1, 'name': 'Synthetischer Tag'}],
                'person': [{'id': 2, 'name': 'Erfundene Person'}],
                'address': {'route': 'Beispielstraße', 'city': 'Beispielstadt', 'country': 'Beispielland'},
                'gps': {'latitude': 51.0, 'longitude': 10.0}, 'favorite': True,
                'exif': {'camera': 'Beispielkamera', 'lens': 'Beispielobjektiv'},
                'rating': 4, 'description': 'Synthetische Bildbeschreibung',
            }} for identifier in ids]}
        else:
            offset = json.loads(params['offset'])
            folder = json.loads(params['folder_id'])
            if folder == 22:
                items = [{'id': 19, 'filename': 'Beispiel.jpg'}]
            elif offset == 0:
                items = [{'id': item, 'filename': f'Probe-{item:03}.jpg'} for item in range(5000)]
            else:
                items = [{'id': 5000, 'filename': 'Beispiel.jpg'}, {'id': 5001, 'filename': 'Beispiel.dng'}]
            payload = {'list': items}
        return {'success': True, 'data': payload}


    def stream(self, params, *, max_bytes, cancelled):
        self.requests.append((params['api'], params['method']))
        if json.loads(params['id']) != 32 or json.loads(params['type']) != 'unit':
            raise AssertionError('Die Miniatur muss mit der Vorschaueinheit angefragt werden.')
        if not cancelled.is_set():
            yield b'\xff\xd8\xffsynthetic\xff\xd9'


def photo_mapping_step():
    started = perf_counter()
    backend = SyntheticPhotos()
    client = DsmClient(backend, session=Session('synthetic-photos', time() + 600, False))
    api = PhotosApi(client, Event(), PhotosCatalog())
    folders = PhotoFolders()
    config = Config(username='synthetic')
    personal = SearchHit('Beispiel.jpg', '/home/Photos/Album/Beispiel.jpg',
                         '/volume1/homes/synthetic/Photos/Album/Beispiel.jpg', False)
    shared = SearchHit('Beispiel.jpg', '/photo/Album/Beispiel.jpg', '/volume1/photo/Album/Beispiel.jpg', False)
    one = folders.find(api, photo_location(personal, config.username))
    cold = (perf_counter() - started) * 1000
    warm_started = perf_counter()
    pair = folders.find(api, (PERSONAL, '/Album', 'Beispiel.dng'))
    warm = (perf_counter() - warm_started) * 1000
    if len(backend.requests) != 4 or one is None or pair is None or (one.item_id, pair.item_id) != (5000, 5001):
        raise AssertionError('Ordnerauflösung, Seitennachladen oder Photos-Cache sind fehlerhaft.')
    two = folders.find(api, photo_location(shared, config.username))
    if two is None or two.space != SHARED or two.item_id != 19 or len(backend.requests) != 7:
        raise AssertionError('Persönlicher und freigegebener Photos-Bereich wurden vermischt.')
    return {'ordner': 2, 'seiten': 3, 'abrufe': 6,
            'kalt_ms': round(cold, 3), 'warm_ms': round(warm, 3),
            'ziel_warm_unter_300_ms': warm < 300}


def photo_hit(path):
    return SearchHit(PurePosixPath(path).name, path, '', False)


def skip_photos(runner, cause):
    runner.active['uebersprungen'] = True
    runner.extra['grund'] = 'Voraussetzung fehlt: ' + cause


def run_photo_step(runner, operation, verify):
    from .ui.workers import Task

    window = runner.window
    window.request_id += 1
    identifier = window.request_id
    outcomes = []
    task = Task(identifier, 'testlauf_photos', operation)
    task.signals.completed.connect(lambda _identity, _kind, value: outcomes.append(value))
    task.signals.failed.connect(lambda *_: outcomes.append(None))
    task.signals.finished.connect(window.finished)
    window.jobs[identifier] = task
    window._tasks.photos_pool.start(task)

    def ready():
        if not outcomes:
            return False
        if outcomes[0] is None:
            raise AssertionError('Photos-Messung konnte nicht abgeschlossen werden.')
        verify(outcomes[0])
        return True

    runner.wait_for(ready)


def photo_live_mapping_step(runner, path):
    if not path:
        skip_photos(runner, 'Bild im Test-Album')
        return
    runner.report.remember_private_inputs(path, PurePosixPath(path).name)
    service = runner.window.service
    hit = photo_hit(path)

    def measure(event):
        times = []
        for _ in range(2):
            started = perf_counter()
            try:
                entry = service.photos_entry(hit, event)
            except SearchError:
                return [], 'Synology Photos mit Leseberechtigung'
            times.append(round((perf_counter() - started) * 1000, 3))
            if entry is None:
                return times, 'Bild im Test-Album'
        return times, ''

    def verify(result):
        times, missing = result
        if missing:
            skip_photos(runner, missing)
            return
        runner.extra.update(zuordnungen=2, erster_abruf_ms=times[0], folgeabruf_ms=times[1],
                            hintergrund=True, ziel_ms=300,
                            ziel_unter_300_ms=all(elapsed < 300 for elapsed in times))

    run_photo_step(runner, measure, verify)


def photo_details_step():
    backend = SyntheticPhotos()
    client = DsmClient(backend, session=Session('synthetic-photos', time() + 600, False))
    api = PhotosApi(client, Event(), PhotosCatalog())
    started = perf_counter()
    entry = PhotoFolders().find(api, (SHARED, '/Album', 'Beispiel.jpg'))
    metadata = api.details(entry)
    fields = {name for name, _ in metadata.rows()} if metadata else set()
    if fields != {'Tags', 'Ort', 'Kamera', 'Objektiv', 'Personen', 'Bewertung', 'Beschreibung', 'Favorit'} or metadata.coordinates != (51.0, 10.0):
        raise AssertionError('Photos-Dateiinformationen sind unvollständig.')
    if len(backend.requests) != 5 or backend.requests[-1] != (SHARED + '.Browse.Item', 'get'):
        raise AssertionError('Photos-Dateiinformationen müssen per Metadatenabruf geladen werden.')
    return {'metadatenfelder': len(fields), 'abrufe': len(backend.requests),
            'dauer_ms': round((perf_counter() - started) * 1000, 3)}


def photo_live_details_step(runner, path):
    if not path:
        skip_photos(runner, 'Bild im Test-Album')
        return
    runner.report.remember_private_inputs(path, PurePosixPath(path).name)
    service = runner.window.service
    hit = photo_hit(path)

    def measure(event):
        started = perf_counter()
        try:
            details = service.photos_details(hit, event)
        except SearchError as error:
            return None, round((perf_counter() - started) * 1000, 3), type(error).__name__
        return details, round((perf_counter() - started) * 1000, 3), ''

    def verify(result):
        details, elapsed, error = result
        runner.extra.update(dauer_ms=elapsed)
        if error:
            runner.extra['photos_fehler'] = error
            raise AssertionError('Photos hat den Metadatenabruf für das angegebene Bild abgelehnt.')
        if details is None:
            raise AssertionError('Photos hat keine Metadatenzeile für das angegebene Bild geliefert.')
        fields = [label for label, _ in details.rows()]
        runner.extra.update(metadatenfelder=len(fields), vorhandene_felder=fields,
                            gps_vorhanden=details.coordinates is not None)

    run_photo_step(runner, measure, verify)


def photo_search_step():
    from .photos.search import photos_across_accounts
    from .search.account_search import account_row
    from .search.nas_query import NasQuery
    from .search.result_filters import ResultFilters
    from .search.service import DocumentService
    from .testlauf_0440 import _SyntheticCredentials
    from .ui.results_model import ResultsModel

    config = Config(dsm_url='https://photos.example.invalid', username='synthetic').with_account_settings()
    backend = SyntheticPhotos()
    service = DocumentService(config, store=_SyntheticCredentials(),
                              client_factory=lambda session: DsmClient(backend, session=session))
    service.vault().save_session(Session('synthetic-photos', time() + 600, True))
    query = NasQuery(text='Probe', photos=True, photo_tag='synthetisch', photo_place='beispielstadt',
                     photo_person='erfundene')
    started = perf_counter()
    outcome = photos_across_accounts(((config.accounts[0], service),), query, Event())
    model = ResultsModel()
    universal = SearchHit('Probe.jpg', '/photo/Album/Probe.jpg', '/volume1/photo/Album/Probe.jpg', False,
                          extension='jpg')
    model.append_rows((account_row(universal, config.accounts[0], None),))
    model.append_rows(outcome.rows)
    filters = ResultFilters(photos_only=True, photo_tag='synthetisch', photo_place='beispielstadt',
                            photo_person='erfundene')
    filtered = sum(filters.matches(hit, path) for hit, path in model.rows)
    merged = sum(hit.from_photos and hit.source == 'universal' for hit, _ in model.rows)
    if not outcome.complete or (len(model.rows), merged, filtered, len(model.photo_primary)) != (4, 1, 4, 2):
        raise AssertionError('Photos-Suche muss Treffer filtern, zusammenführen und JPG mit DNG verbinden.')
    return {'photo_treffer': len(outcome.rows), 'zusammengefuehrt': merged, 'gefiltert': filtered,
            'aufnahmepaare': len(model.photo_primary),
            'dauer_ms': round((perf_counter() - started) * 1000, 3)}


def photo_pair_step():
    from dataclasses import replace
    from types import SimpleNamespace
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication, QMainWindow
    from .search.facets import counts
    from .search.result_filters import ResultFilters
    from .ui.kit import Table
    from .photos.api import PhotoEntry
    from .search.service import DocumentService
    from .ui.drive_controller import DriveController
    from .ui.main.results import ResultsController, ResultsControls
    from .ui.result_merging import projected_photo_rows, transfer_hits
    from .ui.results_model import ResultsModel, ResultsProxy

    app = QApplication.instance() or QApplication([])
    jpg = SearchHit('Probe.jpg', '/photo/Probe.jpg', '/photo/Probe.jpg', False, 'jpg',
                    source='photos', from_photos=True, photo_taken='2026-11-28', photo_tags=('Probe',))
    dng = replace(jpg, name='Probe.dng', extension='dng', share_path='/photo/Probe.dng',
                  nas_path='/photo/Probe.dng')
    other = replace(dng, photo_taken='2026-11-26')
    model = ResultsModel()
    proxy = ResultsProxy()
    proxy.setSourceModel(model)
    table = Table(fill=0)
    table.setModel(proxy)
    table.setSelectionBehavior(Table.SelectionBehavior.SelectRows)
    calls = []
    owner = QMainWindow()
    owner.table, owner.proxy = table, proxy
    owner.config = Config(dsm_url='https://nas.example.invalid', username='synthetic',
                          photos_shared=True, photos_web_url='https://photos.example.invalid/bilder')
    owner.service = DocumentService(owner.config)
    owner.service.photos_api = lambda _: SimpleNamespace(folder_id=lambda space, folder: 17)
    owner.service.photos_entry = lambda *args, **kwargs: PhotoEntry(SHARED, 42, 'Probe.jpg', '/')
    drive = DriveController(owner)
    opened = []
    drive.open_account_url = lambda url, hit, application: opened.append(url)
    drive.action = lambda kind, operation, ready: ready(operation(Event()))
    services = SimpleNamespace(files=SimpleNamespace(act=lambda hit, action: calls.append((hit, action))),
                               drive=drive)
    controls = ResultsControls(table, None, model, None, proxy, None, table)
    controller = ResultsController(SimpleNamespace(demo=True), None, controls, None, services, None)
    owner.model, owner.selected_rows, owner.selected = model, controller.selected_rows, controller.selected
    model.append_rows(((jpg, None), (dng, None)))
    if (len(model.rows), proxy.visible_hits, proxy.rowCount()) != (2, 1, 1):
        raise AssertionError('Ein Dateipaar muss in der Liste als ein Treffer erscheinen.')
    if (proxy.index(0, 0).data(), proxy.index(0, 1).data()) != ('Probe · JPG + DNG', 'JPG + DNG'):
        raise AssertionError('Name und Typ des Paars fehlen.')
    facets = counts(tuple(projected_photo_rows(model)), ResultFilters())
    table.selectRow(0)
    menu = controller.result_context_menu(jpg, None)
    actions = {action.data(): action for action in menu.actions() if isinstance(action.data(), str)}
    actions['open_dng'].trigger()
    actions['download_dng'].trigger()
    if calls != [(dng, 'open'), (dng, 'download')]:
        raise AssertionError('Dateiaktionen für DNG zeigen auf die falsche Datei.')
    if transfer_hits(model, controller.selected_rows()) != (jpg, dng):
        raise AssertionError('Download muss beide Dateien aufnehmen.')
    model.clear()
    model.append_rows(((dng, None),))
    table.selectRow(0)
    model.append_rows(((jpg, None),))
    if controller.selected()[0] != jpg or controller.selected_rows()[0][0] != jpg:
        raise AssertionError('Die Auswahl muss beim Nachladen auf derselben Aufnahme bleiben.')
    model.clear()
    model.append_rows(((jpg, None), (other, None)))
    if proxy.visible_hits != 2:
        raise AssertionError('Aufnahmen mit unterschiedlichen Daten dürfen kein Paar bilden.')
    model.clear()
    model.append_rows(((jpg, None), (dng, None)))
    model.pair_photos = False
    model.update_photo_pairs()
    if proxy.visible_hits != 2 or proxy.index(0, 0).data(Qt.ItemDataRole.DisplayRole) != jpg.name:
        raise AssertionError('Ausgeschaltete Paare zeigen beide Einzeldateien.')
    if facets['photos']['photo_tags'] != {'Probe': 1}:
        raise AssertionError('Die Filterzähler müssen das Paar einmal zählen.')
    table.clearSelection()
    universal = replace(jpg, source='universal', from_photos=False)
    outside = replace(universal, share_path='/music/Probe.jpg', nas_path='/music/Probe.jpg')
    inside_menu = controller.result_context_menu(universal, None)
    outside_menu = controller.result_context_menu(outside, None)
    action = next((action for action in inside_menu.actions() if action.data() == "open_photos"), None)
    if action is None or any(action.data() == "open_photos" for action in outside_menu.actions()) or opened:
        raise AssertionError('Photos-Menüeintrag muss lokal anhand des Bereichs erscheinen.')
    action.trigger()
    if opened != ['https://photos.example.invalid/bilder/#/shared_space/folder/17/item/42']:
        raise AssertionError('Die Photos-Adresse muss den Alias und beide IDs enthalten.')
    table.close()
    owner.close()
    return {'photos_browser': opened[0], 'zeilen_mit_paar': 1, 'treffer_mit_paar': 1, 'zeilen_ohne_paar': proxy.visible_hits,
            'kontextmenue': ['DNG öffnen', 'DNG herunterladen'], 'facetten': facets['photos']['photo_tags']}


def photo_live_search_step(runner, tag):
    from .search.nas_query import NasQuery

    if not tag:
        skip_photos(runner, 'Tag des Test-Albums')
        return
    runner.report.remember_private_inputs(tag)
    service = runner.window.service
    query = NasQuery(photos=True, photo_tag=tag)

    def measure(event):
        started = perf_counter()
        try:
            rows, _, _ = service.photos_search(query, event)
        except SearchError:
            rows = ()
        return len(rows), round((perf_counter() - started) * 1000, 3)

    def verify(result):
        count, elapsed = result
        if not count:
            skip_photos(runner, 'Test-Album mit lesbarem Photos-Tag')
            return
        runner.extra.update(photo_treffer=count, dauer_ms=elapsed)

    run_photo_step(runner, measure, verify)


def photo_failure_step():
    from .errors import ApiError
    from .photos.api import PhotosUnavailable, photo_notice
    from .photos.search import PhotoSearchResult

    statuses = {
        'fehlt': PhotoSearchResult(complete=False, errors=(PhotosUnavailable(),)).status(),
        'verweigert': PhotoSearchResult(complete=False, errors=(ApiError(105),)).status(),
        'leer': PhotoSearchResult().status(),
    }
    if (photo_notice(PhotosUnavailable()) not in statuses['fehlt'] or photo_notice(ApiError(105)) not in statuses['verweigert']
            or 'Keine passenden Fotos' not in statuses['leer']):
        raise AssertionError('Die drei Photos-Zustände benötigen verständliche Hinweise.')
    return {'fehlerfaelle': len(statuses)}


def photo_parallel_step(runner):
    """Hold the two Photos workers while the normal search queue makes progress."""
    from .ui.workers import Task

    window = runner.window
    tasks = window._tasks
    release = Event()
    started = (Event(), Event())
    ordinary = Event()
    times = {}
    begin = perf_counter()

    def make_task(kind, operation):
        tasks.request_id += 1
        return Task(tasks.request_id, kind, operation)

    def slow_photo(index):
        def read(cancelled):
            started[index].set()
            if not cancelled.is_set():
                release.wait(5)
        return read

    photos = tuple(make_task(kind, slow_photo(index))
                   for index, kind in enumerate(('testlauf_photos_tags', 'testlauf_photos_erstabruf')))
    for task in photos:
        tasks.start_photos_task(task)

    def normal_search(_cancelled):
        times['suche_ms'] = round((perf_counter() - begin) * 1000, 2)
        ordinary.set()

    def ready():
        if ordinary.is_set():
            pending = all(not task.finished_event.is_set() for task in photos)
            release.set()
            if not pending:
                raise AssertionError('Die reguläre Suche muss vor den langsamen Photos-Aufträgen fertig sein.')
            runner.extra.update(times, photos_waehrend_suche=2)
            return True
        if perf_counter() - begin > 3:
            release.set()
            raise AssertionError('Die Photos-Aufträge blockieren die reguläre Suche.')
        if all(flag.is_set() for flag in started) and 'eingereiht_ms' not in times:
            times['eingereiht_ms'] = round((perf_counter() - begin) * 1000, 2)
            task = make_task('testlauf_photos_regulaere_suche', normal_search)
            tasks.connect_task(task)
            tasks.pool.start(task)
        return False

    runner.wait_for(ready, 4)


def photo_permissions_step():
    from .photos.search import search_photos
    from .search.nas_query import NasQuery

    observed = {}
    for permission in ('management', 'entry', 'none'):
        backend = SyntheticPhotos(permission)
        client = DsmClient(backend, session=Session('synthetic-photos', time() + 600, False))
        api = PhotosApi(client, Event(), PhotosCatalog())
        hits, complete, errors = search_photos(api, NasQuery(photos=True, photo_tag='synthetisch'),
                                             username='synthetic', limit=50)
        disallowed = [request for request in backend.requests if request[0].startswith(SHARED + '.')]
        if not complete or errors or not hits or (bool(disallowed) != (permission == 'management')):
            raise AssertionError('Photos-Abfragen beachten die Rechte des freigegebenen Bereichs nicht.')
        entry = PhotoFolders().find(api, (SHARED, '/Album', 'Beispiel.jpg'))
        if (entry is None) != (permission == 'none'):
            raise AssertionError('Ordnerbezogener Photos-Abruf beachtet die Rechte nicht.')
        observed[permission] = {'suchtreffer': len(hits), 'ordnerzugriff': entry is not None}
    return {'freigegebener_bereich': observed}



def photo_thumbnail_step():
    backend = SyntheticPhotos()
    api = PhotosApi(DsmClient(backend, session=Session('synthetic', time() + 600, False)), Event(), PhotosCatalog())
    entry = PhotoFolders().find(api, (SHARED, '/Album', 'Beispiel.jpg'))
    if any(not api.thumbnail(entry, size) for size in ('sm', 'xl')) or api.thumbnail(entry, 'm') is not None:
        raise AssertionError('Miniatur oder Vorschau wurde trotz Zustand ready nicht geladen.')
    transfers = sum(name.endswith('.Thumbnail') for name, _ in backend.requests)
    if transfers != 2:
        raise AssertionError('Für eine defekte Miniatur darf kein Bildtransfer erfolgen.')
    return {'miniatur_abrufe': transfers, 'defekte_groesse_uebersprungen': True}



def photo_diff_step():
    from pathlib import Path
    from tempfile import TemporaryDirectory

    backend = SyntheticPhotos()
    session = Session('synthetic', time() + 600, False)
    api = PhotosApi(DsmClient(backend, session=session), Event(), PhotosCatalog())
    location = (SHARED, '/Album', 'Beispiel.jpg')
    with TemporaryDirectory() as directory:
        path = Path(directory) / 'photos.sqlite3'
        first = PhotoFolders()
        first.bind(path)
        assert first.find(api, location).item_id == 19
        baseline = len([call for call in backend.requests if call[0].endswith('.Browse.Folder')])
        restarted = PhotoFolders()
        restarted.bind(path)
        assert restarted.find(api, location).item_id == 19
        retained = len([call for call in backend.requests if call[0].endswith('.Browse.Folder')])
        backend.version = 2
        updated = PhotoFolders()
        updated.bind(path)
        assert updated.find(api, location).item_id == 19
        refreshed = len([call for call in backend.requests if call[0].endswith('.Browse.Folder')])
        if (baseline, retained, refreshed) != (1, 1, 2):
            raise AssertionError('Die Ordnerzuordnung muss einen Neustart überleben und bei Änderungen neu geladen werden.')
    return {'neustart_ohne_ordnerabruf': True, 'ordner_nach_aenderung_erneuert': True}



def photo_rating_step():
    from .photos.search import search_photos
    from .search.nas_query import NasQuery

    backend = SyntheticPhotos()

    def post(params):
        if params['method'] == 'list_with_filter' and json.loads(params.get('rating', '[]')) != [4, 5]:
            raise AssertionError('Bei vier Sternen müssen vier und fünf abgefragt werden.')
        if 'favorite_only' in params and json.loads(params['favorite_only']) is not True:
            raise AssertionError('Favoriten müssen serverseitig eingegrenzt werden.')
        return original(params)

    original = backend.post
    backend.post = post
    api = PhotosApi(DsmClient(backend, session=Session('synthetic', time() + 600, False)), Event(), PhotosCatalog())
    query = NasQuery(photos=True, photo_rating=4, photo_favorite=True)
    hits, complete, errors = search_photos(api, query, username='synthetic', limit=50)
    if not complete or errors or len(hits) != 4:
        raise AssertionError('Die Schnittmenge für Bewertung und Favoriten fehlt.')
    return {'bewertung_ab': 4, 'nur_favoriten': True, 'treffer': len(hits)}



def photo_album_step():
    from pathlib import Path
    from tempfile import TemporaryDirectory

    from .photos.albums import AlbumIndex
    from .photos.folder_cache import FolderCache

    backend = SyntheticPhotos()
    api = PhotosApi(DsmClient(backend, session=Session('synthetic', time() + 600, False)), Event(), PhotosCatalog())
    with TemporaryDirectory() as directory:
        cache = FolderCache(Path(directory) / 'photos.sqlite3')
        index = AlbumIndex(cache)
        index.refresh(api, shared=True)
        if index.memberships(SHARED, 19) != ('Probealbum',) or index.memberships(PERSONAL, 500) != ('Probealbum',):
            raise AssertionError('Albumzuordnung muss persönliche und freigegebene Fotos unterscheiden.')
        AlbumIndex(cache).refresh(api, shared=True)
        reads = backend.requests.count((PERSONAL + '.Browse.Item', 'list'))
        if reads != 1:
            raise AssertionError('Der unveränderte Albuminhalt wurde erneut komplett gelesen.')
    return {'zuordnungen': 2, 'inhaltsabrufe': reads}



def photo_inventory_step():
    from datetime import date
    from pathlib import Path
    from tempfile import TemporaryDirectory

    from .photos.folder_cache import FolderCache
    from .photos.inventory import PhotoInventory

    backend = SyntheticPhotos()
    api = PhotosApi(DsmClient(backend, session=Session('synthetic', time() + 600, False)), Event(), PhotosCatalog())
    day = date(2023, 11, 14)
    with TemporaryDirectory() as directory:
        inventory = PhotoInventory(FolderCache(Path(directory) / 'photos.sqlite3'))
        inventory.refresh(api, SHARED)
        rows = list(inventory.named_dates(SHARED, day, day))
        if [row['id'] for row in rows] != [19]:
            raise AssertionError('Das Aufnahmedatum aus WhatsApp-Dateinamen fehlt im Verzeichnis.')
        if inventory.inferred(SHARED, day, days=0, share=75) != ('Beispielstadt', (48, 9)):
            raise AssertionError('Der vermutete Ort wurde nicht aus eigenen GPS-Fotos bestimmt.')
        if inventory.inferred(SHARED, day, days=0, share=76) is not None:
            raise AssertionError('Bei zu geringer Übereinstimmung darf kein Ort vermutet werden.')
        backend.version = 2
        inventory.refresh(api, SHARED)
        if list(inventory.named_dates(SHARED, day, day)):
            raise AssertionError('Gelöschte Dateien müssen aus dem Verzeichnis verschwinden.')
    return {'namensdatum': day.isoformat(), 'stadt_mit_75_prozent': True, 'per_diff_entfernt': True}
