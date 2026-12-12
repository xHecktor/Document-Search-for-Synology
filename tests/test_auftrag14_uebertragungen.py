"""Shared acquisitions with real local files, synthetic API streams and Qt events."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import json
from pathlib import Path
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from PySide6.QtCore import QTimer, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from document_search.api.client import DsmClient,Session
from document_search.api.file_station import FileStation
from document_search.downloads import DownloadStore
from document_search.drive.paths import Availability,PathResolver,ResolvedPath
from document_search.errors import ConfigurationError,TransportError,UserCancelled
from document_search.search.models import SearchHit,SearchPage
from document_search.search.service import SearchResults
from document_search.transfer_progress import report
from document_search.transfers import TransferManager,TERMINAL
from tests import test_ui as fixture

class SharedAcquisitionTests(unittest.TestCase):
    def wait(self, predicate):
        until=time.monotonic()+3
        while not predicate() and time.monotonic()<until:time.sleep(.005)
        self.assertTrue(predicate())
    def test_identical_consumers_share_job_and_one_waiter_cannot_cancel_another(self):
        manager=TransferManager();release=threading.Event();started=threading.Event();calls=[]
        first,second=threading.Event(),threading.Event()
        def acquire(event):
            calls.append(1);started.set();report('downloading',0,None)
            while not release.wait(.005):
                if event.is_set():raise UserCancelled()
            return Path('Synthetisch.txt')
        entry=(('synthetic',),'Synthetisch.txt','drive',acquire,None,'app_cache')
        try:
            with ThreadPoolExecutor(2) as pool:
                a=pool.submit(manager.acquire,entry,first);self.wait(started.is_set)
                b=pool.submit(manager.acquire,entry,second)
                self.wait(lambda:sum(manager.waiters.values())==2)
                self.assertIsNone(manager.snapshots()[0].percent)
                first.set()
                with self.assertRaises(UserCancelled):a.result(2)
                self.assertNotEqual(manager.snapshots()[0].state,'cancelled')
                release.set();self.assertEqual(b.result(2),Path('Synthetisch.txt'))
            self.assertEqual(calls,[1]);self.assertEqual(len(manager.snapshots()),1)
        finally:release.set();manager.close()
    def test_last_cancelled_consumer_cancels_actual_app_operation(self):
        manager=TransferManager();cancel=threading.Event();started=threading.Event();stopped=threading.Event()
        def operation(event):
            started.set();event.wait(3);stopped.set()
            if event.is_set():raise UserCancelled()
        try:
            with ThreadPoolExecutor(1) as pool:
                future=pool.submit(manager.acquire,(('synthetic',),'Synthetisch.txt','drive',operation),cancel)
                self.wait(started.is_set);cancel.set()
                with self.assertRaises(UserCancelled):future.result(2)
                self.wait(stopped.is_set);self.wait(lambda:not manager.busy)
            self.assertEqual(manager.snapshots()[0].state,'cancelled')
        finally:manager.close()
    def test_bounded_failed_history_and_restart_has_no_queue(self):
        manager=TransferManager(maximum=2)
        def fail(event):raise ConfigurationError('Synthetischer Fehler')
        try:
            manager.add([((n,),f'Datei-{n}.txt','drive',fail) for n in range(2)],group=1)
            self.wait(lambda:not manager.busy)
            manager.add([((3,),'Datei-3.txt','drive',fail)],group=2)
            self.wait(lambda:not manager.busy)
            self.assertEqual([r.key for r in manager.snapshots()], [(1,), (3,)])
            self.assertEqual([r.state for r in manager.snapshots()],['failed','failed'])
            self.assertEqual(len(manager.forget()),2)
        finally:manager.close()
        restarted=TransferManager()
        try:self.assertFalse(restarted.busy);self.assertEqual(restarted.snapshots(),())
        finally:restarted.close()

class ApiStream:
    """Only FileStation metadata and original reads, with cancellable blocks."""
    download_has_filename=True
    def __init__(self):
        self.payloads={};self.calls=[];self.blocked=set();self.entered=set()
        self.release=threading.Event();self.failure=None;self.short=False
    def post(self,values):
        self.calls.append(dict(values));name=Path(json.loads(values['path'])[0]).name
        return dict(success=True,data=dict(files=[dict(isdir=False,additional=dict(size=len(self.payloads[name]),time=dict(mtime=1)))]))
    def stream(self,values,*,max_bytes,cancelled):
        self.calls.append(dict(values));name=Path(json.loads(values['path'])[0]).name
        self.entered.add(name);payload=self.payloads[name]
        if self.short:payload=payload[:len(payload)//2]
        report('downloading',0,len(payload))
        if self.failure:raise self.failure
        while name in self.blocked and not self.release.wait(.005):
            if cancelled.is_set():raise UserCancelled()
        for offset in range(0,len(payload),3):
            if cancelled.is_set():raise UserCancelled()
            if offset+len(payload[offset:offset+3])>max_bytes:raise ConfigurationError('Download-Limit')
            report('downloading',min(offset+3,len(payload)),len(payload))
            yield payload[offset:offset+3]
    def downloads(self):return sum(row['method']=='download' for row in self.calls)

class AutomaticTransferUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    wait=fixture.UiTests.wait
    def setUp(self):
        fixture.UiTests.setUp(self);w=self.window;w.preview_button.setChecked(False)
        w.config=replace(w.config,include_drive_shared=False,download_destination='folder',download_directory=str(Path(self.directory.name)/'Downloads'))
        self.service.config=w.config;self.service.resolver=PathResolver()
        self.backend=ApiStream();self.payload=b'Synthetischer Inhalt'
        patcher=patch.object(self.service,'file_station',side_effect=lambda event:FileStation(DsmClient(self.backend,session=Session('synthetic',9999999999)),event))
        patcher.start();self.addCleanup(patcher.stop)
        confirm=patch.object(w.files,'confirm',return_value=True);confirm.start();self.addCleanup(confirm.stop)
    def tearDown(self):
        self.backend.release.set();self.window.transfers.cancel();self.window.cancel()
        self.wait_for_transfers()
        fixture.UiTests.tearDown(self)
    def hit(self,index=1,*,source='universal',size=True):
        name=f'Datei-{index}.txt';self.backend.payloads[name]=self.payload
        return SearchHit(name,f'/Synthetisch/{name}','',False,'txt',len(self.payload) if size else None,'1',doc_id=('drive:' if source=='drive' else '')+f'synthetic-{index}',source=source)
    def wait_for_transfers(self):
        window = self.window
        transfers = window.transfers
        self.wait(lambda: not window.jobs and not transfers.busy,
                  state=lambda: f'jobs={len(window.jobs)}, transfers.busy={transfers.busy}, '
                                f'preparations={len(transfers.preparations)}, confirmations={len(transfers.confirming)}, '
                                f'manager.busy={transfers.manager.busy}')

    def finish(self):
        self.wait_for_transfers()
        self.window.transfers.refresh()
    def test_main_doubleclick_context_and_repeated_open_share_one_verified_cache_transfer(self):
        w=self.window;hit=self.hit();self.backend.blocked.add(hit.name)
        w.model.append_rows([(hit,None)]);w.table.setCurrentIndex(w.proxy.index(0,0))
        w.activate_selected()
        menu=w.result_context_menu(hit,None)
        next(action for action in menu.actions() if action.text()=='Öffnen').trigger()
        self.wait(lambda:hit.name in self.backend.entered)
        self.assertEqual(len(w.transfers.manager.snapshots()),1)
        self.assertEqual(w.transfers.manager.snapshots()[0].access,'app_cache')
        self.assertEqual(self.opened,[])
        self.backend.release.set();self.finish()
        self.assertEqual(len(self.opened),1);self.assertEqual(self.backend.downloads(),1)
        opened=Path(self.opened[0]);self.assertEqual(opened.read_bytes(),self.payload)
        self.assertEqual(w.model.rows[0][1].availability,Availability.CACHED)
        w.files.act(hit);self.finish()
        self.assertEqual(len(self.opened),2);self.assertEqual(self.backend.downloads(),1)
        self.assertEqual(len(w.transfers.manager.snapshots()),1)
        w.transfers.show();self.assertIn('Zwischenspeicher',w.transfers.table.item(0,1).text())
    def test_local_file_opens_without_job_or_remote_call(self):
        w=self.window;hit=self.hit();local=Path(self.directory.name)/'Lokal.txt';local.write_bytes(self.payload)
        route=ResolvedPath(str(local),True,Availability.LOCAL)
        self.service.resolver=SimpleNamespace(resolve=lambda _:route,validated=lambda _:(route,None))
        w.files.act(hit);self.finish()
        self.assertEqual(self.opened,[str(local)]);self.assertEqual(self.backend.downloads(),0)
        self.assertEqual(w.transfers.manager.snapshots(),())
    def test_native_online_route_opens_in_drive_without_an_app_copy(self):
        w=self.window;hit=self.hit()
        from document_search.drive.native_storage import NativeStorage
        native=NativeStorage(attributes=0x401620,path_attributes=0x401620,reparse_tag=0x9000401a,
            logical_size=len(self.payload),cloud_state=0x39,syncroot_ok=True,standard_hresult=0,on_disk_bytes=0,pin_state=0)
        route=ResolvedPath(r'X:\Synthetisch\Online.txt',True,native_storage=native)
        self.service.resolver=SimpleNamespace(resolve=lambda _:route,validated=lambda _:(route,None))
        w.files.act(hit);self.finish()
        self.assertEqual(self.opened, [route.path])
        self.assertEqual(self.backend.downloads(), 0)
        self.assertEqual(native.pin_state, 0)
        self.assertEqual(w.transfers.manager.snapshots(), ())
    def test_explicit_full_preview_uses_same_manager_and_does_not_call_provider_preview(self):
        w=self.window;hit=self.hit();w.model.append_rows([(hit,None)])
        w.table.setCurrentIndex(w.proxy.index(0,0));w.preview_button.setChecked(True)
        w.preview_timer.stop();w.preview.set_online(True)
        with patch.object(self.service,'prepare_full_preview',side_effect=AssertionError('Provider path')),patch.object(self.service,'preview_full',side_effect=AssertionError('Provider path')):
            w.start_full_preview();self.finish()
        self.assertIn(self.payload.decode(),w.preview.text.toPlainText())
        self.assertEqual(len(w.transfers.manager.snapshots()),1);self.assertEqual(self.backend.downloads(),1)
    def test_four_blocked_automatic_opens_leave_search_pool_and_heartbeat_available(self):
        w=self.window;hits=[self.hit(i) for i in range(4)]
        self.backend.blocked.update(hit.name for hit in hits)
        for hit in hits:w.files.act(hit)
        self.wait(lambda:len(w.transfers.manager.snapshots())==4)
        self.assertEqual(sum(row.state=='waiting' for row in w.transfers.manager.snapshots()),2)
        heart=[];QTimer.singleShot(0,lambda:heart.append(True));self.wait(lambda:bool(heart))
        started=threading.Event()
        def search(text,mode,offset,event,**opts):
            started.set();return SearchResults(SearchPage((),0,offset,2),(),text,mode)
        with patch.object(self.service,'search',side_effect=search):
            w.search_input.setText('synthetisch');w.start_search();self.wait(started.is_set)
            w.cancel_search()
        self.assertTrue(w.transfers.manager.busy)
        self.backend.release.set();self.finish()
        self.assertEqual(len(self.opened),4)
        self.assertTrue(all(row.state=='completed' for row in w.transfers.manager.snapshots()))
    def test_cancelled_api_transfer_never_opens_or_publishes_partial_cache(self):
        w=self.window;hit=self.hit();self.backend.blocked.add(hit.name)
        w.files.act(hit);self.wait(lambda:hit.name in self.backend.entered)
        identifier=w.transfers.manager.snapshots()[0].identifier
        w.transfers.manager.cancel(identifier);self.finish()
        self.assertEqual(self.opened,[]);self.assertEqual(w.transfers.manager.snapshots()[0].state,'cancelled')
        self.assertFalse(self.service.storage().entries())
        self.assertFalse(list(self.service.storage().root.rglob('*.part')))
        self.assertIn('Dateiübertragung abgebrochen',w.status.text())
    def test_timeout_and_corrupt_lengths_leave_no_valid_cache_or_open_and_allow_retry(self):
        w=self.window;hit=self.hit();self.backend.failure=TransportError('Synthetischer Timeout',kind='timeout')
        w.files.act(hit);self.finish()
        self.assertEqual(self.opened,[]);self.assertEqual(w.transfers.manager.snapshots()[0].state,'failed')
        self.assertFalse(self.service.storage().entries());self.assertFalse(w.files.pending_actions)
        self.backend.failure=None;w.files.act(hit);self.finish()
        self.assertEqual(len(self.opened),1)
        self.assertEqual([row.state for row in w.transfers.manager.snapshots()],['failed','completed'])
    def test_manual_and_automatic_intents_share_network_copy_and_keep_durable_download(self):
        w=self.window;hit=self.hit();self.backend.blocked.add(hit.name)
        w.files.act(hit);self.wait(lambda:hit.name in self.backend.entered)
        w.transfers.request((hit,));self.wait(lambda:len(w.transfers.manager.snapshots())==2)
        self.backend.release.set();self.finish()
        self.assertEqual(self.backend.downloads(),1)
        self.assertTrue((Path(w.config.download_directory)/hit.name).is_file())
        self.assertEqual(len(self.opened),1)
        w.transfers.show();w.transfers.dialog.close();self.assertTrue((Path(w.config.download_directory)/hit.name).is_file())
    def test_cache_row_action_only_opens_verified_copy(self):
        w = self.window
        hit = self.hit()
        w.files.act(hit)
        self.finish()
        w.transfers.show()
        row = w.transfers.manager.snapshots()[0]
        action = w.transfers.table.model().index(0, 3)
        self.assertEqual(action.data(), 'Öffnen')
        with patch('document_search.ui.transfers.external.open_file') as opened:
            w.transfers.row_action(action)
            self.finish()
            opened.assert_called_once_with(Path(row.result), self.service.startfile)
            opened.reset_mock()
            Path(row.result).chmod(0o600)
            Path(row.result).write_bytes(b'changed')
            w.transfers.row_action(action)
            self.finish()
            opened.assert_not_called()
        self.assertIn('nicht mehr im Zwischenspeicher', w.status.text())

    def test_logout_and_close_cancel_app_owned_acquisition_without_opening(self):
        w=self.window;hit=self.hit();self.backend.blocked.add(hit.name)
        w.files.act(hit);self.wait(lambda:hit.name in self.backend.entered)
        with patch.object(self.service,'logout',return_value=True):
            w.start('logout',lambda event:self.service.logout());self.finish()
        self.assertEqual(self.opened,[])
        self.assertEqual(w.transfers.manager.snapshots()[0].state,'cancelled')
        self.assertFalse(self.service.storage().entries())

    def test_truncated_api_stream_never_publishes_a_cache_or_opens_partial_content(self):
        w=self.window;hit=self.hit();self.backend.short=True
        w.files.act(hit);self.finish()
        self.assertEqual(self.opened,[]);self.assertFalse(self.service.storage().entries())
        self.assertFalse(list(self.service.storage().root.rglob('*.part')))
        self.assertEqual(w.transfers.manager.snapshots()[0].state,'failed')
    def test_closing_cancels_owned_transfer_and_leaves_no_partial_or_open(self):
        w=self.window;hit=self.hit();self.backend.blocked.add(hit.name)
        w.files.act(hit);self.wait(lambda:hit.name in self.backend.entered)
        w.close();self.wait(lambda:not w.jobs and not w.transfers.busy)
        self.assertTrue(w.closing);self.assertEqual(self.opened,[])
        self.assertEqual(w.transfers.manager.snapshots()[0].state,'cancelled')
        self.assertFalse(self.service.storage().entries())
    def test_unknown_drive_size_keeps_preview_stream_budget(self):
        w=self.window;hit=self.hit(source='drive',size=False)
        w.model.append_rows([(hit,None)]);w.table.setCurrentIndex(w.proxy.index(0,0))
        limits=[]
        def download(identity,target,**options):
            limits.append(options['max_bytes'])
            raise ConfigurationError('Synthetische Antwort überschreitet das Vorschau-Limit.')
        with patch.object(self.service,'drive_api',return_value=SimpleNamespace(download=download)), \
             patch('document_search.ui.open_confirmation.confirm_remote_open', return_value='open'):
            w.files.act(hit,'preview');self.finish()
        from document_search.preview.policy import preview_acquisition_limit
        self.assertEqual(limits,[preview_acquisition_limit(hit.name)]);self.assertEqual(self.opened,[])
        self.assertFalse(self.service.storage().entries())
        self.assertEqual(w.transfers.manager.snapshots()[0].state,'failed')
    def test_connection_change_during_confirmation_cannot_acquire_from_another_service(self):
        import copy
        w=self.window;hit=self.hit();other=copy.copy(self.service)
        def change(*args):w.service=other;return True
        try:
            with patch.object(w.files,'confirm',side_effect=change):
                w.files.act(hit);self.finish()
            self.assertEqual(self.backend.downloads(),0);self.assertEqual(self.opened,[])
            self.assertEqual(w.transfers.manager.snapshots(),())
        finally:w.service=self.service
    def test_search_cancel_preserves_running_confirmed_preview_batch(self):
        from PySide6.QtCore import QItemSelectionModel
        from PySide6.QtWidgets import QMessageBox
        from document_search.ui.message_dialog import MessageBox as QMessageBox
        w=self.window;hits=[self.hit(1),self.hit(2)]
        self.backend.blocked.update(hit.name for hit in hits)
        started=threading.Event();search_release=threading.Event()
        self.addCleanup(search_release.set)
        def search(text,mode,offset,event,**options):
            started.set();search_release.wait(3)
            return SearchResults(SearchPage((),0,offset,2),(),text,mode)
        with patch.object(self.service,'search',side_effect=search),patch.object(QMessageBox,'question',return_value=QMessageBox.StandardButton.Yes):
            w.search_input.setText('synthetisch');w.start_search();self.wait(started.is_set)
            w.model.append_rows([(hit,None) for hit in hits])
            for index in range(2):
                w.table.selectionModel().select(w.proxy.index(index,0),QItemSelectionModel.SelectionFlag.Select|QItemSelectionModel.SelectionFlag.Rows)
            w.batch.start('preview');self.wait(lambda:bool(self.backend.entered))
            w.cancel_search();self.assertTrue(w.batch.active)
            self.backend.release.set();search_release.set()
            self.wait(lambda:not w.batch.active and not w.jobs and not w.transfers.busy)
        self.assertEqual(w.batch.succeeded,2);self.assertEqual(self.backend.downloads(),2)
        self.assertEqual(self.opened,[])
