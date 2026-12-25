"""Local metadata filtering; deliberately has no NAS request serialization."""

from dataclasses import asdict, dataclass, replace
from datetime import date
from hashlib import sha256
from math import isfinite
from string import hexdigits

from .facets import category
from .filters import Filters, in_period, is_below
from ..errors import ConfigurationError
from PySide6.QtCore import QObject


class ResultFiltersTexts(QObject):
    pass


OWNER_UNKNOWN = "\0"


def map_photo_id(hit):
    return sha256(repr((hit.result_key, hit.account_id)).encode()).hexdigest()[:24]


PHOTO_FACETS = (
    'photo_tags', 'photo_people', 'photo_places', 'photo_concepts', 'photo_albums',
    'photo_camera', 'photo_lens', 'photo_focal_length', 'photo_exposure', 'photo_aperture', 'photo_iso',
)


def _unique_texts(values, *, count, length):
    """The values without repetitions, or None unless they are a list of non-empty short texts."""
    if not isinstance(values, (list, tuple)) or len(values) > count or any(
            not isinstance(value, str) or not value or len(value) > length for value in values):
        return None
    return tuple(dict.fromkeys(values))


@dataclass(frozen=True)
class ResultFilters:
    """Conditions on loaded results. The normalized values and everything ``matches`` needs per result
    are prepared once when the filters are created."""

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
        self._normalize_sizes()
        self._check_capture_dates()
        self._normalize_availability()
        self._normalize_locations()
        self._normalize_accounts()
        self._check_simple_values()
        self._normalize_sources()
        self._prepare_metadata_filters()
        self._normalize_map()
        self._normalize_selections()
        self._prepare_matching()

    def _set(self, **values):
        for name, value in values.items():
            object.__setattr__(self, name, value)

    def _normalize_sizes(self):
        """Older saved filters use KiB; both units become bytes."""
        for limit in ("min", "max"):
            value = getattr(self, limit + "_bytes") or getattr(self, limit + "_kb") * 1024
            if type(value) is not int or not 0 <= value <= 10**15:
                raise ConfigurationError(lambda: ResultFiltersTexts.tr("Invalid size filter."))
            self._set(**{limit + "_bytes": value, limit + "_kb": 0})

    def _check_capture_dates(self):
        try:
            for value in (self.captured_from, self.captured_to):
                if value:
                    date.fromisoformat(value)
        except (TypeError, ValueError):
            raise ConfigurationError(lambda: ResultFiltersTexts.tr("Invalid capture date.")) from None

    def _normalize_availability(self):
        from ..storage_status import normalize_availability

        if type(self.exclude_recycle) is not bool:
            raise ConfigurationError(lambda: ResultFiltersTexts.tr("Invalid recycle bin filter."))
        if type(self.local_only) is not bool:
            raise ConfigurationError(lambda: ResultFiltersTexts.tr("Invalid availability."))
        self._set(availability=normalize_availability(self.availability, self.local_only), local_only=False)

    def _normalize_locations(self):
        self._set(categories=tuple(self.categories), shares=tuple(self.shares),
                  folders=tuple(self.folders), excluded_folders=tuple(self.excluded_folders))
        folders = self.folders + self.excluded_folders
        if len(folders) > 100 or any(
            not isinstance(path, str) or not path.startswith("/") or len(path) > 2048
            for path in folders
        ):
            raise ConfigurationError(lambda: ResultFiltersTexts.tr("Invalid local folder filter."))

    def _normalize_accounts(self):
        """One account is stored as text, several as a tuple."""
        accounts = self.account_id
        if isinstance(accounts, str):
            accounts = (accounts,) if accounts else ()
        accounts = _unique_texts(accounts, count=100, length=128)
        if accounts is None:
            raise ConfigurationError(lambda: ResultFiltersTexts.tr("Invalid account filter."))
        self._set(_account_ids=frozenset(accounts),
                  account_id=accounts if len(accounts) > 1 else next(iter(accounts), ""))

    def _check_simple_values(self):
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

    def _normalize_sources(self):
        """One source is stored as text, several as a tuple; none means all."""
        sources = self.match_source
        if not isinstance(sources, (list, tuple)):
            return  # The metadata filters check a single source.
        if any(not isinstance(value, str) or value not in {"name", "content", "both", "unknown"}
               for value in sources):
            raise ConfigurationError(lambda: ResultFiltersTexts.tr("Invalid result source."))
        sources = tuple(dict.fromkeys(sources))
        self._set(match_source=sources if len(sources) > 1 else next(iter(sources), "all"))

    def _prepare_metadata_filters(self):
        """Check the values shared with ``Filters``; keep those that are not matched here."""
        values = {key: getattr(self, key) for key in Filters.__dataclass_fields__ if key in self.__dataclass_fields__}
        if isinstance(self.match_source, tuple):
            values["match_source"] = "all"
        filters = replace(Filters.from_dict(values), categories=(), extensions="", availability="all")
        self._set(_metadata_filters=None if filters == Filters() else filters)

    def _normalize_map(self):
        if not isinstance(self.map_group, (list, tuple)) or len(self.map_group) > 100_000 or any(
                not isinstance(key, str) or len(key) != 24 or any(char not in hexdigits for char in key)
                for key in self.map_group):
            raise ConfigurationError(lambda: ResultFiltersTexts.tr("Invalid map group."))
        self._set(map_group=tuple(dict.fromkeys(self.map_group)), _map_group=frozenset(self.map_group))
        bounds = self.map_bounds
        if not bounds:
            return
        if not isinstance(bounds, (list, tuple)) or len(bounds) != 4 or any(
                type(value) not in (int, float) or not isfinite(value) for value in bounds):
            raise ConfigurationError(lambda: ResultFiltersTexts.tr("Invalid map area."))
        south, west, north, east = bounds
        if not -90 <= south <= north <= 90 or west > east:
            raise ConfigurationError(lambda: ResultFiltersTexts.tr("Invalid map area."))
        self._set(map_bounds=tuple(bounds))

    def _normalize_selections(self):
        for field in (*PHOTO_FACETS, "owners", "drive_labels"):
            count = 100_000 if field in PHOTO_FACETS else 100
            values = _unique_texts(getattr(self, field), count=count, length=512)
            if values is None:
                raise ConfigurationError(lambda: ResultFiltersTexts.tr("Invalid result filter."))
            self._set(**{field: values})

    def _prepare_matching(self):
        self._set(
            _owners=frozenset(self.owners),
            _drive_labels=frozenset(self.drive_labels),
            _photo_selections=tuple((key, set(getattr(self, key))) for key in PHOTO_FACETS if getattr(self, key)),
            _photo_terms=tuple((key, value.casefold()) for key, value in (
                ("photo_tags", self.photo_tag), ("photo_places", self.photo_place), ("photo_people", self.photo_person),
            ) if value),
            _type_endings=frozenset(
                ext.strip().lstrip(".").casefold() for ext in self.extensions.split(",") if ext.strip()),
            _text_terms=tuple(self.text.casefold().split()),
        )
        self._set(_rules=tuple(rule for active, rule in (
            (isinstance(self.match_source, tuple), ResultFilters._matches_source),
            (self._account_ids, ResultFilters._matches_account),
            (self._owners, ResultFilters._matches_owner),
            (self._drive_labels, ResultFilters._matches_label),
            (self.photos_only or self._photo_terms or self._photo_selections, ResultFilters._matches_photo),
            (self.photo_without_location, ResultFilters._matches_unlocated),
            (self._map_group or self.map_bounds, ResultFilters._matches_map),
            (self.min_bytes or self.max_bytes, ResultFilters._matches_size),
            (self.excluded_folders or self.shares or self.folders, ResultFilters._matches_location),
            (self.original_only, ResultFilters._matches_original),
            (self._text_terms, ResultFilters._matches_text),
            (self.categories or self._type_endings, ResultFilters._matches_type),
            (self.captured_from or self.captured_to, ResultFilters._matches_capture_date),
        ) if active))

    def matches(self, hit, path, *, availability_matches=None):
        for rule in self._rules:
            if not rule(self, hit):
                return False
        if self.exclude_recycle and is_recycle(hit):
            return False
        if self.availability != "all":
            if availability_matches is None:
                from ..storage_status import matches_availability
                availability_matches = matches_availability(self.availability, hit, path)
            if not availability_matches:
                return False
        return self._metadata_filters is None or self._metadata_filters.matches(hit, path)

    # One rule per dimension; ``_rules`` holds those that are set.
    def _matches_source(self, hit):
        sources = {"both", "name", "content"} if hit.match_source == "both" else {hit.match_source}
        return not sources.isdisjoint(self.match_source)

    def _matches_account(self, hit):
        return hit.account_id in self._account_ids or any(
            identifier in self._account_ids for identifier, _, _ in hit.visible_accounts)

    def _matches_owner(self, hit):
        return (hit.result_owner[:512] or OWNER_UNKNOWN) in self._owners

    def _matches_label(self, hit):
        return hit.source == "drive" and not self._drive_labels.isdisjoint(hit.labels)

    def _matches_photo(self, hit):
        if self.photos_only and not hit.from_photos:
            return False
        for field, term in self._photo_terms:
            if not any(term in value.casefold() for value in getattr(hit, field)):
                return False
        return all(not selected.isdisjoint(getattr(hit, field)) for field, selected in self._photo_selections)

    def _matches_unlocated(self, hit):
        return unlocated_photo(hit)

    def _matches_map(self, hit):
        if not hit.photo_coordinates or self._map_group and map_photo_id(hit) not in self._map_group:
            return False
        if not self.map_bounds:
            return True
        south, west, north, east = self.map_bounds
        latitude, longitude = hit.photo_coordinates
        return south <= latitude <= north and (longitude - west) % 360 <= east - west

    def _matches_size(self, hit):
        return (hit.size is not None and hit.size >= self.min_bytes
                and (not self.max_bytes or hit.size <= self.max_bytes))

    def _matches_location(self, hit):
        """Shares and folders are alternatives; an excluded folder always wins."""
        path = hit.share_path
        if any(is_below(path, folder) for folder in self.excluded_folders):
            return False
        if not self.shares and not self.folders:
            return True
        parts = path.split("/", 2)
        return (len(parts) > 1 and parts[1] in self.shares
                or any(is_below(path, folder) for folder in self.folders))

    def _matches_original(self, hit):
        return hit.variant_index <= 0

    def _matches_text(self, hit):
        haystack = " ".join((hit.name, hit.share_path, *(value for _, value in hit.metadata),
                             *hit.photo_tags, *hit.photo_places, *hit.photo_people)).casefold()
        return all(term in haystack for term in self._text_terms)

    def _matches_type(self, hit):
        """Categories and explicit extensions are alternatives."""
        return (category(hit) in self.categories
                or not hit.is_dir and hit.extension.lstrip(".").casefold() in self._type_endings)

    def _matches_capture_date(self, hit):
        return in_period(dict(hit.metadata).get("Taken", ""), self.captured_from, self.captured_to)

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
