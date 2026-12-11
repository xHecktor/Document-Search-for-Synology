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


def lookup(service,hit,cancelled):
    started=time.perf_counter();requests=0;result=BrowserLookup()
    try:
        if cancelled.is_set():raise UserCancelled()
        if hit.source=='drive':
            result=BrowserLookup(drive_url(service.config,hit.doc_id[6:]),'file');return result
        if not hit.share_path.startswith('/home/'):
            result=BrowserLookup(outcome='unavailable');return result
        session=service.vault().session()
        session_key=getattr(session,'sid',None)
        key=(session_key,service.config.dsm_url,service.config.username,normalized(hit.share_path))
        with service._drive_lock:
            cached=service._browser_links.get(key)
            preferred=getattr(service,'_browser_root',{}).get(session_key,'home')
        if cached is not None:result=cached;return result
        api=service.drive_api(cancelled)
        if not service.drive_supported(api):
            result=BrowserLookup(outcome='unavailable')
        else:
            def find(path,is_dir):
                nonlocal requests
                roots={'home':'/mydrive/'+path[len('/home/'):]} if path.startswith('/home/') else {}
                if path.startswith('/home/Drive/'):roots['home_drive']='/mydrive/'+path[len('/home/Drive/'):]
                if not roots:return BrowserLookup(outcome='not_found',root=preferred)
                roots=dict(sorted(roots.items(),key=lambda item:item[0]!=preferred))
                name=PurePosixPath(path).name
                keyword=name if is_dir else PurePosixPath(name).stem
                if not keyword:return BrowserLookup(root=preferred)
                if cancelled.is_set():raise UserCancelled()
                requests+=1
                rows=items(api.request('search',dict(keyword=keyword,location='mydrive',enable_content_search=False,limit=500,offset=0,filter=dict(include_transient=True))))
                matches={}
                for root,expected in roots.items():
                    for row in rows:
                        if isinstance(row,dict) and isinstance(row.get('display_path'),str) and normalized(row['display_path'])==normalized(expected) and isinstance(row.get('file_id'),str) and row['file_id']:
                            matches.setdefault(row['file_id'],root)
                if len(matches)>1:return BrowserLookup(outcome='ambiguous',root=preferred)
                if len(matches)==1:
                    identifier,root=next(iter(matches.items()))
                    return BrowserLookup(drive_url(service.config,identifier),'folder' if is_dir else 'file',root)
                return BrowserLookup(root=preferred)
            result=find(hit.share_path,hit.is_dir)
            if result.outcome=='not_found' and not hit.is_dir:
                parent=str(PurePosixPath(hit.share_path).parent)
                if parent.startswith('/home/'):
                    result=find(parent,True)
            if result.url:
                with service._drive_lock:
                    if not hasattr(service,'_browser_root'):service._browser_root={}
                    service._browser_root[session_key]=result.root
        with service._drive_lock:service._browser_links[key]=result
        return result
    except UserCancelled:raise
    except SearchError:
        result=BrowserLookup(outcome='error');return result
    finally:
        event('drive_browser_lookup',outcome=result.outcome,root=result.root,requests=requests,elapsed_ms=round((time.perf_counter()-started)*1000,2))
