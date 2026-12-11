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
    return dict(labor='U',seiten=pages,eindeutige_eintraege=len(seen),doppelte_eintraege=duplicates,
        ende_zweimal_leer=end,begrenzt=not end,dauer_ms=round((time.monotonic()-started)*1000))


def drive(service,text,event,*,maximum=10,limit=1000,references=()):
    api=service.drive_api(event)
    with api.request_budget(maximum):
        result=api.search_pages(dict(keyword=text,location='shared_with_me',enable_content_search=True),max_hits=limit)
    counts={'fehlend':0,'mehrdeutig':0,'eindeutig':0}
    for reference in references:
        matches=[hit for hit in result.hits if hit.name==reference['name']
                 and ('ordner_enthaelt' not in reference or reference['ordner_enthaelt'] in hit.share_path.rsplit('/',1)[0])]
        counts['fehlend' if not matches else 'eindeutig' if len(matches)==1 else 'mehrdeutig']+=1
    return dict(labor='D',anfragen=api.request_count,geladene_eintraege=len(result.hits),vollstaendig=result.complete,referenzen=counts)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('labor',choices=('u','d','t'))
    parser.add_argument('--suchtext',default='')
    parser.add_argument('--einstellungen',type=Path)
    parser.add_argument('--referenzen',type=Path,help='Private JSON-Liste mit name und optional ordner_enthaelt, bleibt lokal')
    parser.add_argument('--ausgabe',type=Path,required=True)
    parser.add_argument('--max-anfragen',type=int,default=10)
    parser.add_argument('--max-sekunden',type=int,default=30)
    args=parser.parse_args()
    if not 1<=args.max_anfragen<=25 or not 1<=args.max_sekunden<=120:parser.error('Grenzen: 1 bis 25 Anfragen, 1 bis 120 Sekunden.')
    try:args.ausgabe.resolve().relative_to(ROOT)
    except ValueError:pass
    else:parser.error('Ausgabe außerhalb des Git-Arbeitsbaums wählen.')
    if args.labor in ('u','d') and not args.suchtext.strip():parser.error('Ein gezielter Suchtext ist erforderlich.')
    from document_search import diagnostics
    from document_search.config.settings import SettingsStore
    from document_search.ocr.tools import TesseractProvider
    from document_search.search.service import DocumentService
    from PySide6.QtCore import QCoreApplication,QStandardPaths
    app=QCoreApplication.instance() or QCoreApplication(sys.argv[:1])
    app.setApplicationName('Synology-Document-Search');app.setOrganizationName('SynologyDocumentSearch')
    config_path=args.einstellungen or Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation))/'settings.json'
    event=threading.Event();timer=threading.Timer(args.max_sekunden,event.set);timer.daemon=True
    diagnostics.shutdown()
    try:
        config=SettingsStore(config_path).load()
        config=replace(config,keep_connection=False,diagnostic_logging=False,timeout_seconds=min(config.timeout_seconds,8))
        timer.start()
        if args.labor=='t':
            info=TesseractProvider(config).probe(event,updates=False)
            report=dict(labor='T',installiert=info.installed,version=info.version,quelle=info.source,status=info.status,
                pruefungen=dict(info.checks),deutsch='deu' in info.languages,englisch='eng' in info.languages)
        else:
            service=DocumentService(config);service.sessions().auto_blocked=True
            if service.vault().session() is None:raise ValueError()
            if args.labor=='u':report=universal(service,args.suchtext,event,maximum=args.max_anfragen,seconds=args.max_sekunden)
            else:
                refs=[]
                if args.referenzen:
                    if args.referenzen.stat().st_size>65536:raise ValueError()
                    refs=json.loads(args.referenzen.read_text(encoding='utf-8-sig'))
                    if not isinstance(refs,list) or len(refs)>100 or any(not isinstance(r,dict) or not set(r)<={'name','ordner_enthaelt'} or not isinstance(r.get('name'),str) or not all(isinstance(v,str) for v in r.values()) for r in refs):raise ValueError()
                report=drive(service,args.suchtext,event,maximum=args.max_anfragen,references=refs)
        report['nur_lesend']=True;code=0
    except Exception:
        report=dict(labor=args.labor.upper(),nur_lesend=True,abgeschlossen=False,
            grund='Nicht abgeschlossen. Sitzung, lokale Voraussetzungen, Grenzen oder Netzwerk prüfen. Keine Installation oder Dateiübertragung ausgeführt.');code=1
    finally:timer.cancel();diagnostics.shutdown()
    args.ausgabe.parent.mkdir(parents=True,exist_ok=True)
    args.ausgabe.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print('Labor abgeschlossen.' if code==0 else 'Labor nicht abgeschlossen; lokalen Aggregatbericht prüfen.')
    return code


if __name__=='__main__':raise SystemExit(main())
