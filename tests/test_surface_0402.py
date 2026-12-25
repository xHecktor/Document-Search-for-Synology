import unittest,time,threading
from unittest.mock import Mock,patch
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
from document_search.test_run import validate_plan
from document_search.errors import ConfigurationError,TransportError
from document_search.search.models import SearchHit
from document_search.preview.reader import Preview
from document_search.ui.document_preview import DocumentPreview
from document_search.test_run_surface import metadata_geometry
from tests import test_test_run as fixture
from tests.test_pdf_viewer import pages_pdf

class Surface0402(unittest.TestCase):
    setUpClass=classmethod(fixture.UiScenarioTests.setUpClass.__func__)
    def setUp(self):
        fixture.UiScenarioTests.setUp(self)
        # Synthetic NAS identities never need a real DNS query.
        from document_search.drive.windows_shares import nas_server
        def known(address,confirmed=()):return {nas_server(address),*confirmed}
        for name in ('document_search.drive.windows_shares.known_servers','document_search.ui.network_shares_dialog.known_servers'):
            adapter=patch(name,side_effect=known);adapter.start();self.addCleanup(adapter.stop)
    tearDown=fixture.UiScenarioTests.tearDown
    run_steps=fixture.UiScenarioTests.run_steps
    def test_folder_tree_keeps_real_overflow_and_hides_empty_scrollbar(self):
        from types import SimpleNamespace
        from document_search.ui.nas_folder_tree import NasFolderTree
        tree=NasFolderTree(SimpleNamespace(),None)
        tree.add_path('/Synthetic/Folder');tree.show()
        try:
            for width,overflow in ((600,False),(100,True),(600,False)):
                tree.resize(width,300);QTest.qWait(50)
                self.assertEqual(tree.horizontalScrollBar().maximum()>0,overflow)
                self.assertEqual(tree.horizontalScrollBar().isVisible(),overflow)
        finally:tree.close()

    def test_help_availability_diagnosis_are_reachable_and_read_only(self):
        from types import SimpleNamespace
        with patch('document_search.ui.main.tools.os',SimpleNamespace(name='nt')):
            code,report=self.run_steps([dict(action='interface',area='search_help'),dict(action='interface',area='availability',values=['synology_pinned','online'],remove=True),dict(action='interface',area='diagnosis')])
        self.assertEqual(code,0,report)
        values=[s['values'] for s in report['steps']]
        self.assertEqual(len(values[1]['chips']),1);self.assertEqual(values[1]['after_remove'],'all')
        self.assertTrue(values[2]['logs_requested']);self.assertFalse(any(e['executed'] for e in report.get('external_actions',[])))
    def test_storage_dialogs_can_be_inspected_without_connecting(self):
        self.service.locations=Mock(return_value=[dict(path='/home')]);self.service.folders=Mock(return_value=dict(folders=[],next_offset=None));self.service.folder_access=Mock(return_value=dict(readable=True,writable=None))
        with patch('document_search.drive.windows_shares.WindowsShares.native_connections',return_value=()),patch('document_search.drive.windows_shares.WindowsShares.connections',return_value=()):
            code,report=self.run_steps([dict(action='interface',area=area,nas_folder='/home/Drive') for area in ('storage_location','network_shares')])
        self.assertEqual(code,0,report);self.assertGreaterEqual(report['steps'][0]['values']['tree_height'],288)
        self.assertFalse(any(call.get('method') in ('create','delete') for call in self.backend.calls))
        for result in report['steps']:
            values=result['values']
            self.assertEqual([c['name'] for c in values['columns']],['NAS folder','In Windows'])
            self.assertTrue(all(c['fully_readable'] for c in values['columns']),values)
            self.assertFalse(values['horizontal_scroll_bar']);self.assertTrue(values['tree_grows_with'])
    def test_network_storage_waits_for_successful_probe_and_records_enabled_apply(self):
        from document_search.drive.windows_shares import Connection,WindowsShares,WindowsShareError
        from document_search.drive.share_probe import probe_share
        from document_search.drive.paths import PathMapping
        from dataclasses import replace
        row=Connection(r'\\nas.example.invalid\home','V:')
        self.window.config=replace(self.window.config,smb_mappings=(PathMapping('/home',row.remote),))
        self.service.locations=Mock(return_value=[dict(path='/home')]);self.service.folders=Mock(return_value=dict(folders=[],next_offset=None));self.service.folder_access=Mock(return_value=dict(readable=True,writable=None))
        def probe(path,event):
            time.sleep(.12)
            return probe_share(path,event,backend=WindowsShares(),reader=lambda *args:None)
        with patch.object(WindowsShares,'native_connections',return_value=(row,)),patch.object(WindowsShares,'sessions',side_effect=WindowsShareError(5)),patch('document_search.ui.mapping_dialog.path_available',side_effect=probe):
            code,report=self.run_steps([dict(action='interface',area='storage_location',nas_folder='/home/Drive',access_kind='network_share'),dict(action='interface',area='network_shares',nas_folder='/home/Drive')])
        self.assertEqual(code,0,report);values=report['steps'][0]['values']
        self.assertTrue(values['reachable']);self.assertTrue(values['take_over_active']);self.assertIn('Windows path reachable. Please confirm the NAS path mapping yourself.',values['texts'])
        self.assertFalse(report.get('interface_errors',[]));self.assertFalse(any(e['executed'] for e in report.get('external_actions',[])))
    def test_wrapped_information_and_first_pdf_frame(self):
        pane=self.window.preview;self.window.preview_button.setChecked(True);pane.show()
        hit=SearchHit('synthetic.docx','/home/'+('long_synthetic_folder/'*12)+'synthetic.docx','',False,extension='docx')
        pane.show_details(hit,None,'needle')
        pane.show_preview(Preview('pdf',pages_pdf([['needle']*15]*3)),hit.name)
        self.assertFalse(pane.content_ready());self.assertNotEqual(pane.preview_state,'loaded')
        deadline=time.monotonic()+4
        while not pane.content_ready() and time.monotonic()<deadline:QTest.qWait(10)
        self.assertTrue(pane.pdf.image_painted);self.assertEqual(pane.preview_state,'loaded')
        code,report=self.run_steps([dict(action='interface',area='file_information'),dict(action='interface',area='divider'),dict(action='columns')])
        self.assertEqual(code,0,report)
        self.assertGreater(len(report['steps'][0]['values']['rows']),5)
        self.assertFalse(report['steps'][0]['values']['rows_overlap'])
        self.assertTrue(all(c['header_fully_readable'] for c in report['steps'][2]['values']['columns']))
    def test_closing_both_storage_dialogs_cancels_pending_checks_without_errors(self):
        from dataclasses import replace
        from document_search.drive.paths import PathMapping
        from document_search.drive.windows_shares import Connection,WindowsShares
        from document_search.errors import UserCancelled
        from document_search.ui.network_shares_dialog import NetworkSharesDialog
        row=Connection(r'\\nas.example.invalid\home','V:')
        self.window.config=replace(self.window.config,smb_mappings=(PathMapping('/home',row.remote),))
        self.service.locations=Mock(return_value=[dict(path='/home')]);self.service.folders=Mock(return_value=dict(folders=[],next_offset=None));self.service.folder_access=Mock(return_value=dict(readable=True,writable=None))
        started=threading.Event()
        def sessions(event):
            started.set()
            if event.wait(3):raise UserCancelled()
            raise AssertionError('The dialog did not cancel its session query')
        def probe(path,event):
            if event.wait(3):raise UserCancelled()
            raise AssertionError('The dialog did not cancel its path probe')
        refresh_details=NetworkSharesDialog.refresh_details
        def start_session_check(dialog,prefix,address):
            refresh_details(dialog,prefix,address)
            self.assertTrue(started.wait(2),'The session worker did not start')
        with (patch.object(WindowsShares,'native_connections',return_value=(row,)),
              patch.object(WindowsShares,'sessions',side_effect=sessions),
              patch.object(NetworkSharesDialog,'refresh_details',start_session_check),
              patch('document_search.ui.mapping_dialog.path_available',side_effect=probe)):
            code,report=self.run_steps([dict(action='interface',area='storage_location',nas_folder='/home/Drive',access_kind='network_share',cancellation=True),dict(action='interface',area='network_shares',nas_folder='/home/Drive',cancellation=True)])
        self.assertEqual(code,0,report);self.assertTrue(started.is_set())
        for result in report['steps']:
            values=result['values'];self.assertTrue(values['cancellation_without_error']);self.assertTrue(values['canceled_checks']);self.assertFalse(values['interface_errors'])
        self.assertFalse(report.get('interface_errors',[]));self.assertFalse(report.get('exceptions',[]))
    def test_validation_refuses_writes_and_bad_areas(self):
        for value in (dict(area='connect'),dict(area='search_help',values=['online']),dict(area='storage_location',nas_folder='/../private'),dict(area='search_help',cancellation=True),dict(area='network_shares',access_kind='network_share')):
            with self.assertRaises(ConfigurationError):validate_plan(dict(version=1,steps=[dict(action='interface',**value)]))
    def test_missing_finder_photo_is_a_recorded_placeholder(self):
        from document_search.thumbnails.source import load_thumbnail
        service=Mock();service.photos_thumbnail.return_value=None
        client=service.client.return_value;client.thumbnail.side_effect=TransportError('synthetic HTTP 404',status=404)
        with patch('document_search.thumbnails.source.count') as count,patch('document_search.diagnostics.event') as log:
            self.assertIsNone(load_thumbnail(service,SearchHit('synthetic.jpg','/photo/synthetic.jpg','',False,extension='jpg'),None,'tiles_medium',threading.Event()))
        client.thumbnail.assert_called_once();count.assert_any_call('thumbnail_unavailable_404')
        self.assertEqual(log.call_args.kwargs['api'],'SYNO.Finder.File.Thumbnail')
