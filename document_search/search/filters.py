"""NAS search conditions and filters for cached metadata; no additional index."""

from dataclasses import asdict, dataclass
from datetime import datetime, date, time, timedelta
from .query import compile_query, literal, native_keyword
from .criteria import compile_criteria
from .facets import CATEGORIES, category

from ..errors import ConfigurationError
from PySide6.QtCore import QObject


class FiltersErrorTexts(QObject):
    pass



def modified_datetime(value):
    try:
        return (
            datetime.fromtimestamp(float(value))
            if str(value).replace(".", "", 1).isdigit()
            else datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        )
    except (ValueError, OverflowError, OSError):
        return None


@dataclass(frozen=True)
class Filters:
    kind: str = "all"
    extensions: str = ""
    share_prefix: str = ""
    name_all: str = ""
    name_any: str = ""
    name_none: str = ""
    min_kb: int = 0
    max_kb: int = 0
    date_from: str = ""
    date_to: str = ""
    local_only: bool = False
    syntax: str = "simple"
    content_all: str = ""
    content_any: str = ""
    content_none: str = ""
    content_phrase: str = ""
    server_filters: bool = False
    match_source: str = "all"
    extra_criteria: tuple = ()
    categories: tuple = ()
    availability: str = "all"
    share: str = ""
    created_from: str = ""
    created_to: str = ""

    def __post_init__(self):
        from ..storage_status import normalize_availability
        object.__setattr__(self,'availability',normalize_availability(self.availability,self.local_only))
        object.__setattr__(self,'local_only',False)

    @classmethod
    def from_dict(cls, values):
        if not isinstance(values, dict) or set(values) - set(cls.__dataclass_fields__):
            raise ConfigurationError(lambda: FiltersErrorTexts.tr("Invalid search filters."))
        result = cls(**values)
        if not isinstance(result.kind, str) or result.kind not in {
            "all",
            "files",
            "directories",
        }:
            raise ConfigurationError(lambda: FiltersErrorTexts.tr("Invalid result type."))
        for key in (
            "extensions",
            "share_prefix",
            "name_all",
            "name_any",
            "name_none",
            "date_from",
            "date_to",
            "content_all",
            "content_any",
            "content_none",
            "content_phrase",
            "share",
            "created_from",
            "created_to",
        ):
            if (
                not isinstance(getattr(result, key), str)
                or len(getattr(result, key)) > 1024
            ):
                raise ConfigurationError(lambda: FiltersErrorTexts.tr("Invalid text in search filters."))
        if (
            any(
                type(getattr(result, key)) is not int
                or not 0 <= getattr(result, key) <= 1000000000
                for key in ("min_kb", "max_kb")
            )
            or type(result.local_only) is not bool
            or type(result.server_filters) is not bool
        ):
            raise ConfigurationError(lambda: FiltersErrorTexts.tr("Invalid size filters."))
        try:
            for value in (
                result.date_from,
                result.date_to,
                result.created_from,
                result.created_to,
            ):
                if value:
                    date.fromisoformat(value)
        except ValueError:
            raise ConfigurationError(lambda: FiltersErrorTexts.tr("Invalid date filter.")) from None
        if result.syntax not in {"simple", "boolean"}:
            raise ConfigurationError(lambda: FiltersErrorTexts.tr("Invalid search syntax."))
        if result.match_source not in {"all", "name", "content", "both", "unknown"}:
            raise ConfigurationError(lambda: FiltersErrorTexts.tr("Invalid result source."))
        if (
            not isinstance(result.extra_criteria, (tuple, list))
            or len(result.extra_criteria) > 64
        ):
            raise ConfigurationError(
                lambda: FiltersErrorTexts.tr("Use at most 64 additional search filters.")
            )
        if not isinstance(result.categories, (list, tuple)) or any(
            not isinstance(key, str) or key not in CATEGORIES
            for key in result.categories
        ):
            raise ConfigurationError(lambda: FiltersErrorTexts.tr("Invalid file type categories."))
        result.criteria()
        return result

    def to_dict(self):
        values = asdict(self)
        values["extra_criteria"] = list(values["extra_criteria"])
        values["categories"] = list(values["categories"])
        return values

    def criteria(self):
        """Field/value Lucene clauses observed in official Synology Finder.js."""
        clauses = []
        terms = []
        for text, operator in ((self.content_all, "&&"), (self.content_any, "||")):
            if text.strip():
                atoms = [literal(term) for term in text.split()]
                terms.append("(" + f" {operator} ".join(atoms) + ")")
        if self.content_none.strip():
            terms.extend("!" + literal(term) for term in self.content_none.split())
        if self.content_phrase.strip():
            terms.append(literal(self.content_phrase.strip(), phrase=True))
        if terms:
            clauses.append({"field": "SYNOMDTextContent", "value": " && ".join(terms)})
        if self.server_filters:
            if self.kind != "all":
                clauses.append(
                    {
                        "field": "SYNOMDIsDir",
                        "value": "N" if self.kind == "files" else "Y",
                    }
                )
            extensions = [
                literal(value.strip().lstrip(".").lower())
                for value in self.extensions.split(",")
                if value.strip()
            ]
            if extensions:
                clauses.append(
                    {"field": "SYNOMDExtension", "value": " OR ".join(extensions)}
                )
            if self.min_kb or self.max_kb:
                if self.max_kb and self.min_kb > self.max_kb:
                    raise ConfigurationError(
                        lambda: FiltersErrorTexts.tr("The minimum file size is above the maximum.")
                    )
                clauses.append(
                    {
                        "field": "SYNOMDFSSize",
                        "value": f"[{self.min_kb * 1024} TO {self.max_kb * 1024 if self.max_kb else '*'}]",
                    }
                )
            if self.date_from or self.date_to:
                if self.date_from and self.date_to and self.date_from > self.date_to:
                    raise ConfigurationError(
                        lambda: FiltersErrorTexts.tr("The start date is after the end date.")
                    )
                start = (
                    int(
                        datetime.combine(
                            date.fromisoformat(self.date_from), time.min
                        ).timestamp()
                    )
                    if self.date_from
                    else 0
                )
                end = (
                    int(
                        datetime.combine(
                            date.fromisoformat(self.date_to) + timedelta(days=1),
                            time.min,
                        ).timestamp()
                    )
                    - 1
                    if self.date_to
                    else 2147483647
                )
                clauses.append(
                    {
                        "field": "SYNOMDContentModificationDate",
                        "value": f"[{start} TO {end}]",
                    }
                )
        return compile_criteria(self.extra_criteria, prefix=clauses)

    def keyword(self, text):
        return compile_query(text, preserve_groups=True) if self.syntax == "boolean" else native_keyword(text)

    def matches(self, hit, path):
        if self.categories and category(hit) not in self.categories:
            return False
        from ..storage_status import matches_availability
        if not matches_availability(self.availability,hit,path):return False
        if self.share and hit.share_path.split("/")[1:2] != [self.share]:
            return False
        if self.created_from or self.created_to:
            value = next(
                (value for label, value in hit.metadata if label == "Erstellt"), ""
            )
            created = modified_datetime(value)
            if not created:
                return False
            day = (
                created.astimezone().date().isoformat()
                if created.tzinfo
                else created.date().isoformat()
            )
            if (
                self.created_from
                and day < self.created_from
                or self.created_to
                and day > self.created_to
            ):
                return False

        if self.match_source == "name" and hit.match_source not in {"name", "both"}:
            return False
        if self.match_source == "content" and hit.match_source not in {
            "content",
            "both",
        }:
            return False
        if (
            self.match_source in {"both", "unknown"}
            and hit.match_source != self.match_source
        ):
            return False
        if (self.kind == "files" and hit.is_dir) or (
            self.kind == "directories" and not hit.is_dir
        ):
            return False
        extensions = {
            v.strip().casefold().lstrip(".")
            for v in self.extensions.split(",")
            if v.strip()
        }
        if extensions and (
            hit.is_dir or hit.extension.casefold().lstrip(".") not in extensions
        ):
            return False
        prefix = self.share_prefix.strip().rstrip("/")
        if (
            prefix
            and hit.share_path != prefix
            and not hit.share_path.startswith(prefix + "/")
        ):
            return False
        name = hit.name.casefold()
        if any(word not in name for word in self.name_all.casefold().split()):
            return False
        if self.name_any.strip() and not any(
            word in name for word in self.name_any.casefold().split()
        ):
            return False
        if any(word in name for word in self.name_none.casefold().split()):
            return False
        if (self.min_kb or self.max_kb) and hit.size is None:
            return False
        if self.min_kb and hit.size < self.min_kb * 1024:
            return False
        if self.max_kb and hit.size > self.max_kb * 1024:
            return False
        if self.date_from or self.date_to:
            modified = modified_datetime(hit.modified)
            if modified is None:
                return False
            day = (
                modified.astimezone().date().isoformat()
                if modified.tzinfo
                else modified.date().isoformat()
            )
            if (
                self.date_from
                and day < self.date_from
                or self.date_to
                and day > self.date_to
            ):
                return False
        return True
