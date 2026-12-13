"""Private rolling page accounting: numbers and timestamps only."""
from datetime import datetime,timedelta,timezone
import json
import os
from pathlib import Path
from ..errors import ConfigurationError
from ..download_lock import entry_lock
from .tool_models import safe_path
from .private_temp import protect_directory

from PySide6.QtCore import QObject


class AbbyyUsageTexts(QObject):
    pass



def directory():
    value=os.environ.get('LOCALAPPDATA')
    if not value:raise ConfigurationError(AbbyyUsageTexts.tr("The local application folder for ABBYY usage is missing."))
    return safe_path(Path(value)/'SynologyDocumentSearch')


class Usage:
    def __init__(self,root=None,*,now=lambda:datetime.now(timezone.utc)):
        self.root=safe_path(Path(root)) if root is not None else directory()
        self.now=now
    def read(self):
        path=safe_path(self.root/'abbyy-usage.json')
        if not path.exists():return []
        try:
            if path.stat().st_size>1024**2:raise ValueError()
            data=json.loads(path.read_text(encoding='utf-8'))
            if data.get('schema')!=1 or not isinstance(data.get('entries'),list):raise ValueError()
            result=[];cutoff=self.now()-timedelta(days=30)
            for item in data['entries']:
                if not isinstance(item,dict) or set(item)!={'time','pages'} or type(item['pages']) is not int or not 0<=item['pages']<=5000:raise ValueError()
                stamp=datetime.fromisoformat(item['time'])
                if stamp.tzinfo is None or stamp>self.now()+timedelta(minutes=1):raise ValueError()
                if stamp>=cutoff:result.append(item)
            return result
        except (ValueError,TypeError,KeyError,OSError):raise ConfigurationError(AbbyyUsageTexts.tr("ABBYY usage cannot be read reliably. No handoff.")) from None
    def total(self):return sum(item['pages'] for item in self.read())
    def write(self,entries):
        from .paddle_runtime import write_json
        write_json(safe_path(self.root/'abbyy-usage.json'),{'schema':1,'entries':entries})
    def reserve(self,pages,limit,event):
        self.root.mkdir(parents=True,exist_ok=True);protect_directory(self.root)
        with entry_lock(self.root,'abbyy-pages',event):
            entries=self.read();used=sum(item['pages'] for item in entries)
            if used+pages>limit:raise ConfigurationError(AbbyyUsageTexts.tr("ABBYY page reserve exceeded: %1 counted, %2 requested, limit %3. No handoff.").replace('%3',str(limit)).replace('%2',str(pages)).replace('%1',str(used)))
            stamp=self.now().isoformat();entries.append({'time':stamp,'pages':pages});self.write(entries)
            return stamp
    def settle(self,stamp,pages):
        with entry_lock(self.root,'abbyy-pages'):
            entries=self.read()
            for item in entries:
                if item['time']==stamp:item['pages']=pages
            self.write(entries)
