"""Shared compact filter, source and timestamp cells for both search tables."""
from datetime import datetime

from PySide6.QtCore import QObject

from ..formatting import datetime_text
from ..search.nas_query import NasQuery
from ..search.result_filters import ResultFilters
from ..search.suggestions import history_filter_description


class SearchSnapshotTexts(QObject):
    pass


def timestamp(value):
    try:
        stamp=datetime.fromisoformat(value).astimezone();return datetime_text(stamp),stamp.timestamp()
    except (ValueError,TypeError):return '–',0.0


def snapshot_columns(entry):
    if entry.get('schema')==1:return entry['legacy_text'],'–','–'
    query=NasQuery.from_dict(entry['nas_query']);local=ResultFilters.from_dict(entry['result_filters'])
    filters=[item.text for item in query.summary_items()]
    if local!=ResultFilters():filters.append(history_filter_description(entry['result_filters']))
    #: Source of a stored search; product names.
    source=SearchSnapshotTexts.tr('Synology Drive') if query.labels or query.where in {'shared','mydrive'} else SearchSnapshotTexts.tr('Universal Search + Drive') if entry.get('options',{}).get('include_drive_shared',True) else SearchSnapshotTexts.tr('Universal Search')
    #: A stored search without search text.
    return query.text or SearchSnapshotTexts.tr('Search with filters only'),' · '.join(filters) or '–',source
