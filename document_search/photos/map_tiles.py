"""On-demand map tiles with HTTP freshness and conditional requests."""
from contextlib import closing
from email.utils import parsedate_to_datetime
from hashlib import sha256
from http.client import HTTPException, HTTPSConnection
from pathlib import Path
import re
import sqlite3
from threading import BoundedSemaphore, Lock
from time import time
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request

from PySide6.QtCore import QObject

from ..errors import ConfigurationError


class MapTileTexts(QObject):
    pass

DEFAULT_TILE_URL = 'https://tile.openstreetmap.org/{z}/{x}/{y}.png'
DEFAULT_TILE_CONTACT = 'https://github.com/xHecktor'
DEFAULT_TTL = 7 * 86400
PNG = b'\x89PNG\r\n\x1a\n'
MAX_TILE = 1024 * 1024


def tile_template(value):
    if not isinstance(value, str) or len(value) > 2048 or any(character.isspace() for character in value):
        raise ConfigurationError(lambda: MapTileTexts.tr("Invalid tile address."))
    if sorted(re.findall(r'\{[^{}]*\}', value)) != ['{x}', '{y}', '{z}']:
        raise ConfigurationError(lambda: MapTileTexts.tr("The tile address needs {z}, {x} and {y}."))
    try:
        url = urlsplit(value.format(x=0, y=0, z=0))
        port = url.port
    except (ValueError, KeyError, IndexError):
        raise ConfigurationError(lambda: MapTileTexts.tr("Invalid tile address.")) from None
    if url.scheme != 'https' or not url.hostname or url.username or url.password or url.fragment or port == 0:
        raise ConfigurationError(lambda: MapTileTexts.tr("Enter an HTTPS tile address without credentials."))
    return value


def contact_address(value):
    if not isinstance(value, str) or len(value) > 320 or any(c.isspace() or ord(c) < 32 for c in value):
        raise ConfigurationError(lambda: MapTileTexts.tr("Invalid contact address for map tiles."))
    if value and not (re.fullmatch(r'[^@()]+@[^@()]+\.[^@()]+', value) or
                      re.fullmatch(r'https://[a-zA-Z0-9.-]+(?:/[^()]*)?', value)):
        raise ConfigurationError(lambda: MapTileTexts.tr("Enter an e-mail or HTTPS contact address for map tiles."))
    return value


def freshness(headers, now):
    control = {part.strip().partition('=')[0].casefold(): part.strip().partition('=')[2].strip('"')
               for part in headers.get('Cache-Control', '').split(',')}
    if 'no-store' in control:
        return None
    if 'no-cache' in control:
        return now
    if control.get('max-age', '').isdecimal():
        age = headers.get('Age', '0')
        return now + max(0, int(control['max-age']) - (int(age) if str(age).isdecimal() else 0))
    if expiry := headers.get('Expires'):
        try:
            return parsedate_to_datetime(expiry).timestamp()
        except (TypeError, ValueError, OverflowError):
            pass
    return now + DEFAULT_TTL


class MapTiles:
    def __init__(self, directory, template=DEFAULT_TILE_URL, contact=DEFAULT_TILE_CONTACT, *, opener=None, clock=time):
        self.path = Path(directory) / 'tiles.sqlite3'
        self.template = tile_template(template)
        self.contact = contact_address(contact)
        self.opener = opener
        self.clock = clock
        self.provider = sha256(self.template.encode()).hexdigest()
        self.slots = BoundedSemaphore(4)
        self.lock = Lock()
        self.connections = []
        self.closed = False

    def close(self):
        with self.lock:
            self.closed = True
            connections, self.connections = self.connections, []
        for _, connection in connections:
            connection.close()

    def fetch(self, request):
        if self.opener is not None:
            try:
                with self.opener(request, timeout=6) as response:
                    return 200, response.read(MAX_TILE + 1), response.headers
            except HTTPError as error:
                with error:
                    return error.code, None, error.headers

        url = urlsplit(request.full_url)
        authority = url.hostname, url.port or 443
        with self.lock:
            reused = next((i for i, (key, _) in enumerate(self.connections) if key == authority), None)
            connection = self.connections.pop(reused)[1] if reused is not None else None
        for attempt in range(2 if connection is not None else 1):
            connection = connection or HTTPSConnection(*authority, timeout=6)
            try:
                target = url.path or '/'
                if url.query:
                    target += '?' + url.query
                connection.request('GET', target, headers=dict(request.header_items()))
                with connection.getresponse() as response:
                    code, headers = response.status, response.headers
                    data = response.read(MAX_TILE + 1)
                if len(data) <= MAX_TILE and not response.will_close:
                    with self.lock:
                        if not self.closed and len(self.connections) < 4:
                            self.connections.append((authority, connection))
                            connection = None
                return code, data, headers
            except (OSError, HTTPException):
                if reused is None or attempt:
                    raise
            finally:
                if connection is not None:
                    connection.close()
                    connection = None

    def connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.path, timeout=2)
        try:
            db.execute('CREATE TABLE IF NOT EXISTS tiles (provider TEXT, z INTEGER, x INTEGER, y INTEGER, '
                       'data BLOB, expires REAL, etag TEXT, modified TEXT, touched REAL, PRIMARY KEY(provider,z,x,y))')
        except Exception:
            db.close()
            raise
        return db

    def get(self, z, x, y):
        return self.get_cached(z, x, y)[0]

    def get_cached(self, z, x, y):
        if not self.contact or not (0 <= z <= 22 and 0 <= x < 2**z and 0 <= y < 2**z):
            return None, None
        with self.slots:
            if self.closed:
                return None, None
            try:
                return self.read(z, x, y)
            except (OSError, HTTPException, sqlite3.Error):
                return None, None

    def read(self, z, x, y):
        key = self.provider, z, x, y
        now = self.clock()
        with closing(self.connect()) as db:
            previous = db.execute('SELECT data,expires,etag,modified,touched FROM tiles WHERE provider=? AND z=? AND x=? AND y=?',
                                  key).fetchone()
        if previous and previous[1] > now:
            return previous[0], int(previous[1] - now)
        headers = {'User-Agent': f'SynologyDocumentSearch/PhotosMap ({self.contact})', 'Accept': 'image/png'}
        if previous:
            if previous[2]:
                headers['If-None-Match'] = previous[2]
            if previous[3]:
                headers['If-Modified-Since'] = previous[3]
        request = Request(self.template.format(z=z, x=x, y=y), headers=headers)
        code, data, response_headers = self.fetch(request)
        now = self.clock()
        if code == 304 and previous:
            data = previous[0]
        elif code != 200 or not data or len(data) > MAX_TILE or not data.startswith(PNG):
            return None, None
        if code == 304 and not any(name in response_headers for name in ('Cache-Control', 'Expires')):
            expiry = now + max(0, previous[1] - previous[4])
        else:
            expiry = freshness(response_headers, now)
        with closing(self.connect()) as db, db:
            if expiry is None:
                db.execute('DELETE FROM tiles WHERE provider=? AND z=? AND x=? AND y=?', key)
            else:
                etag = response_headers.get('ETag', previous[2] if previous else '')
                modified = response_headers.get('Last-Modified', previous[3] if previous else '')
                db.execute('INSERT OR REPLACE INTO tiles VALUES (?,?,?,?,?,?,?,?,?)',
                           (*key, data, expiry, etag, modified, now))
                db.execute('DELETE FROM tiles WHERE rowid IN (SELECT rowid FROM tiles ORDER BY touched DESC LIMIT -1 OFFSET 3500)')
        return data, max(0, int(expiry - now)) if expiry is not None else None
