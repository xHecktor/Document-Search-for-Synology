"""One evidence matrix for filters, immutable icons, tooltips and asynchronous changes."""
from dataclasses import replace
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock,patch
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from document_search.drive.paths import ResolvedPath,Availability,PathResolver
from document_search.drive.native_storage import NativeStorage
from document_search.search.models import SearchHit
from document_search.search.filters import Filters
from document_search.search.result_filters import ResultFilters
from document_search.storage_status import storage_status,matches_availability,availability_filters
from document_search.config.saved_searches import SavedSearches
from document_search.config.settings import Config
from document_search.search.service import DocumentService
from document_search.downloads import DownloadStore,account_scope
from document_search.errors import ConfigurationError
from tests import test_ui as fixture

HIT=SearchHit('Beispiel.pdf','/Synthetisch/Beispiel.pdf','',False,'pdf',4,'1',doc_id='synthetic')

def route(native):return ResolvedPath(r'X:\Synthetisch\Beispiel.pdf',True,native_storage=native,drive_mapping=True)
def cloud(**changes):
    return replace(NativeStorage(attributes=0x420,path_attributes=0x420,reparse_tag=0x9000601a,
        logical_size=4,cloud_state=9,syncroot_ok=True,standard_hresult=0,on_disk_bytes=4,pin_state=0),**changes)

class AvailabilityEvidenceTests(unittest.TestCase):
    def test_filters_use_exact_native_icon_evidence_without_io(self):
        matrix=[
            (route(NativeStorage(attributes=0x20,path_attributes=0x20,reparse_tag=0,logical_size=4,cloud_state=0,syncroot_ok=False)),{'all','local','synology_pinned'},'synology_pinned'),
            (route(cloud()),{'all','local','local_available'},'local_available'),
            (route(cloud(attributes=0x80420,path_attributes=0x80420,pin_state=1)),{'all','local','synology_pinned'},'synology_pinned'),
            (route(cloud(attributes=0x401620,path_attributes=0x401620,reparse_tag=0x9000401a,cloud_state=0x39,on_disk_bytes=0)),{'all','online'},'online_cloud'),
            (None,{'all','online'},'online_cloud'),
            (ResolvedPath('\\\\files.example.invalid\\Synthetisch\\Beispiel.pdf',False,smb_verified=True),{'all','smb'},'smb_network'),
            (ResolvedPath('synthetic-cache',True,Availability.CACHED),{'all','app_cache'},'app_cache'),
            (route(cloud(on_disk_bytes=0)),{'all','unknown'},None),
        ]
        with patch('builtins.open',side_effect=AssertionError('No content or hydration reads')):
            for path,wanted,icon in matrix:
                for cls in (Filters,ResultFilters):
                    actual={key for _,key in availability_filters() if cls(availability=key).matches(HIT,path)}
                    self.assertEqual(actual,wanted)
                status=storage_status(path,HIT)
                self.assertEqual(status.icon if status else None,icon)
        self.assertNotIn('Anheftung ist bestätigt',storage_status(matrix[0][0],HIT).explanation)
    def test_verified_smb_alongside_local_does_not_override_the_displayed_local_status(self):
        path=replace(route(cloud()),smb_verified=True)
        self.assertTrue(matches_availability('local',HIT,path));self.assertFalse(matches_availability('smb',HIT,path))
    def test_legacy_local_only_and_browser_migrate_to_a_single_canonical_selection(self):
        for cls in (Filters,ResultFilters):
            local=cls.from_dict({'local_only':True})
            self.assertEqual(local.availability,'local');self.assertFalse(local.local_only)
            self.assertEqual(cls.from_dict(local.to_dict()).to_dict(),local.to_dict())
            self.assertEqual(cls.from_dict({'availability':'browser'}).availability,'online')
            self.assertEqual(cls.from_dict({'availability':[]}).availability,'all')
            for values in ({'local_only':True,'availability':'online'},{'availability':'invented'}):
                with self.assertRaises(ConfigurationError):cls.from_dict(values)
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'saved.json';path.write_text(json.dumps({'Beispiel':dict(keyword='synthetisch',mode='all',filters={'local_only':True})}), encoding='utf-8')
            store=SavedSearches(path);entry=store.load()['Beispiel'];loaded=Filters.from_dict(entry['filters'])
            self.assertEqual(loaded.availability,'local');self.assertFalse(loaded.local_only)
    def test_invalid_cache_returns_to_readable_nas_only_after_integrity_check(self):
        with tempfile.TemporaryDirectory() as folder:
            config=Config(dsm_url='https://nas.example.invalid',username='synthetic')
            store=DownloadStore(Path(folder),scope=account_scope(config.dsm_url,config.username))
            service=DocumentService(config,resolver=PathResolver(),download_store=store)
            path=store.fetch(HIT.source,HIT.share_path,HIT.name,HIT.size,HIT.modified,lambda target:target.write_bytes(b'data'),threading.Event())
            self.assertTrue(ResultFilters(availability='app_cache').matches(HIT,service.route(HIT)))
            path.chmod(0o600);path.write_bytes(b'xxxx')
            checked=service.route(HIT)
            self.assertFalse(ResultFilters(availability='app_cache').matches(HIT,checked))
            self.assertTrue(ResultFilters(availability='nas').matches(HIT,checked))

class AvailabilityUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    wait=fixture.UiTests.wait
    def setUp(self):fixture.UiTests.setUp(self);self.release=threading.Event()
    def tearDown(self):self.release.set();self.wait(lambda:not self.window.jobs);fixture.UiTests.tearDown(self)
    def test_active_filter_keeps_changed_hit_until_reapplied(self):
        w=self.window;w.preview_button.setChecked(False);w.model.append_rows([(HIT,None)])
        w.filters.restore(ResultFilters(availability='online'));w.commit_filters()
        self.assertEqual(w.proxy.visible_hits,1);w.table.setCurrentIndex(w.proxy.index(0,0))
        w.files.update_path(HIT,ResolvedPath('synthetic-cache',True,Availability.CACHED),keep_visible=True)
        self.app.processEvents();QTest.qWait(10)
        self.assertEqual(w.proxy.visible_hits,1);self.assertEqual(len(w.model.rows),1)
        entry=w.filters.availability.checkboxes['online']
        self.assertEqual(entry.checkState(),Qt.CheckState.PartiallyChecked)
        entry.click();w.commit_filters()
        self.assertEqual(w.proxy.visible_hits,0);self.assertEqual(len(w.model.rows),1)
        self.assertEqual(entry.checkState(),Qt.CheckState.Checked)
        w.filters.restore(ResultFilters());w.commit_filters();self.assertEqual(w.proxy.visible_hits,1)
    def test_route_check_runs_on_worker_and_late_result_cannot_change_a_new_generation(self):
        w=self.window;w.model.append_rows([(HIT,None)]);started=threading.Event();threads=[]
        def inspect(hit,event):
            threads.append(threading.get_ident());started.set();self.release.wait(2)
            return ResolvedPath('synthetic-local',True)
        with patch.object(w.service,'route',side_effect=inspect):
            w.files.refresh_route(HIT);self.wait(started.is_set)
            self.assertTrue(all(t!=threading.get_ident() for t in threads))
            w.query_generation+=1;self.release.set();self.wait(lambda:not w.jobs)
        self.assertIsNone(w.model.rows[0][1])
    def test_metadata_refresh_failure_preserves_transfer_success_and_current_row(self):
        w=self.window;w.model.append_rows([(HIT,None)])
        with patch.object(w.service,'route',side_effect=TimeoutError('synthetic timeout')):
            w.files.refresh_route(HIT);self.wait(lambda:not w.jobs)
        self.assertIsNone(w.model.rows[0][1]);self.assertNotIn('fehlgeschlagen',w.status.text().casefold())
    def test_open_observer_refreshes_status_with_preview_hidden_without_reading_contents(self):
        w=self.window;w.preview_button.setChecked(False);w.model.append_rows([(HIT,route(cloud(cloud_state=0x39,on_disk_bytes=0)))])
        w.table.setCurrentIndex(w.proxy.index(0,0));watch=w.open_preview
        with patch.object(w.service.resolver,'resolve',return_value=route(cloud())) as resolve,patch.object(w,'start_preview') as preview:
            watch.remember(123,HIT);watch.opened(123);self.wait(lambda:watch.hit is None)
            resolve.assert_called_once();preview.assert_not_called()
        self.assertTrue(ResultFilters(availability='local_available').matches(HIT,w.model.rows[0][1]))
