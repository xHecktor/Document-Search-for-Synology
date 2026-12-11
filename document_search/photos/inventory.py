"""Persistent listing for capture dates, GPS and Photos incremental updates."""
from collections import Counter
from contextlib import closing
from datetime import datetime, time, timedelta, timezone
import json

from ..errors import ApiError, ProtocolError
from .api import item_list
from .metadata import filename_capture_date, from_item

PAGE = 5000
FIELDS = ['gps', 'geocoding_id', 'address']


def version_seconds(value):
    """Convert a Photos timestamp to Unix seconds, leaving invalid stamps unknown."""
    if type(value) not in (str, int):
        return None
    try:
        seconds = int(value)
    except ValueError:
        return None
    if seconds >= 10**14:
        seconds //= 1_000_000
    elif seconds >= 10**11:
        seconds //= 1_000
    return seconds if 0 < seconds <= 253402300799 else None


def display_inventory_stamp(value):
    seconds = version_seconds(value)
    if seconds is not None:
        try:
            return 'Stand ' + datetime.fromtimestamp(seconds).strftime('%d.%m. %H:%M')
        except (OSError, OverflowError, ValueError):
            pass
    return 'Stand unbekannt'


def inventory_status(db):
    count, = db.execute('SELECT COUNT(*) FROM inventory').fetchone()
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='inventory_status'").fetchone():
        stamps = db.execute("""SELECT COALESCE(s.seconds, v.stamp) FROM inventory_versions AS v
                               LEFT JOIN inventory_status AS s USING (space, version)""").fetchall()
    else:
        stamps = db.execute('SELECT stamp FROM inventory_versions').fetchall()
    if not stamps:
        return None
    return count, max((seconds for (stamp,) in stamps if (seconds := version_seconds(stamp)) is not None),
                      default=None)


class PhotoInventory:
    def __init__(self, cache):
        self.cache = cache

    def refresh(self, api, space):
        with closing(self.cache.connect()) as db:
            prior = db.execute('SELECT version, stamp FROM inventory_versions WHERE space=?', (space,)).fetchone()
            data = api.request(space, 'Browse.Diff', 'get_version', {}, version=7)
            latest = data.get('diff_version'), data.get('version_time')
            if type(latest[0]) is not int or type(latest[1]) not in (str, int):
                raise ProtocolError('Synology Photos liefert keinen gültigen Änderungsstand.')
            if prior == latest:
                with db:
                    self.store_status(db, space, latest)
                return
            deleted = set()
            if prior:
                try:
                    changed, deleted = self.changed(api, space, prior)
                    rows = self.fetch_items(api, space, changed)
                except ApiError as error:
                    if error.code != 700:
                        raise
                    prior = None
            if not prior:
                rows = self.full(api, space)
            locations = api.request(space, 'Search.Filter', 'list',
                                    {'setting': {'geocoding': True}, 'additional': []}, version=4).get('geocoding', [])
            api.check_cancelled()
            with db:
                if not prior:
                    db.execute('DELETE FROM inventory WHERE space=?', (space,))
                db.executemany('DELETE FROM inventory WHERE space=? AND item=?',
                               ((space, identifier) for identifier in deleted))
                db.executemany('INSERT OR REPLACE INTO inventory VALUES (?, ?, ?, ?, ?)',
                               ((space, row['id'], row.get('time'), row.get('filename'), json.dumps(row, ensure_ascii=False))
                                for row in rows if type(row.get('id')) is int))
                # The NAS expects the original timestamp in subsequent diff requests.
                db.execute('INSERT OR REPLACE INTO inventory_versions VALUES (?, ?, ?)', (space, *latest))
                self.store_status(db, space, latest)
                db.execute('INSERT OR REPLACE INTO photo_places VALUES (?, ?)', (space, json.dumps(locations)))

    @staticmethod
    def store_status(db, space, version):
        db.execute('INSERT OR REPLACE INTO inventory_status VALUES (?, ?, ?)',
                   (space, version[0], version_seconds(version[1])))

    @staticmethod
    def full(api, space):
        rows = []
        seen = set()
        for offset in range(0, 1_000_000, PAGE):
            page = item_list(api.request(space, 'Browse.Item', 'list', {
                'offset': offset, 'limit': PAGE, 'additional': FIELDS,
            }, version=7), limit=PAGE)
            for row in page:
                identifier = row.get('id')
                if type(identifier) is not int or identifier in seen:
                    raise ProtocolError('Synology Photos liefert doppelte oder ungültige Datei-IDs.')
                seen.add(identifier)
            rows.extend(page)
            if len(page) < PAGE:
                return rows
        raise ProtocolError('Synology Photos überschreitet die Grenze des Fotoverzeichnisses.')

    @staticmethod
    def changed(api, space, prior):
        changed, deleted = set(), set()
        for offset in range(0, 500_000, 500):
            page = api.request(space, 'Browse.Diff', 'list_item', {
                'diff_version': prior[0], 'version_time': prior[1], 'offset': offset, 'limit': 500,
            }, version=7)
            items = page.get('item')
            if not isinstance(items, dict):
                raise ProtocolError('Synology Photos liefert keine gültigen Dateiänderungen.')
            for action in ('modify', 'merge', 'move'):
                changed.update(row['id'] for row in items.get(action, ())
                               if isinstance(row, dict) and type(row.get('id')) is int)
            deleted.update(item for item in items.get('delete', ()) if type(item) is int)
            if not page.get('has_next'):
                return changed, deleted
        raise ProtocolError('Synology Photos überschreitet die Grenze der Änderungsseiten.')

    @staticmethod
    def fetch_items(api, space, identifiers):
        ids = sorted(identifiers)
        rows = []
        for offset in range(0, len(ids), 100):
            rows.extend(item_list(api.request(space, 'Browse.Item', 'get', {
                'id': ids[offset:offset + 100], 'additional': FIELDS,
            }, version=7)))
        return rows

    def places(self, space):
        with closing(self.cache.connect()) as db:
            row = db.execute('SELECT data FROM photo_places WHERE space=?', (space,)).fetchone()
        return json.loads(row[0]) if row else None

    def place_names(self, spaces):
        from .metadata import PLACE_SEPARATOR

        names = set()
        for space in spaces:
            pending = [(item, ()) for item in (self.places(space) or [])]
            while pending:
                item, path = pending.pop()
                if not isinstance(item, dict):
                    continue
                name = item.get('name') or item.get('display_name')
                if isinstance(name, str) and name:
                    path = (*path, name)
                    names.add(PLACE_SEPARATOR.join(path))
                children = item.get('children')
                if isinstance(children, list):
                    pending.extend((child, path) for child in children)
        return tuple(sorted(names, key=str.casefold))

    def named_dates(self, space, start, end):
        with closing(self.cache.connect()) as db:
            rows = db.execute("""SELECT data FROM inventory WHERE space=?
                AND (name LIKE '%-WA%' OR name LIKE '%WhatsApp %')""", (space,)).fetchall()
        for (raw,) in rows:
            item = json.loads(raw)
            recorded = item_date(item)
            named = filename_capture_date(item.get('filename') or '', recorded.isoformat() if recorded else '')
            if named and (start is None or named >= start) and (end is None or named <= end):
                yield item

    def inferred(self, space, day, *, days, share):
        first = datetime.combine(day - timedelta(days=days), time(), timezone.utc).timestamp()
        last = datetime.combine(day + timedelta(days=days + 1), time(), timezone.utc).timestamp()
        with closing(self.cache.connect()) as db:
            rows = db.execute('SELECT data FROM inventory WHERE space=? AND captured>=? AND captured<?',
                              (space, first, last)).fetchall()
        samples = []
        for (raw,) in rows:
            row = json.loads(raw)
            coords = from_item(row).coordinates
            if coords is None:
                continue
            address = row.get('additional', {}).get('address') or {}
            if not isinstance(address, dict):
                address = {}
            city = address.get('city') or address.get('town') or address.get('county') or ''
            district = address.get('district') or ''
            samples.append((city, district, coords))
        cities = Counter(city for city, _, _ in samples if isinstance(city, str) and city)
        if not cities:
            return None
        city, count = cities.most_common(1)[0]
        if count * 100 < len(samples) * share:
            return None
        districts = Counter(district for name, district, _ in samples if name == city and isinstance(district, str) and district)
        district = None
        if districts:
            best, count = districts.most_common(1)[0]
            if count * 100 >= len(samples) * share:
                district = best
        matches = [gps for name, area, gps in samples if name == city and (district is None or area == district)]
        coords = tuple(sum(values) / len(matches) for values in zip(*matches))
        return (f'{district}, {city}' if district else city), coords


def item_date(item):
    stamp = item.get('time')
    if type(stamp) is int and 0 < stamp < 253402300799:
        return datetime.fromtimestamp(stamp, timezone.utc).date()
    return None
