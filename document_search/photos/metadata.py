"""Read the Photos-specific fields used by the details pane and result filters."""

from PySide6.QtCore import QObject
from dataclasses import dataclass

PLACE_SEPARATOR = ' · '


def text(value):
    return value.strip()[:4096] if isinstance(value, str) else ''


def names(value):
    if not isinstance(value, list):
        return ()
    return tuple(dict.fromkeys(name for item in value[:1000]
                               if isinstance(item, dict)
                               and (name := text(item.get('name') or item.get('display_name')))))


class PhotoMetadataTexts(QObject):
    pass


@dataclass(frozen=True)
class PhotoMetadata:
    tags: tuple[str, ...] = ()
    places: tuple[str, ...] = ()
    people: tuple[str, ...] = ()
    camera: str = ''
    lens: str = ''
    rating: int | None = None
    description: str = ''
    coordinates: tuple[float, float] | None = None
    favorite: bool | None = None
    albums: tuple[str, ...] = ()
    exif: tuple[tuple[str, str], ...] = ()
    inferred_place: str = ''
    address_path: tuple[str, ...] = ()

    def rows(self):
        values = (
            ('Tags', ', '.join(self.tags)), ('Ort', ', '.join(self.places)),
            ('Kamera', self.camera), ('Objektiv', self.lens), ('Personen', ', '.join(self.people)),
            ('Bewertung', str(self.rating) if self.rating is not None else ''),
            ('Beschreibung', self.description),
            ('In Alben', ', '.join(self.albums)), ('Vermuteter Ort', self.inferred_place), *self.exif,
            ('Favorit', PhotoMetadataTexts.tr("Yes") if self.favorite else PhotoMetadataTexts.tr("No") if self.favorite is not None else ''),
        )
        return tuple((label, value) for label, value in values if value)


def from_item(item):
    additional = item.get('additional')
    if not isinstance(additional, dict):
        return PhotoMetadata()
    exif = additional.get('exif')
    exif = exif if isinstance(exif, dict) else {}
    address = additional.get('address')
    address = address if isinstance(address, dict) else {}
    places = tuple(dict.fromkeys(value for part in (
        'route', 'landmark', 'village', 'town', 'district', 'city', 'county', 'state', 'country',
    ) if (value := text(address.get(part)))))
    rating = additional.get('rating')
    favorite = additional.get('favorite')
    gps = additional.get('gps')
    coordinates = None
    if isinstance(gps, dict):
        lat, lon = gps.get('latitude'), gps.get('longitude')
        if (type(lat) in (int, float) and type(lon) in (int, float)
                and -90 <= lat <= 90 and -180 <= lon <= 180):
            coordinates = lat, lon
    metrics = []
    for key, label in (('focal_length', 'Brennweite'), ('exposure_time', 'Belichtungszeit'),
                       ('aperture', 'Blende'), ('iso', 'ISO')):
        value = exif.get(key)
        if isinstance(value, str) and value or type(value) in (int, float):
            metrics.append((label, str(value)[:128]))
    path = tuple(value for key in ('country', 'state', 'county', 'city', 'town', 'district')
                 if (value := text(address.get(key))))
    return PhotoMetadata(names(additional.get('tag')), places, names(additional.get('person')),
                         text(exif.get('camera')), text(exif.get('lens')),
                         rating if type(rating) is int and 0 <= rating <= 5 else None,
                         text(additional.get('description')), coordinates,
                         favorite if isinstance(favorite, bool) else None, exif=tuple(metrics), address_path=path)


def address_facets(metadata):
    path = metadata.address_path
    return tuple(PLACE_SEPARATOR.join(path[:index]) for index in range(1, len(path) + 1)) or metadata.places


def filename_capture_date(name, capture):
    from datetime import date
    import re

    match = re.search(r'(?:IMG|VID)-(\d{4})(\d{2})(\d{2})-WA\d+|'
                      r'WhatsApp (?:Image|Bild) (\d{4})-(\d{2})-(\d{2})', name, re.I)
    if not match:
        return None
    try:
        named = date(*(int(part) for part in (match.groups()[:3] if match[1] else match.groups()[3:])))
        recorded = date.fromisoformat(capture[:10]) if capture else None
    except ValueError:
        return None
    return named if recorded is None or abs((named - recorded).days) > 1 else None


def paired_photo_indices(rows):
    from posixpath import splitext

    groups = {}
    for index, (hit, _) in enumerate(rows):
        extension = hit.extension.lower()
        if not hit.photo_taken or extension not in {'jpg', 'jpeg', 'dng'}:
            continue
        stem = splitext(hit.merged_identity or hit.absolute_nas_path)[0]
        key = (stem, hit.photo_taken[:10])
        groups.setdefault(key, []).append((index, extension == 'dng'))
    paired = {}
    for group in groups.values():
        primary = next((index for index, raw in group if not raw), None)
        if primary is not None:
            paired.update((index, primary) for index, raw in group if raw)
    return paired
