"""Directory metadata, metadata-only size fallback and coherent preview identity."""
from dataclasses import replace
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from document_search.drive.native_storage import NativeStorage,WindowsStorageApi
from document_search.drive.paths import Availability,ResolvedPath
from document_search.search.models import SearchHit
from document_search.storage_status import storage_status
from tests.test_placeholder_visibility import DisguisedWindows
from tests import test_ui as fixture


class DirectoryMetadataTests(unittest.TestCase):
    def pinned(self):
        return next(row for row in json.loads((Path(__file__).parent/'fixtures/native_storage_0272.json').read_text(encoding='utf-8')) if row['phase']=='dauerhaft_angeheftet')

    def test_verified_directories_do_not_require_a_regular_file_size(self):
        ordinary=NativeStorage(attributes=0x30,path_attributes=0x30,reparse_tag=0,cloud_state=0,syncroot_ok=False)
        local=NativeStorage(attributes=0x430,path_attributes=0x430,reparse_tag=0x9000601a,cloud_state=9,
            syncroot_ok=True,standard_hresult=0,on_disk_bytes=0,pin_state=0)
        examples=[(ordinary,'local','synology_pinned'),(local,'cloud_local','local_available'),
            (replace(local,attributes=0x80430,path_attributes=0x80430,pin_state=1),'pinned','synology_pinned'),
            (replace(local,attributes=0x401630,path_attributes=0x401630,reparse_tag=0x9000401a,cloud_state=0x39),'online','online_cloud')]
        for native,kind,asset in examples:
            with self.subTest(kind=kind):
                self.assertEqual(native.classification()[0],kind)
                route=ResolvedPath(r'X:\Synthetisch\Ordner',True,native_storage=native,drive_mapping=True)
                self.assertEqual(storage_status(route).icon,asset)

    def test_regular_file_missing_size_and_directory_conflicts_stay_unknown(self):
        file=NativeStorage(attributes=0x420,path_attributes=0x420,reparse_tag=0x9000601a,cloud_state=9,
            syncroot_ok=True,standard_hresult=0,on_disk_bytes=0,pin_state=0)
        for native in (file,replace(file,attributes=0x180430,path_attributes=0x180430),
                       replace(file,attributes=0x430,path_attributes=0x430,syncroot_ok=False)):
            self.assertEqual(native.classification()[0],'unknown')

    def test_failed_size_query_falls_back_to_read_attributes_standard_info(self):
        fake=DisguisedWindows(self.pinned())
        fake.kernel.GetFileSizeEx.return_value=0;fake.kernel.GetFileSizeEx.side_effect=None
        def info(handle,kind,pointer,size):
            if kind==9:return fake.tag(handle,kind,pointer,size)
            self.assertEqual(kind,1);self.assertEqual(fake.mode(),2)
            pointer._obj.end_of_file=fake.row['logical_size'];return 1
        fake.kernel.GetFileInformationByHandleEx.side_effect=info
        with patch('ctypes.WinDLL',create=True,side_effect=fake.dll),patch('builtins.open',side_effect=AssertionError('No contents')):
            native=WindowsStorageApi().capture(r'X:\Synthetisch\Beispiel.pdf')
        self.assertEqual(native.logical_size,fake.row['logical_size'])
        self.assertEqual(native.classification()[0],'pinned')
        self.assertEqual(fake.kernel.CreateFileW.call_args.args[1],0x80)
        fake.kernel.ReadFile.assert_not_called();fake.kernel.WriteFile.assert_not_called()

    def test_native_directory_never_requests_file_length(self):
        row=self.pinned();row['attributes']|=0x10
        fake=DisguisedWindows(row)
        with patch('ctypes.WinDLL',create=True,side_effect=fake.dll):
            native=WindowsStorageApi().capture(r'X:\Synthetisch\Ordner')
        fake.kernel.GetFileSizeEx.assert_not_called()
        self.assertIsNone(native.logical_size)
        self.assertEqual(native.classification()[0],'pinned')


class PreviewIdentityTests(unittest.TestCase):
    setUpClass=classmethod(fixture.UiTests.setUpClass.__func__)
    setUp=fixture.UiTests.setUp
    tearDown=fixture.UiTests.tearDown
    wait=fixture.UiTests.wait

    def test_metadata_only_folder_replaces_previous_document_title(self):
        from document_search.preview.reader import Preview
        pane=self.window.preview
        pane.show_preview(Preview('text','Synthetischer Inhalt'),'Altes Dokument.pdf')
        folder=SearchHit('Neuer Ordner','/Synthetisch/Ordner','',True)
        pane.show_details(folder,None,'')
        pane.show_message('Ordner ausgewählt.')
        self.assertEqual(pane.title.text(),folder.name)
        self.assertEqual(pane.storage_hit,folder)
        self.assertEqual(pane.metadata.item(0,1).text(),folder.name)

    def test_clear_details_removes_previous_title_and_identity(self):
        pane=self.window.preview
        pane.show_details(SearchHit('Beispiel.pdf','/Synthetisch/Beispiel.pdf','',False),None,'')
        pane.clear_details()
        self.assertEqual(pane.title.text(),'Preview')
        self.assertIsNone(pane.storage_hit)

    def test_background_path_update_cannot_relabel_another_preview(self):
        w=self.window;w.preview_button.setChecked(False)
        first=SearchHit('Erste.pdf','/Synthetisch/Erste.pdf','',False)
        second=SearchHit('Zweite.pdf','/Synthetisch/Zweite.pdf','',False)
        w.model.append_rows([(first,None),(second,None)]);w.start_panel.hide()
        w.table.setCurrentIndex(w.proxy.mapFromSource(w.model.index(1,0)))
        w.preview.show_details(first,None,'')
        def availability():
            return next(w.preview.metadata.item(r,1).text() for r in range(w.preview.metadata.rowCount()) if w.preview.metadata.item(r,0).text()=='Availability')
        before=availability()
        w.files.update_path(second,ResolvedPath(r'X:\Synthetisch\Zweite.pdf',True,Availability.LOCAL))
        self.assertEqual(availability(),before)

    def test_refresh_visits_more_than_32_visible_rows_and_writes_only_on_worker(self):
        import threading
        from unittest.mock import Mock
        from document_search.drive.paths import PathResolver,PathMapping
        from document_search.storage_diagnostics import write_storage_snapshot
        w=self.window;w.tiles.stop();w.start_panel.hide();w.preview_button.setChecked(False)
        evidence=NativeStorage(attributes=0x420,path_attributes=0x420,reparse_tag=0x9000601a,logical_size=4096,
            cloud_state=9,syncroot_ok=True,standard_hresult=0,on_disk_bytes=4096,pin_state=0)
        calls=[];reader=Mock()
        def get(path,refresh=False):calls.append(path);return evidence
        reader.get.side_effect=get
        self.service.resolver=PathResolver((PathMapping('/Synthetisch',r'X:\Synthetisch'),),canonicalize=lambda p:p,native_reader=reader,root_probe=lambda _:True)
        rows=[(SearchHit(f'Beispiel {n}.pdf',f'/Synthetisch/Beispiel {n}.pdf','',False),None) for n in range(65)]
        w.model.clear();w.model.append_rows(rows)
        indexes=[w.proxy.mapFromSource(w.model.index(n,0)) for n in range(65)]
        writers=[]
        def save(directory,snapshot):writers.append(threading.get_ident());return write_storage_snapshot(directory,snapshot)
        with patch.object(w.tiles,'mode','tiles_medium'),patch.object(w.tiles,'visible_indexes',return_value=indexes),patch('document_search.storage_diagnostics.write_storage_snapshot',side_effect=save):
            for _ in range(3):
                before=len(calls);w.storage_refresh.refresh()
                self.wait(lambda:not w.jobs and w.storage_refresh.task is None)
                self.assertLessEqual(len(calls)-before,32)
        self.assertEqual(len(set(calls)),65)
        self.assertTrue(writers);self.assertTrue(all(n!=threading.get_ident() for n in writers))
        report=w.settings_store.path.parent/'logs'/'storage-status.json'
        self.assertTrue(report.is_file());self.assertLessEqual(len(json.loads(report.read_text(encoding='utf-8'))['samples']),32)

    def test_disabled_diagnostics_keep_refresh_without_writing_snapshot(self):
        from unittest.mock import Mock
        from document_search.drive.paths import PathResolver,PathMapping
        w=self.window;w.tiles.stop();w.start_panel.hide();w.preview_button.setChecked(False)
        w.config=replace(w.config,diagnostic_logging=False)
        reader=Mock();reader.get.return_value=NativeStorage(attributes=0x20,path_attributes=0x20,reparse_tag=0,
            cloud_state=0,syncroot_ok=False,logical_size=4096)
        self.service.resolver=PathResolver((PathMapping('/Synthetisch',r'X:\Synthetisch'),),canonicalize=lambda p:p,native_reader=reader,root_probe=lambda _:True)
        hit=SearchHit('Beispiel.pdf','/Synthetisch/Beispiel.pdf','',False)
        w.model.clear();w.model.append_rows([(hit,None)])
        with patch('document_search.storage_diagnostics.write_storage_snapshot') as writer:
            w.storage_refresh.refresh();self.wait(lambda:not w.jobs and w.storage_refresh.task is None)
            writer.assert_not_called()
        self.assertIsNotNone(w.model.rows[0][1])


class StorageSnapshotTests(unittest.TestCase):
    def test_snapshot_contains_technical_reasons_without_names_paths_or_ids(self):
        from document_search.storage_diagnostics import storage_snapshot
        hit=SearchHit('Vertraulich.pdf','/Synthetisch/Vertraulich.pdf','',False,source='drive',doc_id='drive:synthetic-private')
        route=ResolvedPath(r'X:\Synthetisch\Vertraulich.pdf',True,native_storage=NativeStorage(error='native_metadata_timeout'))
        value=storage_snapshot([(hit,route)])
        text=json.dumps(value)
        for private in (hit.name,hit.share_path,hit.doc_id,route.path):self.assertNotIn(private,text)
        self.assertEqual(value['causes'],{'native_metadata_timeout':1})
        self.assertEqual(value['undetermined'],1)
        self.assertIsNone(value['samples'][0]['placeholder_mode_restored'])
        self.assertIsNone(value['samples'][0]['syncroot_ok'])

    def test_snapshot_is_bounded_and_writer_handles_local_failure(self):
        from document_search.storage_diagnostics import storage_snapshot,write_storage_snapshot
        hit=SearchHit('Beispiel.pdf','/Synthetisch/Beispiel.pdf','',False)
        value=storage_snapshot([(hit,None)]*80)
        self.assertEqual(len(value['samples']),32)
        with tempfile.TemporaryDirectory() as directory:
            self.assertTrue(write_storage_snapshot(Path(directory),value))
            self.assertTrue((Path(directory)/'storage-status.json').is_file())
            self.assertFalse(list(Path(directory).glob('*.tmp')))
        with patch('pathlib.Path.mkdir',side_effect=OSError('synthetic unavailable')):
            self.assertFalse(write_storage_snapshot(Path('Synthetisch'),value))


if __name__=='__main__':unittest.main()
