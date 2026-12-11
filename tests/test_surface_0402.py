import unittest,time,threading
from unittest.mock import Mock,patch
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
from document_search.testlauf import validate_plan
from document_search.errors import ConfigurationError,TransportError
from document_search.search.models import SearchHit
from document_search.preview.reader import Preview
from document_search.ui.document_preview import DocumentPreview
from document_search.testlauf_surface import metadata_geometry
from tests import test_testlauf as fixture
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
            code,report=self.run_steps([dict(aktion='oberflaeche',bereich='suchhilfe'),dict(aktion='oberflaeche',bereich='verfuegbarkeit',werte=['synology_pinned','online'],entfernen=True),dict(aktion='oberflaeche',bereich='diagnose')])
        self.assertEqual(code,0,report)
        values=[s['messwerte'] for s in report['schritte']]
        self.assertEqual(len(values[1]['chips']),1);self.assertEqual(values[1]['nach_entfernen'],'all')
        self.assertTrue(values[2]['logs_angefragt']);self.assertFalse(any(e['ausgefuehrt'] for e in report.get('externe_aktionen',[])))
    def test_storage_dialogs_can_be_inspected_without_connecting(self):
        self.service.locations=Mock(return_value=[dict(path='/home')]);self.service.folders=Mock(return_value=dict(folders=[],next_offset=None));self.service.folder_access=Mock(return_value=dict(readable=True,writable=None))
        with patch('document_search.drive.windows_shares.WindowsShares.native_connections',return_value=()),patch('document_search.drive.windows_shares.WindowsShares.connections',return_value=()):
            code,report=self.run_steps([dict(aktion='oberflaeche',bereich=area,nas_ordner='/home/Drive') for area in ('speicherort','netzwerkfreigaben')])
        self.assertEqual(code,0,report);self.assertGreaterEqual(report['schritte'][0]['messwerte']['baumhoehe'],288)
        self.assertFalse(any(call.get('method') in ('create','delete') for call in self.backend.calls))
        for result in report['schritte']:
            values=result['messwerte']
            self.assertEqual([c['name'] for c in values['spalten']],['NAS-Ordner','In Windows'])
            self.assertTrue(all(c['vollstaendig_lesbar'] for c in values['spalten']),values)
            self.assertFalse(values['waagerechte_bildlaufleiste']);self.assertTrue(values['baum_waechst_mit'])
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
            code,report=self.run_steps([dict(aktion='oberflaeche',bereich='speicherort',nas_ordner='/home/Drive',zugriffsart='netzwerkfreigabe'),dict(aktion='oberflaeche',bereich='netzwerkfreigaben',nas_ordner='/home/Drive')])
        self.assertEqual(code,0,report);values=report['schritte'][0]['messwerte']
        self.assertTrue(values['erreichbar']);self.assertTrue(values['uebernehmen_aktiv']);self.assertIn('Windows-Pfad erreichbar. Die NAS-Pfadzuordnung bitte selbst bestätigen.',values['texte'])
        self.assertFalse(report.get('oberflaechenfehler',[]));self.assertFalse(any(e['ausgefuehrt'] for e in report.get('externe_aktionen',[])))
    def test_wrapped_information_and_first_pdf_frame(self):
        pane=self.window.preview;self.window.preview_button.setChecked(True);pane.show()
        hit=SearchHit('synthetic.docx','/home/'+('long_synthetic_folder/'*12)+'synthetic.docx','',False,extension='docx')
        pane.show_details(hit,None,'needle')
        pane.show_preview(Preview('pdf',pages_pdf([['needle']*15]*3)),hit.name)
        self.assertFalse(pane.content_ready());self.assertNotEqual(pane.preview_state,'geladen')
        deadline=time.monotonic()+4
        while not pane.content_ready() and time.monotonic()<deadline:QTest.qWait(10)
        self.assertTrue(pane.pdf.image_painted);self.assertEqual(pane.preview_state,'geladen')
        code,report=self.run_steps([dict(aktion='oberflaeche',bereich='dateiinformationen'),dict(aktion='oberflaeche',bereich='trennleiste'),dict(aktion='spalten')])
        self.assertEqual(code,0,report)
        self.assertGreater(len(report['schritte'][0]['messwerte']['zeilen']),5)
        self.assertFalse(report['schritte'][0]['messwerte']['zeilen_ueberlappung'])
        self.assertTrue(all(c['kopf_vollstaendig_lesbar'] for c in report['schritte'][2]['messwerte']['spalten']))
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
            code,report=self.run_steps([dict(aktion='oberflaeche',bereich='speicherort',nas_ordner='/home/Drive',zugriffsart='netzwerkfreigabe',abbruch=True),dict(aktion='oberflaeche',bereich='netzwerkfreigaben',nas_ordner='/home/Drive',abbruch=True)])
        self.assertEqual(code,0,report);self.assertTrue(started.is_set())
        for result in report['schritte']:
            values=result['messwerte'];self.assertTrue(values['abbruch_ohne_fehler']);self.assertTrue(values['abgebrochene_pruefungen']);self.assertFalse(values['oberflaechenfehler'])
        self.assertFalse(report.get('oberflaechenfehler',[]));self.assertFalse(report.get('ausnahmen',[]))
    def test_validation_refuses_writes_and_bad_areas(self):
        for value in (dict(bereich='verbinden'),dict(bereich='suchhilfe',werte=['online']),dict(bereich='speicherort',nas_ordner='/../private'),dict(bereich='suchhilfe',abbruch=True),dict(bereich='netzwerkfreigaben',zugriffsart='netzwerkfreigabe')):
            with self.assertRaises(ConfigurationError):validate_plan(dict(version=1,schritte=[dict(aktion='oberflaeche',**value)]))
    def test_missing_finder_photo_is_a_recorded_placeholder(self):
        from document_search.thumbnails.source import load_thumbnail
        service=Mock();service.photos_thumbnail.return_value=None
        client=service.client.return_value;client.thumbnail.side_effect=TransportError('synthetic HTTP 404',status=404)
        with patch('document_search.thumbnails.source.count') as count,patch('document_search.diagnostics.event') as log:
            self.assertIsNone(load_thumbnail(service,SearchHit('synthetic.jpg','/photo/synthetic.jpg','',False,extension='jpg'),None,'tiles_medium',threading.Event()))
        client.thumbnail.assert_called_once();count.assert_any_call('miniatur_nicht_verfuegbar_404')
        self.assertEqual(log.call_args.kwargs['api'],'SYNO.Finder.File.Thumbnail')
