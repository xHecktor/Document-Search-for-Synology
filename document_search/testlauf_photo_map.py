"""Acceptance checks for Photos map geometry, source counts and HTTP caching."""
from io import BytesIO
import os
from tempfile import TemporaryDirectory
from urllib.error import HTTPError


def tiles_step():
    from .photos.map_tiles import MapTiles, PNG

    calls = []
    now = [100.0]
    with TemporaryDirectory() as root:
        def opener(request, timeout):
            calls.append(dict(request.header_items()))
            if len(calls) > 1:
                raise HTTPError(request.full_url, 304, 'unchanged', {'Cache-Control': 'max-age=30'}, None)
            response = BytesIO(PNG + b'test')
            response.headers = {'Cache-Control': 'max-age=15', 'ETag': '"synthetic"'}
            return response

        first = MapTiles(root, contact='synthetic@example.invalid', opener=opener, clock=lambda: now[0])
        data = first.get(4, 7, 8)
        second = MapTiles(root, contact='synthetic@example.invalid', opener=opener, clock=lambda: now[0])
        if not data or data != second.get(4, 7, 8) or len(calls) != 1:
            raise AssertionError('After a restart a fresh map tile must come from the disk cache.')
        now[0] += 16
        if second.get(4, 7, 8) != data or calls[-1].get('If-none-match') != '"synthetic"':
            raise AssertionError('Expired tile without a conditional request.')
        if 'SynologyDocumentSearch/PhotosMap (synthetic@example.invalid)' != calls[0].get('User-agent'):
            raise AssertionError('The user agent for map tiles contains no valid contact.')
    from concurrent.futures import ThreadPoolExecutor
    from time import sleep

    sent = []
    with TemporaryDirectory() as root:
        def delayed(request, timeout):
            sent.append(request.full_url)
            sleep(.32)
            response = BytesIO(PNG + b'concurrent')
            response.headers = {'Cache-Control': 'max-age=60'}
            return response

        tiles = MapTiles(root, opener=delayed)
        with ThreadPoolExecutor(max_workers=30) as pool:
            if not all(pool.map(lambda x: tiles.get(5, x, 0), range(30))):
                raise AssertionError('Map tiles get lost in the queue.')
        if len(sent) != 30 or any(tiles.get_cached(5, x, 0)[1] is None for x in range(30)) or len(sent) != 30:
            raise AssertionError('The second map view must read fresh tiles from the cache.')
    return {'gleichzeitige_kacheln': len(sent), 'abrufe': len(calls), 'zweiter_abruf_auf_platte': True, 'etag': True, 'user_agent': True}


def map_step(runner, *, verify_webview=True):
    window = runner.window
    initial = window.tiles.mode
    settings = window.layout_settings
    geometry_key = 'photo_map/geometry'
    saved_geometry = settings.value(geometry_key)
    # Always start from the list view; starting the program in the map view is the subject of ``karten_start``.
    runner.extra['start_ansicht'] = initial
    window.set_result_view('compact', save=False)
    for mode, segment in (('snippets', 'compact'), ('tiles_large', 'tiles_medium'), ('map', 'map')):
        window.set_result_view(mode, save=False)
        if window.batch.views.currentData() != segment:
            raise AssertionError('The symbol group does not follow the chosen view.')
    view = window.tiles.photo_map
    window.connection_notice.select_page(window.tiles.stack)
    if not verify_webview or os.name != 'nt':
        verify_map_surface(runner, view, saved_geometry)
        reason = 'Die Oberflächenprobe enthält kein WebView2.' if not verify_webview else 'WebView2 benötigt Windows.'
        runner.extra['webview2_uebersprungen'] = reason
        window.set_result_view(initial, save=False)
        return

    from base64 import b64decode
    from time import monotonic
    from types import SimpleNamespace

    from .search.models import SearchHit

    # Use the same rendering pipeline as a live result, with a local raster tile.
    png = b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=')
    synthetic = SearchHit('Kartenprobe.jpg', '/Kartenprobe.jpg', '', False, 'jpg', photo_coordinates=(50, 10))
    original_rows = window.model.rows[:]
    tiles = view.service.tiles if view.service is not None else None
    thumbnail = view.service.thumbnail if view.service is not None else None
    if view.service is not None:
        view.service.tiles = SimpleNamespace(get_cached=lambda *_: (png, 60), close=lambda: None)
        view.service.thumbnail = None

    deadline = monotonic() + 28
    phase = 'opening'

    def check():
        nonlocal phase
        if monotonic() >= deadline or not view.ready and not view.load_timer.isActive():
            raise AssertionError(f'WebView2 reports no complete map view ({phase}).')
        if not view.ready:
            return False
        if phase == 'opening':
            verify_map_surface(runner, view, saved_geometry)
            window.connection_notice.select_page(window.tiles.stack)
            window.model.clear()
            window.model.append_rows(((synthetic, None),))
            view.update_points()
            view.run('photoMap.fit()')
            view.acceptance_result = None
            phase = 'embedded'
            return False
        data = view.acceptance_result
        if phase in {'embedded', 'detached'}:
            view.acceptance_result = None
            if (not data or data.get('tilesLoaded', 0) <= 0 or data.get('markers', 0) <= 0
                    or bool(data.get('detached')) != (phase == 'detached')
                    or not view.container.isVisible() or view.container.width() <= 0 or view.container.height() <= 0):
                view.run('photoMap.status()', 'acceptance')
                return False
            runner.extra[phase] = data
            if phase == 'embedded':
                view.toggle_detached()
                phase = 'detached'
            else:
                view.detached.close()
                view.run('photoMap.exercise()', 'acceptance')
                phase = 'exercise'
            return False
        if data is None:
            return False
        runner.extra.update(data)
        if not data.get('mapControls') or not data.get('groupClick') or not data.get('outsideBand'):
            raise AssertionError('Map controls, group click or selection message are missing.')
        if not data.get('refit') or not data.get('preservesView'):
            raise AssertionError('Loading more must fit the map and keep a chosen visible area.')
        if not all(data.get(key) for key in ('touchpad', 'pinch', 'wheel')):
            raise AssertionError('A synthetic touchpad or wheel movement failed.')
        if data.get('points') != 18000 or data.get('clicks') != 4 or not data.get('attribution') or not data.get('square') or data.get('ms', 500) >= 500:
            raise AssertionError('Map too slow, or the return channel or the OSM notice is missing.')
        return True

    def restore():
        if view.detached is not None:
            view.detached.close()
        if saved_geometry is None:
            settings.remove(geometry_key)
        else:
            settings.setValue(geometry_key, saved_geometry)
        if view.service is not None:
            view.service.tiles = tiles
            view.service.thumbnail = thumbnail
        if phase != 'opening':
            window.model.clear()
            window.model.append_rows(original_rows)
            view.update_points()
        window.set_result_view(initial, save=False)

    def ready():
        try:
            result = check()
        except Exception:
            restore()
            raise
        if result:
            restore()
        return result

    runner.wait_for(ready, 30)


def verify_map_surface(runner, view, saved_geometry):
    from .search.models import SearchHit

    window, settings = runner.window, runner.window.layout_settings
    geometry_key = 'photo_map/geometry'
    window.map_menu.aboutToShow.emit()
    entries = [('abschnitt' if a.isSeparator() and a.text() else 'trenner' if a.isSeparator() else 'aktion', a.text())
               for a in window.map_menu.actions() if a.text() or a.isSeparator()]
    if not window.map_menu.isEnabled() or [action.data() for action in window.map_menu.actions()] != [
            "fit", "follow", "crop", "map_list", "compact", "tiles_medium",
            "map_position", "right", "bottom", "map", None, "detach", "map_source"]:
        raise AssertionError(f'The submenu Map is not as designed: {entries}')
    if any(a.menu() is not None for a in window.map_menu.actions()):
        raise AssertionError('The map menu must not contain submenus.')
    if any(a.actionGroup() is not None for a in window.map_menu.actions()):
        raise AssertionError('The choice in the map menu needs checkmarks, not an option group.')
    point = view.show_menu(120, 32)
    shown = window.map_menu.isVisible()
    window.map_menu.hide()
    if point is None or not shown:
        raise AssertionError('⋯ in the map does not open the native menu “View › Map”.')
    runner.extra['kartenmenue'] = [text for _, text in entries if text]
    if window.results_layout.indexOf(window.filters.active_bar) < 0:
        raise AssertionError('Filter chips must stay above the result list.')
    original_position, original_mode, original_follow = view.position, view.list_mode, view.follow
    keys = ('photo_map/follow', 'photo_map/crop', 'photo_map/list_mode', 'photo_map/list_position', geometry_key)
    saved = {key: settings.value(key) for key in keys}
    saved[geometry_key] = saved_geometry
    try:
        view.set_list_mode('compact', save=False)
        if view.splitter.indexOf(window.table) != 0:
            raise AssertionError('The map view must use the normal result list.')
        from PySide6.QtCore import Qt
        from .ui.kit import PaneHeader
        for mode in ('compact', 'tiles_medium'):
            view.set_list_mode(mode, save=False)
            for position, orientation, hidden in (
                    ('bottom', Qt.Orientation.Vertical, False),
                    ('map', Qt.Orientation.Horizontal, True),
                    ('right', Qt.Orientation.Horizontal, False)):
                view.set_position(position, save=False)
                if view.splitter.orientation() != orientation or view.result_list().isHidden() != hidden:
                    raise AssertionError('The position of the list next to the map is wrong.')
                headings = [header.title for header in window.findChildren(PaneHeader)
                            if header.property('resultHeading')]
                if headings != [window.results_heading] or headings[0].isHidden():
                    raise AssertionError('The map must have exactly one header line “Search results”.')
        view.set_list_mode('compact', save=False)
        view.set_position(original_position, save=False)
        points = [(50, 10), (40, 20), None, (45, 15)]
        hits = [SearchHit(f'Probe{index}.jpg', f'/photo/Probe{index}.jpg', '', False, photo_coordinates=value)
                for index, value in enumerate(points)]
        hits.append(SearchHit('Dokument.pdf', '/Dokument.pdf', '', False))
        hits.append(SearchHit('Video.mp4', '/Video.mp4', '', False))
        selection_step(window, view, hits)
        view.reply('events', [{'type': 'list_mode', 'value': 'tiles_medium'},
                              {'type': 'follow', 'enabled': not original_follow}])
        if view.splitter.indexOf(window.tiles.view) != 0 or view.follow == original_follow:
            raise AssertionError('Tiles and the follow choice must switch through the bridge.')
        if settings.value('photo_map/list_mode') != 'tiles_medium' or settings.value('photo_map/follow', type=bool) != view.follow:
            raise AssertionError('View settings must be kept.')
        view.toggle_detached()
        if view.detached is None or window.tiles.stack.currentWidget() is not window.tiles.view:
            raise AssertionError('When the map is detached, the result list must be in the main window.')
        view.detached.close()
        if view.detached is not None or window.tiles.stack.currentWidget() is not view:
            raise AssertionError('Closing must embed the map again.')
    finally:
        if view.detached is not None:
            view.detached.close()
        view.set_list_mode(original_mode, save=False)
        view.set_position(original_position, save=False)
        view.set_follow(original_follow, save=False)
        for key, value in saved.items():
            if value is None:
                settings.remove(key)
            else:
                settings.setValue(key, value)
    runner.extra.update(ausgekoppelt=True, wieder_eingebettet=True, kartenausschnitt=True,
                        karte_zu_liste=True, liste_zu_karte=True)


def map_detach_loading_step(runner):
    window = runner.window
    initial = window.tiles.mode
    settings = window.layout_settings
    key = 'photo_map/geometry'
    geometry = settings.value(key)
    window.set_result_view('map', save=False)
    view = window.tiles.photo_map
    window.connection_notice.select_page(window.tiles.stack)
    original_ready = view.ready
    simulated = os.name != 'nt' or original_ready
    if simulated:
        view.load_timer.start(10_000)
    if not view.load_timer.isActive():
        window.set_result_view(initial, save=False)
        raise AssertionError('The loading phase of the map could not be observed.')
    view.toggle_detached()
    if not view.detach_pending or view.detached is not None:
        raise AssertionError('While loading, detaching must stay scheduled.')
    if simulated:
        view.loaded()

    def ready():
        if view.detached is None:
            if not view.ready and not view.load_timer.isActive():
                window.set_result_view(initial, save=False)
                raise AssertionError('The scheduled map could not be loaded.')
            return False
        try:
            if not view.ready or view.detach_pending or window.tiles.stack.currentWidget() is not view.result_list():
                raise AssertionError('The scheduled detaching was not carried out correctly.')
            runner.extra.update(auskoppeln_vorgemerkt=True, nach_laden_ausgekoppelt=True,
                                ladephase_simuliert=simulated)
        finally:
            view.detached.close()
            if simulated and not original_ready:
                view.poll.stop()
                view.ready = False
            if geometry is None:
                settings.remove(key)
            else:
                settings.setValue(key, geometry)
            window.set_result_view(initial, save=False)
        return True

    runner.wait_for(ready, 15)


def selection_step(window, view, hits):
    import json
    from unittest.mock import patch

    from PySide6.QtCore import QItemSelectionModel, Qt

    from .search.result_filters import ResultFilters

    model, panel, proxy = window.model, window.filters, window.proxy
    saved_rows, saved_filters, predicate = model.rows[:], panel.values(), proxy.nas_predicate
    saved_bounds, coupled = view.bounds, view.only_bounds
    selection = window.table.selectionModel()
    flags = QItemSelectionModel.SelectionFlag

    def apply(filters):
        panel.restore(filters)
        window.commit_filters()

    try:
        view.couple(False)
        proxy.set_nas_predicate(None)
        model.clear()
        model.append_rows((hit, None) for hit in hits)
        apply(ResultFilters())
        first, second = map(view.token, hits[:2])
        view.reply('events', [{'type': 'select', 'ids': [first], 'toggle': False}])
        if [row.data(Qt.ItemDataRole.UserRole) for row in selection.selectedRows(0)] != [hits[0]]:
            raise AssertionError('The map selection does not reach the result list.')
        index = next(proxy.index(row, 0) for row in range(proxy.rowCount())
                     if proxy.index(row, 0).data(Qt.ItemDataRole.UserRole) == hits[1])
        with patch.object(view, 'run') as dispatch:
            selection.setCurrentIndex(index, flags.ClearAndSelect | flags.Rows)
            dispatch.assert_any_call('photoMap.select(' + json.dumps([[second], second, list(hits[1].photo_coordinates), True]) + ')')
        view.set_bounds([48, 8, 52, 12])
        view.couple(True)
        window.commit_filters()
        if proxy.inner.rowCount() != 1 or proxy.inner.index(0, 0).data(Qt.ItemDataRole.UserRole) != hits[0]:
            raise AssertionError('The visible map area filters coordinates wrongly.')
        view.update_points()
        if view.without_location != 2:
            raise AssertionError('The link may count only media without a location.')
        # Choose a group, then a single photo outside it: the list shows exactly this photo.
        view.reply('events', [{'type': 'group', 'ids': [first, second]}])
        single = view.token(hits[3])
        view.reply('events', [{'type': 'photo', 'ids': [single]}])
        window.commit_filters()
        listed = [proxy.inner.index(row, 0).data(Qt.ItemDataRole.UserRole) for row in range(proxy.inner.rowCount())]
        chosen = [row.data(Qt.ItemDataRole.UserRole) for row in selection.selectedRows(0)]
        if listed != [hits[3]] or chosen != [hits[3]] or panel.current.map_group != (single,):
            raise AssertionError('A click on a single photo must filter the list to exactly this photo and select it.')
        from .ui.result_filter_chips import chip_keys
        chips = chip_keys(panel)
        if ('map_group', 'Probe3.jpg') not in chips:
            raise AssertionError(f'The chip “Map photo: <filename>” is missing: {chips}')
        view.reply('events', [{'type': 'group', 'ids': [first, second]}])
        window.commit_filters()
        if proxy.inner.rowCount() != 2 or panel.current.map_group != (first, second):
            raise AssertionError('The map group must filter exactly the clicked photos.')
        if 'map_group' in panel.current.to_dict(save=True):
            raise AssertionError('Map groups must not be saved.')
        view.reply('events', [{'type': 'viewport', 'bounds': [48, 8, 52, 12]}])
        window.commit_filters()
        if proxy.inner.rowCount() != 2:
            raise AssertionError('A visible map area must not restrict the active group.')
        view.reply('events', [{'type': 'clear_group'}])
        if panel.current.map_group:
            raise AssertionError('Escape in the map must remove the group.')
        view.reply('events', [{'type': 'group', 'ids': [first, second]}, {'type': 'fit'}])
        if panel.current.map_group:
            raise AssertionError('“Show all” must remove the group.')
        view.show_without_location()
        window.commit_filters()
        visible = {proxy.inner.index(row, 0).data(Qt.ItemDataRole.UserRole).name
                   for row in range(proxy.inner.rowCount())}
        if visible != {hits[2].name, 'Video.mp4'}:
            raise AssertionError('The link must filter the list to images and videos without a location.')
    finally:
        view.couple(False)
        view.bounds = saved_bounds
        model.clear()
        model.append_rows(saved_rows)
        proxy.set_nas_predicate(predicate)
        view.couple(coupled)
        apply(saved_filters)


def live_map_step(runner, name):
    from .photos.albums import album_pages
    from .photos.api import PERSONAL
    from .photos.metadata import from_item
    from .search.nas_query import NasQuery
    from .testlauf_photos import run_photo_step, skip_photos

    if not name:
        skip_photos(runner, 'Name des Photos-Testalbums')
        return
    runner.report.remember_private_inputs(name)
    service = runner.window.service

    def measure(event):
        api = service.photos_api(event)
        for key, suffix, method, version in (('album_id', 'Browse.Album', 'list', 4),
                                             ('passphrase', 'Sharing.Misc', 'list_shared_with_me_album', 2)):
            albums = album_pages(api, suffix, method, version)
            album = next((row for row in albums if row.get('name') == name), None)
            if album is not None:
                value = album.get('id' if key == 'album_id' else key)
                rows = album_pages(api, 'Browse.Item', 'list', 7, additional=['gps'], **{key: value})
                expected = sum(from_item(row).coordinates is not None for row in rows)
                query = NasQuery(photos=True, photo_album=name)
                hits, complete, _ = service.photos_search(query, event)
                return expected, sum(hit.photo_coordinates is not None and not hit.photo_place_inferred for hit, _ in hits), complete
        return None, 0, False

    def verify(result):
        expected, points, complete = result
        if expected is None:
            skip_photos(runner, 'Lesbares Testalbum mit dem angegebenen Namen')
            return
        runner.extra.update(fotos_mit_gps=expected, kartenpunkte=points)
        if not complete or points != expected:
            raise AssertionError('The map points do not match the GPS photos of the test album.')

    run_photo_step(runner, measure, verify)
