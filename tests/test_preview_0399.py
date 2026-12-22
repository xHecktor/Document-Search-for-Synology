"""Synthetic acceptance checks for 21i part 1."""
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
from document_search.i18n import using_language, using_region
from document_search.config.settings import Config
from document_search.preview.reader import read_preview, MAX_TEXT
from document_search.preview.tabular import parse_table
from document_search.preview.policy import automatic_limit, exceeds, open_limit
from document_search.drive.paths import ResolvedPath, Availability


class Preview0399Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])

    def test_limits_cover_all_routes_at_home_and_away(self):
        config = Config()
        for state in (Availability.LOCAL, Availability.PINNED, Availability.CACHED):
            route = ResolvedPath('local', True, state)
            for home in (False, True):
                self.assertEqual(automatic_limit(config, route, home=home), 50_000_000)
        smb = ResolvedPath('smb', False, Availability.REMOTE)
        online = ResolvedPath('drive', True, Availability.ONLINE)
        self.assertEqual(automatic_limit(config, smb, home=True), 50_000_000)
        self.assertEqual(automatic_limit(config, smb), 2_000_000)
        self.assertEqual(open_limit(config, 'smb', home=True), None)
        self.assertEqual(open_limit(config, 'smb'), 10)
        for route in (None, online):
            self.assertEqual(automatic_limit(config, route, home=True), 20_000_000)
            self.assertEqual(automatic_limit(config, route), 2_000_000)
        self.assertEqual(open_limit(config, 'online', home=True), 100)
        self.assertEqual(open_limit(config, 'online'), 10)
        self.assertTrue(exceeds(None, None))
        self.assertTrue(exceeds(0, 0))
        self.assertFalse(exceeds(10**12, None))
        self.assertFalse(exceeds(10_000_000, 10))
        self.assertTrue(exceeds(10_000_001, 10))

    def test_network_measurement_minimum_excludes_resolution_and_socket_setup(self):
        import socket
        from unittest.mock import MagicMock, Mock
        from document_search.ui.network_location import classify, is_home, measure_latency

        address = ('192.0.2.1', 5001)
        resolve = Mock(return_value=[(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, '', address)])
        connection = MagicMock()
        connection.__enter__.return_value = connection
        times = iter([0.0, .040, 1.0, 1.090, 2.0, 2.2, 3.0, 3.030, 4.0, 4.012])
        event = threading.Event()
        url = 'https://nas.invalid:5001/dsm'
        latency = measure_latency(url, event, resolve=resolve, socket_factory=lambda *_: connection,
                                  clock=lambda: next(times))
        resolve.assert_called_once_with('nas.invalid', 5001, type=socket.SOCK_STREAM)
        self.assertEqual([call.args for call in connection.connect.call_args_list], [(address,)] * 5)
        self.assertAlmostEqual(latency, 12)
        self.assertTrue(is_home(latency))
        connection.connect.side_effect = OSError('synthetisch')
        self.assertIsNone(measure_latency(url, event, resolve=resolve, socket_factory=lambda *_: connection))

    def test_network_classification_hysteresis(self):
        from document_search.ui.network_location import classify
        self.assertIsNone(classify(None, True))
        self.assertTrue(classify(25))
        self.assertFalse(classify(25.1))
        self.assertTrue(classify(30, True))
        self.assertFalse(classify(30.1, True))
        self.assertFalse(classify(20, False))
        self.assertTrue(classify(19.9, False))

    def test_prefix_reads_two_megabytes_and_binary_stops_after_probe(self):
        self.enterContext(using_region("de_DE"))
        app = QApplication.instance() or QApplication([])
        self.enterContext(using_language(app, "de"))
        from document_search.preview.reader import read_document_bytes, TEXT_PROBE_BYTES
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'ohne-endung'
            path.write_bytes(b'Beispiel\n' * 300_000)
            result = read_preview(path, threading.Event(), max_bytes=1)
            self.assertEqual(len(result.content), MAX_TEXT)
            self.assertIn('Anfang der Datei (2 MB von', result.notice)
            path.write_bytes('Kaffee und Brötchen'.encode('cp1252'))
            self.assertEqual(read_preview(path, threading.Event()).content, 'Kaffee und Brötchen')
            path.write_bytes(b'\0' * (MAX_TEXT + 1))
            sample, total = read_document_bytes(path, threading.Event(), prefix=True)
            self.assertEqual(len(sample), TEXT_PROBE_BYTES)
            self.assertEqual(total, MAX_TEXT + 1)
            result = read_preview(path, threading.Event())
            self.assertEqual((result.kind, result.content), ('message', 'Keine Vorschau für diesen Dateityp'))

    def test_online_thumbnail_offers_full_preview_without_downloading_original(self):
        from document_search.drive.paths import PathResolver
        from document_search.preview.reader import Preview
        from document_search.search.models import SearchHit
        from document_search.search.service import DocumentService
        from tests.fakes import MemoryStore

        service = DocumentService(Config(), store=MemoryStore(), resolver=PathResolver())
        self.addCleanup(service.close)
        hit = SearchHit('synthetic.png', '/team/synthetic.png', '', False, extension='png', size=250_000_000)
        online = ResolvedPath('X:\\synthetic.png', True, Availability.ONLINE)
        with patch.object(service.resolver, 'validated', return_value=(online, None)), \
                patch.object(service, '_thumbnail', return_value=Preview('image', b'synthetic')), \
                patch.object(service, 'remote_file') as download:
            result = service.preview(hit, threading.Event())
        download.assert_not_called()
        self.assertEqual(result.kind, 'image')
        self.assertTrue(result.online)
        self.assertIn('„Vorschau laden“', result.notice)

    def test_service_limits_use_actual_route_and_explicit_smb_loads_full_preview(self):
        self.enterContext(using_region("de_DE"))
        app = QApplication.instance() or QApplication([])
        self.enterContext(using_language(app, "de"))
        from dataclasses import replace
        from unittest.mock import Mock
        from document_search.search.service import DocumentService
        from document_search.search.models import SearchHit
        from document_search.downloads import DownloadStore
        from tests.fakes import MemoryStore
        from tests.main_parts_fixture import composition
        window=composition(self)
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'synthetic.txt';path.write_bytes((b'Synthetic line without personal data.\n'*75000)[:2_600_000])
            config=replace(window.config, preview_local_mb=3, open_smb_external_mb=0, preview_online_external_mb=1)
            resolver=Mock()
            service=DocumentService(config,resolver=resolver,store=MemoryStore(),download_store=DownloadStore(Path(directory)/'copies'))
            self.addCleanup(service.close)
            hit=SearchHit('synthetic.txt','/team/synthetic.txt','',False,extension='txt',size=path.stat().st_size)
            local=ResolvedPath(str(path),True,Availability.LOCAL);smb=ResolvedPath(str(path),False,Availability.REMOTE)
            resolver.validated.return_value=(local,None);resolver.resolve.return_value=local
            self.assertEqual(service.preview(hit,threading.Event()).kind,'text')
            service.resolver.validated.return_value=(smb,None);service.resolver.resolve.return_value=smb
            auto=service.preview(hit,threading.Event());self.assertFalse(auto.online);self.assertIn('Anfang der Datei',auto.notice)
            window.service=service;window.config=config;window.demo=False
            window.model.append_rows([(hit,smb)]);window.table.setCurrentIndex(window.proxy.index(0,0))
            window.files.act(hit,'preview')
            for _ in range(200):
                self.app.processEvents();QTest.qWait(5)
                if not window.jobs:break
            self.assertIn('Anfang der Datei',window.preview.notice.text());self.assertEqual(len(window.preview.text.toPlainText()),MAX_TEXT)
            service.startfile = Mock()
            with patch('document_search.ui.open_confirmation.confirm_remote_open') as confirm:
                window.files.act(hit, 'open')
                for _ in range(200):
                    QTest.qWait(5)
                    if not window.files.pending_actions:
                        break
                confirm.assert_not_called()
                service.startfile.assert_called_once_with(str(path))
            service.resolver.validated.return_value=(local,None);service.resolver.resolve.return_value=local
            window.files.act(hit,'preview')
            for _ in range(200):
                self.app.processEvents();QTest.qWait(5)
                if not window.jobs:break
            self.assertIn('Anfang der Datei',window.preview.notice.text());self.assertEqual(len(window.preview.text.toPlainText()),MAX_TEXT)

    def test_csv_encodings_delimiters_quotes_empty_and_row_limit(self):
        self.enterContext(using_region("de_DE"))
        app = QApplication.instance() or QApplication([])
        self.enterContext(using_language(app, "de"))
        for encoding in ('utf-8','utf-8-sig','cp1252'):
            data=parse_table('Name;Betrag\nBüro;12\nKüche;24\n'.encode(encoding))
            self.assertEqual(data.headers,('Name','Betrag'));self.assertEqual(data.rows[0],('Büro','12'))
        data=parse_table(b'Name,Value\n"a,b",12\n"quoted ""word""",24\n')
        self.assertEqual(data.rows[0][0],'a,b');self.assertEqual(data.rows[1][0],'quoted "word"')
        self.assertEqual(parse_table(b'').total,0)
        data=parse_table(('Name;Value\n'+''.join(f'row {i};{i}\n' for i in range(12000))).encode())
        self.assertEqual(len(data.rows),10000);self.assertEqual(data.total,12000);self.assertEqual(data.notice,'Erste 10.000 von 12.000 Zeilen')

    def test_csv_switch_search_and_drag_frames(self):
        from document_search.ui.document_preview import DocumentPreview
        from document_search.preview.reader import Preview
        with tempfile.TemporaryDirectory() as directory:
            pane=DocumentPreview(settings=QSettings(str(Path(directory)/'layout.ini'),QSettings.Format.IniFormat))
            pane.resize(1100,600);pane.show()
            pane.show_preview(Preview('table',parse_table(b'')),'empty.csv')
            self.assertIs(pane.csv_part.widget.currentWidget(),pane.csv_part.empty)
            data = parse_table(b'12;34\n56;78\n', delimiter=';')
            pane.show_preview(Preview('table', data), 'example.csv')
            self.assertEqual(pane.csv_part.model.headerData(0, Qt.Orientation.Horizontal), 'Column 1')
            pane.show_preview(Preview('table',parse_table(b'Name;Value\nTest;12\nOther;24\n')),'example.csv');self.app.processEvents()
            self.assertIs(pane.stack.currentWidget(),pane.csv_table)
            pane.document_query_changed('Test');self.assertEqual(pane.csv_part.matches,[(0,0)])
            pane.tools.csv_display.setCurrentIndex(1);self.assertIs(pane.stack.currentWidget(),pane.text)
            pane.tools.csv_display.setCurrentIndex(0);self.assertIs(pane.stack.currentWidget(),pane.csv_table)
            toolbar=pane.toolbar;toolbar.set_customizing(True)
            self.assertTrue(all(frame.active for frame in pane.tools.groups.values()))
            frame=pane.tools.groups['view'];frame.setFocus();before=list(toolbar.drag_order)
            QTest.keyClick(frame,Qt.Key.Key_Right,Qt.KeyboardModifier.AltModifier)
            self.assertEqual(toolbar.drag_order.index('view'),before.index('view')+1)
            QTest.keyClick(frame,Qt.Key.Key_Tab)
            self.assertIs(self.app.focusWidget(),pane.tools.groups[toolbar.drag_order[toolbar.drag_order.index('view')+1]])
            self.assertTrue(pane.tools.groups['zoom'].lifted)
            toolbar.drag_name='zoom';toolbar.finish_drag()
            self.assertTrue(pane.tools.groups['zoom'].lifted)
            toolbar.set_customizing(False)
            self.assertTrue(all(not frame.active for frame in pane.tools.groups.values()));pane.close()

    def test_noncontinuous_scrollbar_navigates_pages_and_spreads(self):
        from document_search.ui.document_preview import DocumentPreview
        from document_search.preview.reader import Preview
        from tests.test_pdf_viewer import pages_pdf
        pane=DocumentPreview();pane.resize(900,700);pane.show()
        pane.show_preview(Preview('pdf',pages_pdf([[],[],[],[]])),'synthetic.pdf')
        for _ in range(20):self.app.processEvents()
        view=pane.pdf;view.set_layout(continuous=False,double=False);view.setZoomMode(view.ZoomMode.FitInView)
        bar=view.verticalScrollBar();self.assertTrue(bar.isVisible());self.assertEqual(bar.maximum(),3)
        bar.setValue(3);self.assertEqual(view.pageNavigator().currentPage(),3)
        bar.setValue(0);self.assertEqual(view.pageNavigator().currentPage(),0)
        view.set_layout(double=True);self.assertEqual(bar.maximum(),1);bar.setValue(1);self.assertEqual(view.pageNavigator().currentPage(),2);pane.close()

    def test_office_cache_profile_lock_and_calc_filter(self):
        from document_search.preview import office
        from document_search.download_lock import entry_lock
        with tempfile.TemporaryDirectory() as directory, patch.object(office,'data_root',return_value=Path(directory)), patch.object(office,'office_version',return_value='LibreOffice 25.2'):
            profiles=[]
            def convert(command,*args,**kwargs):
                profiles.append(command[1]);Path(kwargs['cwd'],'document.pdf').write_bytes(b'%PDF-synthetic');return 0
            with patch.object(office,'run_controlled',side_effect=convert) as call:
                one=office.convert_pdf(b'example','.xlsx','/example/soffice',threading.Event())
                self.assertEqual(office.convert_pdf(b'example','.xlsx','/example/soffice',threading.Event()),one)
                self.assertEqual(call.call_count,1)
                with entry_lock(Path(directory),'office-profile'):
                    office.convert_pdf(b'other','.xlsx','/example/soffice',threading.Event())
                self.assertIn('office-profile',profiles[0]);self.assertNotIn('office-profile',profiles[1])
                self.assertIn('SinglePageSheets',call.call_args.args[0][7])
                office.clear_cache();office.convert_pdf(b'example','.xlsx','/example/soffice',threading.Event());self.assertEqual(call.call_count,3)
            self.assertEqual(office.single_page_filter('LibreOffice 7.3','.xlsx'),'pdf')

    def test_splitter_metrics_measure_complete_dispatch_without_content(self):
        import json,os,subprocess,sys
        script="""
import json
from unittest.mock import patch
from PySide6.QtCore import QPoint,Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QWidget
from document_search.ui.splitter_metrics import MeasuredApplication,watch_splitters
from document_search.ui.kit import Splitter
app=MeasuredApplication([]);splitter=Splitter(Qt.Orientation.Horizontal,key='synthetic')
splitter.addWidget(QWidget());splitter.addWidget(QWidget());splitter.resize(600,300);splitter.show();app.processEvents()
watch_splitters(splitter)
events=[];handle=splitter.handle(1)
with patch('document_search.diagnostics.event',side_effect=lambda name,**values:events.append((name,values))):
 QTest.mousePress(handle,Qt.MouseButton.LeftButton,pos=QPoint(2,40))
 QTest.mouseMove(handle,QPoint(24,40));QTest.mouseRelease(handle,Qt.MouseButton.LeftButton,pos=QPoint(24,40));app.processEvents()
print(json.dumps([v for n,v in events if n=='splitter_drag']))
splitter.close()
"""
        result=subprocess.run([sys.executable,'-c',script],capture_output=True,text=True,timeout=15,env=dict(os.environ,QT_QPA_PLATFORM='offscreen'))
        self.assertEqual(result.returncode,0,result.stderr)
        values=json.loads(result.stdout.strip())[-1]
        self.assertGreater(values['movements'],0);self.assertGreaterEqual(values['max_ms'],values['mean_ms'])
        self.assertEqual(set(values),{'movements','mean_ms','max_ms','paint_frames','paint_mean_ms','paint_max_ms','window','splitter'})
        self.assertEqual(values['splitter'],'splitters/synthetic')
