"""Search both Photos spaces and map their item IDs back to NAS file paths."""

from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta, timezone
from pathlib import PurePosixPath
import re
import sqlite3
import unicodedata

from ..errors import ApiError, ProtocolError, SearchError, UserCancelled
from ..search.models import SearchHit
from .api import DETAIL_FIELDS, MEDIA_EXTENSIONS, PAGE_SIZE, PERSONAL, SHARED, SPACES, item_list, photo_notice
from .metadata import address_facets, filename_capture_date, from_item, PLACE_SEPARATOR
from PySide6.QtCore import QObject


class SearchTexts(QObject):
    pass


FILTERS = {'photo_tag': 'general_tag', 'photo_place': 'geocoding', 'photo_person': 'person'}
MAX_RESULTS = 5000


NO_MATCHING_PHOTOS = 'No matching photos in the accessible areas.'


@dataclass(frozen=True)
class PhotoSearchResult:
    rows: tuple = ()
    complete: bool = True
    errors: tuple[SearchError, ...] = ()

    def status(self):
        if self.complete:
            return 'complete' if self.rows else NO_MATCHING_PHOTOS
        messages = tuple(dict.fromkeys(map(photo_notice, self.errors)))
        return 'incomplete · ' + ' '.join(messages or ('Result limit reached.',))


def matching_ids(rows, text):
    if not isinstance(rows, list):
        return ()
    target = tuple(part.casefold() for part in text.split(PLACE_SEPARATOR))
    found = []
    pending = [(item, ()) for item in rows]
    while pending and len(found) < PAGE_SIZE:
        item, parent = pending.pop()
        if not isinstance(item, dict):
            continue
        name, identifier = item.get('name') or item.get('display_name'), item.get('id')
        path = (*parent, name.casefold()) if isinstance(name, str) and name else parent
        matches = bool(path) and (path == target if len(target) > 1 else target[0] in path[-1])
        if matches and type(identifier) is int and identifier >= 0:
            found.append(identifier)
        children = item.get('children')
        if isinstance(children, list):
            pending.extend((child, path) for child in children)
    return tuple(dict.fromkeys(found))


def query_filters(api, space, terms, places):
    configured = {FILTERS[key]: value for key, value in terms}
    requested = configured.keys() - ({'geocoding'} if places is not None else set())
    available = api.request(space, 'Search.Filter', 'list', {
        'setting': dict.fromkeys(requested, True), 'additional': [],
    }, version=4) if requested else {}
    if places is not None:
        available['geocoding'] = places
    result = {}
    for field, text in configured.items():
        ids = matching_ids(available.get(field), text)
        if not ids:
            return None
        result[field] = list(ids)
        if field in {'general_tag', 'person'}:
            result[field + '_policy'] = 'or'
    return result


def paged_items(api, space, suffix, method, values, limit, *, version):
    entries = {}
    while len(entries) < limit:
        size = min(PAGE_SIZE, limit - len(entries))
        page = item_list(api.request(space, suffix, method, dict(values, offset=len(entries), limit=size),
                                     version=version))
        before = len(entries)
        for item in page:
            identifier = item.get('id')
            if type(identifier) is not int or identifier < 0 or identifier in entries:
                raise ProtocolError(lambda: SearchTexts.tr("Synology Photos returns duplicate or invalid file identifiers."))
            entries[identifier] = item
        if len(entries) - before < size:
            return entries, True
    return entries, False


def folder_path(api, space, identifier, folders):
    if type(identifier) is not int or identifier < 0:
        return None
    if identifier not in folders:
        payload = api.request(space, 'Browse.Folder', 'get', {'id': identifier}).get('folder')
        path = payload.get('name') if isinstance(payload, dict) else None
        if not isinstance(path, str) or not path.startswith('/') or any(part in {'.', '..'} for part in path.split('/')):
            raise ProtocolError(lambda: SearchTexts.tr("Synology Photos returns no valid folder path."))
        folders[identifier] = path.rstrip('/')
    return folders[identifier]


def to_hit(api, space, row, folders, username, use_filename_date):
    filename = row.get('filename')
    if not isinstance(filename, str) or '/' in filename or '\\' in filename:
        return None
    suffix = PurePosixPath(filename).suffix[1:].casefold()
    if suffix not in MEDIA_EXTENSIONS:
        return None
    folder = folder_path(api, space, row.get('folder_id'), folders)
    if folder is None:
        return None
    details = from_item(row)
    timestamp = row.get('time')
    captured = (datetime.fromtimestamp(timestamp, timezone.utc).isoformat()
                if type(timestamp) is int and 0 < timestamp < 253402300799 else '')
    size = row.get('filesize')
    size = size if type(size) is int and size >= 0 else None
    path = unicodedata.normalize('NFC', folder + '/' + filename)
    logical = ('/home/Photos' if space == PERSONAL else '/photo') + path
    absolute = '/homes/' + username + '/Photos' + path if space == PERSONAL else logical
    named = filename_capture_date(filename, captured) if use_filename_date else None
    fields = (('Taken', captured),) if captured else ()
    if named is not None:
        captured = named.isoformat()
        fields = (('Taken (from filename)', captured),)
    if space == PERSONAL and username:
        # In the personal area the library belongs to the account; no further request needed.
        fields = (*fields, ('Owner', username))
    metrics = dict(details.exif)

    def single(value):
        return (value,) if value else ()

    return SearchHit(filename, logical, absolute, False, suffix, size, source='photos', match_source='photos',
                     doc_id=f'photos:{space}:{row["id"]}', metadata=fields,
                     photo_tags=details.tags, photo_places=address_facets(details), photo_people=details.people,
                     photo_taken=captured, from_photos=True, photo_coordinates=details.coordinates,
                     photo_revision=str(row.get('indexed_time') or row.get('version') or ''),
                     photo_camera=single(details.camera), photo_lens=single(details.lens),
                     photo_focal_length=single(metrics.get('Focal length')),
                     photo_exposure=single(metrics.get('Exposure time')),
                     photo_aperture=single(metrics.get('Aperture')), photo_iso=single(metrics.get('ISO')))


SUGGESTIONS = {
    'general_tag': ('general_tag_id', 'Tag'),
    'person': ('person_id', 'Person'),
    'concept': ('concept_id', 'Topic'),
    'album': ('album_id', 'Album'),
    'shared_with_me': ('passphrase', 'Album'),
}


def photos_query_context(query):
    from ..search.native_time import DATE_FIELDS, search_rewrite

    legacy_text = getattr(query, 'legacy_text', None)
    keyword, _, dates = search_rewrite(legacy_text if legacy_text is not None else query.text,
                                       legacy=legacy_text is not None)
    lower = [result.start.timestamp() for result in dates if result.start]
    upper = [result.end.timestamp() for result in dates if result.end]
    for criterion in query.criteria():
        if criterion.get('field') not in DATE_FIELDS:
            continue
        match = re.fullmatch(r'\[(-?\d+|\*) TO (-?\d+|\*)\]', criterion.get('value', ''))
        if not match:
            continue
        if match[1] != '*':
            lower.append(int(match[1]))
        if match[2] != '*':
            upper.append(int(match[2]))
    # Saved legacy queries may still carry the range directly.
    if query.date_from:
        lower.append(int(datetime.fromisoformat(query.date_from).timestamp()))
    if query.date_to:
        upper.append(int((datetime.fromisoformat(query.date_to) + timedelta(days=1)).timestamp()) - 1)
    time_range = {}
    if lower:
        time_range['start_time'] = max(lower)
    if upper:
        time_range['end_time'] = min(upper)
    return keyword, time_range


def _suggested_source(suggestion, space, kinds):
    """``(method, filter, reason)`` of a request for the photos of a suggestion, or None if it is unusable."""
    kind = suggestion.get('type')
    if kind not in SUGGESTIONS or (kinds is not None and kind not in kinds):
        return None
    if kind in {'album', 'shared_with_me'} and space != PERSONAL:
        return None
    if suggestion.get('show') is False or suggestion.get('visibility') is False:
        return None
    parameter, label = SUGGESTIONS[kind]
    value = suggestion.get('passphrase' if parameter == 'passphrase' else 'id')
    if (not isinstance(value, str) if parameter == 'passphrase' else type(value) is not int):
        return None
    name = suggestion.get('name')
    if not isinstance(name, str) or not name or value == '':
        return None
    return 'list', {parameter: value}, f'{label}: {name}'


def property_hits(api, space, word, places, time_range, limit, *, kinds=None):
    suggestions = item_list(api.request(space, 'Search.Search', 'suggest', {'keyword': word}, version=7))
    sources = [source for suggestion in suggestions
               if (source := _suggested_source(suggestion, space, kinds)) is not None]
    if ids := matching_ids(places, word):
        sources.append(('list_with_filter', {'geocoding': list(ids)}, f'Place: {word}'))
    hits, reasons, complete = {}, {}, True
    for method, filters, reason in sources:
        time_filter = {'time': [time_range]} if time_range and method == 'list_with_filter' else time_range
        try:
            entries, end = paged_items(api, space, 'Browse.Item', method,
                                       dict(filters, **time_filter, additional=list(DETAIL_FIELDS)), limit, version=7)
        except ApiError as error:
            if error.code == 950 and reason.startswith('Album: '):
                continue
            raise
        complete &= end
        for identifier, item in entries.items():
            hits.setdefault(identifier, item)
            reasons.setdefault(identifier, []).append(reason)
    return hits, reasons, complete


def enrich_photos(api, space, rows):
    identifiers = list(rows)
    for offset in range(0, len(identifiers), 100):
        api.check_cancelled()
        batch = identifiers[offset:offset + 100]
        details = item_list(api.request(space, 'Browse.Item', 'get',
                                       {'id': batch, 'additional': list(DETAIL_FIELDS)}, version=7))
        for detail in details:
            identifier = detail.get('id')
            if identifier not in rows:
                continue
            original = rows[identifier]
            additional = dict(original.get('additional') or {})
            additional.update(detail.get('additional') or {})
            rows[identifier] = dict(original, additional=additional)


def search_photos(api, query, *, username, limit, spaces=SPACES, use_filename_date=True, inventory=None, infer=None):
    """``(results, complete, errors)``; an error ends only the space in which it happens."""
    found, failures = [], []
    complete = True
    spaces = tuple(spaces)
    for space in spaces:
        search = _SpaceSearch(api, query, space, spaces=spaces, username=username, limit=limit,
                              use_filename_date=use_filename_date, inventory=inventory, infer=infer)
        try:
            for hit in search.hits():
                found.append(hit)
        except UserCancelled:
            raise
        except SearchError as error:
            search.failures.append(error)
        failures.extend(search.failures)
        complete &= search.complete and not search.failures
    return tuple(found), complete, tuple(failures)


class _SpaceSearch:
    """Search in one Photos space.

    First the candidates are collected (``candidates``: photo per ID), then enriched and turned into results.
    ``allowed`` is None as long as no photo filter applies; otherwise only its photos can become results."""

    def __init__(self, api, query, space, *, spaces, username, limit, use_filename_date, inventory, infer):
        self.api, self.query, self.space, self.spaces = api, query, space, spaces
        self.username, self.limit, self.use_filename_date = username, limit, use_filename_date
        self.inventory, self.infer = inventory, infer
        self.complete, self.failures = True, []
        self.candidates, self.allowed = {}, None
        self.place_unknown = False  # only photos with an estimated place can match
        self.eligible = None  # for an unknown place: photos that meet the other filters; None means all
        self.reasons = {}  # photo -> "Tag: …", "Album: …"
        self.matched = {}  # search word -> photos found by a property
        self.estimates = {}  # photo -> (place, coordinates) from the photos of the same days
        self.places = None
        self.words, self.time_range, self.start, self.end = (), {}, None, None

    def hits(self):
        if self.space == SHARED and self.api.shared_permission() != 'management':
            return
        self.places = self._stored_places()
        criteria = query_filters(self.api, self.space, self.query.photo_terms, self.places) if self.query.photo_terms else {}
        if criteria is None:
            if not (self.query.photo_place and self.infer is not None and self.inventory is not None
                    and len(self.query.photo_terms) == 1):
                return
            criteria, self.place_unknown = {}, True
        self._read_text()
        if self.time_range.get('start_time', float('-inf')) > self.time_range.get('end_time', float('inf')):
            return
        self.start, self.end = (datetime.fromtimestamp(self.time_range[key]).date() if key in self.time_range else None
                                for key in ('start_time', 'end_time'))
        self._apply_photo_filters(criteria)
        self._search_words()
        if self.time_range and not self.words and self.allowed is None:
            self.candidates, end = self._items('list', self.time_range)
            self.complete &= end
        self._add_from_inventory()
        if self.allowed is not None:
            self.candidates = {identifier: item for identifier, item in self.candidates.items() if identifier in self.allowed}
        self._enrich()
        folders = {PERSONAL: {}, SHARED: {}}
        for identifier, item in self.candidates.items():
            hit = self._result(identifier, item, folders)
            if hit is not None:
                yield hit

    def _stored_places(self):
        if self.inventory is None:
            return None
        try:
            return self.inventory.places(self.space)
        except (OSError, sqlite3.Error):
            return None

    def _read_text(self):
        keyword, self.time_range = photos_query_context(self.query)
        if self.query.syntax != 'boolean':
            self.words = tuple(dict.fromkeys(re.findall(r'[^\W_]+', keyword.casefold())))

    def _items(self, method, values):
        return paged_items(self.api, self.space, 'Browse.Item', method,
                           dict(values, additional=list(DETAIL_FIELDS)), self.limit, version=7)

    def _restrict(self, rows, complete):
        self.allowed = rows if self.allowed is None else {key: row for key, row in self.allowed.items() if key in rows}
        self.candidates.update(self.allowed)
        self.complete &= complete

    def _apply_photo_filters(self, criteria):
        query = self.query
        if query.photo_rating:
            criteria['rating'] = list(range(query.photo_rating, 6))
        if criteria:
            if self.time_range:
                criteria['time'] = [self.time_range]
            self._restrict(*self._items('list_with_filter', criteria))
        for value, kinds in ((query.photo_concept, {'concept'}), (query.photo_album, {'album', 'shared_with_me'})):
            if value:
                rows, labels, end = property_hits(self.api, self.space, value, (), self.time_range, self.limit, kinds=kinds)
                self._restrict(rows, end)
                self.reasons.update(labels)
        if query.photo_favorite:
            self._restrict(*self._items('list', dict(self.time_range, favorite_only=True)))
        if self.place_unknown:
            self.eligible, self.allowed = self.allowed, {}

    def _search_words(self):
        places = self.places
        if self.words and places is None:
            places = self.api.request(self.space, 'Search.Filter', 'list',
                                      {'setting': {'geocoding': True}, 'additional': []}, version=4).get('geocoding', [])
        for word in self.words:
            hits, reasons, end = property_hits(self.api, self.space, word, places, self.time_range, self.limit)
            self.candidates.update(hits)
            self.matched[word] = set(hits)
            for identifier, labels in reasons.items():
                self.reasons.setdefault(identifier, []).extend(labels)
            self.complete &= end

    def _add_from_inventory(self):
        """Photos dated by their file name, and photos whose estimated place matches a word or the place filter."""
        by_date = self.use_filename_date and bool(self.start or self.end)
        by_place = self.infer is not None and bool(self.words or self.query.photo_place)
        if self.inventory is None or not (by_date or by_place):
            return
        estimates_by_day = {}
        try:
            for item in self.inventory.named_dates(self.space, self.start, self.end):
                self.api.check_cancelled()
                if by_date and self.allowed is None:
                    self.candidates.setdefault(item['id'], item)
                if self.infer is None:
                    continue
                day = filename_capture_date(item.get('filename') or '', '')
                if day not in estimates_by_day:
                    estimates_by_day[day] = self._estimate(self.space, day)
                if estimates_by_day[day]:
                    self._match_estimate(item, estimates_by_day[day])
        except (OSError, sqlite3.Error):
            pass

    def _estimate(self, space, day):
        days, share = self.infer
        return self.inventory.inferred(space, day, days=days, share=share)

    def _match_estimate(self, item, estimate):
        query, identifier, label = self.query, item['id'], estimate[0].casefold()
        only_place = query.photo_place and not any((query.photo_tag, query.photo_person, query.photo_rating,
                                                    query.photo_favorite, query.photo_concept, query.photo_album))
        by_place = only_place or self.place_unknown and (self.eligible is None or identifier in self.eligible)
        if by_place and query.photo_place.casefold() in label:
            self.allowed[identifier] = item
        if self.allowed is not None and identifier not in self.allowed:
            return
        self.estimates[identifier] = estimate
        words = [word for word in self.words if word in label]
        for word in words:
            self.matched[word].add(identifier)
        if by_place or words:
            self.candidates.setdefault(identifier, item)

    def _space_of(self, item):
        """Album rows of the personal space can refer to the shared one and need its IDs and paths."""
        return SHARED if item.get('owner_user_id') == 0 else self.space

    def _enrich(self):
        for space in self.spaces:
            rows = {identifier: item for identifier, item in self.candidates.items() if self._space_of(item) == space}
            if not rows or space == SHARED and self.api.shared_permission() != 'management':
                continue
            try:
                enrich_photos(self.api, space, rows)
                self.candidates.update(rows)
            except UserCancelled:
                raise
            except SearchError as error:
                self.failures.append(error)

    def _result(self, identifier, item, folders):
        space = self._space_of(item)
        if space not in self.spaces or space == SHARED and self.api.shared_permission() == 'none':
            return None
        hit = to_hit(self.api, space, item, folders[space], self.username, self.use_filename_date)
        if hit is None or not all(identifier in self.matched[word] or word in hit.share_path.casefold()
                                  for word in self.words):
            return None
        if hit.photo_taken and (self.start or self.end):
            captured = date.fromisoformat(hit.photo_taken[:10])
            if self.start and captured < self.start or self.end and captured > self.end:
                return None
        hit = self._with_estimated_place(hit, space, identifier)
        if labels := self.reasons.get(identifier):
            hit = replace(hit, photo_concepts=_named_in(labels, 'Topic: '), photo_albums=_named_in(labels, 'Album: '),
                          metadata=(*hit.metadata, ('Match reason in Photos', ', '.join(dict.fromkeys(labels)))))
        return hit

    def _with_estimated_place(self, hit, space, identifier):
        if self.inventory is None or self.infer is None or hit.photo_coordinates is not None:
            return hit
        estimate = self.estimates.get(identifier) if space == self.space else None
        day = filename_capture_date(hit.name, '')
        if estimate is None and day is not None:
            try:
                estimate = self._estimate(space, day)
            except (OSError, sqlite3.Error):
                pass
        if estimate is None:
            return hit
        label, coordinates = estimate
        return replace(hit, photo_places=(SearchTexts.tr("%1 (estimated)").replace("%1", label),),
                       photo_coordinates=coordinates, photo_place_inferred=True,
                       metadata=(*hit.metadata, ('Place estimated',
                                                 SearchTexts.tr("%1 (date from filename)").replace("%1", label))))


def _named_in(labels, prefix):
    return tuple(dict.fromkeys(label.removeprefix(prefix) for label in labels if label.startswith(prefix)))


def internal_failure(error):
    """Unexpected error of one account: place and kind go to the log, the search of the
    other accounts continues. No names or paths in the event."""
    import traceback
    from .. import diagnostics
    from ..errors import ConfigurationError

    frames = [frame for frame in traceback.extract_tb(error.__traceback__) if 'document_search' in frame.filename]
    where = frames[-1] if frames else None
    location = f"{where.filename.replace(chr(92), '/').rsplit('document_search/', 1)[-1]}:{where.lineno}" if where else ''
    detail = str(error).split("'")[-2] if isinstance(error, AttributeError) and str(error).count("'") >= 4 else ''
    diagnostics.event('photos_account_error', kind=type(error).__name__, location=location, attribute=detail)
    failure = ConfigurationError(lambda: SearchTexts.tr("The Photos search failed internally for one account; the other accounts were searched."))
    failure.internal = (type(error).__name__, location, detail)
    return failure


def photos_across_accounts(accounts, query, cancelled):
    from ..search.account_search import account_row, parallel

    def search(_account, service):
        try:
            return service.photos_search(query, cancelled)
        except (AttributeError, TypeError, KeyError, IndexError, ValueError) as error:
            return internal_failure(error)

    rows = []
    errors = []
    finished = True
    for account, outcome in parallel(accounts, cancelled, search):
        if isinstance(outcome, SearchError):
            finished = False
            errors.append(outcome)
            continue
        hits, complete, failures = outcome
        rows.extend(account_row(hit, account, path) for hit, path in hits)
        errors.extend(failures)
        finished &= complete
    return PhotoSearchResult(tuple(rows), finished, tuple(errors))
