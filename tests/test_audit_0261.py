"""Reproduce the six audit causes using synthetic data, no NAS or user folders."""
from dataclasses import replace
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch
from document_search.downloads import DownloadStore, clean_legacy_downloads
from document_search.api.client import DsmClient
from document_search.auth.session import Session
from document_search.drive.api import DriveApi
from document_search.errors import ProtocolError, TransportError
from document_search.thumbnails.cache import cache_key
from tests.test_thumbnails import file_hit


class AuditReproductions(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.cancelled=threading.Event()

    def fetch(self,store,content=b'first',name='Beispiel.txt',modified='1'):
        return store.fetch('drive','synthetic-id',name,len(content),modified,
                           lambda p:p.write_bytes(content),self.cancelled)

    def test_a1_profiles_never_share_physical_copy(self):
        first=DownloadStore(self.root,scope='profile-a')
        second=DownloadStore(self.root,scope='profile-b')
        a=self.fetch(first,b'first')
        b=self.fetch(second,b'other')
        self.assertNotEqual(a,b)
        self.assertEqual(first.peek('drive','synthetic-id',5,'1').read_bytes(),b'first')
        self.assertEqual(second.cached('drive','synthetic-id',size=5,modified='1').read_bytes(),b'other')

    def test_a2_drive_rename_does_not_return_old_name(self):
        store=DownloadStore(self.root,scope='profile-a')
        self.fetch(store,name='Alt.pdf')
        path=self.fetch(store,name='Neu ä.pdf')
        self.assertEqual(path.name,'Neu ä.pdf')

    def test_a3_finder_same_id_different_paths_have_different_keys(self):
        hit=file_hit()
        other=replace(hit, nas_path='/volume/Beispiele/Zweite Datei.jpg')
        self.assertNotEqual(cache_key('profile-a',hit,'tiles_medium'),cache_key('profile-a',other,'tiles_medium'))
        alias = replace(hit, share_path='/alias/Beispiel ä.jpg')
        self.assertEqual(cache_key('profile-a', hit, 'tiles_medium'), cache_key('profile-a', alias, 'tiles_medium'))

    def test_a4_binary_400_uses_one_json_session_control_then_one_retry(self):
        transport=Mock()
        transport.stream.side_effect=[TransportError('HTTP 400',kind='http',status=400),iter([b'image'])]
        transport.post.return_value=dict(success=False,error=dict(code=105))
        client=DsmClient(transport,session=Session('synthetic-old',9999999999))
        client.renew_session=Mock(return_value=Session('synthetic-new',9999999999))
        self.assertEqual(DriveApi(client,self.cancelled).thumbnail('synthetic-id'),b'image')
        self.assertEqual(transport.post.call_count,1)
        self.assertEqual(transport.stream.call_count,2)
        client.renew_session.assert_called_once()

    def test_a5_missing_length_never_publishes_short_download(self):
        transport=Mock()
        transport.download_has_filename=True
        transport.stream.return_value=iter([b'short'])
        api=DriveApi(DsmClient(transport,session=Session('synthetic',9999999999)),self.cancelled)
        target=self.root/'Beispiel.pdf'
        with self.assertRaises(ProtocolError):
            api.download('synthetic-id',target,max_bytes=100,expected_size=100)
        self.assertFalse(target.exists())
        self.assertFalse(target.with_name(target.name+'.part').exists())

    def test_a6_unmarked_temp_folder_is_never_deleted(self):
        foreign=self.root/'sds-drive-other-program'
        foreign.mkdir()
        sentinel=foreign/'synthetic-sentinel.txt'
        sentinel.write_text('retain',encoding='utf-8')
        with patch('document_search.downloads.tempfile.gettempdir',return_value=str(self.root)):
            clean_legacy_downloads()
        self.assertTrue(sentinel.is_file())


def process_fetch(root,scope,content,queue):
    """Spawn-safe worker exercises real OS locking, not a simulated mutex."""
    try:
        store=DownloadStore(root,scope=scope)
        path=store.fetch('drive','synthetic-id','Beispiel.txt',len(content),'1',lambda p:p.write_bytes(content),threading.Event())
        queue.put(('ok',str(path),path.read_bytes()))
    except Exception as error:
        queue.put(('error',type(error).__name__,str(error)))


class StorageHardeningTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.event=threading.Event()
        self.store=DownloadStore(self.root,scope='profile-a')

    def fetch(self,store=None,*,name='Beispiel.txt',content=b'first',modified='1',loader=None):
        store=store or self.store
        return store.fetch('drive','synthetic-id',name,len(content),modified,
                           loader or (lambda p:p.write_bytes(content)),self.event)

    def legacy(self,scope,*,source='drive',identity='synthetic-id',name='Alt.txt'):
        import hashlib,time
        folder=self.root/DownloadStore.legacy_key(source,identity)
        folder.mkdir(exist_ok=True)
        path=folder/name;path.write_bytes(b'first')
        entry=dict(scope=scope,source=source,identity=identity,name=name,nas_name=name,size=5,nas_size=5,
                   modified='1',loaded=time.time(),sha256=hashlib.sha256(b'first').hexdigest())
        (folder/'eintrag.json').write_text(json.dumps(entry),encoding='utf-8')
        return path

    def test_parallel_processes_different_profiles_keep_both_copies(self):
        import multiprocessing
        ctx=multiprocessing.get_context('spawn')
        queue=ctx.Queue()
        workers=[ctx.Process(target=process_fetch,args=(str(self.root),scope,content,queue))
                 for scope,content in [('profile-a',b'first'),('profile-b',b'other')]]
        try:
            for worker in workers: worker.start()
            results=[queue.get(timeout=20) for _ in workers]
            for worker in workers: worker.join(20)
            self.assertTrue(all(w.exitcode==0 for w in workers))
            self.assertTrue(all(r[0]=='ok' for r in results),results)
            self.assertEqual({Path(r[1]).read_bytes() for r in results},{b'first',b'other'})
            b=DownloadStore(self.root,scope='profile-b')
            foreign=b.entries()[0]
            self.store.days=0;self.store.cleanup()
            self.assertEqual(b.cached('drive','synthetic-id',size=5,modified='1').read_bytes(),b'other')
            self.assertFalse(self.store.remove(foreign['key']))
            self.assertEqual([e['scope'] for e in b.entries()],['profile-b'])
        finally:
            for worker in workers:
                if worker.is_alive(): worker.terminate();worker.join()
            queue.close()

    def test_parallel_instances_same_profile_publish_one_consistent_generation(self):
        import concurrent.futures,time
        other=DownloadStore(self.root,scope='profile-a')
        calls=[]
        def load(path):
            calls.append(1);time.sleep(.05);path.write_bytes(b'first')
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            jobs=[pool.submit(self.fetch,store,loader=load) for store in (self.store,other)]
            paths=[job.result(5) for job in jobs]
        self.assertEqual(len(calls),1)
        self.assertEqual(paths[0],paths[1])
        self.assertEqual(other.entries()[0]['sha256'],self.store.entries()[0]['sha256'])
        self.assertEqual(len(list(paths[0].parent.parent.glob('v-*'))),1)

    def test_matching_legacy_migrates_without_download_foreign_or_missing_scope_stay(self):
        old=self.legacy('profile-a')
        loader=Mock(side_effect=AssertionError('Verifizierte Altkopie reicht'))
        new=self.fetch(name='Neu ä.txt',loader=loader)
        self.assertEqual(new.name,'Neu ä.txt')
        self.assertEqual(new.read_bytes(),b'first')
        self.assertFalse(old.exists())
        for scope in (None,'profile-b',''):
            with self.subTest(scope=scope):
                old=self.legacy(scope,identity='legacy-'+str(scope),name='Fremd.txt')
                self.store.cleanup()
                self.assertTrue(old.exists())
                self.assertFalse(self.store.remove(old.parent.name))

    def test_old_account_hash_migrates_only_for_this_connection(self):
        from document_search.downloads import account_scope
        import hashlib
        old_scope=hashlib.sha256(b'https://nas.example.invalid\0synthetisch').hexdigest()
        old=self.legacy(old_scope)
        store=DownloadStore(self.root,scope=account_scope('https://nas.example.invalid','synthetisch'),legacy_scopes=(old_scope,))
        self.fetch(store,loader=Mock(side_effect=AssertionError('Kein Download')))
        self.assertFalse(old.exists())

    def test_corrupt_manifest_symlink_missing_and_same_size_tampering_fail_closed(self):
        import stat
        path=self.fetch()
        current=self.root/self.store.key('drive','synthetic-id')/'eintrag.json'
        saved=current.read_bytes()
        self.store._index[self.store.key('drive','synthetic-id')]=dict(path='synthetic-foreign',scope='profile-a')
        self.assertEqual(self.store.peek('drive','synthetic-id',5,'1'),path)
        path.chmod(stat.S_IRUSR|stat.S_IWUSR);path.write_bytes(b'other')
        self.assertIsNone(self.store.peek('drive','synthetic-id',5,'1'))
        path.write_bytes(b'first')
        for payload in (b'{',b'{}',saved.replace(b'profile-a',b'profile-b')):
            current.write_bytes(payload)
            self.assertIsNone(self.store.cached('drive','synthetic-id'))
        current.write_bytes(saved)
        path.unlink()
        self.assertIsNone(self.store.cached('drive','synthetic-id'))
        outside=self.root/'synthetic-outside.txt';outside.write_bytes(b'first')
        path.symlink_to(outside)
        self.assertIsNone(self.store.cached('drive','synthetic-id'))
        self.assertFalse(self.store.remove(self.store.key('drive','synthetic-id')))
        self.assertEqual(outside.read_bytes(),b'first')

    def test_rename_safe_windows_name_old_versions_removed_and_locked_versions_counted(self):
        old=self.fetch(name='Alt.pdf')
        original=Path.unlink
        def locked(path,*args,**kwargs):
            if path==old: raise PermissionError('Synthetische Dateisperre')
            return original(path,*args,**kwargs)
        with patch.object(Path,'unlink',locked):
            new=self.fetch(name='CON: ä.pdf')
            self.assertEqual(new.name,'CON_ ä.pdf')
            self.assertTrue(old.exists())
            self.assertEqual(self.store.disk_usage(),10)
            self.store.max_bytes=4;self.store.cleanup()
            self.assertGreaterEqual(self.store.disk_usage(),5)
        self.store.cleanup()
        self.assertFalse(old.exists())
        self.assertTrue(new.exists())
        self.assertEqual(self.store.disk_usage(),5)

    def test_legacy_file_exchange_during_copy_cannot_publish_other_profile_bytes(self):
        old=self.legacy('profile-a')
        import shutil
        original=shutil.copyfile
        def exchanged(source,target,*args,**kwargs):
            old.write_bytes(b'other')
            return original(source,target,*args,**kwargs)
        with patch('document_search.downloads.shutil.copyfile',side_effect=exchanged):
            with self.assertRaises(ProtocolError): self.fetch(name='Neu.txt')
        self.assertIsNone(self.store.cached('drive','synthetic-id'))
        self.assertTrue(old.exists())

    def test_cancel_before_manifest_publish_preserves_previous_file_and_pointer(self):
        old=self.fetch()
        original=self.store._write_manifest
        pointer=self.root/self.store.key('drive','synthetic-id')/'eintrag.json'
        previous=pointer.read_bytes()
        def update(path,value):
            if path!=pointer and value.get('pending') is False: self.event.set()
            original(path,value)
        with patch.object(self.store,'_write_manifest',side_effect=update):
            from document_search.errors import UserCancelled
            with self.assertRaises(UserCancelled): self.fetch(name='Neu.txt',modified='2',content=b'other')
        self.assertEqual(pointer.read_bytes(),previous)
        self.assertEqual(old.read_bytes(),b'first')
        self.assertEqual(self.store.disk_usage(),5)

    def test_unknown_file_and_foreign_symlink_are_never_removed(self):
        path=self.fetch()
        unknown=path.parent/'unmarked-sentinel.txt';unknown.write_text('retain',encoding='utf-8')
        self.store.days=0;self.store.cleanup()
        self.assertTrue(unknown.exists())
        outside=self.root/'foreign';outside.mkdir()
        sentinel=outside/'data.txt';sentinel.write_text('retain',encoding='utf-8')
        link=self.root/('b'*32);link.symlink_to(outside,target_is_directory=True)
        self.assertFalse(self.store.remove(link.name))
        self.assertTrue(sentinel.exists())

    def test_replaced_root_symlink_never_reads_or_cleans_its_target(self):
        store=DownloadStore(self.root/'cache',scope='profile-a')
        outside=DownloadStore(self.root/'outside',scope='profile-a')
        target=self.fetch(outside)
        (self.root/'cache').rmdir()
        (self.root/'cache').symlink_to(self.root/'outside',target_is_directory=True)
        store.days=0;store.cleanup()
        self.assertTrue(target.exists())
        self.assertEqual(store.entries(),[])
        self.assertIsNone(store.cached('drive','synthetic-id'))
        from document_search.errors import ConfigurationError
        with self.assertRaises(ConfigurationError): self.fetch(store)

    def test_scope_normalization_and_empty_scope_rejection(self):
        from document_search.downloads import account_scope
        self.assertEqual(account_scope('https://NAS.example.invalid:443/','synthetisch'),account_scope('https://nas.example.invalid','synthetisch'))
        self.assertNotEqual(account_scope('https://nas.example.invalid','eins'),account_scope('https://nas.example.invalid','zwei'))
        with self.assertRaises(Exception): DownloadStore(self.root,scope='')
        with self.assertRaises(Exception): account_scope('https://nas.example.invalid',' ')

    def test_stale_cleanup_snapshot_never_deletes_fresh_generation(self):
        self.fetch()
        old=self.store.entries()[0]
        fresh=self.fetch(modified='2',content=b'other')
        self.assertFalse(self.store.remove(old['key'],expected_generation=old['generation']))
        self.assertTrue(fresh.exists())

    def test_corrupt_cache_cannot_be_reported_as_a_route_and_cancellation_is_forwarded(self):
        from document_search.config.settings import Config
        from document_search.downloads import account_scope
        from document_search.search.service import DocumentService
        from document_search.search.models import SearchHit
        from document_search.errors import UserCancelled
        config=Config(dsm_url='https://nas.example.invalid',username='synthetisch')
        store=DownloadStore(self.root,scope=account_scope(config.dsm_url,config.username))
        hit=SearchHit('Beispiel.txt','/Freigabe/Beispiel.txt','',False,size=5,modified='1')
        path=store.fetch('universal',hit.share_path,hit.name,5,'1',lambda p:p.write_bytes(b'first'),self.event)
        service=DocumentService(config,download_store=store)
        self.assertIsNotNone(service.route(hit,self.event))
        def info(share):
            self.event.set();raise UserCancelled()
        api=Mock();api.info.side_effect=info
        with patch.object(service,'file_station',return_value=api) as factory:
            with self.assertRaises(UserCancelled): service.cached_file(hit,self.event)
            self.assertIs(factory.call_args.args[0],self.event)
        self.event.clear()
        path.chmod(0o600);path.write_bytes(b'other')
        self.assertIsNone(service.route(hit,self.event))

    def test_closing_cleanup_does_not_hash_files_on_gui_thread(self):
        self.fetch()
        with patch('document_search.downloads.file_digest',side_effect=AssertionError('Kein Datei-Hash beim Schließen')):
            self.store.cleanup(closing=True)



class BinaryDriveHardeningTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.event=threading.Event()
        self.transport=Mock();self.transport.timeout=8;self.transport.download_has_filename=True
        self.client=DsmClient(self.transport,session=Session('synthetic-old',9999999999))
        self.client.renew_session=Mock(return_value=Session('synthetic-new',9999999999))
        self.api=DriveApi(self.client,self.event)

    def error(self): return TransportError('HTTP 400',kind='http',status=400)

    def test_successful_or_ambiguous_control_preserves_original_error_no_renewal(self):
        from document_search.errors import UserCancelled
        for result in (dict(success=True,data=dict(items=[])),dict(success=True,data={}),
                       dict(success=False,error=dict(code=405)),TransportError('Netzwerk',kind='network')):
            with self.subTest(result=type(result).__name__):
                original=self.error()
                self.transport.reset_mock();self.client.renew_session.reset_mock()
                self.transport.stream.side_effect=original
                self.transport.post.side_effect=result if isinstance(result,Exception) else None
                self.transport.post.return_value=result
                with self.assertRaises(TransportError) as failure: self.api.thumbnail('synthetic-id')
                self.assertIs(failure.exception,original)
                self.client.renew_session.assert_not_called()
                self.assertEqual(self.transport.post.call_count,1)
                self.assertEqual(self.transport.timeout,8)
                params=self.transport.post.call_args.args[0]
                self.assertEqual(json.loads(params['limit']),1)
                self.assertEqual(params['_sid'],'synthetic-old')

    def test_invalid_session_renewal_once_then_repeated_400_stops_without_probe_loop(self):
        self.transport.stream.side_effect=[self.error(),self.error()]
        self.transport.post.return_value=dict(success=False,error=dict(code=105))
        with self.assertRaises(TransportError): self.api.thumbnail('synthetic-id')
        self.assertEqual(self.transport.stream.call_count,2)
        self.assertEqual(self.transport.post.call_count,1)
        self.client.renew_session.assert_called_once()
        self.assertEqual(self.transport.stream.call_args.args[0]['_sid'],'synthetic-new')

    def test_control_and_binary_retry_consume_budget_and_use_bounded_timeout(self):
        self.transport.stream.side_effect=[self.error(),iter([b'complete'])]
        def post(params):
            self.assertEqual(self.transport.timeout,5)
            return dict(success=False,error=dict(code=105))
        self.transport.post.side_effect=post
        with self.api.request_budget(2):
            from document_search.errors import ConfigurationError
            with self.assertRaises(ConfigurationError): self.api.thumbnail('synthetic-id')
        self.assertEqual(self.api.request_count,2)
        self.assertEqual(self.transport.stream.call_count,1)
        self.assertEqual(self.transport.timeout,8)

    def test_cancel_before_probe_during_probe_and_before_retry_never_reopens(self):
        from document_search.errors import UserCancelled
        for point in ('before','during','retry'):
            with self.subTest(point=point):
                self.event.clear();self.transport.reset_mock();self.client.renew_session.reset_mock()
                def stream(*args,**kwargs):
                    if point=='before': self.event.set()
                    raise self.error()
                self.transport.stream.side_effect=stream
                def post(params):
                    if point=='during': self.event.set()
                    return dict(success=False,error=dict(code=105))
                self.transport.post.side_effect=post
                def renew():
                    if point=='retry': self.event.set()
                    return Session('synthetic-new',9999999999)
                self.client.renew_session.side_effect=renew
                with self.assertRaises(UserCancelled): self.api.thumbnail('synthetic-id')
                self.assertEqual(self.transport.stream.call_count,1)
                if point=='before': self.transport.post.assert_not_called()

    def test_no_renew_permission_and_pdf_missing_thumbnail_do_not_login(self):
        from document_search.errors import SessionExpired
        self.transport.stream.side_effect=self.error()
        self.transport.post.return_value=dict(success=False,error=dict(code=105))
        self.client.renew_session=None
        with self.assertRaises(SessionExpired): self.api.thumbnail('synthetic-pdf')
        self.assertEqual(self.transport.stream.call_count,1)

    def test_known_unknown_and_zero_sizes_and_no_partial_after_retry(self):
        for content,size,valid in ((b'abc',3,True),(b'',0,True),(b'abc',None,True),(b'abc',100,False)):
            with self.subTest(size=size):
                target=self.root/('size-'+str(size)+'.txt')
                self.transport.stream.side_effect=None
                self.transport.stream.return_value=iter([content])
                if valid:
                    self.api.download('synthetic-id',target,max_bytes=200,expected_size=size)
                    self.assertEqual(target.read_bytes(),content)
                else:
                    with self.assertRaises(ProtocolError): self.api.download('synthetic-id',target,max_bytes=200,expected_size=size)
                    self.assertFalse(target.exists())
                self.assertFalse(target.with_name(target.name+'.part').exists())
        self.transport.stream.side_effect=[self.error(),iter([b'complete'])]
        self.transport.post.return_value=dict(success=False,error=dict(code=105))
        target=self.root/'retry.txt'
        self.api.download('synthetic-id',target,max_bytes=100,expected_size=8)
        self.assertEqual(target.read_bytes(),b'complete')
        self.client.renew_session.assert_called_once()

    def test_two_simultaneous_expiries_share_one_session_manager_login(self):
        import concurrent.futures
        from document_search.config.settings import Config
        from document_search.search.service import DocumentService
        from tests.fakes import MemoryStore
        barrier=threading.Barrier(2)
        counts={'login':0}
        lock=threading.Lock()
        class Transport:
            timeout=8
            def stream(inner,params,**kwargs):
                if params['_sid']=='synthetic-old':
                    barrier.wait(3)
                    raise TransportError('HTTP 400',kind='http',status=400)
                yield b'image'
            def post(inner,params):
                if params['api']=='SYNO.API.Auth':
                    with lock: counts['login']+=1
                    return dict(success=True,data=dict(sid='synthetic-new'))
                return dict(success=False,error=dict(code=105))
        transport=Transport()
        service=DocumentService(Config(dsm_url='https://nas.example.invalid',username='synthetisch'),store=MemoryStore(),
            client_factory=lambda session:DsmClient(transport,session=session))
        vault=service.vault()
        vault.save_session(Session('synthetic-old',9999999999))
        vault.save_device('synthetic-device','synthetic-device-id')
        vault.remember_password('synthetic-password')
        apis=[service.drive_api(threading.Event()) for _ in range(2)]
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            results=list(pool.map(lambda api:api.thumbnail('synthetic-id'),apis))
        self.assertEqual(results,[b'image',b'image'])
        self.assertEqual(counts['login'],1)

    def test_non_400_and_cancelled_stream_never_probe(self):
        from document_search.errors import UserCancelled
        for error in (TransportError('404',kind='http',status=404),TransportError('Timeout',kind='timeout'),UserCancelled()):
            self.transport.stream.side_effect=error
            with self.assertRaises(type(error)): self.api.thumbnail('synthetic-id')
        self.transport.post.assert_not_called()
        self.client.renew_session.assert_not_called()


from tests import test_ui as ui_fixture


class AuditUiTests(unittest.TestCase):
    setUpClass=classmethod(ui_fixture.UiTests.setUpClass.__func__)
    setUp=ui_fixture.UiTests.setUp
    tearDown=ui_fixture.UiTests.tearDown
    wait=ui_fixture.UiTests.wait

    def test_history_scope_validation_and_corruption_update_cached_result(self):
        from document_search.search.models import SearchHit
        from document_search.drive.paths import Availability
        hit=SearchHit('Beispiel.txt','/Freigabe/Beispiel.txt','',False,size=5,modified='1')
        store=self.service.storage()
        path=store.fetch('universal',hit.share_path,hit.name,5,'1',lambda p:p.write_bytes(b'first'),threading.Event())
        other=DownloadStore(store.root,scope='synthetic-other-profile')
        foreign=other.fetch('universal',hit.share_path,hit.name,5,'1',lambda p:p.write_bytes(b'other'),threading.Event())
        route=self.service.route(hit)
        self.assertEqual(route.availability,Availability.CACHED)
        self.window.model.append_rows([(hit,route)])
        self.window.show_download_history()
        self.wait(lambda:not self.window.jobs)
        dialog=self.window.download_history
        self.assertEqual(len(dialog.rows),1)
        self.assertEqual(Path(dialog.rows[0]['path']).read_bytes(),b'first')
        path.chmod(0o600);path.write_bytes(b'other')
        self.service.startfile=Mock()
        self.service.reveal_files=Mock()
        dialog.table.selectRow(0)
        dialog.open();self.wait(lambda:not self.window.jobs)
        dialog.reveal();self.wait(lambda:not self.window.jobs)
        self.service.startfile.assert_not_called()
        self.service.reveal_files.assert_not_called()
        dialog.refresh();self.wait(lambda:not self.window.jobs)
        self.assertEqual(dialog.rows,[])
        self.assertIsNone(self.window.model.rows[0][1])
        self.assertTrue(foreign.exists())
        self.assertEqual(other.entries()[0]['scope'],'synthetic-other-profile')
        dialog.close()

    def test_profile_change_during_history_read_discards_old_rows(self):
        from dataclasses import replace
        store=self.service.storage()
        store.fetch('drive','drive:synthetic','Beispiel.txt',5,'1',lambda p:p.write_bytes(b'first'),threading.Event())
        entered=threading.Event();release=threading.Event()
        original=store.entries
        config=self.service.config
        def delayed(**kwargs):
            entered.set()
            if not release.wait(2): raise AssertionError('Testfreigabe fehlt')
            return original(**kwargs)
        try:
            with patch.object(store,'entries',side_effect=delayed):
                self.window.show_download_history()
                self.wait(entered.is_set)
                self.service.config=replace(config,username='synthetic-other-profile')
                release.set()
                self.wait(lambda:not self.window.jobs)
                self.assertEqual(self.window.download_history.rows,[])
                self.window.download_history.close()
        finally:
            release.set();self.service.config=config

    def test_profile_change_during_file_preparation_cannot_open_old_result(self):
        from document_search.search.models import SearchHit
        from document_search.drive.paths import ResolvedPath,Availability
        from document_search.search.service import DocumentService
        entered=threading.Event();release=threading.Event()
        hit=SearchHit('Beispiel.txt','/Freigabe/Beispiel.txt','',False,size=5,modified='1')
        path=Path(self.directory.name)/'Beispiel.txt';path.write_bytes(b'first')
        self.service.startfile=Mock()
        old=self.window.service
        def delayed(*args,**kwargs):
            self.assertIs(kwargs.get("service"),old)
            entered.set()
            if not release.wait(2): raise AssertionError('Testfreigabe fehlt')
            return ResolvedPath(str(path),True,Availability.CACHED),5,False
        try:
            with patch.object(self.window.files,'prepare',side_effect=delayed):
                self.window.files.act(hit)
                self.wait(entered.is_set)
                self.window.service=DocumentService(old.config)
                release.set();self.wait(lambda:not self.window.jobs)
                old.startfile.assert_not_called()
        finally:
            release.set();self.window.service=old

    def test_history_hashes_are_on_workers_and_close_does_not_hash(self):
        from document_search import downloads
        store=self.service.storage()
        store.fetch('drive','drive:synthetic','Beispiel.txt',5,'1',lambda p:p.write_bytes(b'first'),threading.Event())
        main_thread=threading.get_ident()
        seen=[]
        digest=downloads.file_digest
        def record(*args,**kwargs):
            seen.append(threading.get_ident())
            return digest(*args,**kwargs)
        with patch('document_search.downloads.file_digest',side_effect=record):
            self.window.show_download_history()
            self.wait(lambda:not self.window.jobs)
            self.window.download_history.close()
            self.window.close()
            self.app.processEvents()
        self.assertTrue(seen)
        self.assertNotIn(main_thread,seen)
