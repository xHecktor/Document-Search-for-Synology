"""Synthetic two-column PDF coordinates, page modes and metadata copying."""
import io,tempfile,time,unittest
from pathlib import Path
from PySide6.QtCore import Qt,QSettings,QPointF,QPoint
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import QApplication,QTableWidgetItem,QAbstractItemView
from PySide6.QtTest import QTest
from pypdf import PdfWriter
from pypdf.generic import DictionaryObject,NameObject,ArrayObject,FloatObject,TextStringObject,DecodedStreamObject

def positioned_pdf(page_count=5):
 writer=PdfWriter()
 font=writer._add_object(DictionaryObject({NameObject('/Type'):NameObject('/Font'),NameObject('/Subtype'):NameObject('/Type1'),NameObject('/BaseFont'):NameObject('/Helvetica')}))
 for number in range(page_count):
  page=writer.add_blank_page(width=600,height=800);page[NameObject('/Resources')]=DictionaryObject({NameObject('/Font'):DictionaryObject({NameObject('/F1'):font})})
  stream=DecodedStreamObject();stream.set_data(b'BT /F1 12 Tf 1 0 0 1 36 520 Tm (Links) Tj 1 0 0 1 320 520 Tm (Rechts) Tj 1 0 0 1 36 480 Tm (Tabelle) Tj 1 0 0 1 200 480 Tm (Wert) Tj ET');page[NameObject('/Contents')]=writer._add_object(stream)
 field=writer._add_object(DictionaryObject({NameObject('/Type'):NameObject('/Annot'),NameObject('/Subtype'):NameObject('/Widget'),NameObject('/FT'):NameObject('/Tx'),NameObject('/T'):TextStringObject('Synthetic'),NameObject('/V'):TextStringObject('Formularwert'),NameObject('/Rect'):ArrayObject([FloatObject(v) for v in (36,400,250,430)])}))
 writer.pages[0][NameObject('/Annots')]=ArrayObject([field]);writer._root_object[NameObject('/AcroForm')]=writer._add_object(DictionaryObject({NameObject('/Fields'):ArrayObject([field])}))
 out=io.BytesIO();writer.write(out);return out.getvalue()

class PositionPreviewTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
 def wait(self,predicate):
  end=time.monotonic()+10
  while not predicate() and time.monotonic()<end:self.app.processEvents();QTest.qWait(5)
  self.assertTrue(predicate())
 def pane(self,folder,key):
  from document_search.ui.document_preview import DocumentPreview
  from document_search.preview.reader import Preview
  pane=DocumentPreview(inspector=key!='audit-preview',state_key=key,settings=QSettings(str(Path(folder)/(key+'.ini')),QSettings.Format.IniFormat))
  pane.resize(1100,850);pane.show();self.addCleanup(lambda:(pane.clear_document(),pane.close()))
  pane.show_preview(Preview('pdf',positioned_pdf()),'synthetic-two-columns.pdf');return pane
 def test_words_and_form_fields_match_the_known_pdf_coordinates(self):
  with tempfile.TemporaryDirectory() as folder:
   pane=self.pane(folder,'main-preview');pane.pdf_display.setCurrentIndex(1);pane.grab()
   self.wait(lambda:0 in pane.pdf.position_words)
   words={word.text:word for word in pane.pdf.position_words[0]}
   for text,x,y in (('Links',36,271),('Rechts',320,271),('Tabelle',36,311),('Wert',200,311),('Formularwert',36,370)):
    self.assertAlmostEqual(words[text].rect[0],x,delta=2);self.assertAlmostEqual(words[text].rect[1],y,delta=2)
   self.assertIs(pane.stack.currentWidget(),pane.pdf);pane.pdf.copy_page_text();self.assertIn('Links',self.app.clipboard().text());self.assertIn('Formularwert',self.app.clipboard().text())
 def test_whole_page_and_two_page_spreads_in_both_shared_previews_and_all_displays(self):
  with tempfile.TemporaryDirectory() as folder:
   for key in ('main-preview','audit-preview'):
    pane=self.pane(folder,key)
    for display in range(3):
     pane.pdf_display.setCurrentIndex(display);pane.pdf.set_layout(continuous=False,double=False);pane.restore_zoom('page',100);pane.pdf.go_to(0);self.app.processEvents()
     event=QWheelEvent(QPointF(20,20),QPointF(20,20),QPoint(),QPoint(0,-120),Qt.MouseButton.NoButton,Qt.KeyboardModifier.NoModifier,Qt.ScrollPhase.ScrollUpdate,False)
     pane.pdf.wheelEvent(event);self.assertEqual(pane.pdf.pageNavigator().currentPage(),1)
     pane.pdf.set_layout(cover=True);pane.restore_zoom('spread',100);self.app.processEvents()
     pages=pane.pdf.pages;self.assertEqual(pages[1].top(),pages[2].top());self.assertEqual(pages[3].top(),pages[4].top());self.assertAlmostEqual(pages[0].center().y(),pages[1].center().y(),delta=1);self.assertTrue(pane.pdf.verticalScrollBar().isVisible())
     self.assertGreater(pages[2].left(),pages[1].right());self.assertEqual(pane.zoom.currentData(),'page');self.assertTrue(pane.pdf.two_page_mode)
 def test_pdf_search_and_position_text_on_same_pdf(self):
  from concurrent.futures import ThreadPoolExecutor
  from threading import Event, Semaphore
  from PySide6.QtCore import QBuffer, QByteArray, QIODevice
  from PySide6.QtPdf import QPdfDocument
  from document_search.ui.pdf_search import PdfSearch
  from document_search.ui.preview.position_worker import prepare_page

  data = positioned_pdf(1)
  buffer = QBuffer()
  buffer.setData(QByteArray(data))
  buffer.open(QIODevice.OpenModeFlag.ReadOnly)
  document = QPdfDocument()
  search = PdfSearch()
  search.setDocument(document)
  document.load(buffer)
  self.app.processEvents()
  cancelled = Event()
  expected = prepare_page(data, 0, (), cancelled)
  self.assertEqual(expected[0][0].text, 'Links')
  rectangles = {}
  stop = Event()
  reads = Semaphore(0)

  def read_positions():
   completed = 0
   while not stop.is_set():
    self.assertEqual(prepare_page(data, 0, (), cancelled), expected)
    completed += 1
    reads.release()
    stop.wait(0.004)
   return completed

  try:
   with ThreadPoolExecutor(max_workers=1) as pool:
    future = pool.submit(read_positions)
    try:
     for iteration in range(200):
      term = ('Links', 'Rechts')[iteration % 2]
      search.setSearchString(term)
      self.wait(lambda: search.count() == 1)
      link = search.resultAtIndex(0)
      rectangles_for_term = tuple(link.rectangles())
      self.assertEqual(link.page(), 0)
      self.assertTrue(rectangles_for_term)
      self.assertEqual(rectangles_for_term, rectangles.setdefault(term, rectangles_for_term))
      if iteration % 20 == 0:
       self.assertTrue(reads.acquire(timeout=2), 'Position worker made no progress during PDF search')
    finally:
     stop.set()
    self.assertGreaterEqual(future.result(), 10)
   self.assertNotEqual(rectangles['Links'], rectangles['Rechts'])
  finally:
   search.clear()
   document.close()
   self.app.processEvents()

 def test_metadata_long_values_wrap_and_selection_copies_properties(self):
  from document_search.ui.metadata_form import MetadataForm
  with tempfile.TemporaryDirectory() as folder:
   table=MetadataForm(settings=QSettings(str(Path(folder)/'metadata.ini'),QSettings.Format.IniFormat));table.resize(450,500);table.show();self.addCleanup(table.close)
   table.setRowCount(3)
   for row,(label,value) in enumerate((('NAS-Pfad','/synthetisch/'+('sehr/langer/pfad/'*14)),('Name','synthetic.pdf'),('Speichernachweis','bestätigt '+('lange Werte '*20)))):
    table.setItem(row,0,QTableWidgetItem(label));table.setItem(row,1,QTableWidgetItem(value))
   self.app.processEvents();self.assertGreater(table.labels['NAS-Pfad'].height(),table.fontMetrics().lineSpacing()*2)
   path=table.labels['NAS-Pfad'];path.setSelection(0,14);table.copy_selection();self.assertTrue(self.app.clipboard().text().startswith('/synthetisch/'))
   table.toggle_group(table.item(table.group_row,0));self.assertFalse(table.isRowHidden(table.group_row+1))

 def test_page_copy_places_a_top_form_field_before_lower_text(self):
  from pypdf import PdfReader
  from document_search.preview.reader import Preview
  with tempfile.TemporaryDirectory() as folder:
   writer=PdfWriter();writer.append(PdfReader(io.BytesIO(positioned_pdf())))
   writer.pages[0]['/Annots'][0].get_object()[NameObject('/Rect')]=ArrayObject([FloatObject(v) for v in (36,700,250,730)])
   raw=io.BytesIO();writer.write(raw)
   pane=self.pane(folder,'main-preview');pane.show_preview(Preview('pdf',raw.getvalue()),'synthetic-top-form.pdf')
   pane.pdf.copy_page_text();self.assertEqual(self.app.clipboard().text().splitlines()[0],'Formularwert')
 def test_slow_position_preparation_leaves_the_gui_responsive_with_a_placeholder(self):
  from unittest.mock import patch
  from PySide6.QtCore import QTimer
  import threading
  from document_search.ui.preview.position_worker import prepare_page
  started=threading.Event();release=threading.Event();ticks=[]
  def slow(data,page,fields,cancelled):
   started.set();release.wait(3);return prepare_page(data,page,fields,cancelled)
  with tempfile.TemporaryDirectory() as folder,patch('document_search.ui.preview.position_worker.prepare_page',side_effect=slow):
   pane=self.pane(folder,'main-preview');pane.pdf_display.setCurrentIndex(1)
   try:
    pane.grab();self.wait(started.is_set);QTimer.singleShot(50,lambda:ticks.append(True));self.wait(lambda:bool(ticks))
    self.assertFalse(pane.pdf.text_ready());self.assertFalse(release.is_set())
   finally:release.set()
   self.wait(pane.pdf.text_ready)

class NaturalButtonGuardTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
 def test_natural_width_in_a_natural_container_is_allowed_but_stretch_is_rejected(self):
  from PySide6.QtWidgets import QWidget,QPushButton,QVBoxLayout
  from scripts.layout_capture_guard import layout_errors
  host=QWidget();self.addCleanup(host.close);button=QPushButton('Anmelden',host);layout=QVBoxLayout(host);layout.setContentsMargins(0,0,0,0);layout.addWidget(button)
  host.resize(button.sizeHint().width(),button.sizeHint().height());host.show();self.app.processEvents()
  self.assertFalse(any('Knopf ' in error for error in layout_errors(host)))
  host.resize(600,button.sizeHint().height());self.app.processEvents()
  self.assertTrue(any('Knopf ' in error for error in layout_errors(host)))
