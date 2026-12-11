"""Exercise the native binding in a disguised Windows thread, not just fixtures."""
import ctypes
import json
from pathlib import Path
import threading
import unittest
from unittest.mock import Mock,patch

from document_search.drive.native_storage import NativeMetadataCache,WindowsStorageApi
from document_search.drive.paths import PathMapping,PathResolver
from document_search.search.models import SearchHit
from document_search.storage_status import storage_diagnosis


class DisguisedWindows:
    def __init__(self,row):
        self.row=row;self.thread=threading.local();self.calls=[]
        self.kernel=Mock();self.cloud=Mock();self.ntdll=Mock()
        self.ntdll.RtlSetThreadPlaceholderCompatibilityMode.side_effect=self.set_mode
        self.kernel.GetFileAttributesW.side_effect=lambda path:self.attributes()
        self.kernel.CreateFileW.return_value=1234
        self.kernel.GetFileInformationByHandleEx.side_effect=self.tag
        self.kernel.GetFileSizeEx.side_effect=lambda handle,size:(setattr(size._obj,'value',row['logical_size']) or 1)
        self.cloud.CfGetPlaceholderStateFromAttributeTag.side_effect=lambda flags,tag:row['cloud_state'] if tag else 0
        self.cloud.CfGetSyncRootInfoByPath.return_value=0
        self.cloud.CfGetPlaceholderInfo.side_effect=self.standard

    def mode(self):return getattr(self.thread,'mode',1)

    def set_mode(self,mode):
        previous=self.mode();self.calls.append(('set',mode,threading.get_ident()))
        self.thread.mode=mode;return previous

    def attributes(self):
        self.calls.append(('attributes',self.mode(),threading.get_ident()))
        flags=self.row['attributes']
        return flags if self.mode()==2 else 0x400020 if self.row['cloud_state'] & 0x30 else flags & ~0x400

    def tag(self,handle,kind,pointer,size):
        pointer._obj.attributes=self.attributes()
        pointer._obj.tag=self.row['reparse_tag'] if self.mode()==2 else 0
        return 1

    def standard(self,handle,kind,buffer,size,returned):
        raw=self.row['on_disk_bytes'].to_bytes(8,'little')+b'\0'*24+self.row['pin_state'].to_bytes(4,'little')+b'\1\0\0\0'
        ctypes.memmove(buffer,raw,40);returned._obj.value=40;return 0

    def dll(self,name,**kwargs):
        return {'kernel32':self.kernel,'cldapi':self.cloud,'ntdll':self.ntdll}[name]


class PlaceholderVisibilityTests(unittest.TestCase):
    def rows(self):
        return json.loads((Path(__file__).parent/'fixtures/native_storage_0272.json').read_text(encoding='utf-8'))

    def pinned(self):
        return next(row for row in self.rows() if row['phase']=='dauerhaft_angeheftet')

    def test_all_existing_samples_cross_the_disguised_native_binding(self):
        hit=SearchHit('Beispiel.pdf','/Synthetisch/Beispiel.pdf','',False)
        for row in self.rows():
            with self.subTest(phase=row['phase']):
                fake=DisguisedWindows(row)
                with patch('ctypes.WinDLL',create=True,side_effect=fake.dll),patch('builtins.open',side_effect=AssertionError('No contents')):
                    result=WindowsStorageApi().capture(r'X:\Synthetisch\Beispiel.pdf')
                expected='online' if row['phase']=='nur_online' else 'pinned' if row['phase']=='dauerhaft_angeheftet' else 'cloud_local'
                self.assertEqual(result.classification()[0],expected)
                self.assertEqual(result.attributes,row['attributes'])
                self.assertEqual(result.reparse_tag,row['reparse_tag'])
                self.assertEqual(result.placeholder_mode,2)
                self.assertTrue(result.placeholder_mode_restored)
                self.assertEqual(fake.mode(),1)
                self.assertTrue(all(mode==2 for call,mode,thread in fake.calls if call=='attributes'))
                fake.kernel.ReadFile.assert_not_called();fake.kernel.WriteFile.assert_not_called()
                fake.kernel.CloseHandle.assert_called_once_with(1234)

    def test_cached_resolver_uses_worker_visibility_and_preserves_calling_thread(self):
        fake=DisguisedWindows(self.pinned());caller=threading.get_ident()
        with patch('ctypes.WinDLL',create=True,side_effect=fake.dll):
            reader=NativeMetadataCache(WindowsStorageApi().capture,ttl=10,timeout=1)
            resolver=PathResolver((PathMapping('/Synthetisch',r'X:\Synthetisch'),),native_reader=reader,
                                  canonicalize=lambda p:p,root_probe=lambda _:True)
            hit=SearchHit('Beispiel.pdf','/Synthetisch/Beispiel.pdf','',False)
            for _ in range(4):
                route=resolver.resolve(hit.share_path)
                diagnosis=storage_diagnosis(hit,route)
                self.assertTrue(diagnosis['pin_proven'])
                self.assertEqual(diagnosis['asset_id'],'synology_pinned')
                self.assertEqual(diagnosis['placeholder_mode'],2)
                self.assertTrue(diagnosis['placeholder_mode_restored'])
        self.assertEqual(fake.mode(),1)
        sets=[row for row in fake.calls if row[0]=='set']
        self.assertEqual([row[1] for row in sets],[2,1])
        self.assertTrue(all(row[2]!=caller for row in sets))

    def test_each_previous_mode_including_full_disguise_is_restored(self):
        for previous in (0,1,2,3):
            fake=DisguisedWindows(self.pinned());fake.thread.mode=previous
            with patch('ctypes.WinDLL',create=True,side_effect=fake.dll):
                native=WindowsStorageApi().capture(r'X:\Synthetisch\Beispiel.pdf')
            self.assertEqual(native.classification()[0],'pinned')
            self.assertEqual(native.placeholder_mode_previous,previous)
            self.assertEqual(fake.mode(),previous)
            self.assertIs(fake.ntdll.RtlSetThreadPlaceholderCompatibilityMode.restype,ctypes.c_byte)

    def test_negative_signed_modes_fail_before_file_metadata(self):
        for error in (-1,-2,-3,-4):
            fake=DisguisedWindows(self.pinned())
            fake.ntdll.RtlSetThreadPlaceholderCompatibilityMode.side_effect=None
            fake.ntdll.RtlSetThreadPlaceholderCompatibilityMode.return_value=error
            with patch('ctypes.WinDLL',create=True,side_effect=fake.dll):
                native=WindowsStorageApi().capture(r'X:\Synthetisch\Beispiel.pdf')
            self.assertEqual(native.classification(),('unknown','placeholder_visibility_failed'))
            fake.kernel.GetFileAttributesW.assert_not_called();fake.kernel.CreateFileW.assert_not_called()

    def test_missing_visibility_function_cannot_prove_local_or_pinned(self):
        fake=DisguisedWindows(self.pinned())
        del fake.ntdll.RtlSetThreadPlaceholderCompatibilityMode
        with patch('ctypes.WinDLL',create=True,side_effect=fake.dll):
            native=WindowsStorageApi().capture(r'X:\Synthetisch\Beispiel.pdf')
        self.assertEqual(native.classification(),('unknown','placeholder_visibility_unavailable'))
        fake.kernel.GetFileAttributesW.assert_not_called()

    def test_native_failure_closes_handle_and_restores_thread_mode(self):
        fake=DisguisedWindows(self.pinned())
        fake.cloud.CfGetPlaceholderInfo.side_effect=OSError('synthetic error')
        with patch('ctypes.WinDLL',create=True,side_effect=fake.dll):
            with self.assertRaises(OSError):WindowsStorageApi().capture(r'X:\Synthetisch\Beispiel.pdf')
        self.assertEqual(fake.mode(),1)
        fake.kernel.CloseHandle.assert_called_once_with(1234)

    def test_restore_failure_never_exports_positive_storage_evidence(self):
        fake=DisguisedWindows(self.pinned());setter=fake.set_mode
        fake.ntdll.RtlSetThreadPlaceholderCompatibilityMode.side_effect=lambda mode:setter(mode) if mode==2 else -1
        with patch('ctypes.WinDLL',create=True,side_effect=fake.dll):
            native=WindowsStorageApi().capture(r'X:\Synthetisch\Beispiel.pdf')
        self.assertEqual(native.classification(),('unknown','placeholder_visibility_restore_failed'))
        self.assertFalse(native.placeholder_mode_restored)

    def test_regular_files_use_probe_open_flags_and_folders_keep_metadata_access(self):
        for directory in (False,True):
            row=self.pinned();row['attributes']=0x80430 if directory else 0x80420
            fake=DisguisedWindows(row)
            with patch('ctypes.WinDLL',create=True,side_effect=fake.dll):WindowsStorageApi().capture(r'X:\Synthetisch\Beispiel.pdf')
            self.assertEqual(fake.kernel.CreateFileW.call_args.args[5],0x00200000 | (0x02000000 if directory else 0))


if __name__=='__main__':unittest.main()
