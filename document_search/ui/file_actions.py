"""Asynchronous acquisition and explicit actions shared by both result sources."""
from ..search.route_diagnostics import summarized_routes
from .kit import Button

from .theme import set_enabled
from document_search import external
from dataclasses import replace
from pathlib import Path
from PySide6.QtCore import QObject, QThreadPool, QTimer, Signal

from ..errors import ConfigurationError, SearchError
from ..drive.paths import Availability, ResolvedPath
from ..preview.policy import MAX_DOWNLOAD_BYTES, needs_cache, open_limit, smb_size, storage_route

class FileActionTexts(QObject):
    pass


BROWSER_TYPES = {'pdf','jpg','jpeg','png','gif','webp','svg','bmp'}


def browser_supported(hit):
    return not hit.is_dir and (hit.extension.lower() or Path(hit.name).suffix.lstrip('.').lower()) in BROWSER_TYPES


class FileActions(QObject):
    office_text_ready=Signal(object)
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.office_text_ready.connect(self.present_office_text)
        self.last_download = None
        self.confirming = False
        self.pending_actions = {}
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(4)
        self.show_folder = Button(FileActionTexts.tr("Show in folder"), window)
        self.show_folder.hide()
        self.show_folder.clicked.connect(self.reveal_download)
        window.statusBar().addPermanentWidget(self.show_folder)

    def present_office_text(self,value):
        service,generation,hit,route,identifier,preview=value
        w=self.window
        current,_=w.selected()
        if w.closing or self.service_for(hit) is not service or generation!=w.query_generation or w.preview_id!=identifier or current!=hit:return
        from .office_preview import defer
        def present():
            w.preview_button.setChecked(True);w.preview_timer.stop()
            w.preview.show_details(hit,route,w.search_input.text());w.preview.show_preview(preview,hit.name);w.preview.set_online(False)
        defer(w.preview,present,lambda:not w.closing and self.service_for(hit) is service and generation==w.query_generation and w.preview_id==identifier and w.selected()[0]==hit)

    def service_for(self, hit):
        runtime = getattr(self.window, '_runtime', None)
        return runtime.service_for_hit(hit) if runtime is not None and hit is not None else self.window.service

    def confirm(self, hit, size):
        # The explicit open/download/preview action is the user's request.
        # Preparation, capacity checks and immutable selection remain enforced.
        return True

    @summarized_routes
    def prepare(self, hit, cancelled, *, service=None):
        service = service or self.service_for(hit)
        if self.window.demo:
            return service.route(hit), hit.size, False
        preferred=service.route(hit,cancelled)
        if preferred and preferred.availability == Availability.CACHED:
            try:
                return preferred, Path(preferred.path).stat().st_size, False
            except FileNotFoundError:
                pass
        try:
            if hasattr(service, 'file_route'):
                route = service.file_route(hit)
            else:
                route, _ = service.resolver.validated(hit.share_path)
                if hit.source == 'drive' and not route.is_local:
                    raise ConfigurationError(lambda: FileActionTexts.tr("No local Drive mapping."))
            size = hit.size if route.is_local else smb_size(route, hit.size)
            return route, size, route.is_local and not route.content_available
        except ConfigurationError:
            cached = service.cached_file(hit,cancelled)
            if cached:
                return ResolvedPath(str(cached),True,Availability.CACHED),cached.stat().st_size,False
            size = hit.size
            if hit.source != 'drive':
                size = service.file_station(cancelled).info(hit.share_path).size
            return None,size,True

    def reject_preview(self,message,operation):
        self.window.drive.show_error(message)
        if operation=='preview':
            self.window.preview.show_message(message,state='error')
            self.window.preview.set_online(True,reason=message)

    def act(self, hit, operation='open'):
        w = self.window
        if operation=='preview':
            from .office_preview import begin
            begin(w.preview)
        service=self.service_for(hit)
        if operation == 'download':
            if hit:
                w.transfers.request((hit,))
            return
        if not hit:return
        if not hit.readable:
            w.drive.show_error(FileActionTexts.tr("DSM marked this result as not readable."));return
        if w.demo and not hasattr(w.service,'resolver'):
            if operation == 'preview':
                w.preview_button.setChecked(True)
                w.start_document_task('preview',hit,lambda event:w.service.preview(hit,event))
            else:
                w.start('open',lambda event:w.service.open(hit))
            return
        if hit.is_dir:
            if hit.source=='drive':w.drive.folder(hit)
            else:self.open_folder(hit,operation=='folder')
            return
        if operation == 'local_browser' and not browser_supported(hit):
            operation = 'open'
        key = (id(service), hit.source, hit.doc_id, hit.share_path, hit.modified, hit.size, operation)
        if key in self.pending_actions:
            w.status.setText(FileActionTexts.tr("This file is already being prepared or loaded for the chosen action."))
            w.status.show()
            return
        if len(self.pending_actions) >= w.transfers.manager.maximum:
            w.drive.show_error(FileActionTexts.tr("Too many file tasks. Finish or cancel running transfers first."))
            return
        self.start_action(hit, operation, service, key)

    def start_action(self, hit, operation, service, key):
        """Check route, size and free space on a worker, then decide in the GUI thread how to go on."""
        w = self.window
        token = object()
        self.pending_actions[key] = token
        handed_over = [False]
        def release():
            if self.pending_actions.get(key) is token:
                self.pending_actions.pop(key, None)
        generation = w.query_generation
        if operation == 'preview':
            self.announce_preview(hit)
        set_enabled(w.cancel_button, True)
        w.status.setText(FileActionTexts.tr("Checking file and access path …"))
        w.status.show()
        def outdated():
            return w.closing or task.cancelled.is_set() or self.service_for(hit) is not service
        def prepared(value):
            # completed can enter a modal loop before the worker's finished signal.
            handed_over[0]=True;performed=False
            try:
                if w.action_id == task.identifier:
                    w.action_id = None
                if outdated():
                    return
                if operation == 'preview':
                    if not self.preview_expected(hit, task, generation):
                        return
                    w.preview_id = None
                performed=self.continue_action(hit, operation, service, generation, value, outdated, release)
            except (SearchError,OSError) as error:
                self.reject_preview(str(error),operation)
            finally:
                if not performed:release()
        def prepare_action(event):
            route, size, needs_loading = self.prepare(hit, event, service=service)
            capacity = getattr(service, 'cache_capacity', None)
            space = capacity(size) if (needs_loading and needs_cache(route) and operation != 'folder' and capacity
                                       and (size is None or size <= MAX_DOWNLOAD_BYTES)) else None
            return route, size, needs_loading, space

        task = w.drive.action('file_prepare', prepare_action, prepared, pool=self.pool,
                              finished=lambda: release() if not handed_over[0] else None)
        if operation == 'preview':
            w.preview_id = task.identifier
            w.preview.set_online(True,busy=True)

    def announce_preview(self, hit):
        from .activity import row_key
        w = self.window
        w.preview_button.setChecked(True)
        w.preview_timer.stop()
        previous = w.jobs.get(w.preview_id)
        if previous:
            previous.cancelled.set()
        w.preview_id = None
        w.preview.set_state('loading')
        w.activity.record('preview_acquire',row_key=row_key(hit),source=hit.source,state='checking_route')

    def preview_expected(self, hit, task, generation):
        """Is the preview still about this search, this task and the selected row?"""
        w = self.window
        if generation != w.query_generation or w.preview_id != task.identifier:
            return False
        current, _ = w.selected()
        return bool(current and current.source == hit.source and current.share_path == hit.share_path)

    def continue_action(self, hit, operation, service, generation, value, outdated, release):
        """``True`` as soon as the action has been handed to ``perform``, which then calls ``release``."""
        w = self.window
        route, size, needs_loading, space = value
        if operation == 'preview' and not self.preview_allowed(hit, route, size):
            return False
        if operation == 'folder':
            if route is None:
                self.show_parent_in_file_station(hit)
                return False
            needs_loading = False
        access = storage_route(route)
        confirmed = getattr(service, 'preview_confirmed', lambda _: False)(hit)
        opening = operation in ('open', 'local_browser') and access != 'local' and not confirmed
        make_space = space is not None and space.needs_confirmation
        if (opening or make_space) and not self.ask_to_open(hit, operation, access, size, space, opening, outdated):
            return False
        if needs_loading and not self.loading_allowed(hit, operation, size) or outdated():
            return False
        if operation == 'preview':
            if generation != w.query_generation or w.selected()[0] != hit:
                return False
            if not w.demo and hasattr(service, 'confirm_preview'):
                service.confirm_preview(hit)
        max_bytes = self.largest_size(service, access, size) if opening else None
        self.perform(hit, operation, route, finished=release, make_space=make_space,
                     expected_access=access, max_bytes=max_bytes)
        return True

    def largest_size(self, service, access, size):
        """The file may grow up to the limit for opening without asking again."""
        from ..config.settings import MEGABYTE
        limit = open_limit(self.window.config, access, home=getattr(service, 'network_home', False))
        return None if size is None or limit is None else max(size, limit * MEGABYTE)

    def preview_allowed(self, hit, route, size):
        from .activity import row_key
        from ..preview.policy import preview_acquisition_limit
        self.window.activity.record('preview_route',row_key=row_key(hit),source=hit.source,state=route.availability.value if route else 'download')
        try:
            limit = preview_acquisition_limit(hit.name)
        except ConfigurationError as error:
            self.reject_preview(str(error),'preview')
            return False
        if size is not None and size > limit:
            self.reject_preview(FileActionTexts.tr("The file exceeds the technical preview limit."), 'preview')
            return False
        return True

    def loading_allowed(self, hit, operation, size):
        if size is not None and size > MAX_DOWNLOAD_BYTES:
            self.reject_preview(FileActionTexts.tr("The file exceeds the download limit."), operation)
            return False
        if not self.confirm(hit, size):
            self.reject_preview(FileActionTexts.tr("Preview or provisioning canceled."), operation)
            return False
        return True

    def show_parent_in_file_station(self, hit):
        import posixpath
        w = self.window
        parent=posixpath.dirname(hit.share_path)
        w.drive.file_station(replace(hit,share_path=parent,name=posixpath.basename(parent),is_dir=True))
        w.statusBar().clearMessage();w.status.setText(FileActionTexts.tr("Folder is not connected as a drive; opened in File Station."));w.status.show()

    def ask_to_open(self, hit, operation, access, size, space, opening, outdated):
        """Ask before opening through the network or freeing cache space; ``True`` means go on."""
        from .open_confirmation import confirm_remote_open
        w = self.window
        self.confirming = True
        try:
            choice = confirm_remote_open(
                w, (hit,), size or 0, int(size is None),
                file_station=access == 'online' and hit.source != 'drive',
                groups={access: (size or 0, int(size is None))},
                space=space, preview=not opening,
            )
        finally:
            self.confirming = False
        if outdated():
            return False
        if choice == 'file_station':
            w.drive.file_station(hit)
            w.status.setText(FileActionTexts.tr("File opened in File Station."))
            w.status.show()
            return False
        if choice == 'cancel':
            w.status.setText(FileActionTexts.tr("File action canceled."))
            w.status.show()
            if operation == 'preview':
                w.preview.show_message(FileActionTexts.tr("Preview not loaded."))
                w.preview.set_online(True)
            return False
        return True

    def open_folder(self,hit,containing_folder=False):
        """Keep filesystem validation on the worker; missing bindings use File Station."""
        w=self.window;service=self.service_for(hit)
        def run(event):
            try:service.open(hit,containing_folder=containing_folder)
            except ConfigurationError:
                resolver=service.resolver
                mappings=tuple(resolver.local)+tuple(resolver.smb)
                if any(mapping.candidate(hit.share_path) is not None for mapping in mappings):raise
                return False
            return True
        def ready(local):
            if self.service_for(hit) is not service:return
            if local:
                w.status.setText(FileActionTexts.tr("Folder opened."));w.status.show();return
            try:
                w.drive.file_station(hit)
                w.statusBar().clearMessage()
                w.status.setText(FileActionTexts.tr("Folder is not connected as a drive; opened in File Station."));w.status.show()
            except (SearchError,OSError) as error:w.drive.show_error(str(error))
        w.drive.action('file_folder_open',run,ready,pool=self.pool)

    def perform(self, hit, operation, prepared_route=None, *, finished=None, make_space=False,
                expected_access=None, max_bytes=None):
        w = self.window
        service=self.service_for(hit)
        from .activity import row_key
        if operation=='preview':
            w.preview.set_state('loading')
            w.activity.record('preview_acquire',row_key=row_key(hit),source=hit.source,state='reading_content')
        generation = w.query_generation
        options = {'make_space': True} if make_space else {}
        if expected_access is not None and hasattr(service, 'preview_confirmed'):
            options['expected_access'] = expected_access
        if prepared_route and prepared_route.availability == Availability.ONLINE:
            options['provider'] = True
        def run(cancelled):
            from ..errors import UserCancelled
            route = self.obtain_route(hit, operation, service, prepared_route, max_bytes, options, cancelled)
            if route is None:
                raise ConfigurationError(lambda: FileActionTexts.tr("No checked access path available."))
            if cancelled.is_set() or self.service_for(hit) is not service:
                raise UserCancelled()
            result = None
            if operation == 'preview':
                result = self.read_preview(hit, service, route, cancelled, lambda preview: self.office_text_ready.emit(
                    (service, generation, hit, route, task.identifier, preview)))
            elif operation == 'download':
                # Copy the already acquired route: do not request the same original twice.
                from ..downloads import copy_to_downloads, destination_folder
                return route,copy_to_downloads(route.path,destination_folder(w.config),hit.name,cancelled)
            elif operation == 'folder':
                external.reveal((route.path,), service.reveal_files)
                return route,None
            elif operation == 'local_browser':
                self.open_in_browser(route, cancelled)
            elif w.demo and prepared_route is not None and route.availability != Availability.CACHED:
                service.open(hit)
            else:
                external.open_file(route.path, service.startfile)
            if hasattr(service, 'touch_cached'):
                service.touch_cached(hit, route)
            return route,result
        def ready(value):
            if task.cancelled.is_set() or self.service_for(hit) is not service:
                return
            if w.action_id == task.identifier:
                w.action_id = None
            route,result = value
            self.update_path(hit,route,keep_visible=True)
            if operation == 'preview':
                if generation == w.query_generation:
                    self.present_preview(hit, route, result)
            elif operation == 'download':
                self.present_download(Path(result))
            else:
                self.present_opened(hit, operation, service, route, task.identifier)
        task = w.drive.action('file_'+operation,run,ready,pool=self.pool,finished=finished)
        if operation == 'open':
            w.open_preview.remember(task.identifier,hit)
        if operation == 'preview':
            w.preview_id = task.identifier
            w.preview.set_online(True,busy=True)

    def obtain_route(self, hit, operation, service, prepared_route, max_bytes, options, cancelled):
        if operation == 'folder':
            return prepared_route
        if self.window.demo:
            return prepared_route or service.obtain_file(hit,cancelled)
        if operation == 'preview':
            from ..preview.policy import preview_acquisition_limit
            return service.obtain_file(hit, cancelled, max_bytes=preview_acquisition_limit(hit.name), **options)
        if max_bytes is not None:
            options = {**options, 'max_bytes': max_bytes}
        return service.obtain_file(hit, cancelled, **options)

    def read_preview(self, hit, service, route, cancelled, text_ready):
        """Runs on a worker; a file that is only online is read by the NAS."""
        if route.availability == Availability.ONLINE:
            return service.preview_full(hit,service.prepare_full_preview(hit,cancelled),cancelled)
        from ..preview.policy import preview_acquisition_limit
        from ..preview.reader import read_preview
        from ..transfers import measure_speed
        with measure_speed(getattr(service, 'transfer_manager', None), 'smb' if not route.is_local else None):
            return read_preview(route.path, cancelled, office_executable=self.window.config.office_executable,
                                max_bytes=preview_acquisition_limit(hit.name), text_ready=text_ready)

    @staticmethod
    def open_in_browser(route, cancelled):
        from ..drive.windows_files import open_in_browser
        from ..errors import UserCancelled
        if route.availability == Availability.ONLINE:
            # Explicit browser action permits bounded hydration on this worker.
            count = 0
            with Path(route.path).open('rb') as stream:
                while block := stream.read(65536):
                    if cancelled.is_set():
                        raise UserCancelled()
                    count += len(block)
                    if count > MAX_DOWNLOAD_BYTES:
                        raise ConfigurationError(lambda: FileActionTexts.tr("The file exceeds the download limit."))
        open_in_browser(route.path)

    def present_download(self, path):
        self.last_download = path
        #: %1 file name.
        self.window.status.setText(FileActionTexts.tr("Saved in Downloads: %1").replace('%1', path.name))
        self.show_folder.show()

    def present_opened(self, hit, operation, service, route, identifier):
        w = self.window
        cached = route.availability == Availability.CACHED
        if operation == 'open' and not cached:
            w.open_preview.opened(identifier)
        notice = FileActionTexts.tr("Copy from the NAS. Changes are not transferred back.") if cached else ''
        #: %1 an optional note on the opened copy (may be empty).
        w.status.setText(FileActionTexts.tr("File opened. %1").replace('%1', notice))
        if operation!='folder' and (operation!='open' or w.open_preview.hit is None):
            self.refresh_route(hit,service=service)

    def present_preview(self, hit, route, preview):
        from .selection_keeper import hit_identity
        w = self.window
        current, _ = w.selected()
        if current and hit_identity(current) == hit_identity(hit):
            w.preview_id = None
            w.preview_button.setChecked(True)
            w.preview_timer.stop()
            w.preview.show_details(hit,route,w.search_input.text())
            w.preview.show_preview(preview,hit.name)
            w.preview.set_online(False)

    def refresh_route(self,hit,*,service=None):
        """Only metadata/cache validation on the existing I/O worker pool."""
        w=self.window;service=service or self.service_for(hit);generation=w.query_generation
        if w.closing or self.service_for(hit) is not service:return
        @summarized_routes
        def inspect(cancelled):
            try:
                resolver=getattr(service,'resolver',None)
                invalidate=getattr(resolver,'invalidate_metadata',None)
                if callable(invalidate):invalidate()
                return True,service.route(hit,cancelled)
            except (ConfigurationError,OSError):return False,None
        def ready(result):
            if w.closing or self.service_for(hit) is not service or generation!=w.query_generation:return
            success,route=result
            if not success:return
            self.update_path(hit,route,keep_visible=True)
        w.drive.action('storage_route_refresh',inspect,ready,pool=self.pool)

    def update_path(self, hit, route, *, keep_visible=False):
        from .selection_keeper import hit_identity

        w = self.window
        identity = hit_identity(hit)
        def same_file(candidate):
            return hit_identity(candidate) == identity and candidate.account_id == hit.account_id and candidate.source == hit.source
        current, _ = w.selected()
        generation=w.query_generation
        for row,(candidate,_) in enumerate(w.model.rows):
            if same_file(candidate):
                w.model.rows[row] = candidate,route
                cache = getattr(w.model,'cache',None)
                if cache is not None and row < len(cache.rows) and hit_identity(cache.rows[row][0]) == identity:
                    cache.rows[row] = candidate,route
                w.model.dataChanged.emit(w.model.index(row,0),w.model.index(row,w.model.columnCount()-1))
        selected, _ = w.selected()
        preview_hit=getattr(w.preview,'storage_hit',None)
        if selected and preview_hit and same_file(selected) and same_file(preview_hit):
            w.preview.update_availability(route)
        def status_changed():
            if w.closing or generation!=w.query_generation:return
            w.update_load_controls()
            w.refresh_facets()
        QTimer.singleShot(0,w,status_changed)
        if keep_visible and current and hit_identity(current) == identity:
            QTimer.singleShot(0, w, lambda: self.follow_result(identity, current.variant_index))

    def follow_result(self, identity, variant_index):
        """A status-column sort can move the opened hit from row 150 to
        row 1. Preserve its current selection and on-screen position."""
        from .selection_keeper import hit_identity
        from PySide6.QtCore import QItemSelectionModel
        from PySide6.QtWidgets import QAbstractItemView

        w = self.window
        if w.closing:
            return
        row = next((row for row,(candidate,_) in enumerate(w.model.rows)
                    if hit_identity(candidate) == identity and candidate.variant_index == variant_index), None)
        if row is None:
            return
        index = w.proxy.mapFromSource(w.model.index(row,0))
        if not index.isValid():
            return  # An explicit active filter can exclude this state.
        selection = w.table.selectionModel()
        selection.select(index, QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows)
        selection.setCurrentIndex(index, QItemSelectionModel.SelectionFlag.NoUpdate)
        w.table.scrollTo(index, QAbstractItemView.ScrollHint.PositionAtCenter)


    def reveal_download(self):
        if self.last_download:
            external.reveal((str(self.last_download),), self.window.service.reveal_files)
