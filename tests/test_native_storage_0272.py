"""Fixed anonymous native evidence and synthetic errors, no Windows/NAS access."""
from dataclasses import replace
from pathlib import Path
import ctypes
import json
import threading
import time
import unittest
from unittest.mock import Mock,patch
from document_search.drive.native_storage import NativeStorage,NativeMetadataCache,WindowsStorageApi
from document_search.drive.paths import PathResolver,PathMapping,Availability,ResolvedPath
from document_search.storage_status import storage_status,storage_diagnosis
from document_search.search.models import SearchHit

FIXTURE=Path(__file__).parent/'fixtures/native_storage_0272.json'


def cloud(**values):
    return replace(NativeStorage(attributes=0x420,path_attributes=0x420,reparse_tag=0x9000601a,
        logical_size=536576,cloud_state=9,syncroot_ok=True,syncroot_hresult=0,
        standard_hresult=0,on_disk_bytes=536576,pin_state=0),**values)


class NativeStorageTests(unittest.TestCase):
    def route(self,evidence):
        reader=Mock();reader.get.return_value=evidence
        resolver=PathResolver((PathMapping('/Synthetisch',r'X:\Synthetisch'),),canonicalize=lambda p:p,native_reader=reader,root_probe=lambda _:True)
        return resolver.resolve('/Synthetisch/Beispiel.pdf')

    def test_all_twelve_native_samples_and_full_sync_have_exact_status_text(self):
        rows=json.loads(FIXTURE.read_text(encoding='utf-8'))
        self.assertEqual(len(rows),12)
        from collections import Counter
        self.assertEqual(Counter(row['phase'] for row in rows),dict(vor_umstellung=3,nur_online=3,lokal_verfuegbar=3,dauerhaft_angeheftet=3))
        for phase in {row['phase'] for row in rows}:
            self.assertEqual(len({json.dumps(row,sort_keys=True) for row in rows if row['phase']==phase}),1)
        for row in rows:
            phase=row.pop('phase');evidence=NativeStorage(**row)
            expected=('online','online_cloud','Online only') if phase=='nur_online' else (
                ('pinned','synology_pinned','Always available locally') if phase=='dauerhaft_angeheftet' else ('cloud_local','local_available','Local'))
            self.assertEqual(evidence.classification()[0],expected[0])
            path=self.route(evidence);status=storage_status(path)
            self.assertEqual((status.icon,status.text),expected[1:])
            self.assertEqual(path.content_available,expected[0]!='online')
        full=NativeStorage(attributes=0x20,path_attributes=0x20,reparse_tag=0,logical_size=4096,
                           cloud_state=0,syncroot_ok=False,syncroot_hresult=0x80070001)
        status=storage_status(self.route(full))
        self.assertEqual(status.icon,'synology_pinned')
        self.assertEqual(status.text,'Always available locally')
        self.assertNotIn('Anheftung ist bestätigt',status.explanation)

    def test_regular_local_file_inside_registered_syncroot_is_valid(self):
        hit=SearchHit('Beispiel.pdf','/Synthetisch/Beispiel.pdf','',False)
        for registered in (True,False,None):
            for size in (0,4096):
                with self.subTest(registered=registered,size=size):
                    native=NativeStorage(attributes=0x20,path_attributes=0x20,reparse_tag=0,
                        logical_size=size,cloud_state=0,syncroot_ok=registered,
                        syncroot_hresult=0 if registered else None)
                    self.assertEqual(native.classification(),('local','native_regular_local'))
                    route=self.route(native)
                    self.assertTrue(route.content_available)
                    diagnosis=storage_diagnosis(hit,route)
                    self.assertEqual(diagnosis['asset_id'],'synology_pinned')
                    self.assertEqual(diagnosis['status_text'],'Always available locally')
                    self.assertFalse(diagnosis['pin_proven'])
                    self.assertFalse(diagnosis['online_placeholder'])
                    self.assertEqual(diagnosis['synchronisationsmodus'],'unknown')
                    self.assertEqual(diagnosis['synchronisationsnachweis'],'native_regular_file')
                    self.assertEqual(diagnosis['cloud_syncroot_verifiziert'],registered)

    def test_syncroot_registration_does_not_override_placeholder_conflicts(self):
        regular=NativeStorage(attributes=0x20,path_attributes=0x20,reparse_tag=0,
            logical_size=4096,cloud_state=0,syncroot_ok=True,syncroot_hresult=0)
        for changes in (dict(cloud_state=9),dict(attributes=0x420,path_attributes=0x420),
                        dict(attributes=0x400020,path_attributes=0x400020),
                        dict(attributes=0x1020,path_attributes=0x1020),
                        dict(logical_size=None),dict(logical_size=-1)):
            with self.subTest(changes=changes):
                native=replace(regular,**changes)
                self.assertEqual(native.classification()[0],'unknown')
                route=self.route(native)
                self.assertFalse(route.content_available)
                self.assertIsNone(storage_status(route,SearchHit('Beispiel.pdf','/Synthetisch/Beispiel.pdf','',False)))

    def test_unknown_and_conflicting_evidence_never_authorizes_content(self):
        bad=[cloud(attributes=0x180420,path_attributes=0x180420),cloud(pin_state=1),cloud(syncroot_ok=False),
             cloud(on_disk_bytes=0),cloud(logical_size=None),cloud(on_disk_bytes=-1),cloud(standard_hresult=1),
             cloud(cloud_state=0xffffffff),cloud(attributes=0x20),cloud(reparse_tag=0),cloud(error='cloud_api_unavailable'),
             cloud(reparse_tag=0xA000000C),cloud(pin_state=4),cloud(cloud_state='9'),cloud(cloud_state=-1),cloud(pin_state=True)]
        for evidence in bad:
            with self.subTest(evidence=evidence):
                self.assertEqual(evidence.classification()[0],'unknown')
                route=self.route(evidence)
                self.assertEqual(route.availability,Availability.UNKNOWN)
                self.assertFalse(route.content_available)
                self.assertIsNone(storage_status(route))
        # Historical Python lstat values are not native Cloud Files evidence.
        for flags in (0x400020,0x20,0x80020):
            self.assertEqual(NativeStorage(attributes=flags,reparse_tag=0).classification()[0],'unknown')

    def test_zero_bytes_size_rounding_and_recall_have_defined_meanings(self):
        self.assertEqual(cloud(logical_size=0,on_disk_bytes=0).classification()[0],'cloud_local')
        self.assertEqual(cloud(logical_size=536575,on_disk_bytes=536576).classification()[0],'cloud_local')
        self.assertEqual(cloud(logical_size=536577,on_disk_bytes=536576).classification()[0],'unknown')
        self.assertEqual(cloud(cloud_state=0x39,on_disk_bytes=0).classification()[0],'online')
        self.assertEqual(cloud(attributes=0x401620,path_attributes=0x401620,reparse_tag=0x9000401a,cloud_state=0x39,on_disk_bytes=0).classification()[0],'online')

    def test_cache_is_single_flight_bounded_invalidated_and_time_limited(self):
        calls=[];release=threading.Event();release.set()
        def capture(path):calls.append(path);release.wait();return cloud()
        reader=NativeMetadataCache(capture,ttl=10,timeout=.02,limit=4)
        for _ in range(20):self.assertEqual(reader.get(r'X:\Synthetisch\Beispiel.pdf').classification()[0],'cloud_local')
        self.assertEqual(len(calls),1)
        reader.invalidate();reader.get(r'X:\Synthetisch\Beispiel.pdf');self.assertEqual(len(calls),2)
        for n in range(20):reader.get(rf'X:\Synthetisch\Beispiel {n}.pdf')
        self.assertEqual(len(reader.entries),4)
        release.clear();self.addCleanup(release.set)
        started=time.monotonic()
        for n in range(10):self.assertEqual(reader.get(rf'X:\Synthetisch\Langsam {n}.pdf').classification()[0],'unknown')
        self.assertLess(time.monotonic()-started,.3)
        self.assertLessEqual(len(reader.pending),4)
        self.assertLessEqual(reader.queue.qsize(),2)
        self.assertTrue(all(v.error in {'native_metadata_timeout','native_workers_busy'} for v in [reader.get(r'X:\Synthetisch\Extra.pdf')]))

    def test_native_binding_opens_only_read_attributes_and_reads_fixed_fields(self):
        kernel=Mock();api=Mock()
        kernel.GetFileAttributesW.return_value=0x80420
        kernel.CreateFileW.return_value=1234
        def tags(handle,kind,pointer,size):
            self.assertEqual(kind,9);self.assertEqual(size,8)
            pointer._obj.attributes=0x80420;pointer._obj.tag=0x9000601a;return 1
        kernel.GetFileInformationByHandleEx.side_effect=tags
        kernel.GetFileSizeEx.side_effect=lambda handle,size:(setattr(size._obj,'value',536576) or 1)
        api.CfGetPlaceholderStateFromAttributeTag.return_value=9
        api.CfGetSyncRootInfoByPath.return_value=0
        def standard(handle,kind,buffer,size,returned):
            self.assertEqual(kind,1)
            ctypes.memmove(buffer,(536576).to_bytes(8,'little')+b'\0'*24+(1).to_bytes(4,'little')+(1).to_bytes(4,'little'),40)
            returned._obj.value=40;return 0
        api.CfGetPlaceholderInfo.side_effect=standard
        visibility=Mock();visibility.RtlSetThreadPlaceholderCompatibilityMode.return_value=1
        with patch('ctypes.WinDLL',create=True,side_effect=[kernel,api,visibility]),patch('builtins.open',side_effect=AssertionError('No content')):
            native=WindowsStorageApi().capture(r'X:\Synthetisch\Beispiel.pdf')
        self.assertEqual(native.classification()[0],'pinned')
        args=kernel.CreateFileW.call_args.args
        self.assertEqual(args[1:3],(0x80,7));self.assertEqual(args[4],3)
        self.assertTrue(args[5]&0x00200000)
        kernel.ReadFile.assert_not_called();kernel.WriteFile.assert_not_called();kernel.CloseHandle.assert_called_once_with(1234)

    def test_nas_only_is_semantic_not_a_false_windows_placeholder(self):
        for source in ('universal','drive'):
            hit=SearchHit('Beispiel.pdf','/Synthetisch/Beispiel.pdf','',False,source=source)
            status=storage_status(None,hit)
            self.assertEqual(status.icon,'online_cloud');self.assertEqual(status.kind,'nas_only')
            self.assertEqual(status.text,'Online only')
            diagnosis=storage_diagnosis(hit,None)
            self.assertFalse(diagnosis['online_placeholder']);self.assertTrue(diagnosis['api_lesbar'])
            self.assertNotIn(hit.share_path,str(diagnosis));self.assertNotIn(hit.name,str(diagnosis))
            self.assertIsNone(storage_status(None,replace(hit,readable=False)))
        self.assertIsNone(storage_status(None,replace(hit,source='unknown')))
        self.assertIsNone(storage_status(None))

    def test_cloud_partial_protects_shell_even_when_python_flags_say_local(self):
        from types import SimpleNamespace
        from document_search.thumbnails.windows import shell_thumbnail,IN_CACHE_ONLY
        factory=Mock(return_value=None)
        with patch('builtins.open',side_effect=AssertionError('No contents')):
            shell_thumbnail(r'X:\Synthetisch\Beispiel.pdf',lstat=lambda _:SimpleNamespace(st_file_attributes=0x20),factory=factory,cache_only=True)
        self.assertTrue(factory.call_args.args[2]&IN_CACHE_ONLY)
        from document_search.thumbnails.source import local_thumbnail
        online=self.route(cloud(cloud_state=0x39,on_disk_bytes=0))
        hit=SearchHit('Beispiel.pdf','/Synthetisch/Beispiel.pdf','',False,extension='pdf')
        service=Mock();service.resolver.validated.return_value=(online,None)
        with patch('document_search.thumbnails.source.shell_thumbnail',return_value=None) as shell,patch('document_search.thumbnails.pdf.pdf_thumbnail',side_effect=AssertionError('No original PDF')):
            self.assertIsNone(local_thumbnail(service,hit,online,threading.Event()))
        shell.assert_called_once_with(online.path,cache_only=True)

    def test_local_mapping_to_unc_is_not_scanned_as_local_content(self):
        reader=Mock()
        resolver=PathResolver((PathMapping('/Synthetisch','\\\\files.example.invalid\\Synthetisch'),),
                              canonicalize=Mock(side_effect=AssertionError('No SMB scan')),native_reader=reader,
                              root_probe=lambda _:True)
        self.assertIsNone(resolver.resolve('/Synthetisch/Beispiel.pdf'))
        reader.get.assert_not_called()

    def test_native_handle_closes_on_cloud_api_failure(self):
        kernel=Mock();kernel.GetFileAttributesW.return_value=0x420;kernel.CreateFileW.return_value=1234
        def tags(handle,kind,pointer,size):pointer._obj.attributes=0x420;pointer._obj.tag=0x9000601a;return 1
        kernel.GetFileInformationByHandleEx.side_effect=tags
        kernel.GetFileSizeEx.side_effect=lambda handle,size:(setattr(size._obj,'value',1024) or 1)
        visibility=Mock();visibility.RtlSetThreadPlaceholderCompatibilityMode.return_value=1
        with patch('ctypes.WinDLL',create=True,side_effect=[kernel,OSError('synthetic unavailable'),visibility]):
            result=WindowsStorageApi().capture(r'X:\Synthetisch\Beispiel.pdf')
        self.assertEqual(result.error,'cloud_api_unavailable')
        self.assertEqual(result.classification()[0],'unknown')
        kernel.CloseHandle.assert_called_once_with(1234)

    def test_runtime_identity_has_version_source_and_only_safe_commit_metadata(self):
        from document_search.runtime_identity import runtime_identity
        from document_search import __version__
        value=runtime_identity()
        self.assertEqual(value['version'],__version__)
        self.assertIn(value['herkunft'],('Git-Arbeitsbaum','Python-Quellcode','gepackt'))
        if value['git_commit']:self.assertRegex(value['git_commit'],r'^[0-9a-f]{40,64}$')
        self.assertEqual(value['lokale_aenderungen'],'nicht geprüft')
        self.assertNotIn('/workspace',json.dumps(value));self.assertNotIn('X:',json.dumps(value))

    def test_native_pin_without_drive_mapping_is_not_a_synology_pin_claim(self):
        hit=SearchHit('Beispiel.pdf','/Synthetisch/Beispiel.pdf','',False)
        route=replace(self.route(cloud(attributes=0x80420,path_attributes=0x80420,pin_state=1)),drive_mapping=False)
        diagnosis=storage_diagnosis(hit,route)
        self.assertEqual(diagnosis['asset_id'],'synology_pinned')
        self.assertEqual(diagnosis['status_text'],'Always available locally')
        self.assertFalse(diagnosis['pin_proven'])

    def test_native_evidence_overrides_inconsistent_constructor_defaults(self):
        partial=cloud(cloud_state=0x39,on_disk_bytes=0)
        route=ResolvedPath(r'X:\Synthetisch\Beispiel.pdf',True,Availability.LOCAL,native_storage=partial)
        self.assertEqual(route.availability,Availability.ONLINE)
        self.assertFalse(route.content_available)
        unknown=replace(route,native_storage=cloud(error='cloud_api_unavailable'))
        self.assertEqual(unknown.availability,Availability.UNKNOWN)
        self.assertFalse(unknown.content_available)
        pinned=replace(route,native_storage=cloud(attributes=0x80420,path_attributes=0x80420,pin_state=1),drive_mapping=True)
        hit=SearchHit('Beispiel.pdf','/Synthetisch/Beispiel.pdf','',False)
        diagnosis=storage_diagnosis(hit,pinned)
        self.assertTrue(diagnosis['pinned_flag']);self.assertTrue(diagnosis['pin_proven'])

    def test_native_worker_limit_is_shared_across_resolver_instances(self):
        release=threading.Event();entered=[];lock=threading.Lock()
        def capture(path):
            with lock:entered.append(1)
            release.wait();return cloud()
        readers=[NativeMetadataCache(capture,timeout=.01) for _ in range(12)]
        try:
            for n,reader in enumerate(readers):reader.get(rf'X:\Synthetisch\Beispiel {n}.pdf')
            self.assertLessEqual(len(entered),2)
            self.assertLessEqual(sum(len(reader.pending) for reader in readers),4)
        finally:
            release.set()
            readers[0].queue.join()

    def test_local_junction_resolving_to_unc_never_uses_native_local_probe(self):
        reader=Mock()
        def canonical(path):return path.replace(r'X:\Synthetisch','\\\\files.example.invalid\\Synthetisch')
        resolver=PathResolver((PathMapping('/Synthetisch',r'X:\Synthetisch'),),canonicalize=canonical,native_reader=reader,root_probe=lambda _:True)
        self.assertIsNone(resolver.resolve('/Synthetisch/Beispiel.pdf'))
        reader.get.assert_not_called()

    def test_unknown_content_still_allows_explicit_folder_without_content_read(self):
        reader=Mock();reader.get.return_value=cloud(error='cloud_api_unavailable')
        resolver=PathResolver((PathMapping('/Synthetisch',r'X:\Synthetisch'),),canonicalize=lambda p:p,native_reader=reader,root_probe=lambda _:True)
        reveal=Mock()
        with patch('builtins.open',side_effect=AssertionError('No content read')):
            route=resolver.open('/Synthetisch/Beispiel.pdf',containing_folder=True,reveal=reveal)
        reveal.assert_called_once_with((r'X:\Synthetisch\Beispiel.pdf',))
        self.assertEqual(route.availability,Availability.UNKNOWN)
        self.assertFalse(route.content_available)
