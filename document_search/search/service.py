"""UI-independent search and explicit Credential Manager authentication operations."""

import json
import os
import threading
import time
from collections import OrderedDict
from contextlib import contextmanager
from contextvars import ContextVar
from document_search import external
from dataclasses import dataclass, replace

from .native_time import native_request
from .query import native_keyword
from ..api.client import DsmClient
from ..api.transport import HttpsTransport
from ..auth.credentials import CredentialVault, WindowsCredentialStore
from ..drive.paths import Availability, PathResolver, ResolvedPath
from ..errors import (
    ApiError,
    ConfigurationError,
    SearchError,
    SessionExpired,
    TransportError,
    UserCancelled,
)
from .models import SearchHit, SearchPage
from ..diagnostics import event
from .route_diagnostics import summarized_routes
from PySide6.QtCore import QObject


class ServiceTexts(QObject):
    pass



@dataclass(frozen=True)
class SearchResults:
    page: SearchPage
    paths: tuple[ResolvedPath | None, ...]
    keyword: str
    mode: str
    account_failures: tuple[str, ...] = ()


RETRY_1600_SECONDS = (2, 5, 10)
# Abnahme S-e, Punkt 0b: ``False`` für Anfragen, die nie in den Suchverlauf der NAS gehören
# (ähnliche Begriffe); gilt im Kontext des Aufrufers und in den Konto-Threads (``copy_context``).
SEARCH_HISTORY = ContextVar('search_history', default=True)


@contextmanager
def without_history():
    token = SEARCH_HISTORY.set(False)
    try:
        yield
    finally:
        SEARCH_HISTORY.reset(token)


def sends_history(offset, probe_only, history=True):
    """Punkt 0b: ``orig_keyword`` nur für die erste Seite der normalen Suche (nicht beim Nachladen,
    nicht für Proben S-c, S-d, S-e und nicht für ähnliche Begriffe unter ``without_history``)."""
    return offset == 0 and not probe_only and bool(history)


class DriveRetry:
    """Teil L12/N3: eine Drive-Suche wiederholt eine Zeitüberschreitung einmal mit 20 s.

    Die Zeitüberschreitung kommt als ``TransportError`` (Fähigkeitsabfrage) oder
    als unvollständiges ``DriveResult`` mit ``kind == 'timeout'`` an, weil
    ``DriveApi.search_pages`` Fehler einer Seite in das Ergebnis übernimmt.
    """

    TIMEOUT_SECONDS = 20

    def __init__(self, api, cancelled):
        self.api, self.cancelled, self.used = api, cancelled, False

    def run(self, operation):
        try:
            result = operation()
        except TransportError as exc:
            if not self.allowed(exc.kind):
                raise
            return self.again(operation)
        if getattr(result, 'complete', True) is False and self.allowed(getattr(result, 'kind', '')):
            return self.again(operation)
        return result

    def allowed(self, kind):
        transport = getattr(getattr(self.api, 'client', None), 'transport', None)
        return kind == "timeout" and not self.used and transport is not None and not self.cancelled.is_set()

    def again(self, operation):
        self.used = True
        transport = self.api.client.transport
        previous = getattr(transport, 'timeout', None)
        transport.timeout = self.TIMEOUT_SECONDS
        event("search_retry", source="drive", kind="timeout", timeout_seconds=self.TIMEOUT_SECONDS)
        try:
            return operation()
        finally:
            if previous is not None:
                transport.timeout = previous


class DocumentService:
    def __init__(
        self, config, *, store=None, client_factory=None, resolver=None, startfile=None, reveal_files=None, download_store=None
    ):
        self.config = config
        self.account_id = config.account_id
        self._store = store
        self._vault = None
        from ..auth.manager import SessionManager

        self._sessions = SessionManager(self)
        self.client_factory = client_factory
        self.network_probe = client_factory is None
        self._first_search_lock = threading.Lock()
        self._first_search = True
        self._binding_lock = threading.Lock()
        self._binding_cache = None
        self._verify_bindings = resolver is None and client_factory is None and os.name == 'nt'
        self.resolver = resolver or self.make_resolver()
        self.startfile = startfile
        self.reveal_files = reveal_files
        self._highlight_lock = threading.Lock()
        self._highlight_blocked_session = None
        self._thumbnail_lock = threading.Lock()
        self._thumbnail_failures = OrderedDict()
        self._drive_lock = threading.RLock()
        self._drive_capability = None
        self._drive_api_paths = {}
        self._drive_labels = None
        from ..photos.api import PhotoFolders, PhotosCatalog
        self._photo_catalog = PhotosCatalog()
        self._photo_folders = PhotoFolders()
        self._photo_albums = None
        self._photo_inventory = None
        self._photo_albums_lock = threading.Lock()
        self._photo_indexes_checked = None
        self.drive_available = None
        self._ablage = download_store
        self._browser_links = {}
        self.transfer_manager = None
        self.transfer_registered = None
        self.network_home = False
        self.preview_approvals = set()
        from ..api.metadata_cache import SessionCatalog
        self._api_catalog = SessionCatalog()
        from .encoding import ZipEncodingDiagnostics
        self._snippet_diagnostics = ZipEncodingDiagnostics()

    def make_resolver(self):
        config = self.config
        return PathResolver(config.local_mappings, config.smb_mappings,
                            smb_fallback=config.smb_fallback, pin_strategy=config.storage_pin_strategy,
                            allow_mapping=self._allow_mapping if self._verify_bindings else None)

    def _allow_mapping(self, local, mapping):
        from ..drive.account_bindings import detect_bindings
        from ..drive.windows_shares import WindowsShares, server_of
        with self._binding_lock:
            cached = self._binding_cache
            fingerprint = self.config.dsm_url, self.config.network_servers
            if cached is None or cached[0] != fingerprint or time.monotonic() - cached[1] >= 30:
                bindings = detect_bindings(self.config, threading.Event())
                self._binding_cache = fingerprint, time.monotonic(), bindings
            else:
                bindings = cached[2]
        if local:
            username = bindings.drive_user
        else:
            try:
                root = WindowsShares().resolve(mapping.windows_root)
            except (SearchError, OSError):
                return False
            username = bindings.smb_users.get(server_of(root).rstrip('.'), '')
        return bool(username) and username.casefold() == self.config.username.casefold()

    def own_hit(self, hit):
        if hit.account_id and hit.account_id != self.account_id:
            raise ConfigurationError(lambda: ServiceTexts.tr("The file belongs to another NAS account."))
        if hit.account_id or not self.account_id:
            return hit
        return replace(hit, account_id=self.account_id, account_username=self.config.username)

    def file_route(self, hit):
        self.own_hit(hit)
        if not self._verify_bindings:
            route, _ = self.resolver.validated(hit.share_path)
            if hit.source != 'drive' or route.is_local:
                return route
        else:
            route = self.resolver.best_readable(hit.share_path, allow_smb=hit.source != 'drive')
            if route is not None:
                return route
        raise ConfigurationError(lambda: ServiceTexts.tr("No Windows access available for the result's account."))

    def vault(self):
        self.config.require_connection()
        if self._vault is None:
            store = self._store if self._store is not None else WindowsCredentialStore()
            vault = CredentialVault(store, self.config.dsm_url, self.config.username)
            if not self.config.main_account_id or self.config.account_id == self.config.main_account_id:
                vault.migrate_legacy()
            self._vault = vault
        return self._vault

    def client(self, session=None):
        self.config.require_connection()
        if self.client_factory:
            client = self.client_factory(session)
        else:
            client = DsmClient(
                HttpsTransport(
                    self.config.dsm_url,
                    timeout=self.config.timeout_seconds,
                    ca_bundle=self.config.ca_bundle,
                    account=self.config.account_id,  # Auftrag 44 N: gehaltene Verbindungen je Konto
                ),
                session=session,
                session_seconds=self.config.session_minutes * 60,
            )
        client.api_catalog = self._api_catalog
        client.snippet_diagnostics = self._snippet_diagnostics
        client.account_username = self.config.username
        from ..auth.traffic import TrafficTransport

        client.transport = TrafficTransport(client.transport, self.sessions())
        return client

    def login(
        self, password, otp, cancelled: threading.Event, *, trust=False, remember=False
    ):
        return self.sessions().login(
            password, otp, cancelled, trust=trust, remember=remember
        )

    def sessions(self):
        if not hasattr(self, "_sessions"):
            from ..auth.manager import SessionManager

            self._sessions = SessionManager(self)
        return self._sessions

    def drive_api(self, cancelled):
        from ..drive.api import DriveApi
        session = self.vault().session()
        if session is None:
            raise SessionExpired()
        client = self.client(session)
        client.renew_session = lambda: self.sessions().recover(session, cancelled)
        return DriveApi(client, cancelled)

    def photos_api(self, cancelled):
        from ..photos.api import PhotosApi

        session = self.vault().session()
        if session is None:
            raise SessionExpired()
        client = self.client(session)
        client.renew_session = lambda: self.sessions().recover(session, cancelled)
        return PhotosApi(client, cancelled, self._photo_catalog)

    def photos_entry(self, hit, cancelled, *, api=None):
        from ..photos.api import photo_location

        hit = self.own_hit(hit)
        location = photo_location(hit, self.config.username)
        if location is None or location[0] not in self.photos_spaces():
            return None
        started = time.monotonic()
        entry = self._photo_folders.find(api if api is not None else self.photos_api(cancelled), location)
        event('photos_folder_match', elapsed_ms=round((time.monotonic() - started) * 1000, 3),
              hits=int(entry is not None))
        return entry

    def photos_browser_url(self, hit, cancelled):
        from ..api.transport import normalize_url
        from ..photos.api import PERSONAL

        api = self.photos_api(cancelled)
        entry = self.photos_entry(hit, cancelled, api=api)
        if entry is None:
            return None
        folder_id = api.folder_id(entry.space, entry.folder)
        if folder_id is None:
            return None
        base = self.config.photos_web_url or normalize_url(self.config.dsm_url).rstrip('/') + '/photos'
        space = 'personal_space' if entry.space == PERSONAL else 'shared_space'
        return f'{base.rstrip("/")}/#/{space}/folder/{folder_id}/item/{entry.item_id}'

    def photos_details(self, hit, cancelled):
        entry = self.photos_entry(hit, cancelled)
        if entry is None:
            return None
        details = self.photos_api(cancelled).details(entry)
        if details is None:
            return None

        import sqlite3
        from ..photos.metadata import filename_capture_date

        try:
            if self._photo_albums is not None and self.config.photos_personal:
                details = replace(details, albums=self._photo_albums.memberships(entry.space, entry.item_id))
            if self._photo_inventory is not None and self.config.photos_infer_place and not details.coordinates:
                named = filename_capture_date(entry.filename, '')
                if named is not None:
                    estimate = self._photo_inventory.inferred(entry.space, named, days=self.config.photos_infer_days,
                                                              share=self.config.photos_infer_share)
                    if estimate is not None:
                        place, coordinates = estimate
                        details = replace(details, inferred_place=ServiceTexts.tr("%1 · date from filename").replace("%1", place), coordinates=coordinates)
        except (OSError, sqlite3.Error):
            pass
        return details

    def has_photo_indexes(self):
        store = self._photo_folders.store
        return store is not None and store.path.is_file()

    def refresh_photo_indexes(self, cancelled):
        if not self.photos_spaces() or self._photo_folders.store is None:
            return
        from ..photos.albums import AlbumIndex
        from ..photos.api import PERSONAL, SHARED
        from ..photos.inventory import PhotoInventory

        if not self._photo_albums_lock.acquire(blocking=False):
            return
        try:
            api = self.photos_api(cancelled)
            session = api.client._session().sid
            scope = session, self.photos_spaces()
            checked = self._photo_indexes_checked
            if checked is not None and checked[0] == scope and time.monotonic() - checked[1] < 60:
                return
            self._photo_indexes_checked = scope, time.monotonic()
            if self._photo_albums is None:
                self._photo_albums = AlbumIndex(self._photo_folders.store)
            if self._photo_inventory is None:
                self._photo_inventory = PhotoInventory(self._photo_folders.store)
            permission = api.shared_permission() if self.config.photos_shared else 'none'
            if self.config.photos_personal:
                try:
                    self._photo_albums.refresh(api, shared=permission != 'none')
                except UserCancelled:
                    raise
                except SearchError:
                    pass
            for space in self.photos_spaces():
                if space == PERSONAL or space == SHARED and permission == 'management':
                    self._photo_inventory.refresh(api, space)
        finally:
            self._photo_albums_lock.release()

    def clear_photo_indexes(self, cancelled):
        from ..errors import UserCancelled

        with self._photo_albums_lock, self._photo_folders.lock:
            if cancelled.is_set():
                raise UserCancelled()
            self._photo_folders.cache.clear()
            self._photo_folders.checked.clear()
            if self._photo_folders.store is not None:
                self._photo_folders.store.clear()
            self._photo_albums = None
            self._photo_inventory = None
            self._photo_indexes_checked = None

    def photo_filter_options(self, cancelled):
        from ..photos.albums import AlbumIndex
        from ..photos.inventory import PhotoInventory

        store = self._photo_folders.store
        if store is None or cancelled.is_set():
            return (), ()
        return (PhotoInventory(store).place_names(self.photos_spaces()),
                AlbumIndex(store).names() if self.config.photos_personal else ())

    def photos_thumbnail(self, hit, cancelled, *, size='sm'):
        from ..photos.api import photo_location

        location = photo_location(hit, self.config.username)
        if location is None or location[0] not in self.photos_spaces():
            return None
        api = self.photos_api(cancelled)
        entry = self.photos_entry(hit, cancelled, api=api)
        return api.thumbnail(entry, size) if entry is not None else None

    def photos_spaces(self):
        from ..photos.api import PERSONAL, SHARED

        return tuple(space for space, enabled in ((PERSONAL, self.config.photos_personal),
                                                   (SHARED, self.config.photos_shared)) if enabled)

    def photos_search(self, query, cancelled):
        from ..photos.search import MAX_RESULTS, search_photos

        spaces = self.photos_spaces()
        if not spaces:
            return (), True, ()
        hits, complete, errors = search_photos(self.photos_api(cancelled), query, username=self.config.username,
                                               limit=MAX_RESULTS, spaces=spaces,
                                               use_filename_date=self.config.photos_filename_date,
                                               inventory=self._photo_inventory,
                                               infer=(self.config.photos_infer_days, self.config.photos_infer_share)
                                               if self.config.photos_infer_place else None)
        rows = tuple((hit, self.route(hit, cancelled)) for hit in map(self.own_hit, hits))
        return rows, complete, errors

    def drive_supported(self, api):
        with self._drive_lock:
            sid = api.client._session().sid
            if self._drive_capability is None or self._drive_capability[0] != sid:
                try:
                    available = api.available()
                except ApiError as error:
                    if error.code not in {102, 103, 104, 105, 405}:
                        raise
                    available = False
                self._drive_capability = (sid, available)
                self._drive_api_paths = dict(getattr(api.client.transport, "api_paths", {}))
                self._drive_labels = None
            api.client.transport.api_paths = dict(getattr(api.client.transport, "api_paths", {}), **self._drive_api_paths)
            self.drive_available = self._drive_capability[1]
            return self.drive_available

    def drive_labels(self, cancelled, *, refresh=False):
        api = self.drive_api(cancelled)
        if not self.drive_supported(api):
            return ()
        with self._drive_lock:
            if self._drive_labels is None or refresh:
                self._drive_labels = api.labels()
            return self._drive_labels

    @summarized_routes
    def drive_search(self, query, cancelled, *, directory=None, progress=None, stop=None):
        from ..drive.api import DriveResult
        from ..drive.query import translate, execute
        api = self.drive_api(cancelled)
        retry = DriveRetry(api, cancelled)
        if not retry.run(lambda: self.drive_supported(api)):
            return False, DriveResult(), ()
        translation = translate(query, directory)
        if translation.unsupported:
            return True, execute(api, translation, {}), translation.warnings
        if query.labels:
            labels = self.drive_labels(cancelled)
            if set(query.labels) - {row["label_id"] for row in labels}:
                return True, DriveResult((), False, ServiceTexts.tr("Label no longer exists")), ()
        base = dict(location=None if query.labels else "shared_with_me",
                    enable_content_search=query.mode != "name", content_snippet=query.mode != "name")
        if query.labels:
            if query.label_match == "all":
                translation = replace(translation, conditions=translation.conditions + tuple(
                    ("leaf", {"labels": [key]}) for key in dict.fromkeys(query.labels)))
            else:
                base["labels"] = list(query.labels)
        legacy_prefix = ("/mydrive/" if query.where == "mydrive" else "/shared-with-me/") if query.labels and query.where != "everywhere" else None
        callback = None
        if progress is not None:
            def callback(hits):
                selected = tuple(self.own_hit(hit) for hit in hits
                                 if legacy_prefix is None or hit.share_path.startswith(legacy_prefix))
                if selected:
                    progress(selected)
        result = retry.run(lambda: execute(api, translation, base, progress=callback, stop=stop))
        result = replace(result, hits=tuple(self.own_hit(hit) for hit in result.hits))
        if legacy_prefix:
            # Legacy saved scopes remain effective although all label requests
            # now use the proven form without location. Newly selected labels
            # keep the default "everywhere" scope.
            result = replace(result, hits=tuple(hit for hit in result.hits if hit.share_path.startswith(legacy_prefix)))
        if not result.hits and result.code in {105, 405}:
            with self._drive_lock:
                self._drive_capability = (api.client._session().sid, False)
                self.drive_available = False
            return False, DriveResult(), ()
        if any(hit.labels for hit in result.hits):
            try:
                self.drive_labels(cancelled)
            except UserCancelled:
                raise
            except SearchError:
                pass  # Search hits remain usable if the optional label list fails.
        return True, result, translation.warnings

    def record_route(self,hit,path):
        from ..storage_status import storage_diagnosis,mapping_evidence
        from .route_diagnostics import part, record
        with part('einordnung'):
            measured=storage_diagnosis(hit,path,mapping_configured=mapping_evidence(self.resolver,hit))
        state = measured['path_type']
        reason = measured['reason']
        if measured['smb_verifiziert']:
            state = 'smb'
        elif reason == 'nas_only_mapped_path_unavailable':
            state = 'unavailable'
        elif measured['semantic_state'] == 'unknown':
            state = 'unknown'
        elif state == 'pinned':
            state = 'local'
        elif state == 'remote':
            state = 'nas_only'
        record(hit.source, state, reason)
        return path

    def route(self, hit, cancelled=None):
        """Resolve on an I/O worker; cached routes include full integrity checks."""
        self.own_hit(hit)
        route=None
        try:
            route=self.resolver.resolve(hit.share_path)
            if route and route.is_local and route.content_available:
                return self.record_route(hit,route)
            if route and hit.source=='drive' and not route.is_local:route=None
        except ConfigurationError:pass
        if self._ablage:
            from .route_diagnostics import part
            identity=hit.file_identity
            with part('ablage'):path=self.storage().peek(hit.source,identity,hit.size,hit.modified,name=hit.name,cancelled=cancelled)
            if path:return self.record_route(hit,ResolvedPath(str(path),True,Availability.CACHED))
        return self.record_route(hit,route)

    @summarized_routes
    def drive_rows(self, hits):
        rows = []
        for hit in hits:
            try:
                path = self.route(hit) if hit.readable else None
            except ConfigurationError:
                path = None
            rows.append((hit, path))
        return rows

    @property
    def download_cache_directory(self):
        from ..downloads import cache_directory
        return self._ablage.root if self._ablage is not None else cache_directory()

    def storage(self):
        with self._drive_lock:
            from ..downloads import DownloadStore, account_scope
            scope=account_scope(self.config.dsm_url,self.config.username)
            if self._ablage is None or self._ablage.scope!=scope:
                import hashlib
                root=self._ablage.root if self._ablage is not None else None
                legacy=hashlib.sha256((self.config.dsm_url+'\0'+self.config.username).encode()).hexdigest()
                self._ablage = DownloadStore(root,scope=scope,legacy_scopes=(legacy,),days=self.config.download_keep_days,max_mb=self.config.download_cache_mb)
            self._ablage.days = self.config.download_keep_days
            self._ablage.max_bytes = self.config.download_cache_mb*1000000
            return self._ablage

    def file_station(self, cancelled):
        from ..api.file_station import FileStation
        session = self.vault().session()
        if session is None:
            raise SessionExpired()
        client = self.client(session)
        client.renew_session = lambda: self.sessions().recover(session,cancelled)
        return FileStation(client,cancelled)

    def remote_file(self, hit, cancelled, *, max_bytes=None, make_space=False):
        self.own_hit(hit)
        if hit.is_dir or not hit.readable:
            raise ConfigurationError(lambda: ServiceTexts.tr("This result cannot be loaded as a file."))
        from ..preview.policy import MAX_DOWNLOAD_BYTES
        limit = MAX_DOWNLOAD_BYTES
        if max_bytes is not None:
            limit = min(limit, max_bytes)
        if hit.source == 'drive':
            if not hit.doc_id.startswith('drive:'):
                raise ConfigurationError(lambda: ServiceTexts.tr("Invalid Drive file ID."))
            size, modified, identity = hit.size, hit.modified, hit.doc_id
            if size is not None and size > limit:
                raise ConfigurationError(lambda: ServiceTexts.tr("The file exceeds the download limit."))
            def loader(target):
                api = self.drive_api(cancelled)
                return api.download(hit.doc_id[6:],target,max_bytes=limit,expected_size=size)
        else:
            api = self.file_station(cancelled)
            info = api.info(hit.share_path)
            size, modified, identity = info.size, info.modified, hit.file_identity
            if size is not None and size > limit:
                raise ConfigurationError(lambda: ServiceTexts.tr("The file exceeds the download limit."))
            loader = lambda target: api.download(hit.share_path,target,max_bytes=limit,info=info)
        store = self.storage()
        from ..transfers import measure_speed
        def tracked_loader(target):
            if size is not None:
                import shutil
                if shutil.disk_usage(store.root).free < size:
                    raise ConfigurationError(lambda: ServiceTexts.tr("Not enough free space in the cache."))
            with measure_speed(self.transfer_manager, 'nas'):
                return loader(target)
        options = {'make_space': True} if make_space else {}
        if hit.source == 'universal' and identity != hit.share_path:
            options['legacy_identity'] = hit.share_path
        return store.fetch(hit.source, identity, hit.name, size, modified, tracked_loader, cancelled,
                           nas_folder=hit.share_path.rsplit('/', 1)[0], **options)

    def cache_capacity(self, size):
        return self.storage().capacity(size)

    @staticmethod
    def preview_key(hit):
        return hit.source, hit.file_identity, hit.modified, hit.size

    def confirm_preview(self, hit):
        self.preview_approvals.add(self.preview_key(hit))

    def preview_confirmed(self, hit):
        return self.preview_key(hit) in self.preview_approvals

    def touch_cached(self, hit, route):
        if route.availability == Availability.CACHED:
            identity = hit.file_identity
            self.storage().touch(hit.source, identity, route.path)

    def drive_download(self, hit, cancelled, *, preview=False):
        # Compatibility entry point; the original now has exactly one shared copy.
        from pathlib import Path
        from ..preview.policy import preview_acquisition_limit
        return Path(self.obtain_file(hit,cancelled,max_bytes=preview_acquisition_limit(hit.name) if preview else None).path)

    def cached_file(self, hit, cancelled):
        identity = hit.file_identity
        store = self.storage()
        cached = store.cached(hit.source, identity, size=hit.size if hit.source == 'drive' else None,
                              modified=hit.modified if hit.source == 'drive' else None,
                              name=hit.name, cancelled=cancelled)
        if cached and hit.source != 'drive':
            info = self.file_station(cancelled).info(hit.share_path)
            cached = store.cached(hit.source, identity, size=info.size, modified=info.modified,
                                  name=hit.name, cancelled=cancelled)
        return cached

    @summarized_routes
    def obtain_file(self, hit, cancelled, *, max_bytes=None, make_space=False, provider=False, expected_access=None):
        """Revalidate locally readable routes; acquire missing data via our API copy.

        Never open an ONLINE/UNKNOWN placeholder to request provider hydration.
        The UI binds the existing TransferManager for explicit acquisitions.
        Metadata-only route/preview/thumbnail paths never call this method.
        """
        if not hit.readable or hit.is_dir:
            raise ConfigurationError(lambda: ServiceTexts.tr("Choose a readable file."))
        if cancelled.is_set():
            raise UserCancelled()
        route = self.route(hit, cancelled)
        if route and route.availability == Availability.CACHED:
            return route
        try:
            resolved = self.file_route(hit)
        except ConfigurationError:
            resolved = None
        from ..preview.policy import storage_route
        if resolved and not resolved.is_local and hit.source == 'drive':
            resolved = None
        access = storage_route(resolved)
        if expected_access is not None and access != 'local' and access != expected_access:
            raise ConfigurationError(lambda: ServiceTexts.tr("The access route has changed. Request the file again."))
        if resolved and (resolved.content_available or not resolved.is_local
                         or provider and resolved.availability == Availability.ONLINE):
            if max_bytes is not None and access != 'local':
                import os
                size = getattr(resolved.native_storage, 'logical_size', None)
                if size is None:
                    try:
                        size = os.stat(resolved.path).st_size
                    except FileNotFoundError:
                        raise ConfigurationError(lambda: ServiceTexts.tr("The file no longer exists.")) from None
                if size > max_bytes:
                    raise ConfigurationError(lambda: ServiceTexts.tr("The file size has changed. Request the file again."))
            return resolved
        options = {} if max_bytes is None else {'max_bytes': max_bytes}
        if make_space:
            options['make_space'] = True
        operation = lambda event: self.remote_file(hit, event, **options)
        manager = self.transfer_manager
        if manager is None:
            path = operation(cancelled)
        else:
            key = (id(self), *self.preview_key(hit), 'app_cache', max_bytes, make_space)
            notice = self.transfer_registered
            registered = (lambda: notice(key, hit, self)) if callable(notice) else None
            entry = (key, hit.name, hit.source, operation, hit.size, 'app_cache')
            path = manager.acquire(entry, cancelled, registered=registered)
        if cancelled.is_set():
            raise UserCancelled()
        return ResolvedPath(str(path), True, Availability.CACHED)

    def download_to_folder(self, hit, cancelled, *, destination=None, make_space=False):
        from ..downloads import copy_to_downloads, destination_folder
        destination = destination_folder(self.config, destination)
        from ..drive.account_writes import target_folder
        from ..transfers import measure_speed

        if nas_folder := target_folder(self, '', destination):
            self.require_write_folder(nas_folder, cancelled)
        path = self.obtain_file(hit, cancelled, provider=True, **({'make_space': True} if make_space else {}))
        with measure_speed(self.transfer_manager, 'smb' if not path.is_local else None):
            return copy_to_downloads(path.path, destination, hit.name, cancelled)

    def close(self):
        if self._ablage is not None:
            # Clean the store actually used by this service. Unsaved or empty
            # connection settings must not create a different account on exit.
            self._ablage.cleanup(closing=True)

    def browser_lookup(self,hit,cancelled):
        from ..drive.browser_lookup import lookup
        return lookup(self,hit,cancelled)

    def browser_url(self, hit, cancelled):
        from ..drive.browser import file_station_url
        result=self.browser_lookup(hit,cancelled)
        return result.url or file_station_url(self.config,hit.share_path)

    def logout(self):
        self.sessions().logout()
        vault = self.vault()
        with vault.store.lock("auth/" + vault.prefix):
            session = vault.session()
            try:
                if session:
                    self.client(session).logout()
            finally:
                vault.invalidate_session(session)
        return True

    @summarized_routes
    def search(
        self,
        keyword,
        mode,
        offset,
        cancelled: threading.Event,
        *,
        size=None,
        filters=None,
        query_id=None,
        query_serial=None,
        probe_only=False,
    ):
        # Teil S-c: ``probe_only`` für die Proben „Wie getippt nehmen“ (liefert etwas?): kein neues
        # Prüfen nicht erreichbarer Freigaben und kein Weg je Treffer; beides kostete unter Windows
        # beim Nachladen der normalen Suche Zeit (Runde nach 0461b, 5: bis 40 s je 100 Treffer).
        if offset == 0 and not probe_only:
            # Runde nach 0461b (5): neuer Abruf → nicht erreichbare Freigaben neu prüfen.
            forget = getattr(self.resolver, 'forget_unreachable', None)
            if callable(forget):
                forget()
        vault = self.vault()
        session = vault.session()
        if session is None:
            session = self.sessions().recover(None, cancelled)
        client = self.client(session)
        client.renew_session = lambda: self.sessions().recover(session, cancelled)
        # Same client-side rewriting as Universal Search (leading stars, colon, dates).
        legacy = getattr(filters, 'legacy_text', None) is not None
        if legacy and keyword == filters.text:
            keyword = filters.search_text
        compiled, criteria = native_request(
            keyword,
            filters.keyword if filters else native_keyword,
            filters.criteria() if filters else [],
            legacy=legacy,
        )
        # Abnahme S-e, Punkt 0b: Nur die erste Seite der eigentlichen Suche trägt in den Suchverlauf
        # der NAS ein (wie die Weboberfläche); weitere Seiten, Proben (S-c, S-d, S-e) und ähnliche
        # Begriffe senden ein leeres ``orig_keyword`` (Labor ``suchverlauf_arten.py``, gleiche Treffer).
        history = sends_history(offset, probe_only, SEARCH_HISTORY.get())
        started = time.monotonic()
        event(
            "search_request",
            offset=offset,
            size=self.config.page_size if size is None else size,
        )
        with self._first_search_lock:
            first_search = self._first_search and not cancelled.is_set() and not probe_only
            if first_search:
                self._first_search = False
        client.transport.defer_timeout_status = first_search
        retried_timeout = False
        retries_1600 = 0
        attempt = 0
        # Abnahme S-d, Punkt 1: jede Wiederholung (nach Zeitüberschreitung, 1600 oder Verbindungsfehler)
        # sendet ``query_serial`` + 1 bei gleicher ``query_id``; mit gleicher ``query_serial`` bricht die
        # NAS sonst die Wiederholung mit 1600 ab, solange die erste Anfrage noch läuft (Labor
        # ``query_wiederholung.py``, Wissenssammlung 5). Ohne vorgegebene Nummer zählt der Client selbst.
        serial = query_serial
        while True:
            if cancelled.is_set():
                raise UserCancelled()
            try:
                page = client.search(
                    compiled,
                    mode=mode,
                    offset=offset,
                    size=self.config.page_size if size is None else size,
                    directories_first=self.config.directories_first,
                    criteria=criteria,
                    orig_keyword=keyword if history else '',
                    query_id=query_id,
                    query_serial=serial,
                )
                break
            except SessionExpired:
                vault.invalidate_session(session)
                raise
            except ApiError as exc:
                # Observed Finder 1600 responses succeeded when the same read
                # was repeated. Teil N4: drei Versuche in 3 s waren zu knapp
                # (29.11.2026 nach etwa 7 Minuten wieder normal); Wartezeiten
                # 2, 5, 10 s. Never restart or skip a page.
                if exc.code != 1600 or retries_1600 >= len(RETRY_1600_SECONDS):
                    raise
                delay = RETRY_1600_SECONDS[retries_1600]
                retries_1600 += 1
                event("search_retry", offset=offset, code=exc.code, attempt=retries_1600, delay_seconds=delay)
                if cancelled.wait(delay):
                    raise UserCancelled()
                serial = None if serial is None else serial + 1
            except TransportError as exc:
                if first_search and not retried_timeout and exc.kind == "timeout":
                    retried_timeout = True
                    client.transport.timeout = 20
                    event("search_retry", offset=offset, kind="timeout", timeout_seconds=20)
                    serial = None if serial is None else serial + 1
                    continue
                self.sessions().state = "offline"
                if attempt or not exc.retryable or client.session is None:
                    raise
                if cancelled.wait(0.25):
                    raise UserCancelled()
                serial = None if serial is None else serial + 1
            attempt += 1
        self.sessions().activity(session=client.session)
        # Runde nach 0461b (3): je Block messen, wo die Zeit nach der Antwort der NAS liegt (nur messen).
        from .route_diagnostics import measure_route
        own_started = time.perf_counter()
        page = replace(page, hits=tuple(self.own_hit(hit) for hit in page.hits))
        own_ms = (time.perf_counter() - own_started) * 1000
        paths = [None] * len(page.hits) if probe_only else []
        route_total, slowest = 0.0, None
        for hit in () if probe_only else page.hits:
            if cancelled.is_set():
                raise UserCancelled()
            with measure_route() as probe:
                try:
                    paths.append(
                        self.route(hit) if hit.readable else None
                    )
                except ConfigurationError:
                    paths.append(None)
            route_total += probe.elapsed
            if slowest is None or probe.elapsed > slowest.elapsed:
                slowest = probe
        timing = {}
        if slowest is not None:
            name, seconds = slowest.slowest_part()
            timing = dict(route_state=slowest.state, route_reason=slowest.reason,
                          route_part=name, route_part_ms=round(seconds * 1000, 2),
                          route_parts=json.dumps({key: round(value * 1000, 2) for key, value in slowest.parts.items()},
                                                 separators=(',', ':'), sort_keys=True))
        event(
            "search_batch_ready",
            offset=offset,
            hits=len(page.hits),
            total=page.total,
            elapsed_ms=round((time.monotonic() - started) * 1000),
            own_ms=round(own_ms, 2),
            route_ms=round(route_total * 1000, 2),
            route_max_ms=round(slowest.elapsed * 1000, 2) if slowest is not None else 0,
            **timing,
        )
        return SearchResults(page, tuple(paths), keyword, mode)

    def indicate(self, query, cancelled):
        if cancelled.is_set():
            raise UserCancelled()
        vault = self.vault()
        session = vault.session()
        if session is None:
            raise SessionExpired()
        client = self.client(session)
        for attempt in range(2):
            if cancelled.is_set():
                raise UserCancelled()
            try:
                keyword, criteria = native_request(
                    query.search_text, query.keyword, query.criteria(),
                    legacy=getattr(query, 'legacy_text', None) is not None,
                )
                result = client.indicate(keyword, mode=query.mode, criteria=criteria)
                if cancelled.is_set():
                    raise UserCancelled()
                self.sessions().activity(session=client.session)
                return result
            except SessionExpired:
                vault.invalidate_session(session)
                raise
            except TransportError as exc:
                # A failed count is not evidence that working Search is offline.
                event("indicate_transport_error", kind=exc.kind, attempt=attempt + 1)
                if attempt or not exc.retryable:
                    raise
                event("indicate_retry", kind=exc.kind, attempt=1)
                if cancelled.wait(0.25):
                    raise UserCancelled()

    def open(self, hit: SearchHit, *, containing_folder=False, expected_access=None, max_bytes=None):
        self.own_hit(hit)
        if not hit.readable:
            raise ConfigurationError(lambda: ServiceTexts.tr("DSM marked this result as not readable."))
        if hit.is_dir or containing_folder:
            # Revealing an existing folder is not permission to fetch file data.
            return self.resolver.open(hit.share_path,
                containing_folder=containing_folder and not hit.is_dir,
                startfile=self.startfile, reveal=self.reveal_files)
        route = self.obtain_file(hit, threading.Event(), provider=True, expected_access=expected_access, max_bytes=max_bytes)
        external.open_file(route.path, self.startfile)
        self.touch_cached(hit, route)
        return route

    @summarized_routes
    def reveal(self, hits):
        from ..drive.explorer import reveal_files
        paths = []
        for hit in hits:
            if not hit.readable:
                raise ConfigurationError(lambda: ServiceTexts.tr("DSM marked this result as not readable."))
            resolved = self.route(hit)
            if resolved is None or resolved.availability != Availability.CACHED:
                resolved, _ = self.resolver.validated(hit.share_path)
            paths.append(resolved.path)
        if self.reveal_files is not None or self.startfile is None:
            external.reveal(tuple(paths), self.reveal_files)
        else:
            # Explicit injected opener for portable/offline callers.
            import ntpath
            for folder in dict.fromkeys(ntpath.dirname(path) for path in paths):
                external.open_file(folder, self.startfile)

    def check_connection(self):
        return self.client().check_connection()

    def directory(self, cancelled):
        return self._metadata("directory", cancelled)

    def locations(self, cancelled):
        return self._metadata("locations", cancelled)

    def folder_access(self,path,cancelled):
        return self._metadata("folder_access",cancelled,path=path)

    def require_write_folder(self, path, cancelled):
        if self.folder_access(path, cancelled).get('writable') is not True:
            raise ConfigurationError(lambda: ServiceTexts.tr("The result's account has no confirmed write permission in the destination folder."))

    def indexed_folders(self, cancelled):
        return self._metadata("indexed_folders", cancelled)

    def folders(self, path, cancelled, offset=0):
        return self._metadata("folders", cancelled, path=path, offset=offset)

    def _metadata(self, operation, cancelled, **values):
        if cancelled.is_set():
            raise UserCancelled()
        vault = self.vault()
        session = vault.session()
        if session is None:
            raise SessionExpired()
        try:
            result = getattr(self.client(session), operation)(**values)
            if cancelled.is_set():
                raise UserCancelled()
            return result
        except SessionExpired:
            vault.invalidate_session(session)
            raise

    def preview_progressive(self,hit,cancelled,text_ready):
        return self.preview(hit,cancelled,text_ready=text_ready)

    def preview(self, hit, cancelled, *, text_ready=None):
        from ..preview.policy import automatic_limit, large_notice
        from ..preview.reader import (Preview, read_preview, IMAGE_TYPES, VIDEO_TYPES, MAX_TEXT,
                                      is_prefix_preview, text_prefix_preview)
        from pathlib import PurePosixPath

        if hit.is_dir or not hit.readable:
            raise ConfigurationError(
                lambda: ServiceTexts.tr("No preview is available for folders or unreadable results.")
            )
        try:
            resolved, _ = self.resolver.validated(hit.share_path)
            mapping_notice = ""
        except ConfigurationError as error:
            resolved = None
            mapping_notice = str(error)
        online = resolved is not None and resolved.availability == Availability.ONLINE
        is_image = PurePosixPath(hit.name).suffix.lower() in IMAGE_TYPES
        is_video = PurePosixPath(hit.name).suffix.lower() in VIDEO_TYPES
        home = self.network_home
        if resolved is None or (not resolved.content_available and self._ablage is not None):
            cached_route = self.route(hit, cancelled) if self._ablage is not None else None
            if cached_route is not None and cached_route.availability == Availability.CACHED:
                resolved = cached_route
            else:
                cached = self.cached_file(hit, cancelled)
                if cached:
                    resolved = ResolvedPath(str(cached), True, Availability.CACHED)
        limit = automatic_limit(self.config, resolved, home=home)
        remote = resolved is None or (resolved.is_local and not resolved.content_available)
        prefix = is_prefix_preview(hit.name)
        if remote and prefix:
            try:
                partial = self.file_station(cancelled).read_prefix(hit.share_path, MAX_TEXT)
                if partial is not None:
                    data, total = partial
                    return text_prefix_preview(data, total, hit.name)
            except (UserCancelled, SessionExpired):
                raise
            except (SearchError, OSError):
                pass
            return Preview('message', large_notice(hit.size), online=True, requires_download=True, size=hit.size, transfer_route='nas')
        over_limit = hit.size is None or limit == 0 or hit.size > limit
        if remote:
            try:
                raw = self.photos_thumbnail(hit, cancelled, size='xl')
                if raw:
                    from ..preview.reader import image_preview
                    return replace(image_preview(raw, cancelled, notice=ServiceTexts.tr("Image preview from Synology Photos")),
                                   size=hit.size, mapping_notice=mapping_notice)
            except UserCancelled:
                raise
            except (SearchError, OSError):
                pass
            if hit.source == 'photos':
                return Preview('message', ServiceTexts.tr("Synology Photos provides no preview."),
                               online=True, size=hit.size, transfer_route='nas')
        if remote and hit.source != 'drive' and (is_image or is_video):
            try:
                result = self._thumbnail(hit, cancelled)
                if is_video:
                    result = replace(result, notice=ServiceTexts.tr("Still image from the NAS"))
                if online or (over_limit and not is_video):
                    notice = ServiceTexts.tr("Online file. Choose “Load preview” for the document content.")
                    return replace(result, online=True, notice='\n'.join(filter(None, (result.notice, notice))),
                                   mapping_notice=mapping_notice, size=hit.size, transfer_route='nas')
                return replace(result, mapping_notice=mapping_notice) if mapping_notice else result
            except (UserCancelled, SessionExpired):
                raise
            except SearchError:
                pass
        if remote and over_limit:
            return Preview('message', large_notice(hit.size), online=True, requires_download=True, size=hit.size, transfer_route='nas')
        if remote:
            try:
                if online and resolved is not None:
                    request = self.prepare_full_preview(hit, cancelled)
                    if request.size > limit:
                        return Preview('message', large_notice(request.size), online=True, requires_download=True,
                                       size=request.size, transfer_route='nas')
                    return self.preview_full(hit, request, cancelled)
                from ..preview.reader import preview_limit
                preview_limit(hit.name)
                path = self.remote_file(hit, cancelled, max_bytes=limit)
                route = ResolvedPath(str(path), True, Availability.CACHED)
                result = read_preview(path, cancelled, office_executable=self.config.office_executable,
                                      max_bytes=limit, text_ready=text_ready)
                self.touch_cached(hit, route)
                return result
            except (UserCancelled, SessionExpired):
                raise
            except (SearchError, OSError):
                return Preview('message', large_notice(hit.size), online=True, requires_download=True, size=hit.size, transfer_route='nas')
        from ..transfers import measure_speed
        import os
        try:
            size = os.stat(resolved.path).st_size
        except OSError:
            if not resolved.is_local:
                return Preview('message', large_notice(None), online=True, requires_download=True, transfer_route='smb')
            raise ConfigurationError(lambda: ServiceTexts.tr("The file could not be read through the chosen access route.")) from None
        if not prefix and (limit == 0 or size > limit):
            return Preview('message', large_notice(size), online=True, requires_download=True, size=size,
                           transfer_route=None if resolved.is_local else 'smb')
        with measure_speed(self.transfer_manager, 'smb' if not resolved.is_local else None):
            result = read_preview(resolved.path, cancelled, office_executable=self.config.office_executable,
                                  max_bytes=limit, **({'text_ready': text_ready} if text_ready else {}))
        self.touch_cached(hit, resolved)
        return result

    def _thumbnail(self, hit, cancelled):
        from ..preview.reader import image_preview

        if cancelled.is_set():
            raise UserCancelled()
        vault = self.vault()
        session = vault.session()
        if session is None:
            raise SessionExpired()
        key = (session, hit.file_identity)
        with self._thumbnail_lock:
            if key in self._thumbnail_failures:
                raise ConfigurationError(lambda: ServiceTexts.tr("No NAS thumbnail is available for this file."))
            try:
                raw = self.client(session).thumbnail(hit)
                return image_preview(raw, cancelled, notice=ServiceTexts.tr("Image preview from the NAS · the original file is not downloaded."))
            except UserCancelled:
                raise
            except SearchError as error:
                self._thumbnail_failures[key] = True
                while len(self._thumbnail_failures) > 128:
                    self._thumbnail_failures.popitem(last=False)
                if isinstance(error, SessionExpired):
                    vault.invalidate_session(session)
                raise

    def prepare_full_preview(self, hit, cancelled):
        """Metadata only. The UI still has to obtain confirmation after this."""
        from ..preview.access import PreviewRequest
        from ..preview.policy import preview_acquisition_limit

        if cancelled.is_set():
            raise UserCancelled()
        if hit.is_dir or not hit.readable:
            raise ConfigurationError(lambda: ServiceTexts.tr("No full preview is available for this result."))
        limit = preview_acquisition_limit(hit.name)
        resolved, mapping = self.resolver.validated(hit.share_path)
        if not resolved.is_local:
            raise ConfigurationError(lambda: ServiceTexts.tr("The full online preview needs a valid Windows mapping to Synology Drive."))
        preview_acquisition_limit(resolved.path)
        request = PreviewRequest.capture(resolved.path, mapping.windows_root)
        if request.size > limit:
            raise ConfigurationError(lambda: ServiceTexts.tr("The file exceeds the technical preview limit."))
        if cancelled.is_set():
            raise UserCancelled()
        return request

    def preview_full(self, hit, request, cancelled):
        from ..preview.on_demand import load_preview
        from ..preview.policy import preview_acquisition_limit

        # Recheck the mapping, file identity and size after the confirmation.
        # A status change from online to local is harmless, a changed file is not.
        if self.prepare_full_preview(hit, cancelled) != request:
            raise ConfigurationError(lambda: ServiceTexts.tr("The file or path mapping was changed. Request the preview again."))
        return load_preview(request, cancelled, office_executable=self.config.office_executable, max_bytes=preview_acquisition_limit(hit.name))

    def highlight(self, hit, keyword, offset, cancelled):
        if not hit.readable or hit.is_dir or not hit.nas_path or not hit.doc_id:
            raise ConfigurationError(
                lambda: ServiceTexts.tr("DSM returns no retrievable match location ID for this result.")
            )
        if cancelled.is_set():
            raise UserCancelled()
        vault = self.vault()
        session = vault.session()
        if session is None:
            raise SessionExpired()
        # DSM error 120 is stable for this session. Do not repeat that NAS
        # request for every selected file; document-local PDF search stays independent.
        with self._highlight_lock:
            if self._highlight_blocked_session == session:
                raise ApiError(120)
            if cancelled.is_set():
                raise UserCancelled()
            try:
                return self.client(session).highlight(hit, keyword, offset)
            except ApiError as error:
                if error.code == 120:
                    self._highlight_blocked_session = session
                raise
            except SessionExpired:
                vault.invalidate_session(session)
                raise

    def startup_session(self, cancelled):
        """One silent verification or login attempt for an enabled account."""
        from ..config.accounts import account_abbreviation
        from ..errors import AuthenticationError

        if self.config.account_disabled or cancelled.is_set():
            return False
        manager = self.sessions()
        if manager.signed_out or manager.login_failed:
            return False
        try:
            return self.check_session(cancelled)
        except SessionExpired:
            pass
        vault = self.vault()
        password = vault.password()
        if not password:
            manager.state = 'signed_out'
            return False
        try:
            result = self.login(password, None, cancelled, trust=bool(vault.device()), remember=True)
            event('account_login', name=account_abbreviation(self.account_id), state='ready')
            return result
        except AuthenticationError as error:
            manager.state = 'password_rejected' if error.code == 400 else 'signed_out'
            manager.login_failed = error.code == 400 or manager.login_failed
            manager.auto_blocked = True
            event('account_login', name=account_abbreviation(self.account_id), state='error', code=error.code)
            return False
        except SessionExpired:
            manager.state = 'signed_out'
            return False

    def check_session(self, cancelled):
        session = self.vault().session()
        if session is None:
            self.sessions().state = "expired"
            raise SessionExpired()
        self.sessions().state = "checking_session"
        try:
            self.client(session).probe_session()
        except SessionExpired:
            self.sessions().expired_despite_keepalive()
            self.vault().invalidate_session(session)
            self.sessions().state = "expired"
            raise
        except TransportError:
            self.sessions().state = "offline"
            raise
        self.sessions().activity(session=session)
        return True

    def forget_device(self):
        self.vault().forget_device()
        self.sessions().auto_blocked = True
        return True

    def restore_keepalive_evidence(self,settings_path,cancelled):
        from ..api_diagnostics.runner import DiagnosticRunner
        report=DiagnosticRunner(self,cancelled,seconds=60).run(('catalog','versions'))
        self.sessions().observe_version(report['dsm_version']);return True
