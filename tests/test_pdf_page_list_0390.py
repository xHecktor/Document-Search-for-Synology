"""The page table shares file marks and ABBYY exports stay flat."""
from pathlib import Path
import tempfile,time,threading,unittest
from PySide6.QtCore import Qt,QSettings,QPoint
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest

class PdfPageListTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
 def wait(self,predicate):
  end=time.monotonic()+10
  while not predicate() and time.monotonic()<end:self.app.processEvents();QTest.qWait(5)
  self.assertTrue(predicate())
 def test_page_checkboxes_space_header_and_navigation_use_shared_marking(self):
  from document_search.ui.pdf_audit_dialog import PdfAuditDialog
  from document_search.ui.pdf_audit_marks import MarkInput,MarkHeader
  from document_search.pdf_audit.analyzer import analyze
  from tests.test_preview_position_0390 import positioned_pdf
  with tempfile.TemporaryDirectory() as folder:
   root=Path(folder);source=root/'synthetic.pdf';source.write_bytes(positioned_pdf())
   audit=PdfAuditDialog(root/'audit.sqlite',QSettings(str(root/'display.ini'),QSettings.Format.IniFormat));self.addCleanup(audit.close)
   audit.resize(1400,1000);audit.open_section(1);audit.show();audit.filters.choose('status','all');audit.model.add(analyze(source));audit.table.selectRow(0)
   pages=audit.page_preview.pages;self.wait(lambda:pages.count()==5)
   self.assertIsInstance(pages.mark_input,MarkInput);self.assertIsInstance(pages.horizontalHeader(),MarkHeader)
   pages.selectRow(0);pages.setFocus();QTest.keyClick(pages,Qt.Key.Key_Space);self.assertEqual(pages.source.selected,{1})
   header=pages.horizontalHeader();QTest.mouseClick(header.viewport(),Qt.MouseButton.LeftButton,pos=QPoint(pages.columnWidth(0)//2,header.height()//2));self.assertEqual(pages.source.selected,set(range(1,6)))
   QTest.mouseClick(header.viewport(),Qt.MouseButton.LeftButton,pos=QPoint(pages.columnWidth(0)//2,header.height()//2));self.assertEqual(pages.source.selected,set())
   first=pages.visualRect(pages.proxy.index(0,0)).center();last=pages.visualRect(pages.proxy.index(2,0)).center()
   QTest.mousePress(pages.viewport(),Qt.MouseButton.LeftButton,pos=first);QTest.mouseMove(pages.viewport(),last);QTest.mouseRelease(pages.viewport(),Qt.MouseButton.LeftButton,pos=last)
   self.assertEqual(pages.source.selected,{1,2,3})
   audit.page_preview.viewer.go_to(3);self.app.processEvents();self.assertEqual(pages.source.current,3)
   self.assertFalse(hasattr(audit.page_preview,'page_mark'))
 def test_abbyy_forces_flat_structure_and_keeps_both_colliding_names(self):
  from document_search.ocr.exchange import ExchangeStore
  from document_search.pdf_audit.analyzer import analyze
  from tests.test_pdf_audit import fixture
  with tempfile.TemporaryDirectory() as folder:
   root=Path(folder);sources=[]
   for name in ('a','b'):
    directory=root/name;directory.mkdir();sources.append(fixture(directory/'Synthetic.pdf','scan'))
   store=ExchangeStore(root/'exchange.sqlite')
   try:
    job=store.export(tuple(analyze(source) for source in sources),root/'export',threading.Event(),structure='preserve',abbyy=True,analyzer=lambda path,event:analyze(path))
    _,payload=store.job(job['id']);names=[entry['name'] for entry in payload['entries']]
    self.assertEqual(len(set(names)),2);self.assertTrue(all('/' not in name for name in names));self.assertIn('Synthetic.pdf',names)
   finally:store.close()
