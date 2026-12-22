"""Display-only history folding; original migration documents stay untouched."""
from datetime import datetime,timedelta
import json

from PySide6.QtCore import QObject


from ..formatting import date_text, datetime_text, day_month, time_text
class HistoryPresentationTexts(QObject):
    pass


def history_time(entry):
    try:return datetime_text(datetime.fromisoformat(entry.get('last_used_at') or entry.get('created_at', '')).astimezone())
    except (ValueError,TypeError):return ''


def recent_time(value,now=None):
    try:stamp=datetime.fromisoformat(value).astimezone()
    except (ValueError,TypeError):return ''
    now=now or datetime.now().astimezone()
    if stamp.date()==now.date():prefix=HistoryPresentationTexts.tr('Today')
    elif stamp.date()==now.date()-timedelta(days=1):prefix=HistoryPresentationTexts.tr('Yesterday')
    else:prefix=day_month(stamp) if stamp.year == now.year else date_text(stamp)
    #: Last use of a search: %1 day (Today, Yesterday or a date), %2 time.
    return HistoryPresentationTexts.tr('%1 %2').replace('%2',time_text(stamp)).replace('%1',prefix)


def history_identity(entry):
    from ..search.nas_query import NasQuery
    from ..search.result_filters import ResultFilters
    if entry.get('schema')==1:query=NasQuery(text=entry['legacy_text']);filters=ResultFilters()
    else:query=NasQuery.from_dict(entry['nas_query']);filters=ResultFilters.from_dict(entry['result_filters'])
    return json.dumps({'nas_query':query.to_dict(),'result_filters':filters.to_dict(save=True),'options':{'include_drive_shared':entry.get('options',{}).get('include_drive_shared',True)}},ensure_ascii=False,sort_keys=True)



def unique_entries(entries):
    selected={}
    for entry in entries:
        key=history_identity(entry)
        try:stamp=datetime.fromisoformat(entry.get('last_used_at') or entry.get('created_at','')).timestamp()
        except (ValueError,TypeError):stamp=0
        if key not in selected or stamp>selected[key][0]:selected[key]=(stamp,entry)
    return [entry for stamp,entry in sorted(selected.values(),key=lambda value:value[0],reverse=True)]
