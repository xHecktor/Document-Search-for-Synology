"""Account-local album memberships from the read-only Photos album APIs."""
from contextlib import closing
from hashlib import sha256
import json
from time import monotonic

from .. import diagnostics
from ..errors import ApiError, ProtocolError, SearchError, UserCancelled
from .api import PERSONAL, SHARED, item_list
from PySide6.QtCore import QObject


class AlbumsTexts(QObject):
    pass


PAGE = 5000


def album_pages(api, suffix, method, version, **parameters):
    for offset in range(0, 500_000, PAGE):
        rows = item_list(api.request(PERSONAL, suffix, method, dict(parameters, offset=offset, limit=PAGE),
                                     version=version), limit=PAGE)
        yield from rows
        if len(rows) < PAGE:
            return
    raise ProtocolError(lambda: AlbumsTexts.tr("Synology Photos exceeds the limit of album pages."))


def album_value(source, row):
    return row.get('id' if source == 'album_id' else source)


def album_key(source, row):
    """Key of an album in the index, or None for an unusable row."""
    name, value = row.get('name'), album_value(source, row)
    if not isinstance(name, str) or not name:
        return None
    if source == 'album_id':
        return f'album:{value}' if type(value) is int else None
    return 'shared:' + sha256(value.encode()).hexdigest() if isinstance(value, str) and value else None


class AlbumIndex:
    def __init__(self, cache):
        self.cache = cache
        self.checked = None

    def names(self):
        with closing(self.cache.connect()) as db:
            return tuple(name for name, in db.execute('SELECT DISTINCT name FROM albums ORDER BY name COLLATE NOCASE'))

    def memberships(self, space, identifier):
        with closing(self.cache.connect()) as db:
            return tuple(name for name, in db.execute(
                'SELECT DISTINCT albums.name FROM albums JOIN album_members USING(album) '
                'WHERE space=? AND item=? ORDER BY albums.name COLLATE NOCASE', (space, identifier)))

    def refresh(self, api, *, shared):
        if self.checked is not None and monotonic() - self.checked < 60:
            return
        with closing(self.cache.connect()) as db:
            current = {key: revision for key, revision in db.execute('SELECT album, revision FROM albums')}
            retained = set()
            for source, suffix, method, version in (
                ('album_id', 'Browse.Album', 'list', 4),
                ('passphrase', 'Sharing.Misc', 'list_shared_with_me_album', 2),
            ):
                for row in album_pages(api, suffix, method, version):
                    api.check_cancelled()
                    key = album_key(source, row)
                    if key is None:
                        continue
                    name = row['name']
                    revision = json.dumps([row.get('version'), row.get('item_count'), shared])
                    retained.add(key)
                    if row.get('version') is not None and current.get(key) == revision:
                        with db:
                            db.execute('UPDATE albums SET name=? WHERE album=?', (name, key))
                        continue
                    members = self.usable_members(api, source, row, shared)
                    if members is None:
                        continue
                    with db:
                        db.execute('INSERT OR REPLACE INTO albums VALUES (?, ?, ?)', (key, name, revision))
                        db.execute('DELETE FROM album_members WHERE album=?', (key,))
                        db.executemany('INSERT OR IGNORE INTO album_members VALUES (?, ?, ?)',
                                       ((key, space, item) for space, item in members))
            with db:
                for key in current.keys() - retained:
                    db.execute('DELETE FROM album_members WHERE album=?', (key,))
                    db.execute('DELETE FROM albums WHERE album=?', (key,))
        self.checked = monotonic()

    def usable_members(self, api, source, row, shared):
        """Photos of an album; None if they cannot be read and the album is skipped."""
        try:
            return tuple(self.read_members(api, source, album_value(source, row), shared))
        except UserCancelled:
            raise
        except ApiError as error:
            if error.code == 950 and row.get('type') == 'condition':
                return ()
            diagnostics.event('photos_album_skipped', code=error.code)
        except SearchError:
            diagnostics.event('photos_album_skipped')
        return None

    def read_members(self, api, source, value, shared):
        for row in album_pages(api, 'Browse.Item', 'list', 7, **{source: value}):
            space = SHARED if row.get('owner_user_id') == 0 else PERSONAL
            identifier = row.get('id')
            if type(identifier) is int and (space == PERSONAL or shared):
                yield space, identifier
