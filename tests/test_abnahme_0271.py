"""Synthetic regressions for the documented 0.26.1 acceptance findings."""
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch
from PySide6.QtCore import Qt, QBuffer, QIODevice, QItemSelectionModel
from PySide6.QtGui import QImage, QColor
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QSignalSpy
from document_search.i18n import using_region
from document_search.preview.reader import image_preview
from document_search.errors import ConfigurationError
from document_search.search.models import SearchHit
from document_search.search.nas_query import NasQuery
from document_search.search.condition_text import describe_query
from document_search.drive.paths import ResolvedPath, Availability
from document_search.api.client import DsmClient, Session
from document_search.search.service import DocumentService
from document_search.config.settings import Config
from tests import test_ui as fixture
from tests.fakes import MemoryStore


def photo_bytes(width=6000,height=7500):
    image=QImage(width,height,QImage.Format.Format_RGB888);image.fill(QColor('#728090'))
    data=QBuffer();data.open(QIODevice.OpenModeFlag.WriteOnly)
    assert image.save(data,'JPEG',70)
    return bytes(data.data())


class AcceptanceCoreTests(unittest.TestCase):
    def test_valid_45mp_jpeg_is_scaled_and_broken_jpeg_still_rejected(self):
        result=image_preview(photo_bytes(),threading.Event())
        self.assertEqual(result.kind,'image')
        self.assertLessEqual(max(result.content.width(),result.content.height()),2048)
        with self.assertRaises(ConfigurationError):image_preview(b'\xff\xd8bad-data',threading.Event())

    def test_api_metadata_shared_for_120_thumbnail_calls_and_renewed_session(self):
        class Transport:
            def __init__(self):self.info=0
            def post(inner,parameters):
                self.assertEqual(parameters['api'],'SYNO.API.Info');inner.info+=1
                return dict(success=True,data={parameters['query']:dict(minVersion=1,maxVersion=1,requestFormat='JSON')})
            def post_binary(inner,parameters):return b'image'
        transport=Transport()
        service=DocumentService(Config(dsm_url='https://nas.example.invalid',username='synthetic'),store=MemoryStore(),
            client_factory=lambda s:DsmClient(transport,session=s))
        session=Session('synthetic-session',time.time()+300,True)
        for n in range(120):
            client=service.client(session)
            client.thumbnail(SearchHit('Beispiel.jpg','/Beispiele/Bild.jpg','',False))
        self.assertEqual(transport.info,1)
        service.client(Session('synthetic-renewed',time.time()+300,True)).thumbnail(SearchHit('Beispiel.jpg','/Beispiele/Bild.jpg','',False))
        self.assertEqual(transport.info,2)


    def test_metadata_single_flight_concurrency_bounds_and_failed_retry(self):
        from concurrent.futures import ThreadPoolExecutor
        from document_search.api.metadata_cache import ApiMetadata,SessionCatalog
        from document_search.errors import ProtocolError
        metadata=ApiMetadata();loads=[]
        def load():
            loads.append(1);time.sleep(.01)
            return dict(minVersion=1,maxVersion=2,requestFormat='JSON',private='never retained')
        with ThreadPoolExecutor(max_workers=4) as pool:
            values=list(pool.map(lambda _:metadata.get('synthetic-api',load),range(120)))
        self.assertEqual(len(loads),1)
        self.assertTrue(all(v==dict(minVersion=1,maxVersion=2,requestFormat='JSON') for v in values))
        values[0]['maxVersion']=999
        self.assertEqual(metadata.get('synthetic-api',load)['maxVersion'],2)
        with self.assertRaises(ProtocolError):metadata.get('bad-api',lambda:dict(minVersion='1',maxVersion=1))
        metadata.get('bad-api',load)
        for n in range(100):metadata.get('synthetic-'+str(n),load)
        self.assertEqual(len(metadata.entries),64)
        sessions=SessionCatalog()
        first=sessions.for_session(SimpleNamespace(sid='SYNTHETIC-SID'))
        self.assertIs(first,sessions.for_session(SimpleNamespace(sid='SYNTHETIC-SID')))
        for n in range(10):sessions.for_session(SimpleNamespace(sid='SYNTHETIC-'+str(n)))
        self.assertEqual(len(sessions._generations),4)
        self.assertNotIn('SYNTHETIC-SID',str(first.entries))

    def test_storage_evidence_conflicts_missing_mapping_and_full_green_proof(self):
        from document_search.storage_status import storage_diagnosis,storage_status,mapping_evidence
        from document_search.drive.paths import PathResolver,PathMapping
        from document_search.drive.metadata import FILE_ATTRIBUTE_PINNED,FILE_ATTRIBUTE_UNPINNED,ONLINE_ATTRIBUTES
        hit=SearchHit('Beispiel mit Leerzeichen.pdf','/shared-with-me/Beispiel mit Leerzeichen.pdf','',False,source='drive')
        pinned=ResolvedPath(r'X:\Beispiele\Beispiel.pdf',True,Availability.PINNED,
                            pin_strategy='attributes_verified',file_attributes=FILE_ATTRIBUTE_PINNED,drive_mapping=True)
        cases=[(pinned,'synology_pinned'),(replace(pinned,file_attributes=None),'synology_pinned'),
            (replace(pinned,drive_mapping=False),'synology_pinned'),(replace(pinned,pin_strategy='local_fallback'),'synology_pinned'),
            (replace(pinned,file_attributes=FILE_ATTRIBUTE_PINNED|FILE_ATTRIBUTE_UNPINNED),None),
            (replace(pinned,file_attributes=FILE_ATTRIBUTE_PINNED|ONLINE_ATTRIBUTES),'online_cloud'),(None,'online_cloud')]
        for path,expected in cases:
            diagnosis=storage_diagnosis(hit,path)
            self.assertEqual(diagnosis['status_id'],expected)
            self.assertEqual(diagnosis['pin_proven'],path is pinned)
            self.assertNotIn(hit.name,str(diagnosis));self.assertNotIn(hit.share_path,str(diagnosis))
        resolver=PathResolver((PathMapping('/shared-with-me',r'X:\Beispiele'),),exists=lambda _:False)
        self.assertTrue(mapping_evidence(resolver,hit))
        self.assertIsNone(resolver.resolve(hit.share_path))
        self.assertEqual(storage_diagnosis(hit,None,mapping_configured=True)['reason'],'nas_only_mapped_path_unavailable')
        self.assertEqual(storage_diagnosis(hit,None)['reason'],'nas_only_no_local_route')


class AcceptanceUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    wait=fixture.UiTests.wait
    def setUp(self):
        fixture.UiTests.setUp(self)
        self.wait(lambda:not self.window.jobs)
        self.window.preview_button.setChecked(False)
    def tearDown(self):fixture.UiTests.tearDown(self)

    def test_background_insert_preserves_selected_drive_identity(self):
        w=self.window
        hit=SearchHit('Beispiel.pdf','/shared-with-me/Beispiel.pdf','',False,source='drive',doc_id='drive:synthetic')
        finder=replace(hit,source='universal',share_path='/Beispiele/Beispiel.pdf',doc_id='synthetic')
        w.model.append_rows([(finder,None),(hit,None)])
        w.proxy.set_sections(True)
        w.table.setCurrentIndex(w.proxy.mapFromSource(w.model.index(1,0)))
        spy=QSignalSpy(w.table.selectionModel().selectionChanged)
        w.model.append_rows([(replace(finder,name='Zweite.pdf',share_path='/Beispiele/Zweite.pdf'),None)])
        self.assertEqual(w.selected()[0],hit)
        self.assertTrue(w.table.selectionModel().hasSelection())

    def test_result_context_has_no_columns_and_header_keeps_selection(self):
        from PySide6.QtCore import QPoint
        w=self.window;hit=SearchHit('Beispiel.pdf','/Beispiele/Beispiel.pdf','',False)
        w.model.append_rows([(hit,None)]);w.table.setCurrentIndex(w.proxy.index(0,0))
        menu=w.result_context_menu(hit,None)
        actions=[a for a in menu.actions() if a.text()=='Spalten auswählen']
        self.assertEqual(actions,[])
        self.assertFalse(any(a.text().startswith('Ergebnisspalten') for top in w.menuBar().actions() if top.menu() for a in top.menu().actions()))
        popup=Mock();point=QPoint(1,1)
        with patch.object(w.results_part,'result_column_menu',return_value=popup) as builder:
            w.table.horizontalHeader().customContextMenuRequested.emit(point)
        builder.assert_called_once_with()
        popup.exec.assert_called_once_with(w.table.horizontalHeader().mapToGlobal(point))
        columns=w.result_column_menu()
        self.assertTrue(columns.isWindow());self.assertFalse(columns.isVisible())
        action=[a for a in columns.column_categories['general'].actions() if a.isCheckable()][1]
        before=action.isChecked();action.trigger()
        self.assertNotEqual(action.isChecked(),before)
        self.assertEqual(w.table.isColumnHidden(1),before)
        columns.deleteLater()
        menu.deleteLater()

    def test_name_status_and_header_no_long_tooltips_but_bytes_remain(self):
        self.enterContext(using_region("de_DE"))
        w=self.window;hit=SearchHit('Beispiel.pdf','/Beispiele/Beispiel.pdf','',False,size=1024)
        w.model.append_rows([(hit,ResolvedPath(r'X:\Beispiel.pdf',True))])
        for col in (0,1,2,6):self.assertIsNone(w.model.index(0,col).data(Qt.ItemDataRole.ToolTipRole))
        self.assertIsNone(w.model.headerData(0,Qt.Orientation.Horizontal,Qt.ItemDataRole.ToolTipRole))
        self.assertIn('1.024',w.model.index(0,3).data(Qt.ItemDataRole.ToolTipRole))

    def test_resolved_labels_also_reach_plain_search_status(self):
        w=self.window
        rows=[dict(label_id='synthetic-a',name='Synthetisch A',color='#123456')]
        w.set_label_catalog(rows)
        query=NasQuery(text='Beispiel',labels=('synthetic-a',))
        plain=describe_query(query,directory=w.nas_filters.directory)
        self.assertIn('Synthetisch A',plain)
        self.assertNotIn('nicht verfügbar',plain)
        self.assertNotIn('synthetic-a',plain)

    def test_async_label_catalog_consistent_for_saved_and_or_searches(self):
        from PySide6.QtCore import QTimer
        from document_search.ui.nas_query_dialog import NasQueryDialog
        w=self.window
        for generation in range(2):
            rows=[dict(label_id=f'synthetic-{generation}-{n}',name='Synthetisch '+name,color='#123456') for n,name in enumerate(('Grün','Blau'))]
            for match in ('all','any'):
                w.model.labels={};w.nas_filters.directory={}
                query=NasQuery.from_dict(NasQuery(text='Beispiel AND Dokument',labels=tuple(r['label_id'] for r in rows),label_match=match).to_dict())
                w.search_input.setText(query.text);w.nas_filters.restore(query)
                self.assertIn('Loading label',describe_query(query,directory=w.nas_filters.directory))
                QTimer.singleShot(0,w,lambda rows=rows:w.set_label_catalog(rows))
                self.wait(lambda:w.nas_filters.directory.get('labels_state')=='loaded')
                dialog=NasQueryDialog(query,w,labels_connector=lambda widget:widget.set_catalog(rows))
                dialog.update_count()
                texts=[w.search_bar.sentence,describe_query(query,directory=w.nas_filters.directory),
                       next(c.item.text for c in w.chip_bar.chips if c.item.key=='labels'),dialog.interaction.summary.full_text]
                for text in texts:
                    for row in rows:self.assertIn(row['name'],text);self.assertNotIn(row['label_id'],text)
                    self.assertNotIn('nicht verfügbar',text)
                dialog.close();dialog.deleteLater()

    def test_headers_and_tooltip_hover_at_four_font_scales(self):
        self.enterContext(using_region("de_DE"))
        from PySide6.QtCore import QEvent,QPoint
        from PySide6.QtGui import QHelpEvent,QFont
        from PySide6.QtWidgets import QToolTip
        from PySide6.QtTest import QTest
        w=self.window
        w.model.append_rows([(SearchHit('Beispiel.pdf','/Beispiele/Beispiel.pdf','',False,size=1024),None)])
        base=QFont(w.font())
        for scale in (1,1.25,1.5,2):
            font=QFont(base);font.setPointSizeF(base.pointSizeF()*scale);w.setFont(font)
            w.resize(1164,850);self.app.processEvents();QTest.qWait(25)
            header=w.table.horizontalHeader()
            for col in range(w.model.columnCount()):
                if not header.isSectionHidden(col):self.assertGreaterEqual(header.sectionSize(col),header.fontMetrics().horizontalAdvance(w.model.headers()[col])+16) # kit header padding; native sizeHint also reserves an unused sort arrow
            position=w.table.visualRect(w.proxy.index(0,0)).center()
            QToolTip.hideText()
            self.app.sendEvent(w.table.viewport(),QHelpEvent(QEvent.Type.ToolTip,position,w.table.viewport().mapToGlobal(position)))
            self.assertFalse(QToolTip.isVisible())
            self.assertIsNone(w.model.headerData(0,Qt.Orientation.Horizontal,Qt.ItemDataRole.ToolTipRole))
            self.assertIn('1.024',w.model.index(0,3).data(Qt.ItemDataRole.ToolTipRole))

    def install_download(self,hit,data):
        from document_search.drive.paths import PathResolver
        self.service.resolver=PathResolver()
        api=Mock()
        def download(identity,target,**kwargs):
            time.sleep(.02)
            target.write_bytes(data)
        api.download.side_effect=download
        self.service.drive_api=Mock(return_value=api)
        self.window.model.append_rows([(hit,None)])
        self.window.table.setCurrentIndex(self.window.proxy.mapFromSource(self.window.model.index(self.window.model.rowCount()-1,0)))
        return api

    def test_six_page_drive_pdf_ready_selection_and_cache_reuse(self):
        from tests.test_pdf_viewer import pages_pdf
        data=pages_pdf([['Anchor first'],[],[],[],['Anchor second'],[]])
        hit=SearchHit('Beispiel.pdf','/shared-with-me/Beispiel.pdf','',False,source='drive',doc_id='drive:synthetic-pdf',size=len(data),modified='1')
        finder=replace(hit,source='universal',share_path='/Beispiele/Beispiel.pdf',doc_id='synthetic-finder')
        self.window.model.append_rows([(finder,None)])
        api=self.install_download(hit,data)
        self.window.proxy.set_sections(True)
        self.window.table.setCurrentIndex(self.window.proxy.mapFromSource(self.window.model.index(1,0)))
        spy=QSignalSpy(self.window.preview.state_changed)
        self.window.files.act(hit,'preview')
        self.window.model.append_rows([(replace(finder,name='Weitere.pdf',share_path='/Beispiele/Weitere.pdf'),None)])
        self.wait(lambda:self.window.preview.content_ready() and not self.window.jobs,timeout=5)
        self.assertEqual(self.window.preview.document.pageCount(),6)
        self.assertEqual(self.window.selected()[0],hit)
        self.assertIn('geladen',[spy.at(i)[0] for i in range(spy.count())])
        self.window.preview.local_search.setText('Anchor')
        self.window.preview.local_search.textEdited.emit('Anchor')
        self.wait(lambda:self.window.preview.search_model.count()==2)
        self.assertEqual(self.window.preview.search_model.resultAtIndex(self.window.preview.match_index).page(),0)
        self.window.preview.move_match(1)
        self.assertEqual(self.window.preview.search_model.resultAtIndex(self.window.preview.match_index).page(),4)
        self.window.preview.move_match(-1)
        self.assertEqual(self.window.preview.search_model.resultAtIndex(self.window.preview.match_index).page(),0)
        self.window.files.act(hit,'preview')
        self.wait(lambda:self.window.preview.content_ready() and not self.window.jobs,timeout=5)
        api.download.assert_called_once()

    def test_large_jpeg_preview_after_new_service_uses_existing_copy(self):
        from document_search.downloads import DownloadStore
        from document_search.config.settings import SettingsStore
        from document_search.ui.main_window import MainWindow
        from document_search.drive.paths import PathResolver
        data=photo_bytes()
        hit=SearchHit('Beispiel.jpg','/shared-with-me/Beispiel.jpg','',False,source='drive',doc_id='drive:synthetic-image',size=len(data),modified='1')
        api=self.install_download(hit,data)
        self.window.files.act(hit,'preview')
        self.wait(lambda:self.window.preview.content_ready() and not self.window.jobs,timeout=5)
        self.assertIs(self.window.preview.stack.currentWidget(),self.window.preview.image_view)
        api.download.assert_called_once()
        root=self.service.storage().root
        self.window.close();self.app.processEvents()
        service=DocumentService(self.config,store=MemoryStore(),download_store=DownloadStore(root),resolver=PathResolver())
        service.drive_api=Mock(side_effect=AssertionError('No second download'))
        self.window=MainWindow(self.config,SettingsStore(Path(self.directory.name)/'new-settings.json'),service=service)
        self.window.show();self.app.processEvents();self.window.preview_button.setChecked(False)
        route=service.route(hit)
        self.window.model.append_rows([(hit,route)])
        self.window.table.setCurrentIndex(self.window.proxy.index(0,0))
        self.window.files.act(hit,'preview')
        self.wait(lambda:self.window.preview.content_ready() and not self.window.jobs,timeout=5)
        self.assertEqual(self.window.preview.preview_state,'geladen')
        service.drive_api.assert_not_called()

    def test_headers_readable_and_manually_saved_width_respected(self):
        from PySide6.QtCore import QPoint
        from PySide6.QtTest import QTest
        w=self.window;w.resize(1164,850);self.app.processEvents()
        w.filter_button.setChecked(False)
        header=w.table.horizontalHeader()
        self.wait(lambda: not w.result_columns.heading_timer.isActive() and not w.table.column_layout().pending)
        for column in range(w.model.columnCount()):
            if not header.isSectionHidden(column):self.assertGreaterEqual(header.sectionSize(column),header.fontMetrics().horizontalAdvance(w.model.headers()[column])+16) # kit header padding; native sizeHint also reserves an unused sort arrow
        column = 1
        original = header.sectionSize(column)
        start = QPoint(header.sectionViewportPosition(column) + original - 1, header.height() // 2)
        target = start + QPoint(32, 0)
        self.assertTrue(header.viewport().rect().contains(target))
        QTest.mousePress(header.viewport(), Qt.MouseButton.LeftButton, pos=start)
        QTest.mouseMove(header.viewport(), target)
        QTest.mouseRelease(header.viewport(), Qt.MouseButton.LeftButton, pos=target)
        expected = original + 32
        self.wait(lambda: not w.result_columns.heading_timer.isActive())
        self.assertEqual(w.table.columnWidth(column), expected)
        self.assertEqual(int(w.layout_settings.value('tables/results')[column]), expected)
        w.resize(1200, 850)
        self.app.processEvents()
        self.assertEqual(w.table.columnWidth(column), expected)

    def test_ui_trace_has_no_filename_path_or_query(self):
        w=self.window
        hit=SearchHit('Synthetisch privat.pdf','/Beispiele/Synthetisch privat.pdf','',False)
        w.model.append_rows([(hit,None)]);w.table.setCurrentIndex(w.proxy.index(0,0))
        import json
        text=json.dumps(list(w.activity.records))
        for private in (hit.name,hit.share_path,'PRIVATE-SID'):self.assertNotIn(private,text)
        self.assertTrue(any(r['kind']=='selection' for r in w.activity.records))
        self.assertTrue(all(row['summe_ms']>=0 for row in w.activity.timings.values()))

    def test_6500_hits_100_pages_responsive_and_no_unrequested_details_dialog(self):
        import json
        from tests.test_client import hit,page
        from PySide6.QtCore import QTimer
        w=self.window
        w.config=replace(w.config,include_drive_shared=False,page_size=65,load_step=0)
        self.service.config=w.config
        self.transport.responses=[page([hit(name=f'Beispiel {n}.jpg',share=f'/Beispiele/Bild {n}.jpg') for n in range(offset,min(offset+65,6500))],6500) for offset in range(0,6500,65)]
        original=self.transport.post
        offsets = []
        def delayed(parameters):
            if parameters.get('api')=='SYNO.Finder.FileIndexing.Search':
                offsets.append(json.loads(parameters['from']))
                time.sleep(.003)
            return original(parameters)
        self.transport.post=delayed
        beats=[];timer=QTimer(w);timer.setInterval(10);timer.timeout.connect(lambda:beats.append(len(w.model.rows)));timer.start()
        # These synthetic Finder hits have no local route or cached file.
        # The paging test measures incremental delivery, independent of disk lookups.
        with patch.object(self.service, 'route', new=lambda hit, cancelled=None: None):
            w.search_input.setText('Beispiel');w.search_button.click()
            try:
                self.wait(lambda:not w.jobs and not w.prefetch_pending and not w.loading,timeout=30)
            except AssertionError:
                self.fail(f'Paging stalled at offset {offsets[-1:]}, {w.model.rowCount()} rows. '
                          f'Pending jobs: {[job.kind for job in w.jobs.values()]}; '
                          f'loading={w.loading}, prefetch={w.prefetch_pending}, end={w.end_state}.')
            finally:
                timer.stop()
        self.assertEqual(offsets, [*range(0, 6500, 65), 6500])
        self.assertEqual(w.model.rowCount(),6500)
        self.assertEqual(len({(h.source,h.share_path,h.doc_id) for h,p in w.model.rows}),6500)
        self.assertGreater(len(beats),3)
        self.assertTrue(any(0<n<6500 for n in beats))
        self.assertFalse(any(r['kind']=='dialog_open' for r in w.activity.records))
        self.assertIsNone(QApplication.activeModalWidget())
        self.assertEqual(w.end_state,'observed')

    def test_optional_highlight_120_keeps_selection_and_local_preview_working(self):
        from document_search.errors import ApiError
        w=self.window
        target=Path(self.directory.name)/'Beispiel.txt';target.write_text('Synthetisches Dokument', encoding='utf-8')
        hit=SearchHit(target.name,'/Beispiele/Beispiel.txt','/volume/Beispiele/Beispiel.txt',False,
                      doc_id='synthetic-file',extension='txt',snippets=('Synthetischer Auszug',))
        route=ResolvedPath(str(target),True)
        w.model.append_rows([(hit,route)]);w.table.setCurrentIndex(w.proxy.index(0,0))
        w.preview_button.setChecked(True);w.preview_timer.stop();w.preview.show_details(hit,route,'Synthetisch')
        with patch.object(self.service,'highlight',side_effect=ApiError(120)),patch.object(self.service,'route',return_value=route),patch.object(self.service.resolver,'validated',return_value=(route,target.stat())):
            w.start_highlight();self.wait(lambda:w.highlight_id is None)
            self.assertEqual(w.selected()[0],hit)
            self.assertIn('Synthetischer Auszug',w.preview.snippet.toPlainText())
            w.files.act(hit,'preview')
            self.wait(lambda:w.preview.content_ready() and not w.jobs)
        self.assertEqual(w.preview.preview_state,'geladen')
        self.assertIn('Synthetisches Dokument',w.preview.text.toPlainText())
        self.assertEqual(w.selected()[0],hit)

    def test_corrupt_download_ends_in_error_and_empty_text_is_not_loading_forever(self):
        from document_search.preview.reader import Preview
        w=self.window
        data=b'\xff\xd8bad-data'
        hit=SearchHit('Defekt.jpg','/shared-with-me/Defekt.jpg','',False,source='drive',doc_id='drive:synthetic-broken',size=len(data),modified='1')
        api=self.install_download(hit,data)
        w.files.act(hit,'preview')
        self.wait(lambda:not w.jobs and w.preview.preview_state=='fehler')
        self.assertFalse(w.preview.content_ready())
        self.assertIs(w.preview.stack.currentWidget(),w.preview.message)
        api.download.assert_called_once()
        w.preview.show_preview(Preview('text',''),'Leer.txt')
        self.assertEqual(w.preview.preview_state,'hinweis')
        self.assertFalse(w.preview.content_ready())
