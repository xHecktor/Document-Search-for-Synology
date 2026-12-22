"""Windows Bedienprüfung 0.25.1: synthetic requests and actual Qt state."""
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
import ctypes
import io
import tempfile
import threading
import time
import unittest
import unicodedata
from unittest.mock import Mock,patch
from PySide6.QtCore import Qt,QRect,QRectF,QPoint,QPointF,QTimer
from PySide6.QtGui import QFont,QImage,QColor,QPainter
from PySide6.QtWidgets import QApplication,QHeaderView,QCheckBox,QWidget,QDialog
from PySide6.QtTest import QTest
from document_search.i18n import using_region
from document_search.formatting import file_size,exact_size
from document_search.search.models import SearchHit,SearchPage
from document_search.search.service import DocumentService,SearchResults
from document_search.search.result_filters import ResultFilters
from document_search.search.facets import counts
from document_search.config.settings import Config
from document_search.drive.paths import Availability,ResolvedPath
from document_search.drive.explorer import reveal_files,select_in_folder,ShellSelectionError
from document_search.thumbnails.cache import cache_key,decode_image
from document_search.thumbnails.source import load_thumbnail
from document_search.ui.icons import thumbnail_badge,SYMBOL_LEGEND
from document_search.errors import UserCancelled,ConfigurationError
from tests import test_ui as fixture
from tests.test_pdf_viewer import pages_pdf
from tests.test_thumbnails import file_hit,image_bytes
from tests.fakes import MemoryStore


class RepairCoreTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])
    def setUp(self):
        self.directory=tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root=Path(self.directory.name)
        self.event=threading.Event()
    def service(self):
        service=DocumentService(Config(dsm_url='https://nas.example.invalid',username='synthetisch'),store=MemoryStore())
        self.addCleanup(service.close)
        return service

    def test_decimal_sizes_and_exact_bytes(self):
        self.enterContext(using_region("de_DE"))
        for value,expected in [(0,'0 bytes'),(830,'830 bytes'),(312000,'312 KB'),(1200000,'1,2 MB'),(2400000000,'2,4 GB'),(1200000000000,'1,2 TB')]:
            self.assertEqual(file_size(value),expected)
        self.assertEqual(exact_size(1234567),'1.234.567 bytes')
        self.assertEqual(file_size(None),'Size unknown')

    def test_recycle_default_and_hidden_count_follow_other_local_filters(self):
        ordinary=replace(file_hit(),share_path='/Bilder/Normal.jpg')
        trashed=replace(file_hit(),share_path='/Bilder/#recycle/Kopie.jpg')
        similar=replace(file_hit(),share_path='/Bilder/#recycle-anders/Normal.jpg')
        rows=[(ordinary,None),(trashed,None),(similar,None)]
        self.assertFalse(ResultFilters().matches(trashed,None))
        self.assertTrue(ResultFilters(exclude_recycle=False).matches(trashed,None))
        self.assertTrue(ResultFilters().matches(similar,None))
        self.assertEqual(counts(rows,ResultFilters())['recycle'],1)
        self.assertEqual(counts(rows,ResultFilters(extensions='pdf'))['recycle'],0)
        self.assertEqual(ResultFilters.from_dict(ResultFilters().to_dict()),ResultFilters())

    def test_drive_single_page_full_path_nfc_original_keyword_and_cached(self):
        service=self.service()
        hit=SearchHit('Béispiel (2)& #.pdf','/home/Drive/Ordner/Béispiel (2)& #.pdf','',False)
        other=dict(file_id='synthetic-other',display_path='/mydrive/Anders/Béispiel (2)& #.pdf',type='file')
        target=dict(file_id='synthetic-target',display_path=unicodedata.normalize('NFD','/mydrive/ORDNER/Béispiel (2)& #.pdf'),type='file')
        api=Mock()
        api.request.side_effect=[dict(items=[other,target])]
        with patch.object(service,'drive_api',return_value=api),patch.object(service,'drive_supported',return_value=True):
            url=service.browser_url(hit,self.event)
            self.assertTrue(url.endswith('file_id%3Dsynthetic-target'))
            self.assertEqual(service.browser_url(hit,self.event),url)
        self.assertEqual(api.request.call_count,1)
        for call,offset in zip(api.request.call_args_list,(0,)):
            self.assertEqual(call.args[0],'search')
            values=call.args[1]
            self.assertEqual(values['keyword'],'Béispiel (2)& #' )
            self.assertEqual(values['location'],'mydrive')
            self.assertEqual(values['offset'],offset)
            self.assertEqual(values['limit'],500)
        self.assertNotIn('_sid',url)
        self.assertNotIn('SynoToken',url)

    def test_drive_parent_fallback_and_non_drive_paths_never_search(self):
        service=self.service()
        hit=SearchHit('Fehlt.pdf','/home/Drive/Ordner/Fehlt.pdf','',False)
        api=Mock()
        api.request.side_effect=[dict(items=[]),dict(items=[dict(file_id='synthetic-folder',display_path='/mydrive/Ordner',type='dir')])]
        with patch.object(service,'drive_api',return_value=api),patch.object(service,'drive_supported',return_value=True):
            self.assertTrue(service.browser_url(hit,self.event).endswith('file_id%3Dsynthetic-folder'))
        self.assertEqual(api.request.call_args_list[1].args[1]['keyword'],'Ordner')
        with patch.object(service,'drive_api') as api:
            self.assertIn('FileStation3',service.browser_url(replace(hit,share_path='/Fotos/Fehlt.pdf'),self.event))
            api.assert_not_called()

    def test_drive_ambiguous_or_truncated_search_has_bounded_requests(self):
        service=self.service()
        hit=SearchHit('Beispiel.pdf','/home/Drive/Beispiele/Beispiel.pdf','',False)
        api=Mock()
        duplicate=[dict(file_id=f'synthetic-{n}',display_path='/mydrive/Beispiele/Beispiel.pdf',type='file') for n in range(2)]
        api.request.return_value=dict(items=duplicate)
        with patch.object(service,'drive_api',return_value=api),patch.object(service,'drive_supported',return_value=True):
            self.assertIn('FileStation3',service.browser_url(hit,self.event))
            self.assertLessEqual(api.request.call_count,8)
        api.reset_mock();service._browser_links.clear()
        api.request.return_value=dict(items=[dict(file_id='synthetic-other',display_path='/mydrive/Anders.pdf')]*500)
        with patch.object(service,'drive_api',return_value=api),patch.object(service,'drive_supported',return_value=True):
            self.assertIn('FileStation3',service.browser_url(hit,self.event))
        self.assertEqual(api.request.call_count,2)
        self.assertEqual(max(c.args[1]['offset'] for c in api.request.call_args_list),0)

    def test_explorer_uses_same_native_call_for_single_and_multiple_and_hresult_fallback(self):
        paths=[r'X:\Beispiel Ordner\Unterordner\..\ä (2).pdf',r'X:\Beispiel Ordner\Zweite.pdf']
        for count in (1,2):
            with patch('document_search.drive.explorer.os.name','nt'),patch('document_search.drive.explorer.select_in_folder') as native,patch('document_search.drive.explorer.subprocess.Popen') as process:
                reveal_files(paths[:count])
                native.assert_called_once_with(tuple(p.replace('Unterordner\\..\\','') for p in paths[:count]))
                process.assert_not_called()
        with patch('document_search.drive.explorer.os.name','nt'),patch('document_search.drive.explorer.select_in_folder',side_effect=ShellSelectionError('HRESULT')),patch('document_search.drive.explorer.subprocess.Popen') as process:
            reveal_files(paths[:1])
            process.assert_called_once_with('explorer.exe /select,"X:\\Beispiel Ordner\\ä (2).pdf"',shell=False)

    def test_explorer_absolute_pidls_lifetime_and_native_hresult_failure(self):
        shell,ole=Mock(),Mock()
        ole.CoInitializeEx.return_value=0
        parsed=[]
        def parse(path,context,out,attrs,flags):
            parsed.append(path)
            ctypes.cast(out,ctypes.POINTER(ctypes.c_void_p))[0]=1000+len(parsed)
            return 0
        shell.SHParseDisplayName.side_effect=parse
        shell.ILFindLastID.side_effect=lambda p:p.value+100
        shell.SHOpenFolderAndSelectItems.return_value=0
        with patch.object(ctypes,'WinDLL',side_effect=lambda name,**kw:shell if name=='shell32' else ole,create=True):
            select_in_folder([r'X:\Ordner ä\Unter\..\Datei (2).pdf',r'X:\Ordner ä\Zweite.pdf'])
        self.assertEqual(parsed,[r'X:\Ordner ä',r'X:\Ordner ä\Datei (2).pdf',r'X:\Ordner ä\Zweite.pdf'])
        parent,number,children,flags=shell.SHOpenFolderAndSelectItems.call_args.args
        self.assertEqual(parent.value,1001)
        self.assertEqual(number,2)
        self.assertEqual(list(children),[1102,1103])
        self.assertEqual(ole.CoTaskMemFree.call_count,3)
        ole.CoUninitialize.assert_called_once()
        shell.SHOpenFolderAndSelectItems.return_value=-1
        with patch.object(ctypes,'WinDLL',side_effect=lambda name,**kw:shell if name=='shell32' else ole,create=True):
            with self.assertRaises(ShellSelectionError):select_in_folder([r'X:\Ordner ä\Datei.pdf'])
        self.assertEqual(ole.CoTaskMemFree.call_count,5)

    def test_pdf_miniature_from_local_cache_and_smb_never_placeholder(self):
        path=self.root/'Beispiel.pdf'
        path.write_bytes(pages_pdf([['Synthetischer Text']]))
        hit=replace(file_hit('drive'),name=path.name,extension='pdf')
        service=Mock()
        for local,availability in ((True,Availability.CACHED),(True,Availability.LOCAL),(False,Availability.REMOTE)):
            route=ResolvedPath(str(path),local,availability)
            service.resolver.validated.return_value=(route,None)
            with patch('document_search.thumbnails.source.shell_thumbnail',return_value=None):
                image=load_thumbnail(service,hit,route,'tiles_large',self.event)
            self.assertFalse(image.isNull())
            self.assertLessEqual(max(image.width(),image.height()),512)
        from concurrent.futures import ThreadPoolExecutor
        cached=ResolvedPath(str(path),True,Availability.CACHED)
        with ThreadPoolExecutor(max_workers=1) as pool,patch("document_search.thumbnails.source.shell_thumbnail",return_value=None):
            self.assertFalse(pool.submit(load_thumbnail,service,hit,cached,"tiles_large",self.event).result(3).isNull())
        route=ResolvedPath(str(path),True,Availability.ONLINE)
        service.resolver.validated.return_value=(route,None)
        with patch('document_search.thumbnails.source.shell_thumbnail',return_value=None),patch('document_search.thumbnails.source.os.lstat',return_value=SimpleNamespace(st_file_attributes=0x400000)),patch('document_search.thumbnails.pdf.pdf_thumbnail') as render:
            self.assertIsNone(load_thumbnail(service,hit,route,'tiles_large',self.event))
            render.assert_not_called()
        service.drive_api.assert_not_called()
        service.remote_file.assert_not_called()

    def test_badge_rules_replaced_by_proven_storage_status(self):
        hit=replace(file_hit('drive'),share_path='/shared-with-me/Beispiel.jpg')
        self.assertEqual(thumbnail_badge(hit,None),'online_cloud')  # Readable API result proves the NAS route.
        self.assertEqual(thumbnail_badge(hit,ResolvedPath(r'X:\Beispiel.jpg',True,Availability.CACHED)),'app_cache')
        self.assertEqual(thumbnail_badge(file_hit(),None),'online_cloud')
        self.assertIn('Nur online',SYMBOL_LEGEND)
        self.assertNotIn('Personen',SYMBOL_LEGEND)


class RepairUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])
    def setUp(self):
        fixture.UiTests.setUp(self)
        self.wait(lambda:not self.window.jobs)
        self.window.preview_button.setChecked(False)
    def tearDown(self):
        self.window.tiles.stop()
        self.wait(lambda:not self.window.tiles.jobs)
        fixture.UiTests.tearDown(self)
    wait=fixture.UiTests.wait

    def test_filter_picker_vertical_twenty_rows_synonyms_and_no_storage(self):
        w=self.window
        w.resize(1280,800)
        picker=w.chip_bar.field_menu
        font=QFont(picker.font());font.setPointSize(14);picker.setFont(font)
        picker.recent=[]
        with patch('document_search.ui.filter_picker.available_geometry',return_value=QRect(0,0,1280,800)):
            picker.open_at(w.chip_bar.add_button)
            QTest.qWait(30)
        positions=[b.mapTo(picker.scroll.viewport(),QPoint(0,0)) for b in picker.options]
        fully_visible=[b for b in picker.options if picker.scroll.viewport().rect().contains(QRect(b.mapTo(picker.scroll.viewport(),QPoint(0,0)),b.size()))]
        self.assertGreaterEqual(len(fully_visible),20)
        self.assertEqual(len({p.x() for p in positions}),1)
        self.assertTrue(all(a.y()<b.y() for a,b in zip(positions,positions[1:])))
        self.assertNotIn('storage',[b.field for b in picker.options])
        for heading in picker.headings:
            self.assertTrue(heading.font().bold())
            self.assertEqual(heading.textInteractionFlags(),Qt.TextInteractionFlag.NoTextInteraction)
        for word,field in [('label','labels'),('format','SYNOMDExtension'),('folder','kind')]:
            picker.search.setText(word)
            self.assertIn(' · ',next(b.text() for b in picker.options if b.field==field))
        picker.search.clear()
        self.assertIn('Label',next(b.toolTip() for b in picker.options if b.field=='labels'))
        picker.field_chosen.disconnect()
        picked=[];picker.field_chosen.connect(picked.append)
        QTest.keyClick(picker.search,Qt.Key.Key_Down)
        chosen=picker.options[picker.current_index].field
        QTest.keyClick(picker.search,Qt.Key.Key_Return)
        self.assertEqual(picked,[chosen])
        picker.open_at(w.chip_bar.add_button)
        self.assertEqual(picker.headings[0].text(),'Recently chosen')
        QTest.keyClick(picker.search,Qt.Key.Key_Escape)
        self.assertFalse(picker.isVisible())

    def test_similar_control_below_search_and_no_stop_button(self):
        w=self.window
        row=w.search_bar.row
        self.app.processEvents()
        self.assertFalse(hasattr(w.search_bar,'expand_toggle'))
        self.assertEqual(w.expand_check.text(),'Related terms')
        self.assertFalse(any(button.isVisible() and button.toolTip()=='Suche abbrechen' for button in w.findChildren(__import__('PySide6.QtWidgets',fromlist=['QPushButton']).QPushButton)))
        w.expand_check.setChecked(True)
        self.assertTrue(w.expand_check.isChecked())
        self.assertTrue(w.prepared_query().expand)

    def test_search_click_cancels_old_search_and_escape_keeps_status_visible(self):
        w=self.window
        w.config=replace(w.config,include_drive_shared=False)
        w.service.config=w.config
        events={};entered=threading.Event()
        def search(word,mode,offset,event,**kw):
            events[word]=event
            if word in {'Erste','Zweite'}:
                entered.set()
                event.wait(3)
                if event.is_set():raise UserCancelled()
            return SearchResults(SearchPage((),0,0,20),(),word,mode)
        with patch.object(self.service,'search',side_effect=search):
            w.search_input.setText('Erste');w.start_search()
            self.wait(entered.is_set)
            self.assertTrue(w.search_button.isEnabled())
            w.search_input.setText('Zweite')
            # Runde nach 0461b (1): geänderter Text → derselbe Knopf startet die neue Suche wie Enter;
            # die alte endet. „Abbrechen“ nur bei unverändertem Text.
            QTest.mouseClick(w.search_button,Qt.MouseButton.LeftButton)
            self.wait(lambda:'Zweite' in events)
            self.assertTrue(events['Erste'].is_set())
            self.assertNotIn('Suche abgebrochen',w.status.text())
            w.search_input.setFocus()
            QTest.keyClick(w.search_input,Qt.Key.Key_Escape)
            self.assertTrue(w.paused)
            self.assertTrue(w.status.isVisible())
            self.assertIn('canceled',w.status.text().casefold())
            self.wait(lambda:not w.jobs)
            self.assertIn('canceled',w.status.text().casefold())

    def test_interactive_columns_overflow_rest_width_and_saved_user_sizes(self):
        w=self.window
        w.model.append_rows([(SearchHit('Synthetic widths.pdf','/Synthetic/widths.pdf','',False),None)])
        w.resize(1280,800)
        QTest.qWait(40)  # Finish the automatic first-show split before testing manual widths.
        w.preview_button.setChecked(False);w.filter_button.setChecked(False)
        self.app.processEvents()
        header=w.table.horizontalHeader()
        for c in range(w.model.columnCount()):
            self.assertEqual(header.sectionResizeMode(c),QHeaderView.ResizeMode.Interactive)
        w.table._kit_columns._dragging=True  # wie Ziehen mit der Maus (Baukasten 09.11.2026)
        w.table.setColumnWidth(0,w.table.viewport().width()+300)
        w.table._kit_columns._dragging=False
        QTest.qWait(40)
        self.assertGreater(w.table.horizontalScrollBar().maximum(),0)
        w.result_columns.save()
        widths=list(w.layout_settings.value('column_widths',[],type=list))
        desired=w.table.columnWidth(0)
        w.resize(1100,800);QTest.qWait(40)
        self.assertEqual(w.table.columnWidth(0),desired) # Sichtung 0.39.6: gezogene Breite bleibt, Bildlaufleiste statt Schrumpfen
        self.assertEqual(int(widths[0]),desired)
        for c in range(w.model.columnCount()):
            w.table.setColumnHidden(c,c not in (0,2))
        w.table._kit_columns._dragging=True
        w.table.setColumnWidth(0,120);w.table.setColumnWidth(2,130)
        w.table._kit_columns._dragging=False
        QTest.qWait(40)
        self.assertEqual(w.result_columns.widths[2],130)
        self.assertEqual(w.table.columnWidth(2),130)
        w.resize(1200,800);QTest.qWait(40)
        self.assertEqual(w.table.columnWidth(2),130) # only the declared name column fills the rest
        self.assertEqual(w.table.horizontalScrollBar().maximum(),0)
        self.assertGreaterEqual(w.table.columnWidth(2)+w.table.columnWidth(0),w.table.viewport().width()-2)

    def test_sizes_in_table_tooltip_sort_details_and_history(self):
        self.enterContext(using_region("de_DE"))
        w=self.window
        a=replace(file_hit(),size=1200000,doc_id='synthetic-a')
        b=replace(file_hit(),size=830,doc_id='synthetic-b')
        w.model.append_rows([(a,None),(b,None)])
        self.assertEqual(w.model.index(0,3).data(),'1,2 MB')
        self.assertEqual(w.model.index(0,3).data(Qt.ItemDataRole.ToolTipRole),'1.200.000 bytes')
        w.proxy.sort(3)
        self.assertEqual(w.proxy.index(0,0).data(Qt.ItemDataRole.UserRole).size,830)
        w.preview.show_details(a,None,'')
        row=next(i for i in range(w.preview.metadata.rowCount()) if w.preview.metadata.item(i,0).text()=='Size')
        self.assertEqual(w.preview.metadata.item(row,1).text(),'1,2 MB')
        self.assertEqual(w.preview.metadata.item(row,1).toolTip(),'1.200.000 bytes')

    def test_startup_preview_action_and_natural_wrapping_chips(self):
        w=self.window
        self.assertTrue(w.batch.all_button.isVisible())
        self.assertGreater(w.batch.all_button.mapTo(w,QPoint()).x(),w.results_heading.mapTo(w,QPoint()).x())
        panel=w.filters
        panel.restore(ResultFilters(name_all='Beispiel',extensions='pdf',name_none='Andere'))
        area=panel.active_bar
        area.resize(220,area.height())
        self.app.processEvents()
        panel.chips.setGeometry(QRect(0,0,220,panel.chips.heightForWidth(220)))
        widgets=[panel.chips.itemAt(i).widget() for i in range(panel.chips.count())]
        self.assertEqual(widgets[0].x(),0)
        self.assertTrue(all(widget.width()==widget.sizeHint().width() for widget in widgets))
        self.assertGreater(len({widget.y() for widget in widgets}),1)

    def test_download_route_recycle_text_and_sidebar_switch_count(self):
        w=self.window
        a=file_hit();b=replace(a,doc_id='synthetic-trash',share_path='/Fotos/#recycle/Kopie.jpg')
        w.model.append_rows([(a,None),(b,None)])
        w.refresh_facets()
        self.assertEqual(w.model.index(0,6).data(),'Online only')
        w.model.append_rows([(replace(a,source='drive',doc_id='drive:synthetic'),None)])
        self.assertEqual(w.model.index(2,6).data(),'Online only')
        self.assertEqual(w.model.index(1,6).data(),'NAS recycle bin')
        self.assertEqual(w.proxy.visible_hits,2)
        self.assertEqual(w.filters.include_recycle.text().replace('\n',' '),'Show recycle bin');self.assertEqual(w.filters.recycle_count.text(),'1')
        w.filters.include_recycle.setChecked(True)
        w.commit_filters()
        self.assertEqual(w.proxy.visible_hits,3)

    def test_unmapped_preview_uses_metadata_load_button_and_disabled_pdf_toolbar(self):
        self.enterContext(using_region("de_DE"))
        w=self.window
        self.service.config = w.config = replace(w.config, preview_online_external_mb=1)
        w.preview_button.setChecked(True)
        for source in ('universal','drive'):
            w.model.clear()
            hit=replace(file_hit(source),name='Synthetisch.pdf',extension='pdf',size=1200000)
            w.model.append_rows([(hit,None)])
            w.table.setCurrentIndex(w.proxy.index(0,0))
            w.preview_timer.stop()
            w.start_preview()
            self.wait(lambda:w.preview_id is None)
            self.assertTrue(w.preview.full_preview_button.isEnabled())
            self.assertIn('1,2 MB',w.preview.full_preview_button.text())
            self.assertTrue(w.preview.online)
            self.assertIn('Load preview',w.preview.message.text())
            self.assertNotIn('Zuordnung',w.preview.message.text())
            self.assertFalse(w.preview.pdf_tools_visible if hasattr(w.preview,'pdf_tools_visible') else w.preview.zoom.isVisible())
            self.assertNotIn('0 / 0',w.preview.page_indicator.text())
            self.assertGreater(w.preview.metadata.rowCount(),0)
        w.preview_timer.stop()

    def test_label_names_compact_list_alignment_and_drive_warning(self):
        from document_search.ui.nas_query_dialog import NasQueryDialog
        from document_search.search.nas_query import NasQuery
        labels=[dict(label_id='synthetic-label',name='Beispiel Grün',color='#008833')]
        query=NasQuery(text='Beispiel',labels=('synthetic-label',),extra_criteria=(dict(field='SYNOMDAperture',operator='is_not',value='f/2.8',end=''),))
        def catalog(widget):widget.set_catalog(labels)
        dialog=NasQueryDialog(query,self.window,labels_connector=catalog)
        self.addCleanup(dialog.close)
        dialog.show();QTest.qWait(40)
        label=next(row for row in dialog.rows() if getattr(row,'special',None)=='labels')
        ordinary=next(row for row in dialog.rows() if not hasattr(row,'special'))
        dialog.update_count()
        summary=dialog.interaction.summary.full_text
        self.assertIn('Beispiel Grün',summary)
        self.assertNotIn('synthetic-label',summary)
        self.assertEqual(label.selection_placeholder.width(),ordinary.selection.sizeHint().width())
        self.assertLessEqual(abs(label.field.mapTo(dialog,QPoint()).x()-ordinary.field.mapTo(dialog,QPoint()).x()),1)
        self.assertLessEqual(abs(label.operator.mapTo(dialog,QPoint()).x()-ordinary.operator.mapTo(dialog,QPoint()).x()),1)
        self.assertIn('Cannot be grouped',label.selection_placeholder.toolTip())
        self.assertLessEqual(label.value.listing.height(),label.value.listing.sizeHintForRow(0)+2*label.value.listing.frameWidth())
        self.assertTrue(ordinary.drive_warning.isVisible())
        self.assertIn('with a label there are no hits',ordinary.drive_warning.text())
        self.assertTrue(dialog.buttons.button(__import__('PySide6.QtWidgets',fromlist=['QDialogButtonBox']).QDialogButtonBox.StandardButton.Apply).isEnabled())
        dialog.interaction.summary.set_text('Lange vollständige Bedingung '+('Beispiel und anderer Wert '*30))
        self.assertEqual(dialog.interaction.summary.full.text(),dialog.interaction.summary.full_text)
        self.assertNotIn('…',dialog.interaction.summary.full.text())

    def test_pdf_search_enter_arrows_f3_center_page_five_after_zoom_without_tiles(self):
        from document_search.ui.preview_pane import PreviewPane
        from document_search.preview.reader import Preview
        from pypdf import PdfReader,PdfWriter
        pane=PreviewPane();self.addCleanup(pane.close)
        pane.resize(850,650);pane.show()
        writer=PdfWriter();writer.clone_document_from_reader(PdfReader(io.BytesIO(pages_pdf([['Beispiel'],[],[],[],['Beispiel']]))))
        for page in writer.pages:
            content=page.get_contents()
            if content is not None:
                content.set_data(content.get_data().replace(b'72 740 Td',b'260 440 Td'))
                page.replace_contents(content)
        output=io.BytesIO();writer.write(output)
        pane.show_details(replace(file_hit(),name='Beispiel.pdf',extension='pdf'),None,'Beispiel')
        pane.show_preview(Preview('pdf',output.getvalue()),'Beispiel.pdf')
        self.wait(lambda:pane.search_model.count()==2)
        pane.local_search.setFocus()
        QTest.keyClick(pane.local_search,Qt.Key.Key_Return)
        self.assertEqual(pane.pdf.pageNavigator().currentPage(),4)
        self.assertEqual(pane.match_counter.text(),'2 / 2')
        pane.pdf.setZoomFactor(2.0)
        self.app.processEvents()
        link=pane.search_model.resultAtIndex(1);bounds=link.rectangles()[0]
        point=pane.pdf.viewport_point(4,bounds.center())
        self.assertTrue(pane.pdf.viewport().rect().contains(point.toPoint()))
        self.assertLess(abs(point.y()-pane.pdf.viewport().height()/2),3)
        self.assertLess(abs(point.x()-pane.pdf.viewport().width()/2),3)
        QTest.keyClick(pane.local_search,Qt.Key.Key_F3,Qt.KeyboardModifier.ShiftModifier)
        self.assertEqual(pane.pdf.pageNavigator().currentPage(),0)
        pane.match_next.click()
        self.assertEqual(pane.pdf.pageNavigator().currentPage(),4)
        pane.pdf.cache.clear();pane.pdf.cache_bytes=0
        pane.pdf.setCurrentSearchResultIndex(1)
        self.assertTrue(pane.pdf.viewport().rect().contains(pane.pdf.viewport_point(4,bounds.center()).toPoint()))
        pane.clear_document()

    def test_tile_roundtrip_three_screens_cache_and_image_badge_rules(self):
        w=self.window
        from document_search.thumbnails.cache import ThumbnailCache
        w.tiles.cache=ThumbnailCache(Path(self.directory.name)/'Miniaturen')
        rows=[(replace(file_hit(),doc_id=f'synthetic-{n}',share_path=f'/Bilder/Bild {n}.jpg',name=f'Bild {n}.jpg'),None) for n in range(150)]
        w.model.append_rows(rows)
        loaded=[]
        def image(service,hit,path,stage,event):
            loaded.append(hit.doc_id)
            return decode_image(image_bytes())
        badges=[]
        def badge(painter,rect,kind):badges.append(kind)
        with patch('document_search.ui.tiles.load_thumbnail',side_effect=image),patch('document_search.ui.tiles.draw_badge',new=badge):
            w.set_result_view('tiles_large')
            self.wait(lambda:bool(loaded) and not w.tiles.jobs)
            w.tiles.view.grab()
            self.assertTrue(badges)
            self.assertEqual(set(badges),{'online_cloud'})
            first=set(loaded)
            bar=w.tiles.view.verticalScrollBar()
            page=w.tiles.view.viewport().height()
            for position in (page,2*page,page,0):
                bar.setValue(position);w.tiles.refresh()
                self.wait(lambda:not w.tiles.jobs)
                QTest.qWait(20)
            for identity in first:
                self.assertEqual(loaded.count(identity),1)
            self.assertTrue(all(loaded.count(identity)==1 for identity in loaded))
            self.assertGreaterEqual(w.tiles.cache.memory_limit,3*max(1,w.tiles.view.viewport().width()//250)*max(1,w.tiles.view.viewport().height()//350)*w.tiles.cache.memory_edge**2*4)
            current=rows[0][0]
            primary=w.tiles.image(current)
            w.set_result_view('tiles_medium')
            self.assertIsNotNone(w.tiles.image(current))
            self.assertIsNotNone(primary)

    def test_badge_remains_small_with_and_without_real_thumbnail(self):
        from PySide6.QtWidgets import QStyleOptionViewItem
        w=self.window
        hit=replace(file_hit('drive'),share_path='/shared-with-me/Beispiel.jpg')
        cached=ResolvedPath(r'X:\Ablage\Beispiel.jpg',True,Availability.CACHED)
        for path,kind in ((None,'online_cloud'),(cached,'app_cache')):
            w.model.clear();w.model.append_rows([(hit,path)])
            for image in (None,decode_image(image_bytes())):
                canvas=QImage(512,512,QImage.Format.Format_RGB32)
                canvas.fill(QColor('white'))
                painter=QPainter(canvas)
                option=QStyleOptionViewItem()
                option.widget=w.tiles.view
                option.font=w.tiles.view.font()
                option.fontMetrics=w.tiles.view.fontMetrics()
                option.palette=w.tiles.view.palette()
                option.rect=QRect(0,0,300,400)
                drawn=[]
                def badge(painter,rect,kind):drawn.append((rect.width(),rect.height(),kind))
                try:
                    with patch.object(w.tiles,'image',return_value=image),patch('document_search.ui.tiles.draw_badge',new=badge):
                        w.tiles.view.itemDelegate().paint(painter,option,w.proxy.index(0,0))
                    self.assertEqual(len(drawn),1)
                    width,height,actual=drawn[0]
                    self.assertEqual(actual,kind)
                    self.assertLessEqual(width,16);self.assertLessEqual(height,16)
                finally:painter.end()

    def test_cached_route_retries_only_failed_remote_miniature_with_same_key(self):
        w=self.window
        from document_search.thumbnails.cache import ThumbnailCache
        w.tiles.cache=ThumbnailCache(Path(self.directory.name)/'Miniaturen')
        hit=replace(file_hit('drive'),extension='pdf',name='Beispiel.pdf')
        w.model.append_rows([(hit,None)])
        local=ResolvedPath(str(Path(self.directory.name)/'Beispiel.pdf'),True,Availability.CACHED)
        def load(service,hit,path,stage,event):
            return decode_image(image_bytes()) if path else None
        with patch('document_search.ui.tiles.load_thumbnail',side_effect=load) as loader:
            w.set_result_view('tiles_large')
            self.wait(lambda:loader.call_count==1 and not w.tiles.jobs)
            key=w.tiles.key(hit)
            self.assertIn(key,w.tiles.failures)
            w.files.update_path(hit,local)
            self.wait(lambda:loader.call_count==2 and not w.tiles.jobs)
            self.assertEqual(w.tiles.key(hit),key)
            self.assertIsNotNone(w.tiles.image(hit))
            self.assertEqual(loader.call_args.args[2],local)

    def test_default_open_and_existing_doubleclick_choice_and_modal_settings(self):
        self.assertEqual(Config.from_settings({}).doubleclick_action,'open')
        self.assertEqual(Config.from_settings(dict(doubleclick_browser=True)).doubleclick_action,'browser')
        self.assertEqual(Config.from_settings(dict(doubleclick_action='download')).doubleclick_action,'download')
        seen=[]
        def inspect():
            dialog=QApplication.activeModalWidget()
            seen.append(isinstance(dialog,QDialog) and dialog.isModal())
            if dialog:dialog.reject()
        QTimer.singleShot(30,inspect)
        self.window.edit_settings()
        self.assertEqual(seen,[True])
