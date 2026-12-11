"""Synthetic DSM transport used by capture runs through the normal search path."""
import json
import time
from pathlib import Path
from document_search.api.client import DsmClient,Session
from document_search.search.service import DocumentService
from document_search.drive.paths import PathResolver
from document_search.downloads import DownloadStore
from document_search.ui.demo import DemoService
from tests.fakes import MemoryStore
from tests.test_client import hit,page


class SyntheticTransport:
    last_http_status=200
    def __init__(self):self.requests=[];self.last_keyword='Rechnung'
    def names(self,keyword):
        word=keyword.replace('"','').strip()
        if word=='Rechnung':return [f'Rechnung {n}.pdf' for n in range(1,33)]
        if word=='Rechnungen':return ['Rechnung 1.pdf',*[f'Rechnungen {n}.pdf' for n in range(1,9)]]
        if word=='Rechnungsbeleg':return ['Rechnung 2.pdf',*[f'Beleg {n}.pdf' for n in range(1,7)]]
        if word=='Beleg':return [f'Beleg {n}.pdf' for n in range(1,6)]
        if word=='Wartung':return ['Wartung 1.pdf','Wartung 2.pdf']
        if word=='Wartungen':return [f'Wartungen {n}.pdf' for n in range(1,8)]
        return []
    def post(self,parameters):
        self.requests.append(dict(parameters));api=parameters['api']
        if api.endswith('.Search'):
            word=json.loads(parameters['keyword']);self.last_keyword=word
            names=self.names(word);offset=json.loads(parameters['from']);size=json.loads(parameters['size'])
            rows=[]
            for number,name in enumerate(names[offset:offset+size],offset+1):
                value=hit(name,'/home/Drive/Dokumente/'+name)
                value.update(SYNOMDExtension='pdf',SYNOMDFSSize=number*1024,SYNOMDContentModificationDate='2026-10-01')
                rows.append(value)
            return page(rows,len(names))
        if api=='SYNO.Finder.FileIndexing.Indicate':
            count=len(self.names(self.last_keyword))
            return dict(success=True,data=dict(file=count,document=count,audio=0,image=0,video=0))
        if api=='SYNO.API.Info':return dict(success=True,data={'SYNO.FileStation.List':dict(path='entry.cgi',minVersion=1,maxVersion=2)})
        if api=='SYNO.FileStation.List':return dict(success=True,data=dict(files=[],shares=[]))
        raise AssertionError('Unexpected synthetic API: '+api)


def service(config,root):
    transport=SyntheticTransport()
    result=DocumentService(config,store=MemoryStore(),client_factory=lambda session:DsmClient(transport,session=session),resolver=PathResolver(()),download_store=DownloadStore(Path(root)/'cache'))
    result.vault().save_session(Session('synthetic-capture-session',time.time()+3600))
    result.sessions().activity(session=result.vault().session())
    result.preview=DemoService(config).preview
    result.capture_transport=transport
    return result
