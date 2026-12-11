"""Immutable, explicitly confirmed file lists; no global cloud-read permission."""
from ..search.route_diagnostics import summarized_routes

from document_search import external
from dataclasses import dataclass, replace
import ntpath
import os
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
    items, seen = [], set()
    total_bytes = unknown = local = skipped = duplicates = 0
    for index, hit in enumerate(hits):
        if cancelled.is_set():
            raise UserCancelled()
        if index % 25 == 0:
            progress((index, len(hits)))
        try:
            if not hit.readable or (operation == "preview" and hit.is_dir):
                skipped += 1
                continue
            if operation == "preview":
                preview_acquisition_limit(hit.name)
            from ..drive.browser import is_office
            if operation == 'open' and is_office(hit):
                key = (hit.source,hit.doc_id,hit.share_path)
                if key not in seen:
                    seen.add(key)
                    items.append(BatchItem(hit,'browser'))
                else:
                    duplicates += 1
                continue
            if operation == 'preview' and callable(getattr(service, 'obtain_file', None)) and getattr(service, 'transfer_manager', None) is not None:
                route = service.route(hit, cancelled)
                key = (hit.source, hit.doc_id, hit.share_path, hit.modified, hit.size)
                if key in seen:
                    duplicates += 1
                    continue
                seen.add(key)
                if route and route.content_available:
                    local += 1
                    continue
                size = hit.size
                if route is None and hit.source != 'drive':
                    info = service.file_station(cancelled).info(hit.share_path)
                    size = info.size
                    hit = replace(hit,size=info.size,modified=info.modified)
                limit = min(preview_acquisition_limit(hit.name), MAX_DOWNLOAD_BYTES)
                if size is not None and size > limit:
                    skipped += 1
                    continue
                total_bytes += size or 0
                unknown += size is None
                request = ('smb-preview' if route is not None and not route.is_local else
                           'provider-preview' if route is not None and route.availability == Availability.ONLINE else 'api-copy')
                items.append(BatchItem(hit, request))
                continue
            if operation == 'download':
                if hit.is_dir:
                    skipped += 1
                    continue
                key = (hit.source,hit.doc_id,hit.share_path)
                if key in seen:
                    duplicates += 1
                    continue
                seen.add(key)
                route = service.route(hit)
                remote = route is None or route.availability == Availability.ONLINE
                if remote and hit.source != 'drive' and route is None:
                    info = service.file_station(cancelled).info(hit.share_path)
                    hit = replace(hit,size=info.size,modified=info.modified)
                if remote and hit.size is not None and hit.size > MAX_DOWNLOAD_BYTES:
                    skipped += 1
                    continue
                total_bytes += hit.size or 0
                unknown += remote and hit.size is None
                local += not remote
                items.append(BatchItem(hit,'save-remote' if remote else 'save-local'))
                continue
            if hit.source == "drive" or service.route(hit) is None:
                try:
                    route = service.route(hit)
                except SearchError:
                    route = None
                if route is None:
                    if hit.is_dir or operation == "folder":
                        if hit.source=='drive':skipped+=1;continue
                        if operation=='folder' and not hit.is_dir:
                            import posixpath
                            parent=posixpath.dirname(hit.share_path)
                            hit=replace(hit,share_path=parent,name=posixpath.basename(parent),is_dir=True)
                        key=('file-station',hit.share_path)
                        if key in seen:duplicates+=1;continue
                        seen.add(key);items.append(BatchItem(hit,'file-station'))
                        continue
                    key = (hit.source, hit.doc_id or hit.share_path)
                    if key in seen:
                        duplicates += 1
                        continue
                    seen.add(key)
                    limit = MAX_DOWNLOAD_BYTES
                    if operation == "preview":
                        limit = min(limit, preview_acquisition_limit(hit.name))
                    if operation=='preview' and hit.size is not None and hit.size > limit:
                        skipped += 1
                        continue
                    total_bytes += hit.size or 0
                    unknown += hit.size is None
                    items.append(BatchItem(hit, "drive-download"))
                    continue
            resolved = service.route(hit)
            if resolved is None or resolved.availability != Availability.CACHED:
                resolved, _ = service.resolver.validated(hit.share_path)
            key = ntpath.normcase(ntpath.normpath(resolved.path))
            if key in seen:
                duplicates += 1
                continue
            seen.add(key)
            if operation == "preview":
                if resolved.content_available:
                    local += 1
                    continue
                if not resolved.is_local or resolved.availability != Availability.ONLINE:
                    skipped += 1
                    continue
                request = service.prepare_full_preview(hit, cancelled)
                # Aliases of one actual file also get only one read permission.
                canonical_key = (os.path.normcase(request.canonical_path), request.fingerprint)
                if canonical_key in seen:
                    duplicates += 1
                    continue
                seen.add(canonical_key)
                total_bytes += request.size
                items.append(BatchItem(hit, request))
            else:
                if not hit.is_dir and operation == "open":
                    if not resolved.is_local:
                        hit = replace(hit, size=smb_size(resolved, hit.size))
                    if hit.size is None:
                        unknown += 1
                    else:
                        total_bytes += hit.size
                request = None
                if operation == 'open' and not hit.is_dir:
                    if resolved.availability == Availability.ONLINE:
                        request = 'online-open'
                    elif not resolved.is_local:
                        request = 'smb-open'
                items.append(BatchItem(hit, request))
        except (UserCancelled, SessionExpired):
            raise
        except (SearchError, OSError):
            skipped += 1
    if cancelled.is_set():
        raise UserCancelled()
    if operation == "folder":
        grouped = {};browser_items=[]
        for item in items:
            if item.request=='file-station':browser_items.append(item);continue
            if item.hit.is_dir:
                grouped[("directory", item.hit.share_path)] = [item.hit]
            else:
                resolved = service.route(item.hit)
                if resolved is None or resolved.availability != Availability.CACHED:
                    resolved, _ = service.resolver.validated(item.hit.share_path)
                grouped.setdefault(("files", ntpath.normcase(ntpath.dirname(resolved.path))), []).append(item.hit)
        items = [BatchItem(hits[0], tuple(hits) if key[0] == "files" else None)
                 for key, hits in grouped.items()]+browser_items
    sizes = [item.hit.size for item in items if item.request in ('api-copy', 'drive-download')]
    capacity = getattr(service, 'cache_capacity', None)
    space = capacity(None if None in sizes else sum(sizes)) if capacity and sizes else None
    return BatchPlan(operation, tuple(items), total_bytes, unknown, local, skipped, duplicates, space)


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
    if item.request == 'drive-download':
        from ..drive.paths import ResolvedPath
        from .reader import read_preview
        path = service.drive_download(item.hit, cancelled, preview=operation == 'preview')
        if cancelled.is_set():
            raise UserCancelled()
        route = ResolvedPath(str(path), True, Availability.CACHED)
        if operation == 'preview':
            result = read_preview(path, cancelled, office_executable=service.config.office_executable)
        else:
            external.open_file(str(path), service.startfile)
            result = None
        if hasattr(service, 'touch_cached'):
            service.touch_cached(item.hit, route)
        return route, result
    if operation == "preview":
        # Includes revalidation against the individually confirmed snapshot.
        value = service.preview_full(item.hit, item.request, cancelled)
        return service.resolver.resolve(item.hit.share_path), value
    return service.open(item.hit, containing_folder=operation == "folder"), None
