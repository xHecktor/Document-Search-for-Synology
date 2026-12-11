"""Persistent marks, filtered bulk operations and real selected-page OCR."""
from dataclasses import replace
import hashlib
import os
from pathlib import Path
import sqlite3
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from PySide6.QtCore import Qt,QSettings
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
from document_search.pdf_audit.analyzer import analyze,PdfResult
from document_search.pdf_audit.cache import AuditCache
from document_search.ocr.engine import OcrResult,process_pdf
from document_search.ocr.pages import page_argument,selected_pages
from document_search.errors import ConfigurationError
from document_search.config.settings import Config
from document_search.ui.pdf_audit_dialog import PdfAuditDialog
from document_search.ui.pdf_audit_marks import MARK_COLUMN
from tests.test_pdf_audit import fixture


class AuditMarksTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def setUp(self):
        folder=tempfile.TemporaryDirectory();self.addCleanup(folder.cleanup);self.root=Path(folder.name)
        self.config=Config();self.cache=self.root/'audit.sqlite'
        self.settings=QSettings(str(self.root/'layout.ini'),QSettings.Format.IniFormat)
    def wait(self,predicate):
        limit=time.monotonic()+15
        while not predicate() and time.monotonic()<limit:self.app.processEvents();QTest.qWait(5)
        self.assertTrue(predicate())
    def dialog(self):
        dialog=PdfAuditDialog(self.cache,self.settings,config=self.config);self.addCleanup(dialog.close)
        dialog.show();return dialog
    def test_selection_filter_sort_and_reopen_preserve_mark_and_custom_pages(self):
        a=analyze(fixture(self.root/'A.pdf','mixed'));b=analyze(fixture(self.root/'B.pdf','text'))
        cache=AuditCache(self.cache);cache.save_scan((a,b),(str(self.root),),complete=True,total=2);cache.close()
        dialog=self.dialog();dialog.load_last_scan();self.wait(lambda:dialog.worker is None)
        dialog.model.set_pages(a,(2,));self.assertEqual(dialog.model.marks[a.path],(2,))
        dialog.table.selectRow(1);self.app.processEvents()
        self.assertEqual(dialog.model.marks,{a.path:(2,)})
        dialog.filters.choose('status','all');dialog.filters.choose('marked','unmarked');self.assertEqual(dialog.proxy.rowCount(),1)
        dialog.mark_visible(True);self.assertEqual(set(dialog.model.marks),{a.path,b.path})
        dialog.filters.choose('marked','all');dialog.table.sortByColumn(0,Qt.SortOrder.DescendingOrder)
        self.assertEqual(set(dialog.model.marks),{a.path,b.path});dialog.close()
        reopened=self.dialog();reopened.load_last_scan();self.wait(lambda:reopened.worker is None)
        self.assertEqual(reopened.model.marks,{a.path:(2,),b.path:None})
        reopened.receive_ocr(1,1,OcrResult(a.path,a.path+'_OCR.pdf','created','Synthetisch geprüft',2))
        self.assertNotIn(a.path,reopened.model.marks)
        cache=AuditCache(self.cache)
        try:self.assertEqual(cache.load_marks(),{b.path:None});self.assertEqual(cache.load_ocr()[a.path].status,'created')
        finally:cache.close()
    def test_space_and_header_bulk_marks_follow_filtered_rows_only(self):
        dialog=self.dialog()
        for name,status in (('A.pdf','none'),('B.pdf','text'),('C.pdf','none')):
            dialog.model.add(PdfResult(str(self.root/name),status,1,(1,) if status=='none' else (),(),(1,)))
        dialog.open_section(1);dialog.table.selectRow(0);dialog.table.setFocus();QTest.keyClick(dialog.table,Qt.Key.Key_Space)
        self.assertEqual(len(dialog.model.marks),1)
        header=dialog.table.horizontalHeader();self.assertEqual(header.state(),Qt.CheckState.PartiallyChecked)
        dialog.filters.choose('status','none');dialog.mark_visible(True)
        self.assertEqual(set(dialog.model.marks),{str(self.root/'A.pdf'),str(self.root/'C.pdf')})
        self.assertEqual(header.state(),Qt.CheckState.Checked)
        dialog.filters.choose('status','all');self.assertEqual(header.state(),Qt.CheckState.PartiallyChecked)
        self.assertEqual(header.visualIndex(MARK_COLUMN),0)
        self.assertTrue(dialog.table.verticalHeader().isHidden())
    def test_drag_in_checkbox_column_keeps_filtered_rows_stable_until_release(self):
        dialog=self.dialog()
        for index in range(4):dialog.model.add(PdfResult(str(self.root/f'Synthetic-{index}.pdf'),'none',1,(1,),(),(1,)))
        dialog.open_section(1);dialog.filters.choose('marked','unmarked');self.app.processEvents()
        first=dialog.table.visualRect(dialog.proxy.index(0,MARK_COLUMN)).center()
        last=dialog.table.visualRect(dialog.proxy.index(2,MARK_COLUMN)).center()
        QTest.mousePress(dialog.table.viewport(),Qt.MouseButton.LeftButton,pos=first)
        QTest.mouseMove(dialog.table.viewport(),last)
        self.assertEqual(dialog.proxy.rowCount(),4)
        QTest.mouseRelease(dialog.table.viewport(),Qt.MouseButton.LeftButton,pos=last)
        self.assertEqual(len(dialog.model.marks),3);self.assertEqual(dialog.proxy.rowCount(),1)

    def test_preview_uses_shared_viewer_page_choices_and_text_layer_overlay(self):
        from document_search.ui.pdf_viewer import PdfViewer
        source=fixture(self.root/'Preview.pdf','mixed');before=source.read_bytes()
        dialog=self.dialog();result=analyze(source);dialog.model.add(result)
        dialog.open_section(1);dialog.table.selectRow(0)
        self.wait(lambda:dialog.page_preview.pages.count()==2)
        preview=dialog.page_preview;self.assertIsInstance(preview.viewer,PdfViewer)
        dialog.model.change_marks([str(source)],True)
        preview.pages.source.change_marks(('1',),True)
        self.assertEqual(dialog.model.marks[str(source)],(1,2))
        preview.preview.pdf_display.setCurrentIndex(2);self.app.processEvents()
        self.assertTrue(preview.viewer._show_text_layer)
        preview.pages.setCurrentRow(1);self.assertEqual(preview.viewer.pageNavigator().currentPage(),1)
        self.assertEqual(source.read_bytes(),before)
    def test_legacy_database_backup_contains_unchanged_scan_and_no_marks_table(self):
        db=sqlite3.connect(self.cache)
        db.execute('CREATE TABLE checks (path TEXT PRIMARY KEY, signature TEXT NOT NULL,result TEXT NOT NULL)')
        db.execute('CREATE TABLE last_scan (id INTEGER PRIMARY KEY,payload TEXT NOT NULL)')
        db.execute('INSERT INTO last_scan VALUES(1,?)',('synthetic historical metadata',));db.commit();db.close()
        cache=AuditCache(self.cache)
        try:self.assertEqual(cache.load_marks(),{})
        finally:cache.close()
        backup=sqlite3.connect(str(self.cache)+'.v0351.bak')
        try:
            self.assertEqual(backup.execute('SELECT payload FROM last_scan').fetchone()[0],'synthetic historical metadata')
            self.assertNotIn('audit_marks',{row[0] for row in backup.execute('SELECT name FROM sqlite_master')})
        finally:backup.close()
    def test_trial_rasterizes_one_page_in_private_copy_and_removes_temporary_outputs(self):
        from document_search.ui.pdf_audit_preview import PageTrial
        from tests.test_ocr import READY
        from tests.ocr_fixtures import pdf
        from unittest.mock import Mock
        from document_search.ocr.engines import ENGINES
        source=fixture(self.root/'Trial.pdf','mixed');before=source.read_bytes();seen=[];texts=[];messages=[]
        def process(path,destination,config,tools,event,**options):
            checked=analyze(path);self.assertEqual(checked.pages,1);self.assertEqual(checked.no_text,(1,))
            seen.append(Path(path).parent)
            output=pdf(Path(destination)/'recognized.pdf',text=True)
            return OcrResult(str(path),str(output),'created','Synthetic one-page OCR',1)
        task=PageTrial(replace(self.config,ocr_engine='tesseract'),str(source),0,None)
        task.text_ready.connect(texts.append);task.ended.connect(messages.append)
        with patch('document_search.ocr.discovery.probe',return_value=READY),patch.dict(ENGINES,{'tesseract':Mock(process=process)}):
            task.run()
        self.assertEqual(len(texts),1,messages);self.assertTrue(texts[0]);self.assertEqual(source.read_bytes(),before)
        self.assertTrue(seen);self.assertTrue(all(not folder.exists() for folder in seen))

    def test_selected_page_validation_and_argument(self):
        self.assertEqual(page_argument((3,5,6,7,10)),'3,5-7,10')
        self.assertEqual(selected_pages((3,1,3),3),(1,3))
        for values in ((),(0,),(4,),(True,)):
            with self.assertRaises(ConfigurationError):selected_pages(values,3)


class NativeSelectedPagesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def test_native_tesseract_and_paddle_skip_and_redo_apply_only_selected_page(self):
        from pypdf import PdfReader,PdfWriter
        from tests.ocr_fixtures import pdf
        from document_search.ocr.discovery import probe_tesseract
        from document_search.ocr.paddle_runtime import chain
        event=threading.Event()
        config=Config(ocr_engine='tesseract',ocr_tessdata=os.environ.get('TESSDATA_PREFIX',''),ocr_rotate_pages=False)
        tess=probe_tesseract(config,event)
        tools=[]
        if tess.ready:tools.append(tess)
        elif os.environ.get('SDS_REQUIRE_OCR')=='1':self.fail('Verlangte native Tesseract-Laufzeit fehlt: '+tess.status)
        root=os.environ.get('SDS_PADDLE_TEST_ROOT')
        if root:tools.append(chain(Path(root),languages=('deu','eng')))
        elif os.environ.get('SDS_REQUIRE_PADDLE')=='1':self.fail('Verlangte native Paddle-Laufzeit fehlt')
        if not tools:self.skipTest('Keine optionale native OCR-Laufzeit angegeben')
        with tempfile.TemporaryDirectory() as temporary:
            folder=Path(temporary);scan=pdf(folder/'single.pdf',scan=True)
            for tool in tools:
                source=folder/(tool.engine+'.pdf');writer=PdfWriter()
                for _ in range(3):writer.add_page(PdfReader(scan).pages[0])
                writer.write(source);original=hashlib.sha256(source.read_bytes()).digest()
                current=source
                for mode in ('mixed','redo'):
                    with self.subTest(engine=tool.engine,mode=mode):
                        result=process_pdf(current,folder,replace(config,ocr_engine=tool.engine),tool,event,mode=mode,pages=(2,))
                        self.assertEqual(result.status,'created',result.message)
                        checked=analyze(result.output);self.assertEqual(checked.pages,3)
                        self.assertEqual(checked.no_text,(1,3));current=Path(result.output)
                self.assertEqual(hashlib.sha256(source.read_bytes()).digest(),original)
