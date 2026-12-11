import io
import json
import stat
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock,patch
from dataclasses import replace
from document_search.api.file_station import FileStation,NotFound
from document_search.api.client import DsmClient,Session
from document_search.downloads import CacheFull, DownloadStore, last_used, safe_name, copy_to_downloads
from document_search.config.settings import Config
from document_search.drive.paths import PathResolver,Availability
from document_search.errors import ConfigurationError,TransportError,UserCancelled,SessionExpired
from document_search.search.models import SearchHit
from document_search.search.service import DocumentService
from tests.fakes import MemoryStore


class Transport:
    def __init__(self):
        self.calls=[]
        self.failure=None
        self.content=b'Beispielinhalt'
        self.mtime=1
        self.code=None
    def post(self,params):
        self.calls.append(params.copy())
        row=dict(additional=dict(size=len(self.content),time=dict(mtime=self.mtime)),isdir=False)
        if self.code: row['code']=self.code
        return dict(success=True,data=dict(files=[row]))
    def stream(self,params,**kw):
        self.calls.append(params.copy())
        if self.failure: raise self.failure
        yield self.content


class DownloadTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.event=threading.Event()
        self.transport=Transport()
        self.client=DsmClient(self.transport,session=Session('synthetic-sid',9999999999))
        self.api=FileStation(self.client,self.event)
        self.store=DownloadStore(self.root/'Ablage')
    def hit(self,**kwargs):
        return SearchHit('Beispiel ä # (2).txt','/Freigabe/Beispiel ä # (2).txt','',False,size=len(self.transport.content),modified='1',**kwargs)
    def service(self):
        config=Config(dsm_url='https://nas.example.invalid',username='synthetisch',download_destination='folder',download_directory=str(self.root/'Downloads'))
        service=DocumentService(config,store=MemoryStore(),client_factory=lambda session:DsmClient(self.transport,session=session),download_store=self.store,resolver=PathResolver(),startfile=Mock())
        service.vault().save_session(Session('synthetic-sid',9999999999))
        self.addCleanup(service.close)
        return service

    def test_json_post_special_path_and_only_body_sid(self):
        target=self.root/'Kopie.txt'
        path='/Freigabe/ä # & (a).txt'
        self.api.download(path,target,max_bytes=100)
        info,download=self.transport.calls
        for call in (info,download):
            self.assertEqual(json.loads(call['path']),[path])
            self.assertEqual(call['_sid'],'synthetic-sid')
        self.assertEqual(download['api'],'SYNO.FileStation.Download')
        self.assertEqual(download['mode'],'"download"')
        self.assertEqual(target.read_bytes(),self.transport.content)

    def test_not_found_limit_502_and_cancel_leave_no_partial(self):
        self.transport.code=408
        with self.assertRaises(NotFound):self.api.info('/Freigabe/Fehlt.txt')
        self.transport.code=None
        with self.assertRaises(ConfigurationError):self.api.download('/Freigabe/A.txt',self.root/'A.txt',max_bytes=1)
        self.transport.failure=TransportError('Serverfehler',status=502)
        with self.assertRaisesRegex(TransportError,'gerade nicht liefern'):
            self.api.download('/Freigabe/A.txt',self.root/'A.txt',max_bytes=100)
        self.assertEqual(sum(c['method']=='download' for c in self.transport.calls),2)
        self.assertFalse((self.root/'A.txt').exists())
        self.assertFalse((self.root/'A.txt.part').exists())
        self.transport.failure=None
        def stream(params,**kw):
            yield b'x'
            self.event.set()
            yield b'y'
        self.transport.stream=stream
        with self.assertRaises(UserCancelled):self.api.download('/Freigabe/A.txt',self.root/'A.txt',max_bytes=100)
        self.assertFalse((self.root/'A.txt.part').exists())

    def test_preexisting_partial_is_not_removed(self):
        partial=self.root/'A.txt.part'
        partial.write_bytes(b'anderer Auftrag')
        with self.assertRaises(FileExistsError):
            self.api.download('/Freigabe/A.txt',self.root/'A.txt',max_bytes=100)
        self.assertEqual(partial.read_bytes(),b'anderer Auftrag')

    def test_json_session_error_renewal_only_once(self):
        first=[True]
        def stream(params,**kw):
            self.transport.calls.append(params.copy())
            if first[0]:
                first[0]=False
                yield b'{"success":false,"error":{"code":119}}'
            else:yield self.transport.content
        self.transport.stream=stream
        self.client.renew_session=Mock(return_value=Session('new-synthetic-sid',9999999999))
        self.api.download('/Freigabe/A.txt',self.root/'A.txt',max_bytes=100)
        self.client.renew_session.assert_called_once()
        self.assertEqual(self.transport.calls[-1]['_sid'],'new-synthetic-sid')

    def test_cache_name_identity_readonly_reuse_and_changed_metadata(self):
        count=[]
        def load(path):count.append(path);path.write_bytes(b'inhalt')
        target=self.store.fetch('universal','/Freigabe/A.txt','CON.pdf',6,'1',load,self.event)
        self.assertEqual(target.name,'_CON.pdf')
        self.assertFalse(target.stat().st_mode & stat.S_IWUSR)
        self.assertEqual(self.store.fetch('universal','/Freigabe/A.txt','CON.pdf',6,'1',load,self.event),target)
        self.assertEqual(len(count),1)
        self.store.fetch('universal','/Freigabe/A.txt','CON.pdf',6,'2',load,self.event)
        self.assertEqual(len(count),2)
        other=self.store.fetch('universal','/Andere/A.txt','CON.pdf',6,'1',load,self.event)
        self.assertNotEqual(other.parent,target.parent)
        self.assertEqual(safe_name('a.',self.root),'a')
        reserved = self.store.fetch('drive','json','eintrag.json',2,'1',lambda p:p.write_bytes(b'{}'),self.event)
        self.assertNotEqual(reserved.name,'eintrag.json')
        self.assertEqual(reserved.read_bytes(),b'{}')
        self.assertIn('ä',safe_name('ä.txt',self.root))
        self.assertLess(len(str(self.root/safe_name('x'*400+'.pdf',self.root))),240)
        entry=json.loads((self.store.root/self.store.key('universal','/Freigabe/A.txt')/'eintrag.json').read_text(encoding='utf-8'))
        self.assertNotIn('sid',entry)
        self.assertEqual(entry['source'],'universal')

    def test_retention_uses_last_access_and_never_evicts_for_size(self):
        self.store.clock = lambda: 1
        fetch = lambda key: self.store.fetch('drive', key, key + '.txt', 2, '1',
                                             lambda path: path.write_bytes(b'da'), self.event)
        a, b = fetch('a'), fetch('b')
        self.store.clock = lambda: 6 * 86400
        self.store.touch('drive', 'a', a)
        self.store.max_bytes = 2
        self.store.cleanup()
        self.assertTrue(a.exists() and b.exists())
        self.store.days = 7
        self.store.clock = lambda: 8 * 86400
        with patch.object(Path, 'unlink', side_effect=PermissionError('gesperrt')):
            self.store.cleanup()
        self.assertTrue(b.exists())
        self.store.cleanup()
        self.assertFalse(b.exists())
        self.assertEqual(last_used(self.store.entries()[0]), 6 * 86400)
        self.store.days = None
        self.store.clock = lambda: 300 * 86400
        self.store.cleanup()
        self.assertTrue(a.exists())

    def test_capacity_requires_approval_evicts_least_recent_and_allows_oversize(self):
        self.store.clock = lambda: 1
        def fetch(key, data, **options):
            return self.store.fetch('drive', key, key + '.txt', len(data), '1',
                                    lambda path: path.write_bytes(data), self.event, **options)
        a, b = fetch('a', b'aa'), fetch('b', b'bb')
        self.store.clock = lambda: 10
        self.store.touch('drive', 'a', a)
        self.store.max_bytes = 4
        with self.assertRaises(CacheFull):
            fetch('c', b'cc')
        self.assertTrue(a.exists() and b.exists())
        c = fetch('c', b'cc', make_space=True)
        self.assertFalse(b.exists())
        self.assertTrue(a.exists() and c.exists())
        oversize = fetch('d', b'large', make_space=True)
        self.assertFalse(a.exists() or c.exists())
        self.assertEqual(oversize.read_bytes(), b'large')

    def test_last_access_keeps_legacy_payload_with_metadata_like_name(self):
        from hashlib import sha256
        store = self.store
        store.clock = lambda: 20
        folder = store.root / store.legacy_key('drive', 'old')
        folder.mkdir()
        path = folder / 'nutzung.json'
        path.write_bytes(b'legacy')
        pointer = {'scope': store.scope, 'source': 'drive', 'identity': 'old', 'name': path.name,
                   'size': 6, 'nas_size': 6, 'modified': '1', 'loaded': 10,
                   'sha256': sha256(b'legacy').hexdigest()}
        (folder / 'eintrag.json').write_text(json.dumps(pointer), encoding='utf-8')
        self.assertEqual(last_used(store.entries()[0]), 10)
        store.touch('drive', 'old', path)
        self.assertEqual(path.read_bytes(), b'legacy')
        self.assertEqual(last_used(store.entries()[0]), 20)

    def test_cleanup_removes_missing_payload_and_invalid_metadata_preserves_foreign_files(self):
        store = self.store
        path = store.fetch('drive', 'a', 'a.txt', 1, '1', lambda p: p.write_bytes(b'a'), self.event)
        path.chmod(0o600)
        path.unlink()
        invalid = store.root / ('b' * 32)
        invalid.mkdir()
        (invalid / 'eintrag.json').write_text('kaputt', encoding='utf-8')
        foreign = store.root / ('c' * 32)
        foreign.mkdir()
        (foreign / 'eintrag.json').write_text('kaputt', encoding='utf-8')
        (foreign / 'fremd.txt').write_text('synthetisch', encoding='utf-8')
        store.days = None
        store.cleanup()
        self.assertFalse(path.parent.parent.exists())
        self.assertFalse(invalid.exists())
        self.assertTrue((foreign / 'fremd.txt').is_file())

    def test_remote_preview_then_open_one_download_and_retained_copy(self):
        service=self.service()
        hit=self.hit()
        path=service.remote_file(hit,self.event)
        preview=service.preview(hit,self.event)
        self.assertEqual(preview.kind,'text')
        service.open(hit)
        self.assertEqual(sum(c['method']=='download' for c in self.transport.calls),1)
        service.startfile.assert_called_once_with(str(path))
        service.close()
        self.assertTrue(path.exists())
        self.transport.mtime=2
        service.remote_file(hit,self.event)
        self.assertEqual(sum(c['method']=='download' for c in self.transport.calls),2)

    def test_download_directory_conflict_no_overwrite_and_abort(self):
        service=self.service()
        hit=self.hit()
        a=service.download_to_folder(hit,self.event)
        b=service.download_to_folder(hit,self.event)
        self.assertEqual(a.parent,self.root/'Downloads')
        self.assertNotEqual(a,b)
        self.assertEqual(b.name,a.stem+' (2)'+a.suffix)
        self.assertEqual(a.read_bytes(),self.transport.content)
        self.assertEqual(sum(c['method']=='download' for c in self.transport.calls),1)
        self.assertTrue(a.stat().st_mode & stat.S_IWUSR)
        self.event.set()
        with self.assertRaises(UserCancelled):copy_to_downloads(a,a.parent,'Abbruch.txt',self.event)
        self.assertFalse((a.parent/'Abbruch.txt').exists())
        self.assertFalse(list(a.parent.glob('*.part')))

    def test_config_migrates_old_double_click(self):
        self.assertEqual(Config.from_settings({'doubleclick_browser':True}).doubleclick_action,'browser')
        self.assertEqual(Config.from_settings({}).doubleclick_action,'open')
        self.assertFalse(Config.from_settings({'doubleclick_action':'open','doubleclick_browser':True}).doubleclick_browser)
        import shutil
        shutil.rmtree(self.store.root)
        self.store.cleanup()  # Concurrent cleanup or removed profile must be harmless.
        value=Config.from_settings({'doubleclick_action':'download','download_keep_days':30})
        self.assertEqual(Config.from_settings(value.to_settings()),value)
