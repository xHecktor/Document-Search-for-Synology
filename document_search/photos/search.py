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
from .query import applicable_to  # Re-export for code checking Photos search eligibility.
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


def property_hits(api, space, word, places, time_range, limit, *, kinds=None):
    suggestions = item_list(api.request(space, 'Search.Search', 'suggest', {'keyword': word}, version=7))
    sources = []
    for suggestion in suggestions:
        kind = suggestion.get('type')
        if kind not in SUGGESTIONS or (kinds is not None and kind not in kinds):
            continue
        if kind in {'album', 'shared_with_me'} and space != PERSONAL:
            continue
        if suggestion.get('show') is False or suggestion.get('visibility') is False:
            continue
        parameter, label = SUGGESTIONS[kind]
        value = suggestion.get('passphrase' if parameter == 'passphrase' else 'id')
        if (not isinstance(value, str) if parameter == 'passphrase' else type(value) is not int):
            continue
        name = suggestion.get('name')
        if isinstance(name, str) and name and value != '':
            sources.append(('list', {parameter: value}, f'{label}: {name}'))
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
    found = []
    failures = []
    complete = True
    spaces = tuple(spaces)
    for space in spaces:
        try:
            if space == SHARED and api.shared_permission() != 'management':
                continue
            cached_places = None
            if inventory is not None:
                try:
                    cached_places = inventory.places(space)
                except (OSError, sqlite3.Error):
                    pass
            criteria = query_filters(api, space, query.photo_terms, cached_places) if query.photo_terms else {}
            if criteria is None:
                if not (query.photo_place and infer is not None and inventory is not None and len(query.photo_terms) == 1):
                    continue
                criteria = {}
                no_native_place = True
            else:
                no_native_place = False
            keyword, time_range = photos_query_context(query)
            if time_range.get('start_time', float('-inf')) > time_range.get('end_time', float('inf')):
                continue
            words = tuple(dict.fromkeys(re.findall(r'[^\W_]+', keyword.casefold())))
            if query.syntax == 'boolean':
                words = ()
            candidates, reasons, matched = {}, {}, {}
            allowed = {} if no_native_place else None
            if query.photo_rating:
                criteria['rating'] = list(range(query.photo_rating, 6))
            if criteria:
                if time_range:
                    criteria['time'] = [time_range]
                allowed, end = paged_items(api, space, 'Browse.Item', 'list_with_filter',
                                           dict(criteria, additional=list(DETAIL_FIELDS)), limit, version=7)
                candidates.update(allowed)
                complete &= end
            for value, kinds in ((query.photo_concept, {'concept'}),
                                 (query.photo_album, {'album', 'shared_with_me'})):
                if not value:
                    continue
                scoped, labels, end = property_hits(api, space, value, (), time_range, limit, kinds=kinds)
                allowed = scoped if allowed is None else {key: row for key, row in allowed.items() if key in scoped}
                candidates.update(allowed)
                reasons.update(labels)
                complete &= end
            if query.photo_favorite:
                favorites, end = paged_items(api, space, 'Browse.Item', 'list',
                                              dict(time_range, favorite_only=True, additional=list(DETAIL_FIELDS)),
                                              limit, version=7)
                allowed = favorites if allowed is None else {key: row for key, row in allowed.items() if key in favorites}
                candidates.update(allowed)
                complete &= end
            places = cached_places
            if words and places is None:
                filter_data = api.request(space, 'Search.Filter', 'list',
                                          {'setting': {'geocoding': True}, 'additional': []}, version=4)
                places = filter_data.get('geocoding', [])
            for word in words:
                hits, why, end = property_hits(api, space, word, places, time_range, limit)
                candidates.update(hits)
                matched[word] = hits.keys()
                for identifier, labels in why.items():
                    reasons.setdefault(identifier, []).extend(labels)
                complete &= end
            start, end = (datetime.fromtimestamp(time_range[key]).date() if key in time_range else None
                          for key in ('start_time', 'end_time'))
            if time_range and not words and allowed is None:
                candidates, end_of_results = paged_items(api, space, 'Browse.Item', 'list',
                                                         dict(time_range, additional=list(DETAIL_FIELDS)),
                                                         limit, version=7)
                complete &= end_of_results
            inferred_items = {}
            if inventory is not None and ((use_filename_date and (start or end)) or
                                          (infer is not None and (words or query.photo_place))):
                try:
                    estimates_by_day = {}
                    for item in inventory.named_dates(space, start, end):
                        api.check_cancelled()
                        identifier = item['id']
                        if allowed is None and use_filename_date and (start or end):
                            candidates.setdefault(identifier, item)
                        if infer is None:
                            continue
                        named = filename_capture_date(item.get('filename') or '', '')
                        if named not in estimates_by_day:
                            estimates_by_day[named] = inventory.inferred(space, named, days=infer[0], share=infer[1])
                        if not (estimated := estimates_by_day[named]):
                            continue
                        label = estimated[0].casefold()
                        only_place = (query.photo_place and not any((query.photo_tag, query.photo_person, query.photo_rating,
                                                                      query.photo_favorite, query.photo_concept, query.photo_album)))
                        if only_place and query.photo_place.casefold() in label:
                            allowed[identifier] = item
                        if allowed is None or identifier in allowed:
                            inferred_items[identifier] = estimated
                            for word in words:
                                if word in label:
                                    matched[word] = {*matched[word], identifier}
                            if only_place or any(word in label for word in words):
                                candidates.setdefault(identifier, item)
                except (OSError, sqlite3.Error):
                    pass
            if allowed is not None:
                candidates = {identifier: item for identifier, item in candidates.items() if identifier in allowed}
            # Album rows can refer to the other space and need a separate ID lookup there.
            for actual_space in spaces:
                scope = {identifier: item for identifier, item in candidates.items()
                         if (SHARED if item.get('owner_user_id') == 0 else space) == actual_space}
                if not scope or actual_space == SHARED and api.shared_permission() != 'management':
                    continue
                try:
                    enrich_photos(api, actual_space, scope)
                    candidates.update(scope)
                except UserCancelled:
                    raise
                except SearchError as error:
                    failures.append(error)
                    complete = False
            folders_by_space = {PERSONAL: {}, SHARED: {}}
            for identifier, item in candidates.items():
                if allowed is not None and identifier not in allowed:
                    continue
                actual_space = SHARED if space == PERSONAL and item.get('owner_user_id') == 0 else space
                if actual_space not in spaces or actual_space == SHARED and api.shared_permission() == 'none':
                    continue
                hit = to_hit(api, actual_space, item, folders_by_space[actual_space], username, use_filename_date)
                if hit is None or not all(identifier in matched[word] or word in hit.share_path.casefold()
                                          for word in words):
                    continue
                if hit.photo_taken and (start or end):
                    captured = date.fromisoformat(hit.photo_taken[:10])
                    if start and captured < start or end and captured > end:
                        continue
                if inventory is not None and infer is not None and hit.photo_coordinates is None:
                    estimate = inferred_items.get(identifier) if actual_space == space else None
                    named = filename_capture_date(hit.name, '')
                    if estimate is None and named is not None:
                        try:
                            estimate = inventory.inferred(actual_space, named, days=infer[0], share=infer[1])
                        except (OSError, sqlite3.Error):
                            pass
                    if estimate is not None:
                        label, coordinates = estimate
                        hit = replace(hit, photo_places=(SearchTexts.tr("%1 (estimated)").replace("%1", label),), photo_coordinates=coordinates,
                                      photo_place_inferred=True,
                                      metadata=(*hit.metadata, ('Place estimated',
                                                 SearchTexts.tr("%1 (date from filename)").replace("%1", label))))
                if labels := reasons.get(identifier):
                    hit = replace(hit,
                                  photo_concepts=tuple(dict.fromkeys(label[7:] for label in labels
                                                                     if label.startswith('Topic: '))),
                                  photo_albums=tuple(dict.fromkeys(label[7:] for label in labels if label.startswith('Album: '))),
                                  metadata=(*hit.metadata, ('Match reason in Photos', ', '.join(dict.fromkeys(labels)))))
                found.append(hit)
        except UserCancelled:
            raise
        except SearchError as error:
            failures.append(error)
            complete = False
    return tuple(found), complete, tuple(failures)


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
