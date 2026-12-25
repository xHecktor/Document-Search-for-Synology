"""Small reviewed German suggestions and opt-out local search history."""

import json
import os
from pathlib import Path
import re
import tempfile
from datetime import datetime,timezone,timedelta
from .expansion import DEFAULT_GROUPS
from .expression_migration import backup_expression_file, legacy_display, migrate_query, remove_expression_backups
from ..errors import ConfigurationError
from PySide6.QtCore import QObject


class SuggestionTexts(QObject):
    pass

# Authored vocabulary: German administrative/document words, not a document-derived index.
WORDS = tuple(
    sorted(
        set(
            """Abrechnung Abrechnungen Anmeldung Antrag Anträge Arbeitsvertrag Arbeitszeugnis Arzt Arztbericht Attest Ausbildung Ausflug Ausflüge Ausweis Bank Bankkonto Beleg Belege Bescheinigung Bescheinigungen Bewerbung Bildung Brief Briefe Dokument Dokumente Einkommen Einkommensteuer Elektronik Eltern Erklärung Erklärungen Erstattung Familie Fahrtkosten Formular Formulare Garantie Gehalt Gehaltsabrechnung Gesundheit Gesundheitsamt Handbuch Haushalt Heizung Hochzeit Impfung Impfungen Impfbescheinigung Impfbescheinigungen Impfnachweis Impfnachweise Impfpass Jahresabrechnung Kaufvertrag Kinder Kindergarten Konto Kontoauszug Kontoauszüge Korrespondenz Krankenversicherung Krankmeldung Kündigung Kündigungen Lebenslauf Lieferung Mahnung Miete Mietvertrag Nachweis Nachweise Nebenkosten Nebenkostenabrechnung Rechnung Rechnungen Reise Reisekosten Reparatur Schule Schreiben Schulbescheinigung Sicherheit Steuer Steuerbescheid Steuererklärung Strom Teilnahmebescheinigung Termin Urlaub Unterlagen Versicherung Versicherungen Versicherungsnachweis Vertrag Verträge Vollmacht Wartung Wartungsbericht Zeugnis Zahlung Zahlungsbeleg""".split()
        )
        | {term for group in DEFAULT_GROUPS for term in group}
    )
)


def distance(a, b, limit):
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    previous = list(range(len(b) + 1))
    before = None
    for i, x in enumerate(a, 1):
        current = [i]
        for j, y in enumerate(b, 1):
            value = min(current[-1] + 1, previous[j] + 1, previous[j - 1] + (x != y))
            if (
                before is not None
                and i > 1
                and j > 1
                and x == b[j - 2]
                and a[i - 2] == y
            ):
                value = min(value, before[j - 2] + 1)
            current.append(value)
        if min(current) > limit:
            return limit + 1
        before, previous = previous, current
    return previous[-1]


def spelling(text, words=WORDS):
    lookup = {word.casefold() for word in words}
    result = []
    for match in re.finditer(r"\b[^\W\d_]{5,}\b", text):
        term = match.group()
        folded = term.casefold()
        if folded in lookup:
            continue
        limit = 1 if len(term) <= 7 else 2
        candidates = sorted(
            (distance(folded, word.casefold(), limit), word)
            for word in words
            if abs(len(word) - len(term)) <= limit
        )
        for cost, word in [pair for pair in candidates if pair[0] <= limit][:3]:
            result.append(
                (text[: match.start()] + word + text[match.end() :], "spelling")
            )
    return result[:12]


# History entries predate the addition of a per-document migration marker.
# 2ba1078 introduced 0.40.1 on main. Existing entries only have a timestamp.
RESULT_FILTERS_FIXED_AT = datetime.fromisoformat('2026-11-19T12:17:04+00:00')
HISTORY_SCHEMA = 5


def _migrate_history_entry(entry):
    if not isinstance(entry, dict):
        return entry
    if entry.get('schema') == 2:
        query = migrate_query(entry.get('nas_query'))
        return dict(entry, nas_query=query) if query != entry.get('nas_query') else entry
    if entry.get('schema') == 1 and 'legacy_source' not in entry:
        query = migrate_query(dict(text=entry.get('legacy_text')))
        if 'legacy_text' in query:
            return dict(entry, legacy_text=query['text'], legacy_source=query['legacy_text'])
    return entry


def _has_unfixed_filters(entry):
    """Whether result filters saved before ``RESULT_FILTERS_FIXED_AT`` differ from the defaults."""
    from .result_filters import ResultFilters

    created = datetime.fromisoformat(entry['created_at'])
    if created.tzinfo is None or created >= RESULT_FILTERS_FIXED_AT:
        return False
    try:
        return ResultFilters.from_dict(entry['result_filters']) != ResultFilters()
    except ConfigurationError:
        return True


def _has_time_zone(value):
    return isinstance(value, str) and len(value) <= 50 and datetime.fromisoformat(value).tzinfo is not None


def _is_count(value, low, high):
    return type(value) is int and low <= value <= high


def _validate_text_entry(entry, fields):
    if fields - {'legacy_source'} != {'schema', 'legacy_text', 'created_at'} or entry['created_at'] != '':
        raise ValueError()
    if not isinstance(entry['legacy_text'], str) or len(entry['legacy_text']) > 1024:
        raise ValueError()
    if 'legacy_source' in entry:
        source = entry['legacy_source']
        if not isinstance(source, str) or not 0 < len(source) <= 1024 or legacy_display(source, 'simple') != entry['legacy_text']:
            raise ValueError()


def _validate_query_entry(entry, fields):
    from .nas_query import NasQuery
    from .result_filters import ResultFilters

    if fields != {'schema', 'nas_query', 'result_filters', 'options', 'created_at'} or entry['schema'] != 2:
        raise ValueError()
    for key, kind in (('nas_query', NasQuery), ('result_filters', ResultFilters)):
        if not isinstance(entry[key], dict) or not set(entry[key]) <= set(kind.__dataclass_fields__):
            raise ValueError()
    query = NasQuery.from_dict(entry['nas_query'])
    ResultFilters.from_dict(entry['result_filters'])
    if not (query.text.strip() or query.criteria() or query.labels or query.has_photo_filters):
        raise ValueError()
    options = entry['options']
    if not isinstance(options, dict) or set(options) != {'include_drive_shared'} or type(options['include_drive_shared']) is not bool:
        raise ValueError()
    if not _has_time_zone(entry['created_at']):
        raise ValueError()


class SearchHistory:
    def __init__(self, path, enabled=True, *, limit=200, days=180):
        self.path = Path(path)
        self.enabled = enabled
        self.limit=limit;self.days=days

    MAX_BYTES=16*1024*1024
    MAX_ENTRIES=2000

    def document(self):
        return self._document()[:3]

    def _document(self):
        """``(schema, entries, time of the migration, whether entries were changed while reading)``."""
        if not self.path.exists():return HISTORY_SCHEMA,[],datetime.now(timezone.utc).isoformat(),False
        if self.path.stat().st_size>self.MAX_BYTES:raise ValueError()
        original = self.path.read_bytes()
        value=json.loads(original.decode('utf-8'))
        if isinstance(value,list):
            if len(value)>20 or not all(isinstance(item,str) and len(item)<=1024 for item in value):raise ValueError()
            old = [dict(schema=1, legacy_text=item, created_at='') for item in value]
            entries = [_migrate_history_entry(entry) for entry in old]
            return 1, entries, '', entries != old
        schema, entries = self._checked_entries(value, len(original))
        cleaned = False
        for index, entry in enumerate(entries):
            if schema < HISTORY_SCHEMA:
                updated = _migrate_history_entry(entry)
                cleaned |= updated != entry
                entries[index] = entry = updated
            if schema < 4 and isinstance(entry, dict) and entry.get('schema') == 2 and _has_unfixed_filters(entry):
                entry['result_filters'] = {}
                cleaned = True
            self.validate(entry)
        migrated=value.get('migrated_at','')
        if schema>=3 and not _has_time_zone(migrated):raise ValueError()
        return schema,entries,migrated,cleaned

    def _checked_entries(self, value, size):
        """Schema and entries of a file since schema 2; the entries themselves are not checked yet."""
        if not isinstance(value, dict):
            raise ValueError()
        schema = value.get('schema')
        if type(schema) is not int or not 2 <= schema <= HISTORY_SCHEMA:
            raise ValueError()
        if set(value) != ({'schema', 'entries'} if schema == 2 else {'schema', 'entries', 'migrated_at'}):
            raise ValueError()
        if schema < HISTORY_SCHEMA and size > 8 * 1024 * 1024:
            raise ValueError()
        entries = value['entries']
        if not isinstance(entries, list) or len(entries) > (20 if schema == 2 else self.MAX_ENTRIES):
            raise ValueError()
        return schema, entries

    def entries(self):
        if not self.enabled:return []
        try:
            schema,entries,migrated,cleaned=self._document()
            if cleaned:
                try:
                    self.write(entries)
                except OSError:
                    pass  # The cleaned entries remain usable if storage is read-only.
            if schema<3:return entries[:self.limit]
            floor=datetime.fromisoformat(migrated);cutoff=datetime.now(timezone.utc)-timedelta(days=self.days)
            result=[]
            for entry in entries:
                raw=entry.get('last_used_at') or entry['created_at']
                used=datetime.fromisoformat(raw) if raw else floor
                # Old dates stay visible for a full retention period after migration.
                if max(used,floor)>=cutoff:result.append(entry)
            return result[:self.limit]
        except (ValueError,OSError,TypeError,KeyError,OverflowError,ConfigurationError):return []

    @staticmethod
    def validate(entry):
        """``ValueError`` (or an error of the query or the filters) for an entry that cannot be used."""
        if not isinstance(entry,dict) or type(entry.get('schema'))is not int:raise ValueError()
        if 'last_used_at' in entry and not _has_time_zone(entry['last_used_at']):raise ValueError()
        if 'used_count' in entry and not _is_count(entry['used_count'], 1, 1000000):raise ValueError()
        if 'hit_count' in entry and not _is_count(entry['hit_count'], 0, 2**63-1):raise ValueError()
        fields = set(entry) - {'last_used_at', 'hit_count', 'used_count'}
        if entry['schema'] == 1:
            _validate_text_entry(entry, fields)
        else:
            _validate_query_entry(entry, fields)

    def load(self):
        return [entry.get('legacy_text',entry.get('nas_query',{}).get('text','')) for entry in self.entries()]

    @staticmethod
    def identity(entry):
        return json.dumps({key:value for key,value in entry.items() if key not in {'created_at','last_used_at','hit_count','used_count'}},ensure_ascii=False,sort_keys=True)

    def add(self, text):
        if not self.enabled or not text.strip():return
        self._add(dict(schema=1,legacy_text=text,created_at='',last_used_at=datetime.now(timezone.utc).isoformat()))

    def add_query(self,query,filters,*,include_drive_shared=True):
        if not self.enabled:return
        entry=dict(schema=2,nas_query=query.to_dict(),result_filters=filters.to_dict(save=True),
            options={'include_drive_shared':include_drive_shared},created_at=datetime.now(timezone.utc).isoformat())
        self.validate(entry);return self._add(entry)

    def _add(self,entry):
        identity=self.identity(entry)
        previous=self.entries();entry['used_count']=min(1000000,1+sum(value.get('used_count',1) for value in previous if self.identity(value)==identity))
        values=[entry]+[v for v in previous if self.identity(v)!=identity]
        self.write(values[:self.limit])
        return identity

    def write(self,values):
        for entry in values:self.validate(entry)
        try:
            original = self.path.read_bytes() if self.path.exists() else None
            schema, _, migrated, cleaned = self._document()
        except (ValueError,OSError,TypeError,KeyError,ConfigurationError):
            raise OSError("Search history is not readable.") from None
        migrated=migrated or datetime.now(timezone.utc).isoformat()
        encoded=json.dumps({'schema':HISTORY_SCHEMA,'migrated_at':migrated,'entries':values},ensure_ascii=False)
        if len(values)>self.MAX_ENTRIES or len(encoded.encode('utf-8'))>self.MAX_BYTES:raise OSError("Search history exceeds the size limit.")
        if original is not None and cleaned:
            if self.path.read_bytes() != original:
                raise OSError("The search history was changed during the takeover.")
            backup_expression_file(self.path, original)
        if schema<3 and original is not None:
            backup=self.path.with_name(self.path.name+'.v0351.bak')
            try:
                with backup.open('xb') as output:
                    output.write(original);output.flush();os.fsync(output.fileno())
            except FileExistsError:pass
        self.path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary = tempfile.mkstemp(
            dir=self.path.parent, prefix="history-", suffix=".tmp"
        )
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as output:
                output.write(encoded)
                output.flush();os.fsync(output.fileno())
            os.replace(temporary, self.path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)

    def set_count(self,identity,count):
        if not self.enabled:return
        if type(count)is not int or not 0<=count<=2**63-1:raise ValueError('Invalid hit count')
        values=self.entries();found=False
        for entry in values:
            if self.identity(entry)==identity:entry['hit_count']=count;found=True
        if found:self.write(values)

    def remove(self,entry):
        if not self.enabled:return
        self.remove_entries((entry,))

    def remove_entries(self,entries):
        if not self.enabled:return
        identities={self.identity(entry) for entry in entries}
        self.write([entry for entry in self.entries() if self.identity(entry) not in identities])

    def clear(self):
        self.path.unlink(missing_ok=True)
        self.path.with_name(self.path.name+'.v0351.bak').unlink(missing_ok=True)
        remove_expression_backups(self.path)


def history_filter_description(values):
    """Local, user-facing description; never a log/report serialization."""
    from .result_filters import ResultFilters
    labels=dict(
        kind=lambda:SuggestionTexts.tr('Result type'),
        extensions=lambda:SuggestionTexts.tr('File extensions'),
        share_prefix=lambda:SuggestionTexts.tr('Path start'),
        name_all=lambda:SuggestionTexts.tr('Name contains all'),
        name_any=lambda:SuggestionTexts.tr('Name contains one'),
        name_none=lambda:SuggestionTexts.tr('Name without'),
        min_kb=lambda:SuggestionTexts.tr('Minimum size in KiB'),
        max_kb=lambda:SuggestionTexts.tr('Maximum size in KiB'),
        date_from=lambda:SuggestionTexts.tr('Modified from'),
        date_to=lambda:SuggestionTexts.tr('Modified until'),
        match_source=lambda:SuggestionTexts.tr('Result source'),
        categories=lambda:SuggestionTexts.tr('File categories'),
        availability=lambda:SuggestionTexts.tr('Availability'),
        share=lambda:SuggestionTexts.tr('Location'),
        created_from=lambda:SuggestionTexts.tr('Created from'),
        created_to=lambda:SuggestionTexts.tr('Created until'),
        text=lambda:SuggestionTexts.tr('Search in results'),
        shares=lambda:SuggestionTexts.tr('Locations'),
        folders=lambda:SuggestionTexts.tr('Folders'),
        original_only=lambda:SuggestionTexts.tr('Original results only'),
        exclude_recycle=lambda:SuggestionTexts.tr('Show recycle bin'),
    )
    values=ResultFilters.from_dict(values).to_dict()
    defaults=ResultFilters().to_dict();parts=[]
    for key,label in labels.items():
        value=values.get(key,defaults.get(key))
        if value==defaults.get(key):continue
        from .filter_display import filter_value
        shown=filter_value(key,not value if key=='exclude_recycle' else value)
        #: A local filter of a stored search: %1 its name, %2 its value.
        parts.append(SuggestionTexts.tr('%1: %2').replace('%2',shown).replace('%1',label()))
    return '; '.join(parts) or SuggestionTexts.tr('No additional local filters')
