"""Named searches in local AppData; only user-selected query and filter values."""

import json
from pathlib import Path

from ..errors import ConfigurationError
from ..local_files import keep_original, replace_text
from ..search.expression_migration import EXPRESSION_VERSION, backup_expression_file, migrate_query
from ..search.filters import Filters
from PySide6.QtCore import QObject


class SavedSearchesTexts(QObject):
    pass



def _entries(content):
    """The searches of the file and whether their expressions already have the present form."""
    values = json.loads(content.decode('utf-8'))
    versioned = isinstance(values, dict) and type(values.get('expression_version')) is int
    if versioned:
        if set(values) != {'expression_version', 'searches'} or values['expression_version'] != EXPRESSION_VERSION:
            raise ValueError
        values = values['searches']
    elif len(content) > 512000:
        raise ValueError
    if not isinstance(values, dict) or len(values) > 100:
        raise ValueError
    return values, versioned


def _has_condition(query):
    return bool(query.text.strip() or query.criteria() or query.labels or query.has_photo_filters)


def _check_metadata(metadata):
    if not isinstance(metadata, dict):
        raise ValueError
    keys = set(metadata)
    if keys - {'last_used_at', 'hit_count', 'used_count'} or not {'last_used_at', 'hit_count'} <= keys:
        raise ValueError
    used, hits = metadata['last_used_at'], metadata['hit_count']
    if not isinstance(used, str) or len(used) > 50 or hits is not None and (type(hits) is not int or hits < 0):
        raise ValueError


def _check_entry(entry, *, convert):
    """Check a search and convert its expression if asked to; True if that changed the entry."""
    from ..search.nas_query import NasQuery
    from ..search.result_filters import ResultFilters

    required = {'schema', 'nas_query', 'result_filters'}
    if set(entry) - required - {'options', 'metadata'} or not required <= set(entry):
        raise ValueError
    if 'metadata' in entry:
        _check_metadata(entry['metadata'])
    if 'options' in entry:
        options = entry['options']
        if (not isinstance(options, dict) or set(options) != {'include_drive_shared'}
                or type(options['include_drive_shared']) is not bool):
            raise ValueError
    changed = False
    if convert:
        before = entry['nas_query']
        entry['nas_query'] = migrate_query(before)
        changed = entry['nas_query'] != before
    query = NasQuery.from_dict(entry["nas_query"])
    ResultFilters.from_dict(entry["result_filters"])
    if not _has_condition(query):
        raise ValueError
    return changed


def _check_older_entry(entry, *, convert):
    """The same for an entry of the form with one keyword, a mode and one set of filters."""
    if set(entry) - {'legacy_text'} != {"keyword", "mode", "filters"}:
        raise ValueError
    if not isinstance(entry["keyword"], str) or len(entry["keyword"]) > 1024:
        raise ValueError
    if entry["mode"] not in {"all", "name", "content"}:
        raise ValueError
    filters = Filters.from_dict(entry["filters"])
    if not entry["keyword"].strip() and not filters.criteria():
        raise ValueError
    changed = False
    if convert:
        migrated = migrate_query(dict(text=entry['keyword'], syntax=filters.syntax))
        if 'legacy_text' in migrated:
            entry.update(keyword=migrated['text'], legacy_text=migrated['legacy_text'])
            changed = True
    if 'legacy_text' in entry:
        from ..search.nas_query import NasQuery

        NasQuery(text=entry['keyword'], syntax=filters.syntax, legacy_text=entry['legacy_text'])
    else:
        filters.keyword(entry["keyword"])
    return changed


class SavedSearches:
    MAX_BYTES = 1536000

    def __init__(self, path):
        self.path = Path(path)

    def load(self):
        return self._load()[0]

    def _load(self, *, for_write=False):
        if not self.path.exists():
            return {}, None
        try:
            if self.path.stat().st_size > self.MAX_BYTES:
                raise ValueError
            original = self.path.read_bytes()
            values, versioned = _entries(original)
            changed = False
            for name, entry in values.items():
                if not isinstance(name, str) or not 1 <= len(name) <= 100 or not isinstance(entry, dict):
                    raise ValueError
                check = _check_entry if entry.get("schema") == 2 else _check_older_entry
                changed |= check(entry, convert=not versioned)
            if changed:
                if self.path.read_bytes() != original:
                    raise OSError("The saved searches were changed during the takeover.")
                try:
                    backup_expression_file(self.path, original)
                except OSError:
                    if for_write:
                        raise
                    return values, None  # Read the migrated values and retry the disk update later.
                self.write(values)
            return values, original
        except (ValueError, TypeError, OSError, ConfigurationError):
            raise ConfigurationError(
                lambda: SavedSearchesTexts.tr("Saved searches cannot be read.")
            ) from None

    def write(self, values):
        encoded = json.dumps(dict(expression_version=EXPRESSION_VERSION, searches=values), ensure_ascii=False, indent=2)
        if len(encoded.encode("utf-8")) > self.MAX_BYTES:
            raise ConfigurationError(
                lambda: SavedSearchesTexts.tr("The saved searches exceed the size limit.")
            )
        replace_text(self.path, encoded, prefix="searches-")

    def save(self, name, keyword, mode, filters, *, replace=False):
        name, keyword = name.strip(), keyword.strip()
        if (
            not 1 <= len(name) <= 100
            or len(keyword) > 1024
            or not (keyword or filters.criteria())
            or mode not in {"all", "name", "content"}
        ):
            raise ConfigurationError(lambda: SavedSearchesTexts.tr("Search name and search text must be filled in."))
        filters.keyword(keyword)
        values, _ = self._load(for_write=True)
        if name in values and not replace:
            raise ConfigurationError(lambda: SavedSearchesTexts.tr("This search name already exists."))
        if name not in values and len(values) >= 100:
            raise ConfigurationError(lambda: SavedSearchesTexts.tr("At most 100 saved searches are possible."))
        values[name] = {
            "keyword": keyword,
            "mode": mode,
            "filters": Filters.from_dict(filters.to_dict()).to_dict(),
        }
        self.write(values)

    def delete(self, name):
        values, _ = self._load(for_write=True)
        values.pop(name, None)
        self.write(values)

    def rename(self, name, new_name):
        values, _ = self._load(for_write=True)
        new_name = new_name.strip()
        if not 1 <= len(new_name) <= 100 or new_name in values or name not in values:
            raise ConfigurationError(
                lambda: SavedSearchesTexts.tr("The new search name is empty or already taken.")
            )
        values[new_name] = values.pop(name)
        self.write(values)

    def documents(self, *, for_write=False):
        """Migrate after validation, with an exclusive byte-for-byte backup outside Git."""
        from ..search.coordinator import migrate_legacy

        values, original = self._load(for_write=for_write)
        migrated = {}
        changed = False
        for name, entry in values.items():
            if entry.get("schema") == 2:
                from ..search.nas_query import NasQuery

                normalized = NasQuery.from_dict(entry["nas_query"]).to_dict()
                migrated[name] = dict(entry, nas_query=normalized)
                changed |= normalized != entry["nas_query"]
                continue
            query, filters = migrate_legacy(
                entry["keyword"], entry["mode"], entry["filters"], legacy_text=entry.get('legacy_text')
            )
            migrated[name] = {
                "schema": 2,
                "nas_query": query.to_dict(),
                "result_filters": filters.to_dict(save=True),
            }
            changed = True
        if changed and original is not None:
            for version in ("v071", "v040"):
                keep_original(self.path.with_name(f"{self.path.name}.{version}.bak"), original)
            self.write(migrated)
        return migrated

    def save_query(self, name, query, filters, *, replace=False,include_drive_shared=None):
        name = name.strip()
        if not 1 <= len(name) <= 100 or not _has_condition(query):
            raise ConfigurationError(
                lambda: SavedSearchesTexts.tr("Enter a search name and a search text or search filter.")
            )
        values = self.documents(for_write=True)
        if name in values and not replace:
            raise ConfigurationError(lambda: SavedSearchesTexts.tr("This search name already exists."))
        if name not in values and len(values) >= 100:
            raise ConfigurationError(lambda: SavedSearchesTexts.tr("At most 100 saved searches are possible."))
        previous=values.get(name,{})
        values[name] = {
            "schema": 2,
            "nas_query": query.to_dict(),
            "result_filters": filters.to_dict(save=True),
        }
        if include_drive_shared is not None:
            if type(include_drive_shared)is not bool:raise ConfigurationError(lambda: SavedSearchesTexts.tr("Invalid additional search source."))
            values[name]['options']={'include_drive_shared':include_drive_shared}
        elif 'options' in previous:values[name]['options']=previous['options']
        if 'metadata' in previous:values[name]['metadata']=previous['metadata']
        self.write(values)


    def record_use(self,name,count=None,*,increment=True):
        from datetime import datetime,timezone
        values=self.documents(for_write=True)
        if name not in values:return
        values[name]['metadata']={'last_used_at':datetime.now(timezone.utc).isoformat(timespec='seconds'),'hit_count':count,'used_count':min(1000000,values[name].get('metadata',{}).get('used_count',0)+(1 if increment else 0))}
        self.write(values)
