"""Local metadata filtering; deliberately has no NAS request serialization."""

from dataclasses import asdict, dataclass, replace
from hashlib import sha256
from .filters import Filters
from ..errors import ConfigurationError
from PySide6.QtCore import QObject


class ResultFiltersTexts(QObject):
    pass



OWNER_UNKNOWN = "\0"


def map_photo_id(hit):
    return sha256(repr((hit.result_key, hit.account_id)).encode()).hexdigest()[:24]


PHOTO_FACETS = {
    'photo_tags': 'Tags', 'photo_people': 'Personen', 'photo_places': 'Orte',
    'photo_concepts': 'Themen', 'photo_albums': 'Alben',
    'photo_camera': 'Kamera', 'photo_lens': 'Objektiv', 'photo_focal_length': 'Brennweite',
    'photo_exposure': 'Belichtungszeit', 'photo_aperture': 'Blende', 'photo_iso': 'ISO',
}


@dataclass(frozen=True)
class ResultFilters:
    kind: str = "all"
    extensions: str = ""
    share_prefix: str = ""
    name_all: str = ""
    name_any: str = ""
    name_none: str = ""
    min_bytes: int = 0
    max_bytes: int = 0
    min_kb: int = 0
    max_kb: int = 0
    date_from: str = ""
    date_to: str = ""
    local_only: bool = False
    match_source: str | tuple[str, ...] = "all"
    categories: tuple = ()
    availability: str = "all"
    share: str = ""
    created_from: str = ""
    created_to: str = ""
    text: str = ""
    shares: tuple = ()
    folders: tuple = ()
    excluded_folders: tuple = ()
    original_only: bool = False
    exclude_recycle: bool = True
    captured_from: str = ""
    captured_to: str = ""
    account_id: str | tuple[str, ...] = ""
    photos_only: bool = False
    photo_tag: str = ""
    photo_place: str = ""
    photo_person: str = ""
    photo_tags: tuple[str, ...] = ()
    photo_people: tuple[str, ...] = ()
    photo_places: tuple[str, ...] = ()
    photo_concepts: tuple[str, ...] = ()
    photo_albums: tuple[str, ...] = ()
    photo_camera: tuple[str, ...] = ()
    photo_lens: tuple[str, ...] = ()
    photo_focal_length: tuple[str, ...] = ()
    photo_exposure: tuple[str, ...] = ()
    photo_aperture: tuple[str, ...] = ()
    photo_iso: tuple[str, ...] = ()
    map_bounds: tuple[float, ...] = ()
    map_group: tuple[str, ...] = ()
    photo_without_location: bool = False
    owners: tuple[str, ...] = ()
    drive_labels: tuple[str, ...] = ()

    def __post_init__(self):
        for prefix in ('min','max'):
            value=getattr(self,prefix+'_bytes') or getattr(self,prefix+'_kb')*1024
            if type(value) is not int or not 0<=value<=10**15:raise ConfigurationError(lambda: ResultFiltersTexts.tr("Invalid size filter."))
            object.__setattr__(self,prefix+'_bytes',value)
            object.__setattr__(self,prefix+'_kb',0)
        from datetime import date
        try:
            for value in (self.captured_from,self.captured_to):
                if value:date.fromisoformat(value)
        except (TypeError,ValueError):raise ConfigurationError(lambda: ResultFiltersTexts.tr("Invalid capture date.")) from None
        if type(self.exclude_recycle) is not bool:
            raise ConfigurationError(lambda: ResultFiltersTexts.tr("Invalid recycle bin filter."))
        if type(self.local_only) is not bool:
            raise ConfigurationError(lambda: ResultFiltersTexts.tr("Invalid availability."))
        from ..storage_status import normalize_availability
        object.__setattr__(self,'availability',normalize_availability(self.availability,self.local_only))
        object.__setattr__(self,'local_only',False)
        object.__setattr__(self, "categories", tuple(self.categories))
        object.__setattr__(self, "shares", tuple(self.shares))
        object.__setattr__(self, "folders", tuple(self.folders))
        object.__setattr__(self,"excluded_folders",tuple(self.excluded_folders))
        if len(self.folders)+len(self.excluded_folders) > 100 or any(
            not isinstance(path, str) or not path.startswith("/") or len(path) > 2048
            for path in (*self.folders,*self.excluded_folders)
        ):
            raise ConfigurationError(lambda: ResultFiltersTexts.tr("Invalid local folder filter."))
        accounts = (self.account_id,) if isinstance(self.account_id, str) and self.account_id else (
            () if self.account_id == '' else self.account_id)
        if not isinstance(accounts, (tuple, list)) or len(accounts) > 100 or any(
                not isinstance(value, str) or not value or len(value) > 128 for value in accounts):
            raise ConfigurationError(lambda: ResultFiltersTexts.tr("Invalid account filter."))
        accounts = tuple(dict.fromkeys(accounts))
        object.__setattr__(self, '_account_ids', frozenset(accounts))
        object.__setattr__(self, 'account_id', accounts if len(accounts) > 1 else next(iter(accounts), ''))
        if (
            not isinstance(self.text, str)
            or len(self.text) > 1024
            or type(self.original_only) is not bool
            or len(self.shares) > 100
            or any(not isinstance(s, str) or len(s) > 512 for s in self.shares)
            or type(self.photos_only) is not bool
            or any(not isinstance(value, str) or len(value) > 512
                   for value in (self.photo_tag, self.photo_place, self.photo_person))
        ):
            raise ConfigurationError(lambda: ResultFiltersTexts.tr("Invalid result filter."))
        sources = self.match_source
        if isinstance(sources, (list, tuple)):
            if any(not isinstance(value, str) or value not in {'name', 'content', 'both', 'unknown'}
                   for value in sources):
                raise ConfigurationError(lambda: ResultFiltersTexts.tr("Invalid result source."))
            sources = tuple(dict.fromkeys(sources))
            object.__setattr__(self, 'match_source', sources if len(sources) > 1 else next(iter(sources), 'all'))
        object.__setattr__(
            self,
            "_legacy",
            Filters.from_dict(
                {
                    key: ("all" if key == "match_source" and isinstance(self.match_source, tuple) else getattr(self, key))
                    for key in Filters.__dataclass_fields__
                    if key in self.__dataclass_fields__
                }
            ),
        )

        from string import hexdigits

        if not isinstance(self.map_group, (list, tuple)) or len(self.map_group) > 100_000 or any(
                not isinstance(key, str) or len(key) != 24 or any(char not in hexdigits for char in key)
                for key in self.map_group):
            raise ConfigurationError(lambda: ResultFiltersTexts.tr("Invalid map group."))
        object.__setattr__(self, 'map_group', tuple(dict.fromkeys(self.map_group)))
        object.__setattr__(self, '_map_group', frozenset(self.map_group))
        bounds = self.map_bounds
        if bounds:
            from math import isfinite
            if not isinstance(bounds, (list, tuple)) or len(bounds) != 4 or any(
                    type(value) not in (int, float) or not isfinite(value) for value in bounds):
                raise ConfigurationError(lambda: ResultFiltersTexts.tr("Invalid map area."))
            south, west, north, east = bounds
            if not -90 <= south <= north <= 90 or west > east:
                raise ConfigurationError(lambda: ResultFiltersTexts.tr("Invalid map area."))
            object.__setattr__(self, 'map_bounds', tuple(bounds))

        for field in (*PHOTO_FACETS, "owners", "drive_labels"):
            values = getattr(self, field)
            maximum = 100_000 if field in PHOTO_FACETS else 100
            if not isinstance(values, (list, tuple)) or len(values) > maximum or any(
                    not isinstance(value, str) or not value or len(value) > 512 for value in values):
                raise ConfigurationError(lambda: ResultFiltersTexts.tr("Invalid result filter."))
            object.__setattr__(self, field, tuple(dict.fromkeys(values)))
        object.__setattr__(self, '_owners', frozenset(self.owners))
        object.__setattr__(self, '_drive_labels', frozenset(self.drive_labels))
        object.__setattr__(self, '_photo_facets', tuple((key, set(getattr(self, key))) for key in PHOTO_FACETS
                                                       if getattr(self, key)))

        metadata_filters=replace(self._legacy,categories=(),extensions='',availability='all')
        object.__setattr__(self,'_metadata_filters',metadata_filters)
        object.__setattr__(self,'_metadata_empty',metadata_filters==Filters())
        object.__setattr__(self,'_type_endings',frozenset(ext.strip().lstrip('.').casefold() for ext in self.extensions.split(',') if ext.strip()))
        object.__setattr__(self,'_legacy_empty',self._legacy==Filters())
        object.__setattr__(self,'_text_terms',tuple(self.text.casefold().split()))
        object.__setattr__(self, '_photo_terms', tuple(
            (key, value.casefold()) for key, value in (
                ('photo_tags', self.photo_tag), ('photo_places', self.photo_place),
                ('photo_people', self.photo_person),
            ) if value
        ))
        object.__setattr__(self,'_fast_match',self._metadata_empty and not (self.min_bytes or self.max_bytes or self.categories or self._type_endings or self.shares or self.folders or self.excluded_folders or self._text_terms or self.original_only or self.captured_from or self.captured_to))

    def adapter(self):
        return self._legacy

    def matches(self, hit, path, *, availability_matches=None):
        if isinstance(self.match_source, tuple):
            sources = {hit.match_source, 'name', 'content'} if hit.match_source == 'both' else {hit.match_source}
            if sources.isdisjoint(self.match_source):
                return False
        if self._account_ids and hit.account_id not in self._account_ids and not any(
                identifier in self._account_ids for identifier, _, _ in hit.visible_accounts):
            return False
        if self._owners and (hit.result_owner[:512] or OWNER_UNKNOWN) not in self._owners:
            return False
        if self._drive_labels and (hit.source != 'drive' or not self._drive_labels.intersection(hit.labels)):
            return False
        if self.photos_only and not hit.from_photos:
            return False
        for field, requested in self._photo_terms:
            if not any(requested in value.casefold() for value in getattr(hit, field)):
                return False
        if any(not selected.intersection(getattr(hit, field)) for field, selected in self._photo_facets):
            return False
        if self.photo_without_location and not unlocated_photo(hit):
            return False
        if self._map_group and (not hit.photo_coordinates or map_photo_id(hit) not in self._map_group):
            return False
        if self.map_bounds:
            if not hit.photo_coordinates:
                return False
            south, west, north, east = self.map_bounds
            latitude, longitude = hit.photo_coordinates
            if not south <= latitude <= north or (longitude - west) % 360 > east - west:
                return False
        if self.availability != 'all':
            if availability_matches is None:
                from ..storage_status import matches_availability
                availability_matches = matches_availability(self.availability, hit, path)
            if not availability_matches:
                return False
        if self.min_bytes or self.max_bytes:
            if hit.size is None:return False
            if self.min_bytes and hit.size<self.min_bytes or self.max_bytes and hit.size>self.max_bytes:return False
        if self.exclude_recycle and is_recycle(hit):
            return False
        if self._fast_match:return True
        if any(hit.share_path==prefix or hit.share_path.startswith(prefix.rstrip("/")+"/") for prefix in self.excluded_folders):return False
        if self.original_only and getattr(hit, "variant_index", 0) > 0:
            return False
        if (self.shares or self.folders) and not (
            hit.share_path.split("/")[1:2] in [[share] for share in self.shares]
            or any(
                hit.share_path == prefix
                or hit.share_path.startswith(prefix.rstrip("/") + "/")
                for prefix in self.folders
            )
        ):
            return False
        if self._text_terms:
            haystack=" ".join((hit.name,hit.share_path,*(value for key,value in hit.metadata),
                               *hit.photo_tags,*hit.photo_places,*hit.photo_people)).casefold()
            if any(term not in haystack for term in self._text_terms):return False
        # Legacy saved categories and explicit extensions form one OR section.
        from .facets import category
        endings=self._type_endings
        if (self.categories or endings) and not (category(hit) in self.categories or (not hit.is_dir and hit.extension.lstrip('.').casefold() in endings)):
            return False
        if self.captured_from or self.captured_to:
            from .filters import modified_datetime
            captured=modified_datetime(dict(hit.metadata).get('Aufgenommen',''))
            if not captured:return False
            day=captured.astimezone().date().isoformat() if captured.tzinfo else captured.date().isoformat()
            if self.captured_from and day<self.captured_from or self.captured_to and day>self.captured_to:return False
        return self._metadata_empty or self._metadata_filters.matches(hit,path)

    def without(self, dimension):
        groups = {
            "categories": ("categories", "extensions", "kind"),
            "extensions": ("categories", "extensions", "kind"),
            "shares": ("shares", "share", "share_prefix", "folders", "excluded_folders"),
        }
        return replace(
            self,
            **{
                key: getattr(ResultFilters(), key)
                for key in groups.get(dimension, (dimension,))
            },
        )

    def to_dict(self, *, save=False):
        values = asdict(self)
        values.pop("min_kb");values.pop("max_kb")
        if not self.account_id:
            values.pop("account_id")
        for key in ('photos_only', 'photo_tag', 'photo_place', 'photo_person', 'map_bounds', 'map_group', 'photo_without_location', 'owners', 'drive_labels', *PHOTO_FACETS):
            if not values[key]:
                values.pop(key)
        if save:
            values.pop('map_group', None)
        values["categories"] = list(self.categories)
        values["shares"] = list(self.shares)
        return values

    @classmethod
    def from_dict(cls, values):
        if not isinstance(values, dict) or set(values) - set(cls.__dataclass_fields__):
            raise ConfigurationError(lambda: ResultFiltersTexts.tr("Invalid result filters."))
        try:
            return cls(**values)
        except (TypeError, ValueError):
            raise ConfigurationError(lambda: ResultFiltersTexts.tr("Invalid result filters.")) from None


def is_recycle(hit):
    return "#recycle" in hit.share_path.casefold().split("/")


def unlocated_photo(hit):
    from ..photos.api import MEDIA_EXTENSIONS

    return (not hit.is_dir and hit.name.rpartition('.')[2].casefold() in MEDIA_EXTENSIONS
            and not hit.photo_coordinates and not hit.photo_place_inferred)
