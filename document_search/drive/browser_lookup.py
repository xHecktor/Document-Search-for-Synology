"""Exact Drive identity lookup with two supported personal-root mappings."""
from dataclasses import dataclass
from pathlib import PurePosixPath
import time
import unicodedata
from .api import items
from .browser import drive_url
from ..errors import SearchError,UserCancelled
from ..diagnostics import event


@dataclass(frozen=True)
class BrowserLookup:
    url: str = ''
    outcome: str = 'not_found'
    root: str = 'home'


def normalized(value):return unicodedata.normalize('NFC',value).casefold()


def _match(rows,roots):
    """File ID → place for every row that lies exactly at one of the expected paths."""
    matches={}
    for root,expected in roots.items():
        for row in rows:
            if (isinstance(row,dict) and isinstance(row.get('display_path'),str) and normalized(row['display_path'])==normalized(expected)
                    and isinstance(row.get('file_id'),str) and row['file_id']):
                matches.setdefault(row['file_id'],root)
    return matches


class _Finder:
    """Requests of one lookup; ``requests`` and the last ``result`` go to the log, also after a cancellation."""
    def __init__(self,service,cancelled):
        self.service,self.cancelled,self.requests,self.result=service,cancelled,0,BrowserLookup()

    def find(self,api,path,is_dir,preferred):
        roots={'home':'/mydrive/'+path[len('/home/'):]} if path.startswith('/home/') else {}
        if path.startswith('/home/Drive/'):roots['home_drive']='/mydrive/'+path[len('/home/Drive/'):]
        if not roots:return BrowserLookup(outcome='not_found',root=preferred)
        roots=dict(sorted(roots.items(),key=lambda item:item[0]!=preferred))
        name=PurePosixPath(path).name
        keyword=name if is_dir else PurePosixPath(name).stem
        if not keyword:return BrowserLookup(root=preferred)
        if self.cancelled.is_set():raise UserCancelled()
        self.requests+=1
        matches=_match(items(api.request('search',dict(keyword=keyword,location='mydrive',enable_content_search=False,limit=500,offset=0,filter=dict(include_transient=True)))),roots)
        if len(matches)>1:return BrowserLookup(outcome='ambiguous',root=preferred)
        for identifier,root in matches.items():
            return BrowserLookup(drive_url(self.service.config,identifier),'folder' if is_dir else 'file',root)
        return BrowserLookup(root=preferred)

    def lookup(self,hit):
        service=self.service
        if self.cancelled.is_set():raise UserCancelled()
        if hit.source=='drive':return BrowserLookup(drive_url(service.config,hit.doc_id[6:]),'file')
        if not hit.share_path.startswith('/home/'):return BrowserLookup(outcome='unavailable')
        session_key=getattr(service.vault().session(),'sid',None)
        key=(session_key,service.config.dsm_url,service.config.username,normalized(hit.share_path))
        with service._drive_lock:
            cached=service._browser_links.get(key)
            preferred=getattr(service,'_browser_root',{}).get(session_key,'home')
        if cached is not None:return cached
        api=service.drive_api(self.cancelled)
        if not service.drive_supported(api):
            result=BrowserLookup(outcome='unavailable')
        else:
            result=self.result=self.find(api,hit.share_path,hit.is_dir,preferred)
            parent=str(PurePosixPath(hit.share_path).parent)
            if result.outcome=='not_found' and not hit.is_dir and parent.startswith('/home/'):
                result=self.find(api,parent,True,preferred)
            if result.url:
                with service._drive_lock:
                    if not hasattr(service,'_browser_root'):service._browser_root={}
                    service._browser_root[session_key]=result.root
        with service._drive_lock:service._browser_links[key]=result
        return result


def lookup(service,hit,cancelled):
    started=time.perf_counter();finder=_Finder(service,cancelled)
    try:
        finder.result=finder.lookup(hit);return finder.result
    except UserCancelled:raise
    except SearchError:
        finder.result=BrowserLookup(outcome='error');return finder.result
    finally:
        event('drive_browser_lookup',outcome=finder.result.outcome,root=finder.result.root,requests=finder.requests,elapsed_ms=round((time.perf_counter()-started)*1000,2))
