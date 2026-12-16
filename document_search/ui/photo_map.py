"""Lazy result-map pane. Session details stay behind the local thumbnail endpoint."""
from dataclasses import replace
import json
import math
import os
from threading import BoundedSemaphore, Event, Lock

from PySide6.QtCore import QByteArray, QBuffer, QEvent, QIODevice, QItemSelection, QItemSelectionModel, QLocale, QMetaObject, QObject, QPoint, QTimer, Qt, QUrl, Q_ARG, Slot
from PySide6.QtWidgets import QVBoxLayout, QWidget

from .. import diagnostics
from ..errors import SearchError
from ..photos.map_tiles import MapTiles
from ..search.result_filters import map_photo_id, unlocated_photo
from ..thumbnails.source import load_thumbnail
from .kit import Hint, Splitter, web_css
from .photo_map_web import ASSETS, PhotoMapService
from .result_merging import projected_photo_rows
from .workspace_window import WorkspaceDialog

class PhotoMapTexts(QObject):
    pass


def web_texts():
    """Texts of the map page in the interface language; the page replaces %1 and %2 (map.js)."""
    return {
        'lang': QLocale().name().split('_')[0] or 'en',
        'title': PhotoMapTexts.tr("Photo map"),
        'map': PhotoMapTexts.tr("Map of photo hits"),
        #: Map button: fit the map to all photo points.
        'fit': PhotoMapTexts.tr("Show all"),
        #: Map toggle: the map follows the selected hit.
        'follow': PhotoMapTexts.tr("Follows selection"),
        #: Map toggle: the hit list shows only photos in the visible map area.
        'crop': PhotoMapTexts.tr("Visible area only"),
        'menu': PhotoMapTexts.tr("Map menu"),
        'contact': PhotoMapTexts.tr("Enter contact for map tiles …"),
        #: Map button: move the map to the selected photo.
        'jump': PhotoMapTexts.tr("Jump there"),
        'outside': PhotoMapTexts.tr("Selected photo is outside"),
        'no_place': PhotoMapTexts.tr("Selected photo has no place"),
        #: %1 number of loaded photos.
        'loading': PhotoMapTexts.tr("Loading places · %1"),
        #: %1 number of loaded photos, %2 total.
        'loading_total': PhotoMapTexts.tr("Loading places · %1 of %2"),
        'empty': PhotoMapTexts.tr("No photos with a place for the current hit filters"),
        #: %1 number of photos without place.
        'empty_without': PhotoMapTexts.tr("No photos with a place for the current hit filters (%1 without place)"),
        'without_location': PhotoMapTexts.tr("Photos without place ›"),
        #: %1 number of photos without place.
        'without_location_count': PhotoMapTexts.tr("%1 photos without place ›"),
        #: Marker title: %1 photo name.
        'place_guessed': PhotoMapTexts.tr("%1 · place guessed"),
        #: Marker title of a group: %1 number of photos.
        'group': PhotoMapTexts.tr("%1 photos"),
        #: Marker title of a group: %1 number of photos, %2 photos with a guessed place.
        'group_guessed': PhotoMapTexts.tr("%1 photos · %2 of them place guessed"),
    }


def web_script(texts):
    """``texts.js`` of the map page: the texts as a JSON object, safe inside a script element."""
    return ('window.photoMapTexts = ' + json.dumps(texts).replace('</', '<\\/') + ';').encode('utf-8')


# Runde K: Datei der Kartenansicht; Tests setzen unter Linux eine QML-Datei ohne WebView ein.
MAP_QML = ASSETS / 'map.qml'


class MapBridge(QObject):
    def __init__(self, view):
        super().__init__(view)
        self.view = view

    @Slot(int, str)
    def loaded(self, status, error):
        try:
            if status == 2:
                self.view.loaded()
            elif status == 3:
                self.view.load_failed('navigation')
        except Exception as error:
            diagnostics.event('photo_map_error', phase='bridge_loaded', kind=type(error).__name__)

    @Slot(str, str)
    def reply(self, key, response):
        try:
            self.view.reply(key, json.loads(response))
        except Exception as error:
            diagnostics.event('photo_map_error', phase='bridge_reply', kind=type(error).__name__)


def embedded_map_available():
    return os.name == 'nt'


def show_on_map(window, coordinates):
    photo_map = getattr(window.tiles, 'photo_map', None)
    if photo_map is None or photo_map.detached is None:
        window.set_result_view('map')
        photo_map = window.tiles.photo_map
    else:
        photo_map.detached.raise_()
        photo_map.detached.activateWindow()
    photo_map.focus_coordinates(coordinates)


class DetachedMapWindow(WorkspaceDialog):
    def __init__(self, owner, photo_map):
        super().__init__(owner)
        self.photo_map = photo_map
        self.setWindowTitle(PhotoMapTexts.tr("Map of photo hits"))
        self.resize(960, 650)
        geometry = owner.layout_settings.value('photo_map/geometry')
        if geometry:
            self.restoreGeometry(geometry)
        self.create_layout().addWidget(photo_map)

    def closeEvent(self, event):
        self.photo_map.reattach(self)
        event.accept()


class PhotoMap(QWidget):
    def __init__(self, window):
        super().__init__(window)
        self.main_window = window
        self.thumbnail_cache = window.tiles.cache
        self.service = None
        self.detached = None
        self.detach_pending = False
        self.webview = None
        self.map_component = None
        self.container = None
        self.ready = False
        self.start_pending = False
        self.closed = Event()
        self.thumbnail_slots = BoundedSemaphore(3)
        self.lock = Lock()
        self.sources = {}
        self.points = []
        self.acceptance_result = None
        self.last_payload = None
        self.fit_next = True
        self.fit_at_end = True
        self.pending_focus = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.notice = Hint()
        self.filter_bounds = window.filters.current.map_bounds
        self.bounds = None
        self.web_labels = None
        self.only_bounds = bool(self.filter_bounds) or window.layout_settings.value('photo_map/crop', False, type=bool)
        self.group = window.filters.current.map_group
        self.follow = window.layout_settings.value('photo_map/follow', True, type=bool)
        self.list_mode = window.layout_settings.value('photo_map/list_mode', 'compact')
        if self.list_mode not in {'compact', 'tiles_medium'}:
            self.list_mode = 'compact'
        self.without_location = 0
        self.progress = (0, None)
        self.web_state = None
        window.filters.changed.connect(self.sync_filters)
        outer.addWidget(self.notice)
        self.splitter = Splitter(parent=self, key='photo_map/results', settings=window.layout_settings)
        from .kit import EmptyState
        self.empty_list = EmptyState(PhotoMapTexts.tr("No hits match the hit filters"),
                                     PhotoMapTexts.tr("Reset the hit filters or choose “Photos without place” on the map."))
        # hidden-adapter: Teil P8 – Hinweis über der Liste neben der Karte, sichtbar nur bei null Treffern.
        self.empty_list.setParent(self)
        self.empty_list.hide()
        self.splitter.splitterMoved.connect(self.update_empty_list)
        self.surface = QWidget(self.splitter)
        self.content = QVBoxLayout(self.surface)
        self.content.setContentsMargins(0, 0, 0, 0)
        self.splitter.addWidget(self.surface)
        self.splitter.setCollapsible(0, False)
        self.splitter.set_default_sizes([400, 600])
        outer.addWidget(self.splitter, 1)
        self.surface_refresh = QTimer(self)
        self.surface_refresh.setSingleShot(True)
        self.surface_refresh.timeout.connect(self.refresh_surface)
        self.position = window.layout_settings.value('photo_map/list_position', 'right')
        self.set_position(self.position, save=False)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(80)
        self.timer.timeout.connect(self.update_points)
        self.load_timer = QTimer(self)
        self.load_timer.setSingleShot(True)
        self.load_timer.timeout.connect(lambda: self.load_failed('timeout'))
        self.poll = QTimer(self)
        self.poll.setInterval(100)
        self.poll.timeout.connect(self.poll_web)
        self.selection = window.table.selectionModel()
        self.selection.selectionChanged.connect(self.sync_selection)
        self.selection.currentChanged.connect(self.sync_selection)
        window.model.modelReset.connect(self.new_results)
        window.model.photoPairsChanged.connect(self.schedule)
        for signal in (window.model.rowsInserted, window.model.rowsRemoved, window.model.modelReset, window.model.dataChanged):
            signal.connect(self.schedule)
        # Teil R3: Kästchen der Seitenleiste wirken erst nach ``filter_timer`` auf die Liste
        # (``proxy.set_filters``); die Karte folgt der Liste, nicht dem ersten Signal.
        proxy = getattr(window, 'proxy', None)
        if proxy is not None:
            for signal in (proxy.modelReset, proxy.layoutChanged, proxy.rowsInserted, proxy.rowsRemoved):
                signal.connect(self.schedule)
        window.destroyed.connect(lambda *_: self.close_service())

    def set_position(self, position, *, save=True):
        self.position = position if position in {'right', 'bottom', 'map'} else 'right'
        orientation = Qt.Orientation.Vertical if self.position == 'bottom' else Qt.Orientation.Horizontal
        self.splitter.setOrientation(orientation)
        if self.detached is None:
            self.result_list().setVisible(self.position != 'map')
        if save:
            self.main_window.layout_settings.setValue('photo_map/list_position', self.position)
        self.update_web_state()

    def set_list_mode(self, mode, *, save=True):
        if mode not in {'compact', 'tiles_medium'}:
            return
        self.list_mode = mode
        if save:
            self.main_window.layout_settings.setValue('photo_map/list_mode', mode)
        if self.detached is not None:
            self.main_window.set_result_view(mode, save=False)
        elif self.main_window.tiles.mode == 'map':
            self.mount_table()
        self.main_window.tiles.schedule()
        self.update_web_state()

    def result_list(self):
        return self.main_window.tiles.view if self.list_mode == 'tiles_medium' else self.main_window.table

    def mount_table(self):
        listing = self.result_list()
        self.release_table(except_widget=listing)
        if self.splitter.indexOf(listing) < 0:
            self.main_window.tiles.stack.removeWidget(listing)
            self.splitter.insertWidget(0, listing)
            self.splitter.setStretchFactor(0, 0)
            self.splitter.setStretchFactor(1, 1)
        listing.setVisible(self.position != 'map')
        self.surface.show()
        index = self.splitter.indexOf(self.surface)
        self.splitter.setCollapsible(index, False)
        self.enforce_map_size()
        QTimer.singleShot(0, self, self.enforce_map_size)
        self.surface_refresh.start(0)

    MIN_MAP = 320

    def enforce_map_size(self):
        """Teil M6: Karte mindestens 320 px bzw. 40 % der Fläche, auch bei gespeicherter Aufteilung."""
        index = self.splitter.indexOf(self.surface)
        sizes = self.splitter.sizes()
        if len(sizes) != 2 or index < 0:
            return
        total = sum(sizes)
        horizontal = self.splitter.orientation() == Qt.Orientation.Horizontal
        self.surface.setMinimumWidth(self.MIN_MAP if horizontal else 0)
        self.surface.setMinimumHeight(0 if horizontal else 240)
        if total <= 0:
            return
        minimum = min(total, max(self.MIN_MAP if horizontal else 240, round(total * .4)))
        if sizes[index] < minimum:
            sizes[index] = minimum
            sizes[1 - index] = max(0, total - minimum)
            self.splitter.setSizes(sizes)

    def log_layout(self):
        container = getattr(self, 'container', None)
        describe = lambda widget: (
            f'{widget.width()}x{widget.height()}, sichtbar={widget.isVisible()}' if widget is not None else 'fehlt')
        diagnostics.event('photo_map_layout', mode='detached' if self.detached else 'embedded',
                          phase=self.position, size=describe(self.surface), window_geometry=describe(container),
                          splitter=','.join(str(size) for size in self.splitter.sizes()))

    def release_table(self, *, except_widget=None):
        for listing in (self.main_window.table, self.main_window.tiles.view):
            if listing is not except_widget and self.splitter.indexOf(listing) >= 0:
                self.main_window.tiles.stack.addWidget(listing)

    def start(self):
        if self.main_window.closing or self.closed.is_set():
            return
        if self.webview is not None or self.service is not None:
            self.schedule()
            return
        if not self.isVisible():
            # Beim Programmstart in der Kartenansicht liegt die Karte noch hinter
            # der Start- oder Ladeseite. Das native WebView2-Fenster entsteht erst,
            # wenn die Fläche wirklich angezeigt wird (Teil L9).
            if not self.start_pending:
                diagnostics.event('photo_map_load', state='deferred')
            self.start_pending = True
            self.schedule()
            return
        self.start_pending = False
        if not embedded_map_available():
            self.notice.setText(PhotoMapTexts.tr("The map view needs WebView2 on Windows."))
            self.schedule()
            return
        try:
            from PySide6.QtQuick import QQuickView
        except ImportError:
            self.notice.setText(PhotoMapTexts.tr("WebView2 is not available."))
            return
        self.notice.setText(PhotoMapTexts.tr("Loading map …"))
        self.load_timer.start(10_000)
        diagnostics.event('photo_map_load', state='starting')
        try:
            self.service = PhotoMapService()
        except OSError:
            self.load_failed('loopback')
            return
        self.service.texts = web_script(web_texts())
        self.service.tiles = self.tiles()
        self.service.thumbnail = self.thumbnail
        self.bridge = MapBridge(self)
        view = QQuickView()
        view.setResizeMode(QQuickView.ResizeMode.SizeRootObjectToView)
        view.rootContext().setContextProperty('bridge', self.bridge)
        view.rootContext().setContextProperty('mapUrl', QUrl(self.service.url))
        self.webview = view
        self.container = QWidget.createWindowContainer(view, self.surface)
        self.content.addWidget(self.container)
        view.statusChanged.connect(self.webview_status)
        QTimer.singleShot(0, self, self.load_webview)
        self.schedule()

    def load_webview(self):
        # Runde K: asynchron übersetzen. ``setSource`` wartete im Haupt-Thread mit der GIL auf den
        # QML-Lade-Thread, der bei überschriebenem ``notify`` (Testlauf) die GIL braucht: Deadlock.
        if not self.main_window.closing and self.load_timer.isActive() and self.webview is not None:
            from .qml_loading import load_view

            diagnostics.event('photo_map_load', state='qml_start')
            self.map_component = load_view(self.webview, MAP_QML, ready=self.qml_ready, failed=self.qml_failed)

    def qml_ready(self, root):
        diagnostics.event('photo_map_load', state='qml_ready')

    def qml_failed(self, text):
        diagnostics.event('photo_map_error', phase='qml', kind='load', message=text[:300])
        self.load_failed('qml')

    def webview_status(self, status):
        if self.webview is not None and status == self.webview.Status.Error:
            self.load_failed('qml')

    def load_failed(self, reason):
        if not self.load_timer.isActive() and reason != 'timeout':
            return
        self.load_timer.stop()
        if self.webview is not None:
            self.container.hide()
        self.notice.setText(PhotoMapTexts.tr("The map view could not be loaded."))
        self.notice.show()
        self.detach_pending = False
        diagnostics.event('photo_map_load', state=reason)

    def tiles(self):
        config = self.main_window.config
        return MapTiles(self.main_window.settings_store.path.parent / 'map-tiles',
                        config.photos_tile_url, config.photos_tile_contact)

    def show_tile_status(self):
        self.notice.hide()
        self.update_web_state()

    def tile_settings_changed(self):
        if self.service is not None:
            previous = self.service.tiles
            self.service.tiles = self.tiles()
            if previous is not None:
                previous.close()
            if self.ready:
                self.show_tile_status()
            self.run('photoMap.reloadTiles()')

    def loaded(self):
        try:
            self.finish_loading()
        except Exception as error:
            diagnostics.event('photo_map_error', phase='loaded', kind=type(error).__name__)

    def finish_loading(self):
        if self.main_window.closing or not self.load_timer.isActive():
            return
        self.load_timer.stop()
        diagnostics.event('photo_map_load', state='ready')
        self.show_tile_status()
        self.ready = True
        self.surface_refresh.start(0)
        self.apply_web_theme()
        self.update_web_state()
        if self.only_bounds and not self.filter_bounds:
            self.run('photoMap.bounds()', 'bounds')
        self.last_payload = None
        self.poll.start()
        if self.pending_focus is not None:
            self.focus_coordinates(self.pending_focus)
        self.schedule()
        if self.detach_pending:
            self.detach_pending = False
            QTimer.singleShot(0, self, self.toggle_detached)

    def apply_web_theme(self):
        self.run('photoMap.theme(' + json.dumps(web_css(self)) + ')')

    def showEvent(self, event):
        super().showEvent(event)
        if self.main_window.closing or self.closed.is_set():
            return
        if self.start_pending:
            self.start()
        else:
            self.surface_refresh.start(0)
        self.schedule()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.PaletteChange and getattr(self, 'ready', False):
            self.apply_web_theme()

    def run(self, source, key=''):
        root = self.webview.rootObject() if self.webview is not None else None
        if self.ready and root is not None:
            if not QMetaObject.invokeMethod(root, 'run', Q_ARG('QVariant', source), Q_ARG('QVariant', key)):
                diagnostics.event('photo_map_error', phase='javascript_dispatch', kind='invoke_failed')

    def toggle_detached(self):
        if self.load_timer.isActive():
            self.detach_pending = not self.detach_pending
            return
        if self.main_window.closing:
            return
        if self.detached is not None:
            self.detached.close()
            return
        tiles = self.main_window.tiles
        tiles.stack.removeWidget(self)
        self.detached = DetachedMapWindow(self.main_window, self)
        self.main_window.set_result_view(self.list_mode, save=False)
        self.update_web_state()
        self.detached.show()
        self.show()
        self.surface_refresh.start(0)

    def reattach(self, dialog):
        if self.detached is not dialog:
            return
        self.main_window.layout_settings.setValue('photo_map/geometry', dialog.saveGeometry())
        self.detached = None
        if not self.main_window.closing:
            dialog.layout().removeWidget(self)
            self.main_window.tiles.stack.addWidget(self)
            self.main_window.set_result_view('map', save=False)
            self.update_web_state()
            self.surface_refresh.start(0)
        dialog.deleteLater()

    def focus_coordinates(self, coordinates):
        self.pending_focus = coordinates
        self.fit_next = self.fit_at_end = False
        if self.ready:
            self.run('photoMap.focusCoordinates(' + json.dumps(coordinates) + ')')
            self.pending_focus = None

    def refresh_surface(self):
        if self.webview is not None and self.ready and self.isVisible():
            self.container.hide()
            self.container.show()
            self.container.update()
            self.webview.requestUpdate()
            self.run('window.photoMap?.resize()')
        self.log_layout()

    def update_web_state(self):
        try:
            self.send_web_state()
        except Exception as error:
            diagnostics.event('photo_map_error', phase='update_web_state', kind=type(error).__name__)

    def send_web_state(self):
        if not self.ready:
            return
        state = self.web_state_values()
        if state != self.web_state:
            self.web_state = state
            self.run('photoMap.controls(' + json.dumps(state) + ')')

    def web_state_values(self):
        return dict(follow=self.follow, crop=self.only_bounds, group=self.group,
                     position=self.position, listMode=self.list_mode, detached=self.detached is not None,
                     withoutLocation=self.without_location, loading=self.loading_points(), progress=self.progress,
                     empty=not self.points and bool(self.main_window.model.rows),
                     tileContact=bool(self.main_window.config.photos_tile_contact))

    def set_follow(self, enabled, *, save=True):
        self.follow = bool(enabled)
        if save:
            self.main_window.layout_settings.setValue('photo_map/follow', self.follow)
        self.update_web_state()
        self.sync_selection()

    def set_group(self, ids):
        wanted = set(key for key in ids if isinstance(key, str)) if isinstance(ids, (tuple, list)) else set()
        group = tuple(point['id'] for point in self.points if point['id'] in wanted)
        if not group:
            return
        self.remember_bounds(False)
        panel = self.main_window.filters
        if self.detached is None and self.position == 'map':
            self.set_position('right')
        panel.restore(replace(panel.current, map_group=group, map_bounds=(), photo_without_location=False))
        self.update_web_state()

    def choose_photo(self, ids):
        """Klick auf ein Einzelfoto: Liste auf dieses Foto, Foto gewählt und in der Vorschau (Teil L11)."""
        if not isinstance(ids, (tuple, list)) or len(ids) != 1:
            return
        self.set_group(ids)
        if self.main_window.filters.current.map_group != tuple(ids):
            return
        commit = getattr(self.main_window, 'commit_filters', None)
        if commit is not None:
            commit()
        self.select_points(ids)

    def clear_group(self):
        panel = self.main_window.filters
        if panel.current.map_group:
            panel.restore(replace(panel.current, map_group=()))

    def fit(self):
        self.remember_bounds(False)
        panel = self.main_window.filters
        panel.restore(replace(panel.current, map_bounds=(), map_group=(), photo_without_location=False))
        self.update_web_state()
        self.run('photoMap.fit()')

    def show_without_location(self):
        self.remember_bounds(False)
        panel = self.main_window.filters
        panel.restore(replace(panel.current, map_bounds=(), map_group=(), photo_without_location=True))
        self.update_web_state()
        if self.detached is None and self.position == 'map':
            self.set_position('right', save=False)

    def show_menu(self, right, bottom):
        """⋯ in der Karte: natives Menü „Ansicht › Karte“ unter dem Knopf (Teil L10).

        Ein HTML-Menü endet am Rand der Webansicht und wird abgeschnitten.
        """
        menu = getattr(self.main_window, 'map_menu', None)
        if menu is None or any(type(value) not in (int, float) or not math.isfinite(value) for value in (right, bottom)):
            return None
        anchor = getattr(self, 'container', None) or self.surface
        point = anchor.mapToGlobal(QPoint(round(right), round(bottom)))
        point.setX(point.x() - menu.sizeHint().width())
        menu.popup(point)
        diagnostics.event('photo_map_menu', detached=self.detached is not None)
        return point

    def show_tile_settings(self):
        self.main_window.edit_settings('photos')

    def new_results(self):
        self.fit_next = True
        self.fit_at_end = True
        self.points = []
        self.run('photoMap.resetFit()')

    def loading_points(self):
        progress = self.main_window._search_progress
        return bool(progress.loading or progress.prefetch_pending or progress.photos_id is not None
                    or self.main_window.drive.running)

    def poll_web(self):
        if self.isVisible():
            self.run('[...(window.photoMapErrors || []).splice(0), ...(window.photoMap?.events() || [])]', 'events')
            self.update_web_state()
            if self.fit_at_end and self.points and not self.timer.isActive() and not self.loading_points():
                self.fit_at_end = False
                self.run('photoMap.fitIfUntouched()')

    def reply(self, key, value):
        if key == 'acceptance' and isinstance(value, dict):
            self.acceptance_result = value
        elif key == 'bounds' and isinstance(value, list):
            self.set_bounds(value)
        elif key == 'labels' and isinstance(value, dict):
            # Testlauf (0460c): Texte von emptyLabel und loadingLabel.
            self.web_labels = {name: str(value.get(name) or '')[:200] for name in ('empty', 'loading')}
            self.web_labels['empty_shown'] = value.get('empty_shown') is True
        elif key == 'events' and isinstance(value, list):
            for event in value:
                if not isinstance(event, dict):
                    continue
                kind = event.get('type')
                if kind == 'error':
                    problem = event.get('kind')
                    if problem in {'script', 'promise'}:
                        diagnostics.event('photo_map_error', phase='javascript', kind=problem)
                elif kind == 'select':
                    self.select_points(event.get('ids', ()), bool(event.get('toggle')))
                elif kind == 'viewport':
                    self.set_bounds(event.get('bounds'))
                elif kind == 'group':
                    self.set_group(event.get('ids', ()))
                elif kind == 'photo':
                    self.choose_photo(event.get('ids', ()))
                elif kind == 'fit':
                    self.fit()
                elif kind == 'clear_group':
                    self.clear_group()
                elif kind == 'without_location':
                    self.show_without_location()
                elif kind == 'follow':
                    self.set_follow(bool(event.get('enabled')))
                elif kind == 'crop':
                    self.couple(bool(event.get('enabled')))
                elif kind == 'position' and self.detached is None:
                    self.set_position(event.get('value'))
                elif kind == 'list_mode':
                    self.set_list_mode(event.get('value'))
                elif kind == 'detach':
                    self.toggle_detached()
                elif kind == 'tile_settings':
                    self.show_tile_settings()
                elif kind == 'menu':
                    self.show_menu(event.get('right'), event.get('bottom'))

    @staticmethod
    def token(hit):
        return map_photo_id(hit)

    def sync_selection(self, *_):
        rows = self.selection.selectedRows(0)
        ids = [self.token(hit) for index in rows
               if (hit := index.data(Qt.ItemDataRole.UserRole)) is not None and hit.photo_coordinates]
        current = self.selection.currentIndex().siblingAtColumn(0).data(Qt.ItemDataRole.UserRole)
        active = self.token(current) if current is not None and current.photo_coordinates else None
        coordinates = current.photo_coordinates if current is not None else None
        self.run('photoMap.select(' + json.dumps([ids, active, coordinates, bool(current and (coordinates or unlocated_photo(current)))]) + ')')

    def select_points(self, ids, toggle=False):
        if not isinstance(ids, (tuple, list)):
            return
        wanted = {value for value in ids if isinstance(value, str)}
        proxy = self.main_window.proxy
        indexes = []
        for row in range(proxy.rowCount()):
            index = proxy.index(row, 0)
            hit = index.data(Qt.ItemDataRole.UserRole)
            if hit is not None and hit.photo_coordinates and self.token(hit) in wanted:
                indexes.append(index)
        if not indexes:
            if not toggle:
                self.selection.clearSelection()
            return
        selection = QItemSelection()
        for index in indexes:
            selection.select(index, index)
        flags = QItemSelectionModel.SelectionFlag
        self.selection.select(selection, (flags.Toggle if toggle else flags.ClearAndSelect) | flags.Rows)
        self.selection.setCurrentIndex(indexes[-1], flags.NoUpdate)
        listing = self.result_list() if self.detached is None else (
            self.main_window.tiles.view if self.main_window.tiles.mode.startswith('tiles_') else self.main_window.table)
        listing.scrollTo(indexes[-1])

    def sync_filters(self, filters):
        if self.filter_bounds != filters.map_bounds:
            self.filter_bounds = filters.map_bounds
            self.remember_bounds(bool(self.filter_bounds))
        self.group = filters.map_group
        self.schedule()  # Teil P8: die Karte folgt den übrigen Trefferfiltern
        self.update_web_state()
        self.update_empty_list()

    # Teil P8: in der Kartenansicht bleibt die Karte sichtbar; die Liste daneben zeigt
    # bei null Treffern einen Hinweis statt einer leeren Tabelle.
    keeps_empty_results = True

    def update_empty_list(self, *_):
        empty = self.empty_list
        listing = self.result_list()
        none = bool(self.main_window.model.rows) and not getattr(self.main_window.proxy, 'visible_hits', 1)
        if (not none or self.detached is not None or self.position == 'map'
                or self.splitter.indexOf(listing) < 0 or not listing.isVisible()):
            empty.hide()
            return
        from PySide6.QtCore import QPoint, QRect
        empty.setGeometry(QRect(listing.mapTo(self, QPoint(0, 0)), listing.size()))
        empty.show()
        empty.raise_()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.update_empty_list()

    def remember_bounds(self, enabled):
        self.only_bounds = bool(enabled)
        self.main_window.layout_settings.setValue('photo_map/crop', self.only_bounds)

    def couple(self, enabled):
        self.remember_bounds(enabled)
        if not enabled:
            self.apply_bounds(())
        elif self.bounds is None:
            self.run('photoMap.bounds()', 'bounds')
        else:
            self.apply_bounds(self.bounds)
        self.update_web_state()

    def set_bounds(self, values):
        if not isinstance(values, list) or len(values) != 4 or any(
                type(item) not in (int, float) or not math.isfinite(item) for item in values):
            return
        south, west, north, east = values
        self.bounds = max(-90, south), west, min(90, north), east
        if self.only_bounds:
            self.apply_bounds(self.bounds)

    def apply_bounds(self, bounds):
        filters = self.main_window.filters.current
        if filters.map_bounds != bounds:
            self.main_window.filters.restore(replace(filters, map_bounds=bounds,
                                                photo_without_location=filters.photo_without_location and not bounds,
                                                map_group=() if bounds else filters.map_group))

    def schedule(self, *_):
        if not self.main_window.closing and not self.closed.is_set():
            self.timer.start()

    def map_filters(self):
        """Teil P8: alle Trefferfilter außer dem eigenen der Karte (Ausschnitt, Gruppe, ohne Ort)."""
        filters = getattr(self.main_window.proxy, 'filters', None)
        if filters is None:
            return None
        return replace(filters, map_bounds=(), map_group=(), photo_without_location=False)

    def update_points(self):
        rows = tuple(projected_photo_rows(self.main_window.model))
        filters = self.map_filters()
        if filters is not None:
            rows = tuple((hit, route) for hit, route in rows if filters.matches(hit, route))
        points = []
        sources = {}
        runtime = self.main_window._runtime
        services = {}
        for hit, route in rows:
            if not hit.photo_coordinates:
                continue
            lat, lon = hit.photo_coordinates
            if not (math.isfinite(lat) and math.isfinite(lon) and -90 <= lat <= 90 and -180 <= lon <= 180):
                continue
            token = self.token(hit)
            points.append({'id': token, 'lat': lat, 'lon': lon, 'name': hit.name, 'inferred': hit.photo_place_inferred})
            if hit.account_id not in services:
                try:
                    services[hit.account_id] = runtime.service_for_hit(hit)
                except SearchError:
                    services[hit.account_id] = None
            if services[hit.account_id] is not None:
                sources[token] = hit, route, services[hit.account_id]
        with self.lock:
            self.sources = sources
        self.points = points
        self.without_location = sum(unlocated_photo(hit) for hit, _ in rows)
        self.update_empty_list()
        # Teil R4: nur echte Zahlen – geladene Foto-Treffer (gefiltert wie die Karte); die
        # Gesamtzahl ist erst nach dem Laden bekannt (``original_total`` ist die technische
        # Indexzahl ohne Berechtigungsprüfung und zählt alle Dateien, nicht nur Fotos).
        self.progress = len(rows), (None if self.loading_points() else len(rows))
        self.update_web_state()
        if self.ready:
            payload = json.dumps(points, ensure_ascii=True, separators=(',', ':'))
            if payload != self.last_payload:
                self.last_payload = payload
                self.run('photoMap.replace(' + payload + ')')
                self.sync_selection()
                if self.fit_next and points:
                    self.run('photoMap.fitIfUntouched()')
                    self.fit_next = False
                elif self.follow and points:
                    # Teil R3: neue Punkte (z. B. nach einem Trefferfilter) bei „Folgt Auswahl“ einpassen.
                    self.run('photoMap.fit()')

    def thumbnail(self, token):
        if self.closed.is_set() or not self.thumbnail_slots.acquire(timeout=2):
            return None
        try:
            with self.lock:
                source = self.sources.get(token)
            if source is None:
                return None
            hit, route, service = source
            from ..thumbnails.cache import cache_key

            key = cache_key(hit.account_id or 'map', hit, 'tiles_medium')
            key = f'{hit.account_id}/{key}' if hit.account_id else key
            cache = self.thumbnail_cache
            image = cache.get(key)
            if image is None:
                image = load_thumbnail(service, hit, route, 'tiles_medium', self.closed)
                if image is None or image.isNull():
                    return None
                cache.put(key, image)
            data = QByteArray()
            stream = QBuffer(data)
            stream.open(QIODevice.OpenModeFlag.WriteOnly)
            return bytes(data) if image.save(stream, 'PNG') else None
        except (SearchError, OSError, RuntimeError):
            return None
        finally:
            self.thumbnail_slots.release()

    def shutdown(self):
        self.start_pending = self.detach_pending = self.ready = False
        for timer in (self.load_timer, self.timer, self.surface_refresh, self.poll):
            timer.stop()
        self.close_service()
        container = self.container
        self.map_component = None
        if container is not None:
            self.webview = self.container = None
            # The container owns the QQuickView and its WebView loader.
            container.hide()
            container.deleteLater()

    def close_service(self):
        self.closed.set()
        service = self.service
        if service is not None:
            self.service = None
            service.close()
