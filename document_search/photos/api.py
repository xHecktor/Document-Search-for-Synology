"""Map localizable NAS paths to Photos items via the containing folder."""

from collections import OrderedDict
from dataclasses import dataclass
import json
import posixpath
import re
import sqlite3
from threading import Lock
from time import monotonic
import unicodedata

from ..api.client import _data
from ..errors import ApiError, ProtocolError, SearchError, SessionExpired, TransportError, UserCancelled
from PySide6.QtCore import QObject


class ApiErrorTexts(QObject):
    pass


PERSONAL = 'SYNO.Foto'
SHARED = 'SYNO.FotoTeam'
SPACES = (PERSONAL, SHARED)
PAGE_SIZE = 500
FOLDER_PAGE_SIZE = 5000
CACHE_TTL = 300
CACHE_FOLDERS = 64
IMAGE_EXTENSIONS = frozenset({'jpg', 'jpeg', 'jpe', 'png', 'gif', 'tif', 'tiff', 'heic', 'heif', 'webp',
                              'bmp', 'avif', 'dng', 'arw', 'cr2', 'cr3', 'nef', 'orf', 'raf', 'rw2', 'pef'})
VIDEO_EXTENSIONS = frozenset({'mp4', 'mov', 'avi', 'mpg', 'mpeg', 'mts', 'm2ts', '3gp', 'wmv', 'asf'})
MEDIA_EXTENSIONS = IMAGE_EXTENSIONS | VIDEO_EXTENSIONS
PHOTO_READS = frozenset((f'{space}.{suffix}', method) for space in SPACES for suffix, method in (
    ('Browse.Folder', 'get'), ('Browse.Item', 'list'), ('Browse.Item', 'get'),
    ('Browse.Item', 'list_with_filter'), ('Search.Search', 'suggest'), ('Search.Filter', 'list'), ('Thumbnail', 'get'),
    ('Browse.Diff', 'list'), ('Browse.Diff', 'list_item'), ('Browse.Diff', 'get_version'),
)) | {(f'{PERSONAL}.Setting.User', 'get'), (f'{PERSONAL}.Browse.Album', 'list'),
      (f'{PERSONAL}.Sharing.Misc', 'list_shared_with_me_album')}
DETAIL_FIELDS = ('tag', 'address', 'exif', 'person', 'rating', 'description', 'gps', 'favorite')


class PhotosUnavailable(ProtocolError):
    pass


def photo_notice_code(error):
    if isinstance(error, PhotosUnavailable):
        return "unavailable"
    if isinstance(error, ApiError) and error.code in {105, 160, 405, 602, 801, 803}:
        return "permission"
    if isinstance(error, SessionExpired):
        return "session"
    return "failed"


def photo_notice(error):
    return {
        "unavailable": ApiErrorTexts.tr("Synology Photos is unavailable here. Check the installation and Photos version."),
        "permission": ApiErrorTexts.tr("This account lacks read permission for the Photos area."),
        "session": ApiErrorTexts.tr("Sign in to DSM again for Synology Photos."),
        "failed": ApiErrorTexts.tr("Could not read Synology Photos."),
    }[photo_notice_code(error)]


@dataclass(frozen=True)
class PhotoEntry:
    space: str
    item_id: int
    filename: str
    folder: str


def photo_location(hit, username):
    if hit.is_dir or posixpath.splitext(hit.name)[1][1:].casefold() not in MEDIA_EXTENSIONS:
        return None
    logical = hit.share_path.removeprefix('/')
    personal = re.match(r'^volume[0-9]+/homes/([^/]+)/Photos/(.*)$', hit.absolute_nas_path.removeprefix('/'))
    if logical.startswith('photo/'):
        space, relative = SHARED, logical.removeprefix('photo/')
    elif logical.startswith('home/Photos/') and username:
        space, relative = PERSONAL, logical.removeprefix('home/Photos/')
    elif personal and personal[1] == username:
        space, relative = PERSONAL, personal[2]
    else:
        return None
    parts = relative.split('/')
    if any(part in {'', '.', '..'} for part in parts):
        return None
    return space, '/' + '/'.join(parts[:-1]), unicodedata.normalize('NFC', parts[-1])


def item_list(data, *, limit=PAGE_SIZE):
    items = data.get('list')
    if not isinstance(items, list) or len(items) > limit or any(not isinstance(item, dict) for item in items):
        raise ProtocolError(lambda: ApiErrorTexts.tr("Synology Photos returns no valid file list."))
    return items


class PhotosCatalog:
    """Load the API metadata for both spaces in one read per active session."""

    def __init__(self):
        self.lock = Lock()
        self.generation = None
        self.apis = {}
        self.permissions = None

    def get(self, client, api):
        session = client._session().sid
        with self.lock:
            if self.generation != session:
                query = ','.join(sorted({name for name, _ in PHOTO_READS}))
                self.apis = _data(client.transport.post({
                    'api': 'SYNO.API.Info', 'method': 'query', 'version': '1', 'query': query,
                }))
                self.generation = session
                self.permissions = None
            return self.apis.get(api)


class PhotosApi:
    def __init__(self, client, cancelled, catalog):
        self.client = client
        self.cancelled = cancelled
        self.catalog = catalog

    def check_cancelled(self):
        if self.cancelled.is_set():
            raise UserCancelled()

    def request(self, space, suffix, method, parameters, *, version=2, binary=False):
        api = f'{space}.{suffix}'
        if (api, method) not in PHOTO_READS:
            raise ValueError("Synology Photos call is not allowed for reading.")
        for attempt in range(2):
            self.check_cancelled()
            try:
                session = self.client._session()
                metadata = self.catalog.get(self.client, api)
                if not isinstance(metadata, dict) or any(type(metadata.get(key)) is not int
                                                        for key in ('minVersion', 'maxVersion')):
                    raise PhotosUnavailable(lambda: ApiErrorTexts.tr("Synology Photos is not available for this account."))
                supported = version if isinstance(version, tuple) else (version,)
                selected = next((v for v in supported if metadata['minVersion'] <= v <= metadata['maxVersion']), None)
                if selected is None:
                    raise PhotosUnavailable(lambda: ApiErrorTexts.tr("This Photos version does not support this query."))
                paths = dict(getattr(self.client.transport, 'api_paths', {}))
                paths[api] = metadata.get('path', 'entry.cgi')
                self.client.transport.api_paths = paths
                request = {key: self.encode(value, metadata) for key, value in parameters.items()}
                request.update(api=api, method=method, version=str(selected), _sid=session.sid)
                if binary:
                    data = b''.join(self.client.transport.stream(request, max_bytes=8 * 1024 * 1024,
                                                                 cancelled=self.cancelled))
                    if data.lstrip().startswith(b'{'):
                        try:
                            value = json.loads(data)
                        except (ValueError, UnicodeError):
                            raise ProtocolError(lambda: ApiErrorTexts.tr("Photos returns no image data.")) from None
                        _data(value)
                        raise ProtocolError(lambda: ApiErrorTexts.tr("Photos returns no image data."))
                else:
                    data = _data(self.client.transport.post(request))
            except SessionExpired:
                self.client.session = None
                if attempt or self.client.renew_session is None:
                    raise
                self.client.session = self.client.renew_session()
                continue
            self.check_cancelled()
            return data

    @staticmethod
    def encode(value, metadata):
        if metadata.get('requestFormat') == 'JSON' or isinstance(value, (tuple, list, dict)):
            return json.dumps(value, ensure_ascii=False)
        return str(value).lower() if isinstance(value, bool) else str(value)

    def shared_permission(self):
        from ..diagnostics import event

        session = self.client._session().sid
        with self.catalog.lock:
            cached = self.catalog.permissions
            if cached is not None and cached[0] == session:
                return cached[1]
        payload = self.request(PERSONAL, 'Setting.User', 'get', {}, version=1)
        permission = payload.get('team_space_permission')
        if permission not in ('management', 'entry', 'none'):
            event('photos_shared_permission', state='unknown')
            permission = 'entry'
        with self.catalog.lock:
            self.catalog.permissions = self.client._session().sid, permission
        return permission

    def folder_id(self, space, folder):
        params = {'name': folder} if folder != '/' else {'id': 1 if space == SHARED else 0}
        try:
            data = self.request(space, 'Browse.Folder', 'get', params)
        except ApiError as error:
            if error.code in {117, 642}:
                return None
            raise
        details = data.get('folder')
        identifier = details.get('id') if isinstance(details, dict) else None
        if type(identifier) is not int or identifier < 0:
            raise ProtocolError(lambda: ApiErrorTexts.tr("Synology Photos returns no valid folder ID."))
        return identifier

    def folder_listing(self, space, folder):
        if space == SHARED and self.shared_permission() == 'none':
            return None, {}
        identifier = self.folder_id(space, folder)
        if identifier is None:
            return None, {}
        entries = {}
        previous = ()
        for offset in range(0, 100_000, FOLDER_PAGE_SIZE):
            items = item_list(self.request(space, 'Browse.Item', 'list', {
                'folder_id': identifier, 'offset': offset, 'limit': FOLDER_PAGE_SIZE,
                'sort_by': 'filename', 'sort_direction': 'asc',
            }, version=7), limit=FOLDER_PAGE_SIZE)
            signature = tuple(item.get('id') for item in items)
            if items and signature == previous:
                raise ProtocolError(lambda: ApiErrorTexts.tr("Synology Photos repeats the same folder page."))
            for item in items:
                item_id, name = item.get('id'), item.get('filename')
                if type(item_id) is int and item_id >= 0 and isinstance(name, str) and name:
                    name = unicodedata.normalize('NFC', name)
                    entries[name] = PhotoEntry(space, item_id, name, folder)
            if len(items) < FOLDER_PAGE_SIZE:
                return identifier, entries
            previous = signature
        raise ProtocolError(lambda: ApiErrorTexts.tr("The folder exceeds the Photos retrieval limit."))

    def thumbnail(self, entry, size):
        items = item_list(self.request(entry.space, 'Browse.Item', 'get',
                                       {'id': [entry.item_id], 'additional': ['thumbnail']}, version=7))
        item = next((row for row in items if row.get('id') == entry.item_id), {})
        additional = item.get('additional')
        thumbnail = additional.get('thumbnail') if isinstance(additional, dict) else None
        if not isinstance(thumbnail, dict) or thumbnail.get(size) != 'ready':
            return None
        cache_key, identifier = thumbnail.get('cache_key'), thumbnail.get('unit_id')
        if not isinstance(cache_key, str) or not cache_key or type(identifier) is not int:
            return None
        try:
            return self.request(entry.space, 'Thumbnail', 'get',
                                {'id': identifier, 'cache_key': cache_key, 'size': size, 'type': 'unit'},
                                version=2, binary=True)
        except TransportError as error:
            if error.status != 404:
                raise
            return None

    def details(self, entry):
        from .metadata import from_item

        items = item_list(self.request(entry.space, 'Browse.Item', 'get', {
            'id': [entry.item_id], 'additional': list(DETAIL_FIELDS),
        }, version=7))
        return next((from_item(item) for item in items if item.get('id') == entry.item_id), None)


class PhotoFolders:
    """Bounded in-memory folder listings for one account, separated by session."""

    def __init__(self, clock=monotonic):
        self.clock = clock
        self.cache = OrderedDict()
        self.lock = Lock()
        self.store = None
        self.checked = {}

    def bind(self, path):
        from .folder_cache import FolderCache

        if self.store is None:
            self.store = FolderCache(path)

    def persisted(self, api, space, folder):
        cache = self.store
        if cache is None or space == SHARED and api.shared_permission() != 'management':
            return None, None
        session = api.client._session().sid
        with self.lock:
            key = session, space
            try:
                if self.clock() - self.checked.get(key, float('-inf')) >= 15:
                    if cache.refresh(api, space):
                        for previous in tuple(self.cache):
                            if previous[1] == space:
                                self.cache.pop(previous)
                    self.checked = {k: v for k, v in self.checked.items() if k[0] == session}
                    self.checked[key] = self.clock()
                items = cache.lookup(space, folder)
            except UserCancelled:
                raise
            except (SearchError, OSError, ValueError, sqlite3.Error):
                return None, None
        if items is None:
            return cache, None
        return cache, {name: PhotoEntry(space, item_id, name, folder) for name, item_id in items.items()}

    def find(self, api, location):
        api.check_cancelled()
        space, folder, filename = location
        store, persisted = self.persisted(api, space, folder)
        if persisted is not None:
            return persisted.get(filename)
        key = api.client._session().sid, space, folder
        with self.lock:
            cached = self.cache.get(key)
            if cached is not None and self.clock() - cached[0] < CACHE_TTL:
                self.cache.move_to_end(key)
                return cached[1].get(filename)
        folder_id, items = api.folder_listing(space, folder)
        if store is not None and folder_id is not None:
            try:
                store.remember(space, folder, folder_id, {name: entry.item_id for name, entry in items.items()})
            except (OSError, sqlite3.Error):
                pass
        key = api.client._session().sid, space, folder
        with self.lock:
            self.cache[key] = self.clock(), items
            self.cache.move_to_end(key)
            while len(self.cache) > CACHE_FOLDERS:
                self.cache.popitem(last=False)
        return items.get(filename)
