"""Pure search state transitions, generation guards and RAM-only result identity."""

from dataclasses import dataclass, field
import secrets
from .nas_query import NasQuery, DraftNasQuery, ActiveNasQuery
from .result_filters import ResultFilters


@dataclass
class SearchResultCache:
    generation: int = 0
    rows: list = field(default_factory=list)
    identities: set = field(default_factory=set)
    paths: set = field(default_factory=set)
    row_positions: dict = field(default_factory=dict)

    def append(self, rows, generation, *, deduplicate=True):
        if generation != self.generation:
            return []
        accepted = []
        for hit, path in rows:
            identity = hit.result_key if hit.merged_identity else (hit.source, hit.file_identity)
            if deduplicate and identity in self.identities:
                continue
            self.identities.add(identity)
            self.paths.add((hit.source, hit.absolute_nas_path))
            self.row_positions.setdefault(hit.result_key, len(self.rows))
            self.rows.append((hit, path))
            accepted.append((hit, path))
        return accepted


class SearchCoordinator:
    def __init__(self):
        self.draft = DraftNasQuery()
        self.active = None
        self.filters = ResultFilters()
        self.cache = SearchResultCache()

    @property
    def dirty(self):
        return self.active is not None and self.draft.query != self.active.query

    def prepare(self, query):
        self.draft = DraftNasQuery(query)

    def set_filters(self, filters):
        if not isinstance(filters, ResultFilters):
            raise TypeError("ResultFilters required")
        self.filters = filters

    def execute(self):
        generation = self.cache.generation + 1
        self.active = ActiveNasQuery(self.draft.query, generation, secrets.token_hex(8))
        self.cache = SearchResultCache(generation)
        return self.active


def migrate_legacy(keyword, mode, filters, *, legacy_text=None):
    """Preserve old activation: metadata could apply to both layers; source set NAS mode."""
    from .filters import Filters

    old = Filters.from_dict(filters)
    local = ResultFilters.from_dict(
        {
            key: value
            for key, value in old.to_dict().items()
            if key in ResultFilters.__dataclass_fields__
        }
    )
    common = {
        key: getattr(old, key)
        for key in (
            "syntax",
            "content_all",
            "content_any",
            "content_none",
            "content_phrase",
            "extra_criteria",
        )
    }
    if old.server_filters:
        common.update(
            {
                key: getattr(old, key)
                for key in (
                    "kind",
                    "extensions",
                    "min_kb",
                    "max_kb",
                    "date_from",
                    "date_to",
                )
            }
        )
    query = NasQuery(
        text=keyword,
        legacy_text=legacy_text,
        mode=old.match_source if old.match_source in {"name", "content"} else mode,
        **common,
    )
    from .criteria_migration import unified

    return unified(query), local
