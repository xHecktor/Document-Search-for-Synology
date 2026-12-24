"""Asynchronous acquisition and explicit actions shared by both result sources."""
from ..search.route_diagnostics import summarized_routes
from .kit import Button

from .theme import set_enabled
from document_search import external
from dataclasses import replace
from pathlib import Path
import threading
from PySide6.QtCore import QObject, Qt, QThreadPool, Signal

from document_search.ui.message_dialog import MessageBox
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
        token = object()
        self.pending_actions[key] = token
        handed_over = [False]
        def release():
            if self.pending_actions.get(key) is token:
                self.pending_actions.pop(key, None)
        generation = w.query_generation
        if operation == 'preview':
            w.preview_button.setChecked(True)
            w.preview_timer.stop()
            previous = w.jobs.get(w.preview_id)
            if previous:
                previous.cancelled.set()
            w.preview_id = None
        from .activity import row_key
        if operation=='preview':
            w.preview.set_state('loading')
            w.activity.record('preview_acquire',row_key=row_key(hit),source=hit.source,state='checking_route')
        set_enabled(w.cancel_button, True)
        w.status.setText(FileActionTexts.tr("Checking file and access path …"))
        w.status.show()
        def prepared(value):
            # completed can enter a modal loop before the worker's finished signal.
            handed_over[0]=True;performed=False
            try:
                if w.action_id == task.identifier:
                    w.action_id = None
                if w.closing or task.cancelled.is_set() or self.service_for(hit) is not service or operation == 'preview' and generation != w.query_generation:
                    return
                if operation == 'preview':
                    if w.preview_id != task.identifier:
                        return
                    current, _ = w.selected()
                    if not current or current.source != hit.source or current.share_path != hit.share_path:
                        return
                    w.preview_id = None
                route, size, needs_loading, space = value
                if operation=='preview':
                    w.activity.record('preview_route',row_key=row_key(hit),source=hit.source,state=route.availability.value if route else 'download')
                if operation == 'preview':
                    from ..preview.policy import preview_acquisition_limit
                    try:
                        limit = preview_acquisition_limit(hit.name)
                        if size is not None and size > limit:
                            self.reject_preview(FileActionTexts.tr("The file exceeds the technical preview limit."), operation)
                            return
                    except ConfigurationError as error:
                        self.reject_preview(str(error),operation)
                        return
                if operation == 'folder':
                    if route is None:
                        import posixpath
                        parent=posixpath.dirname(hit.share_path)
                        w.drive.file_station(replace(hit,share_path=parent,name=posixpath.basename(parent),is_dir=True))
                        w.statusBar().clearMessage();w.status.setText(FileActionTexts.tr("Folder is not connected as a drive; opened in File Station."));w.status.show()
                        return
                    needs_loading = False
                access = storage_route(route)
                confirmed = getattr(service, 'preview_confirmed', lambda _: False)(hit)
                opening = operation in ('open', 'local_browser') and access != 'local' and not confirmed
                make_space = space is not None and space.needs_confirmation
                if opening or make_space:
                    from .open_confirmation import confirm_remote_open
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
                    if w.closing or task.cancelled.is_set() or self.service_for(hit) is not service:
                        return
                    if choice == 'file_station':
                        w.drive.file_station(hit)
                        w.status.setText(FileActionTexts.tr("File opened in File Station."))
                        w.status.show()
                        return
                    if choice == 'cancel':
                        w.status.setText(FileActionTexts.tr("File action canceled."))
                        w.status.show()
                        if operation == 'preview':
                            w.preview.show_message(FileActionTexts.tr("Preview not loaded."))
                            w.preview.set_online(True)
                        return
                if needs_loading and size is not None and size > MAX_DOWNLOAD_BYTES:
                    self.reject_preview(FileActionTexts.tr("The file exceeds the download limit."), operation)
                    return
                if needs_loading and not self.confirm(hit, size):
                    self.reject_preview(FileActionTexts.tr("Preview or provisioning canceled."), operation)
                    return
                if w.closing or task.cancelled.is_set() or self.service_for(hit) is not service:
                    return
                if operation == 'preview' and (generation != w.query_generation or w.selected()[0] != hit):
                    return
                if operation == 'preview' and not w.demo and hasattr(service, 'confirm_preview'):
                    service.confirm_preview(hit)
                max_bytes = None
                if opening:
                    from ..config.settings import MEGABYTE
                    limit = open_limit(w.config, access, home=getattr(service, 'network_home', False))
                    if size is not None and limit is not None:
                        max_bytes = max(size, limit * MEGABYTE)
                self.perform(hit, operation, route, finished=release, make_space=make_space,
                             expected_access=access, max_bytes=max_bytes)
                performed=True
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
        def run(cancelled):
            from ..preview.policy import preview_acquisition_limit
            options = {'make_space': True} if make_space else {}
            if expected_access is not None and hasattr(service, 'preview_confirmed'):
                options['expected_access'] = expected_access
            if prepared_route and prepared_route.availability == Availability.ONLINE:
                options['provider'] = True

            if operation == 'folder':
                route = prepared_route
            elif w.demo:
                route = prepared_route or service.obtain_file(hit,cancelled)
            elif operation == 'preview':
                route = service.obtain_file(hit, cancelled, max_bytes=preview_acquisition_limit(hit.name), **options)
            else:
                if max_bytes is not None:
                    options['max_bytes'] = max_bytes
                route = service.obtain_file(hit, cancelled, **options)
            if route is None:
                raise ConfigurationError(lambda: FileActionTexts.tr("No checked access path available."))
            if cancelled.is_set() or self.service_for(hit) is not service:
                from ..errors import UserCancelled
                raise UserCancelled()
            if operation == 'preview':
                if route.availability == Availability.ONLINE:
                    request = service.prepare_full_preview(hit,cancelled)
                    preview = service.preview_full(hit,request,cancelled)
                else:
                    from ..preview.reader import read_preview
                    from ..transfers import measure_speed
                    with measure_speed(getattr(service, 'transfer_manager', None), 'smb' if not route.is_local else None):
                        preview = read_preview(route.path, cancelled, office_executable=w.config.office_executable,
                                               max_bytes=preview_acquisition_limit(hit.name),
                                               text_ready=lambda preview: self.office_text_ready.emit(
                                                   (service, generation, hit, route, task.identifier, preview)))
                if hasattr(service, 'touch_cached'):
                    service.touch_cached(hit, route)
                return route,preview
            if operation == 'download':
                # Copy the already acquired route: do not request the same original twice.
                from ..downloads import copy_to_downloads, destination_folder
                destination = destination_folder(w.config)
                return route,copy_to_downloads(route.path,destination,hit.name,cancelled)
            if operation == 'folder':
                from ..drive.explorer import reveal_files
                external.reveal((route.path,), service.reveal_files)
            elif operation == 'local_browser':
                if route.availability == Availability.ONLINE:
                    # Explicit browser action permits bounded hydration on this worker.
                    from ..preview.policy import MAX_DOWNLOAD_BYTES
                    limit = MAX_DOWNLOAD_BYTES
                    count = 0
                    with Path(route.path).open('rb') as stream:
                        while block := stream.read(65536):
                            if cancelled.is_set():
                                from ..errors import UserCancelled
                                raise UserCancelled()
                            count += len(block)
                            if count > limit:
                                raise ConfigurationError(lambda: FileActionTexts.tr("The file exceeds the download limit."))
                from ..drive.windows_files import open_in_browser
                open_in_browser(route.path)
            else:
                if w.demo and prepared_route is not None and route.availability != Availability.CACHED:
                    service.open(hit)
                else:
                    external.open_file(route.path, service.startfile)
            if operation != 'folder' and hasattr(service, 'touch_cached'):
                service.touch_cached(hit, route)
            return route,None
        def ready(value):
            if task.cancelled.is_set() or self.service_for(hit) is not service:
                return
            if w.action_id == task.identifier:
                w.action_id = None
            route,result = value
            self.update_path(hit,route,keep_visible=True)
            if operation == 'preview':
                current, _ = w.selected()
                from .selection_keeper import hit_identity
                if current and hit_identity(current) == hit_identity(hit) and generation == w.query_generation:
                    w.preview_id = None
                    w.preview_button.setChecked(True)
                    w.preview_timer.stop()
                    w.preview.show_details(hit,route,w.search_input.text())
                    w.preview.show_preview(result,hit.name)
                    w.preview.set_online(False)
            elif operation == 'download':
                self.last_download = Path(result)
                #: %1 file name.
                w.status.setText(FileActionTexts.tr("Saved in Downloads: %1").replace('%1', self.last_download.name))
                self.show_folder.show()
            else:
                if operation == 'open' and route.availability != Availability.CACHED:
                    w.open_preview.opened(task.identifier)
                notice = (FileActionTexts.tr("Copy from the NAS. Changes are not transferred back.")
                          if route.availability == Availability.CACHED else '')
                #: %1 an optional note on the opened copy (may be empty).
                w.status.setText(FileActionTexts.tr("File opened. %1").replace('%1', notice))
                if operation!='folder' and (operation!='open' or w.open_preview.hit is None):
                    self.refresh_route(hit,service=service)
        task = w.drive.action('file_'+operation,run,ready,pool=self.pool,finished=finished)
        if operation == 'open':
            w.open_preview.remember(task.identifier,hit)
        if operation == 'preview':
            w.preview_id = task.identifier
            w.preview.set_online(True,busy=True)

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
        current, _ = w.selected()
        generation=w.query_generation
        follow = bool(keep_visible and current and hit_identity(current) == identity)
        for row,(candidate,_) in enumerate(self.window.model.rows):
            if (hit_identity(candidate) == identity and candidate.account_id == hit.account_id
                    and candidate.source == hit.source):
                self.window.model.rows[row] = candidate,route
                cache = getattr(self.window.model,'cache',None)
                if cache is not None and row < len(cache.rows) and hit_identity(cache.rows[row][0]) == identity:
                    cache.rows[row] = candidate,route
                self.window.model.dataChanged.emit(self.window.model.index(row,0),self.window.model.index(row,self.window.model.columnCount()-1))
        selected, _ = self.window.selected()
        preview_hit=getattr(self.window.preview,'storage_hit',None)
        if (selected and preview_hit
                and hit_identity(selected) == identity and hit_identity(preview_hit) == identity
                and selected.account_id == hit.account_id and preview_hit.account_id == hit.account_id
                and selected.source == hit.source and preview_hit.source == hit.source):
            self.window.preview.update_availability(route)
        from PySide6.QtCore import QTimer
        def status_changed():
            if w.closing or generation!=w.query_generation:return
            w.update_load_controls()
            w.refresh_facets()
        QTimer.singleShot(0,w,status_changed)
        if follow:
            # A status-column sort can move the opened hit from row 150 to
            # row 1. Preserve its current selection and on-screen position.
            from PySide6.QtCore import QTimer, QItemSelectionModel
            from PySide6.QtWidgets import QAbstractItemView

            def follow_result():
                if w.closing:
                    return
                selected_row = None
                for row,(candidate,_) in enumerate(w.model.rows):
                    if (hit_identity(candidate) == identity
                            and candidate.variant_index == current.variant_index):
                        selected_row = row
                        break
                if selected_row is None:
                    return
                index = w.proxy.mapFromSource(w.model.index(selected_row,0))
                if not index.isValid():
                    return  # An explicit active filter can exclude this state.
                selection = w.table.selectionModel()
                selection.select(index, QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows)
                selection.setCurrentIndex(index, QItemSelectionModel.SelectionFlag.NoUpdate)
                w.table.scrollTo(index, QAbstractItemView.ScrollHint.PositionAtCenter)

            QTimer.singleShot(0, w, follow_result)


    def reveal_download(self):
        if self.last_download:
            from ..drive.explorer import reveal_files
            external.reveal((str(self.last_download),), self.window.service.reveal_files)
