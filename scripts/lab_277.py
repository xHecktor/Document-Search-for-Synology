"""Explicit, bounded read-only Windows laboratories U/D/T. No file downloads."""
import argparse
from dataclasses import replace
import json
from pathlib import Path
import sys
import threading
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def universal(service,text,event,*,maximum=10,seconds=30):
    offset=0;seen=set();pages=0;duplicates=0;empty=0;started=time.monotonic();end=False
    for _ in range(maximum):
        if event.is_set() or time.monotonic()-started>=seconds:break
        result=service.search(text,'all',offset,event,size=100)
        pages+=1
        if not result.page.hits:
            empty+=1
            if empty==2:end=True;break
            continue
        empty=0
        for hit in result.page.hits:
            key=(hit.share_path,hit.doc_id)
            duplicates+=key in seen;seen.add(key)
        offset=result.page.next_offset
    return dict(lab='U',pages=pages,unique_entries=len(seen),duplicate_entries=duplicates,
        end_twice_empty=end,limited=not end,duration_ms=round((time.monotonic()-started)*1000))


def drive(service,text,event,*,maximum=10,limit=1000,references=()):
    api=service.drive_api(event)
    with api.request_budget(maximum):
        result=api.search_pages(dict(keyword=text,location='shared_with_me',enable_content_search=True),max_hits=limit)
    counts={'missing':0,'ambiguous':0,'unique':0}
    for reference in references:
        matches=[hit for hit in result.hits if hit.name==reference['name']
                 and ('folder_contains' not in reference or reference['folder_contains'] in hit.share_path.rsplit('/',1)[0])]
        counts['missing' if not matches else 'unique' if len(matches)==1 else 'ambiguous']+=1
    return dict(lab='D',requests=api.request_count,loaded_entries=len(result.hits),complete=result.complete,references=counts)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('lab',choices=('u','d','t'))
    parser.add_argument('--search-text',default='')
    parser.add_argument('--settings',type=Path)
    parser.add_argument('--references',type=Path,help='private JSON list with name and optionally folder_contains, stays local')
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--max-requests',type=int,default=10)
    parser.add_argument('--max-seconds',type=int,default=30)
    args=parser.parse_args()
    if not 1<=args.max_requests<=25 or not 1<=args.max_seconds<=120:parser.error('Limits: 1 to 25 requests, 1 to 120 seconds.')
    try:args.output.resolve().relative_to(ROOT)
    except ValueError:pass
    else:parser.error('Choose an output outside the Git working tree.')
    if args.lab in ('u','d') and not args.search_text.strip():parser.error('A specific search text is required.')
    from document_search import diagnostics
    from document_search.config.settings import SettingsStore
    from document_search.ocr.tools import TesseractProvider
    from document_search.search.service import DocumentService
    from PySide6.QtCore import QCoreApplication,QStandardPaths
    app=QCoreApplication.instance() or QCoreApplication(sys.argv[:1])
    app.setApplicationName('Synology-Document-Search');app.setOrganizationName('SynologyDocumentSearch')
    config_path=args.settings or Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation))/'settings.json'
    event=threading.Event();timer=threading.Timer(args.max_seconds,event.set);timer.daemon=True
    diagnostics.shutdown()
    try:
        config=SettingsStore(config_path).load()
        config=replace(config,keep_connection=False,diagnostic_logging=False,timeout_seconds=min(config.timeout_seconds,8))
        timer.start()
        if args.lab=='t':
            info=TesseractProvider(config).probe(event,updates=False)
            report=dict(lab='T',installed=info.installed,version=info.version,source=info.source,status=info.status,
                checks=dict(info.checks),german='deu' in info.languages,english='eng' in info.languages)
        else:
            service=DocumentService(config);service.sessions().auto_blocked=True
            if service.vault().session() is None:raise ValueError()
            if args.lab=='u':report=universal(service,args.search_text,event,maximum=args.max_requests,seconds=args.max_seconds)
            else:
                refs=[]
                if args.references:
                    if args.references.stat().st_size>65536:raise ValueError()
                    refs=json.loads(args.references.read_text(encoding='utf-8-sig'))
                    if not isinstance(refs,list) or len(refs)>100 or any(not isinstance(r,dict) or not set(r)<={'name','folder_contains'} or not isinstance(r.get('name'),str) or not all(isinstance(v,str) for v in r.values()) for r in refs):raise ValueError()
                report=drive(service,args.search_text,event,maximum=args.max_requests,references=refs)
        report['read_only']=True;code=0
    except Exception:
        report=dict(lab=args.lab.upper(),read_only=True,finished=False,
            reason='Not finished. Check the session, local requirements, limits or network. No installation or file transfer was run.');code=1
    finally:timer.cancel();diagnostics.shutdown()
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print('Laboratory completed.' if code==0 else 'Laboratory not completed; check the local aggregate report.')
    return code


if __name__=='__main__':raise SystemExit(main())
