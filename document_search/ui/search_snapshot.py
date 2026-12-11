"""Shared compact filter, source and timestamp cells for both search tables."""
from datetime import datetime
from ..search.nas_query import NasQuery
from ..search.result_filters import ResultFilters
from ..search.suggestions import history_filter_description


def timestamp(value):
    try:
        stamp=datetime.fromisoformat(value).astimezone();return stamp.strftime('%d.%m.%Y %H:%M'),stamp.timestamp()
    except (ValueError,TypeError):return '–',0.0


def snapshot_columns(entry):
    if entry.get('schema')==1:return entry['legacy_text'],'–','–'
    query=NasQuery.from_dict(entry['nas_query']);local=ResultFilters.from_dict(entry['result_filters'])
    filters=[item.text for item in query.summary_items()]
    if local!=ResultFilters():filters.append(history_filter_description(entry['result_filters']))
    source='Synology Drive' if query.labels or query.where in {'shared','mydrive'} else 'Universal Search + Drive' if entry.get('options',{}).get('include_drive_shared',True) else 'Universal Search'
    return query.text or 'Suche nur mit Filtern',' · '.join(filters) or '–',source
