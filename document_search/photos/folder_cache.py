"""Persistent Photos folder assignments, partitioned by account and space."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3

from ..errors import ApiError, ProtocolError
from PySide6.QtCore import QObject


class FolderCacheTexts(QObject):
    pass



class FolderCache:
    def __init__(self, path):
        self.path = Path(path)

    def connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.path, timeout=1)
        try:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS versions(space TEXT PRIMARY KEY, version INTEGER, stamp BLOB);
                CREATE TABLE IF NOT EXISTS albums(album TEXT PRIMARY KEY, name TEXT, revision TEXT);
                CREATE TABLE IF NOT EXISTS album_members(album TEXT, space TEXT, item INTEGER,
                    PRIMARY KEY(album, space, item));
                CREATE INDEX IF NOT EXISTS album_photo_lookup ON album_members(space, item);
                CREATE TABLE IF NOT EXISTS photo_places(space TEXT PRIMARY KEY, data TEXT);
                CREATE TABLE IF NOT EXISTS inventory_versions(space TEXT PRIMARY KEY, version INTEGER, stamp BLOB);
                CREATE TABLE IF NOT EXISTS inventory_status(space TEXT PRIMARY KEY, version INTEGER, seconds INTEGER);
                CREATE TABLE IF NOT EXISTS inventory(
                    space TEXT, item INTEGER, captured INTEGER, name TEXT, data TEXT, PRIMARY KEY(space, item)
                );
                CREATE INDEX IF NOT EXISTS inventory_capture ON inventory(space, captured);
                CREATE TABLE IF NOT EXISTS folders(
                    space TEXT, path TEXT, folder_id INTEGER, items TEXT,
                    PRIMARY KEY(space, path)
                );
            """)
        except Exception:
            db.close()
            raise
        return db

    def lookup(self, space, folder):
        with closing(self.connect()) as db:
            row = db.execute('SELECT items FROM folders WHERE space=? AND path=?', (space, folder)).fetchone()
        return json.loads(row[0]) if row else None

    def remember(self, space, folder, folder_id, items):
        with closing(self.connect()) as db, db:
            db.execute('INSERT OR REPLACE INTO folders VALUES (?, ?, ?, ?)',
                       (space, folder, folder_id, json.dumps(items, ensure_ascii=False)))

    def clear(self):
        with closing(self.connect()) as db, db:
            for table in ('versions', 'folders', 'album_members', 'albums', 'inventory_versions', 'inventory_status', 'inventory', 'photo_places'):
                db.execute(f'DELETE FROM {table}')

    def refresh(self, api, space):
        with closing(self.connect()) as db:
            current = db.execute('SELECT version, stamp FROM versions WHERE space=?', (space,)).fetchone()
            latest = api.request(space, 'Browse.Diff', 'get_version', {}, version=7)
            version, stamp = latest.get('diff_version'), latest.get('version_time')
            if type(version) is not int or type(stamp) not in (str, int):
                raise ProtocolError(lambda: FolderCacheTexts.tr("Synology Photos returns no valid change state."))
            if current == (version, stamp):
                return False
            reset = current is None
            folders, deleted = set(), set()
            if current:
                try:
                    folders, deleted = changed_items(api, space, *current)
                except ApiError as error:
                    if error.code != 700:
                        raise
                    reset = True
            with db:
                if reset:
                    db.execute('DELETE FROM folders WHERE space=?', (space,))
                else:
                    for path, identifier, items in db.execute(
                            'SELECT path, folder_id, items FROM folders WHERE space=?', (space,)).fetchall():
                        if identifier in folders or deleted.intersection(json.loads(items).values()):
                            db.execute('DELETE FROM folders WHERE space=? AND path=?', (space, path))
                db.execute('INSERT OR REPLACE INTO versions VALUES (?, ?, ?)', (space, version, stamp))
        return True


def changed_items(api, space, version, stamp):
    folders, deleted = set(), set()
    for offset in range(0, 500_000, 500):
        page = api.request(space, 'Browse.Diff', 'list', {
            'diff_version': version, 'version_time': stamp, 'offset': offset, 'limit': 500,
        }, version=7)
        items = page.get('item', {})
        if not isinstance(items, dict):
            raise ProtocolError(lambda: FolderCacheTexts.tr("Synology Photos returns no valid file changes."))
        for kind in ('modify', 'merge', 'move'):
            for entry in items.get(kind, []):
                if isinstance(entry, dict) and type(entry.get('folder_id')) is int:
                    folders.add(entry['folder_id'])
                    if type(entry.get('id')) is int:
                        deleted.add(entry['id'])
        deleted.update(identifier for identifier in items.get('delete', []) if type(identifier) is int)
        if not page.get('has_next'):
            return folders, deleted
    raise ProtocolError(lambda: FolderCacheTexts.tr("Synology Photos exceeds the limit of change pages."))
