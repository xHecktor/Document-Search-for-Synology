"""Immutable, explicitly confirmed file lists; no global cloud-read permission."""
from ..search.route_diagnostics import summarized_routes

from document_search import external
from dataclasses import dataclass, replace
import ntpath
import os
import posixpath
from ..errors import SearchError, SessionExpired, UserCancelled
from ..drive.paths import Availability
from .policy import MAX_DOWNLOAD_BYTES, preview_acquisition_limit, smb_size


@dataclass(frozen=True)
class BatchItem:
    hit: object
    request: object = None


@dataclass(frozen=True)
class BatchPlan:
    operation: str
    items: tuple
    total_bytes: int
    unknown_sizes: int
    local: int
    skipped: int
    duplicates: int
    space: object = None


@summarized_routes
def prepare(service, hits, operation, cancelled, progress=lambda value: None):
    """Metadata only; each preview captures its own checked file identity."""
    if operation not in {"preview", "open", "folder", "download"}:
        raise ValueError("Unknown batch operation")
    preparation = _Preparation(service, operation, cancelled)
    for index, hit in enumerate(hits):
        if cancelled.is_set():
            raise UserCancelled()
        if index % 25 == 0:
            progress((index, len(hits)))
        try:
            preparation.add_hit(hit)
        except (UserCancelled, SessionExpired):
            raise
        except (SearchError, OSError):
            preparation.skipped += 1
    if cancelled.is_set():
        raise UserCancelled()
    items = preparation.items
    if operation == "folder":
        items = _grouped_by_folder(service, items)
    sizes = [item.hit.size for item in items if item.request in ('api-copy', 'drive-download')]
    capacity = getattr(service, 'cache_capacity', None)
    space = capacity(None if None in sizes else sum(sizes)) if capacity and sizes else None
    return BatchPlan(operation, tuple(items), preparation.total_bytes, preparation.unknown, preparation.local,
                     preparation.skipped, preparation.duplicates, space)


class _Preparation:
    """Items of a plan and its counts; every file is added, or counted as local, skipped or a duplicate."""

    def __init__(self, service, operation, cancelled):
        self.service, self.operation, self.cancelled = service, operation, cancelled
        self.items, self.seen = [], set()
        self.total_bytes = self.unknown = self.local = self.skipped = self.duplicates = 0

    def is_duplicate(self, *key):
        if key in self.seen:
            self.duplicates += 1
            return True
        self.seen.add(key)
        return False

    def count_size(self, size):
        self.total_bytes += size or 0
        self.unknown += size is None

    def add_hit(self, hit):
        from ..drive.browser import is_office

        service, operation = self.service, self.operation
        if not hit.readable or (operation == "preview" and hit.is_dir):
            self.skipped += 1
            return
        if operation == "preview":
            preview_acquisition_limit(hit.name)  # raises for a file type without a preview
        if operation == 'open' and is_office(hit):
            if not self.is_duplicate(hit.source, hit.doc_id, hit.share_path):
                self.items.append(BatchItem(hit, 'browser'))
        elif (operation == 'preview' and callable(getattr(service, 'obtain_file', None))
                and getattr(service, 'transfer_manager', None) is not None):
            self.add_transferred_preview(hit)
        elif operation == 'download':
            self.add_download(hit)
        elif (hit.source == "drive" or service.route(hit) is None) and self.route_or_none(hit) is None:
            self.add_remote(hit)
        else:
            self.add_routed(hit)

    def route_or_none(self, hit):
        try:
            return self.service.route(hit)
        except SearchError:
            return None

    def add_transferred_preview(self, hit):
        """Preview of a copy that the transfers of the app obtain."""
        route = self.service.route(hit, self.cancelled)
        if self.is_duplicate(hit.source, hit.doc_id, hit.share_path, hit.modified, hit.size):
            return
        if route and route.content_available:
            self.local += 1
            return
        if route is None:
            request = 'api-copy'
            if hit.source != 'drive':
                hit = self.with_current_data(hit)
        elif not route.is_local:
            request = 'smb-preview'
        else:
            request = 'provider-preview' if route.availability == Availability.ONLINE else 'api-copy'
        if hit.size is not None and hit.size > min(preview_acquisition_limit(hit.name), MAX_DOWNLOAD_BYTES):
            self.skipped += 1
            return
        self.count_size(hit.size)
        self.items.append(BatchItem(hit, request))

    def with_current_data(self, hit):
        info = self.service.file_station(self.cancelled).info(hit.share_path)
        return replace(hit, size=info.size, modified=info.modified)

    def add_download(self, hit):
        if hit.is_dir:
            self.skipped += 1
            return
        if self.is_duplicate(hit.source, hit.doc_id, hit.share_path):
            return
        route = self.service.route(hit)
        if route is not None and route.availability != Availability.ONLINE:
            self.local += 1
            self.total_bytes += hit.size or 0
            self.items.append(BatchItem(hit, 'save-local'))
            return
        if route is None and hit.source != 'drive':
            hit = self.with_current_data(hit)
        if hit.size is not None and hit.size > MAX_DOWNLOAD_BYTES:
            self.skipped += 1
            return
        self.count_size(hit.size)
        self.items.append(BatchItem(hit, 'save-remote'))

    def add_remote(self, hit):
        """A result without a local or network path."""
        if hit.is_dir or self.operation == "folder":
            if hit.source == 'drive':
                self.skipped += 1
                return
            if not hit.is_dir:
                parent = posixpath.dirname(hit.share_path)
                hit = replace(hit, share_path=parent, name=posixpath.basename(parent), is_dir=True)
            if not self.is_duplicate('file-station', hit.share_path):
                self.items.append(BatchItem(hit, 'file-station'))
            return
        if self.is_duplicate(hit.source, hit.doc_id or hit.share_path):
            return
        if (self.operation == 'preview' and hit.size is not None
                and hit.size > min(MAX_DOWNLOAD_BYTES, preview_acquisition_limit(hit.name))):
            self.skipped += 1
            return
        self.count_size(hit.size)
        self.items.append(BatchItem(hit, "drive-download"))

    def add_routed(self, hit):
        """A result with a path: the file behind it is checked once more."""
        resolved = _checked_route(self.service, hit)
        if self.is_duplicate(ntpath.normcase(ntpath.normpath(resolved.path))):
            return
        if self.operation == "preview":
            self.add_confirmed_preview(hit, resolved)
            return
        request = None
        if self.operation == "open" and not hit.is_dir:
            if not resolved.is_local:
                hit = replace(hit, size=smb_size(resolved, hit.size))
            self.count_size(hit.size)
            if resolved.availability == Availability.ONLINE:
                request = 'online-open'
            elif not resolved.is_local:
                request = 'smb-open'
        self.items.append(BatchItem(hit, request))

    def add_confirmed_preview(self, hit, resolved):
        if resolved.content_available:
            self.local += 1
            return
        if not resolved.is_local or resolved.availability != Availability.ONLINE:
            self.skipped += 1
            return
        request = self.service.prepare_full_preview(hit, self.cancelled)
        # Aliases of one actual file also get only one read permission.
        if self.is_duplicate(os.path.normcase(request.canonical_path), request.fingerprint):
            return
        self.total_bytes += request.size
        self.items.append(BatchItem(hit, request))


def _checked_route(service, hit):
    route = service.route(hit)
    if route is None or route.availability != Availability.CACHED:
        route, _ = service.resolver.validated(hit.share_path)
    return route


def _grouped_by_folder(service, items):
    """One item per folder with all its files, then the folders that open in File Station."""
    grouped, in_browser = {}, []
    for item in items:
        if item.request == 'file-station':
            in_browser.append(item)
        elif item.hit.is_dir:
            grouped["directory", item.hit.share_path] = [item.hit]
        else:
            folder = ntpath.dirname(_checked_route(service, item.hit).path)
            grouped.setdefault(("files", ntpath.normcase(folder)), []).append(item.hit)
    return [BatchItem(hits[0], tuple(hits) if kind == "files" else None)
            for (kind, _), hits in grouped.items()] + in_browser


def execute(service, item, operation, cancelled, *, make_space=False):
    if cancelled.is_set():
        raise UserCancelled()
    if item.request=='file-station':
        from ..drive.browser import file_station_url
        url=file_station_url(service.config,item.hit.share_path)
        from PySide6.QtCore import QUrl
        external.open_url(QUrl(url))
        return None,None
    if item.request == 'browser':
        url = service.browser_url(item.hit,cancelled)
        external.dispatch('browser',url,lambda:(service.startfile or os.startfile)(url))
        return None,None
    if operation == 'download':
        return None,service.download_to_folder(item.hit,cancelled)
    if operation == "folder" and isinstance(item.request, tuple):
        service.reveal(item.request)
        return None, None
    if item.request in ('api-copy', 'smb-preview', 'provider-preview') or (
            item.request == 'drive-download' and make_space):
        return _execute_with_copy(service, item, operation, cancelled, make_space)
    if item.request == 'drive-download':
        return _execute_drive_download(service, item, operation, cancelled)
    if operation == "preview":
        # Includes revalidation against the individually confirmed snapshot.
        value = service.preview_full(item.hit, item.request, cancelled)
        return service.resolver.resolve(item.hit.share_path), value
    return service.open(item.hit, containing_folder=operation == "folder"), None


def _execute_with_copy(service, item, operation, cancelled, make_space):
    from .reader import read_preview
    from ..transfers import measure_speed

    options = {'make_space': True} if make_space else {}
    if item.request == 'provider-preview':
        options['provider'] = True
    if operation == 'preview':
        options['max_bytes'] = preview_acquisition_limit(item.hit.name)
    route = service.obtain_file(item.hit, cancelled, **options)
    if cancelled.is_set():
        raise UserCancelled()
    if operation == 'open':
        external.open_file(route.path, service.startfile)
        value = None
    elif route.availability == Availability.ONLINE:
        value = service.preview_full(item.hit, service.prepare_full_preview(item.hit, cancelled), cancelled)
    else:
        with measure_speed(getattr(service, 'transfer_manager', None), 'smb' if not route.is_local else None):
            value = read_preview(route.path, cancelled, office_executable=service.config.office_executable)
    if hasattr(service, 'touch_cached'):
        service.touch_cached(item.hit, route)
    if operation == 'preview' and hasattr(service, 'confirm_preview'):
        service.confirm_preview(item.hit)
    return route, value


def _execute_drive_download(service, item, operation, cancelled):
    from ..drive.paths import ResolvedPath
    from .reader import read_preview

    path = service.drive_download(item.hit, cancelled, preview=operation == 'preview')
    if cancelled.is_set():
        raise UserCancelled()
    route = ResolvedPath(str(path), True, Availability.CACHED)
    if operation == 'preview':
        value = read_preview(path, cancelled, office_executable=service.config.office_executable)
    else:
        external.open_file(str(path), service.startfile)
        value = None
    if hasattr(service, 'touch_cached'):
        service.touch_cached(item.hit, route)
    return route, value
