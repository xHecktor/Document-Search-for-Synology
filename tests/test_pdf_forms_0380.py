import io
import tempfile
from pathlib import Path
import unittest
from pypdf import PdfWriter
from pypdf.generic import DictionaryObject,NameObject,TextStringObject,ArrayObject,FloatObject
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication
from PySide6.QtPdf import QPdfDocument
from document_search.preview.reader import Preview
from document_search.ui.document_preview import DocumentPreview
from document_search.ui.pdf_text_layer import page_text,text_layer,form_fields


def form_pdf():
 writer=PdfWriter();page=writer.add_blank_page(width=400,height=600)
 field=DictionaryObject({NameObject('/Type'):NameObject('/Annot'),NameObject('/Subtype'):NameObject('/Widget'),NameObject('/FT'):NameObject('/Tx'),NameObject('/T'):TextStringObject('Synthetic'),NameObject('/V'):TextStringObject('Formularwert 123'),NameObject('/Rect'):ArrayObject([FloatObject(v) for v in (30,500,250,530)])})
 ref=writer._add_object(field);page[NameObject('/Annots')]=ArrayObject([ref]);writer._root_object[NameObject('/AcroForm')]=writer._add_object(DictionaryObject({NameObject('/Fields'):ArrayObject([ref])}))
 buffer=io.BytesIO();writer.write(buffer);return buffer.getvalue()

class FormPreviewTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
 def test_form_values_are_in_shared_text_and_marked_bounds_and_mode_is_remembered(self):
  with tempfile.TemporaryDirectory() as folder:
   settings=QSettings(str(Path(folder)/'layout.ini'),QSettings.Format.IniFormat)
   pane=DocumentPreview(settings=settings,state_key='audit-preview');pane.resize(1000,800);pane.show()
   self.addCleanup(pane.close);pane.show_preview(Preview('pdf',form_pdf()),'Synthetic.pdf');self.app.processEvents()
   self.assertEqual(pane.document.status(),QPdfDocument.Status.Ready)
   self.assertEqual(pane.pdf_display.currentIndex(),2)
   self.assertIn('Formularwert 123',page_text(pane.document,0));self.assertTrue(text_layer(pane.document,0))
   rect=form_fields(pane.document,0)[0][1];self.assertEqual(round(rect.top()),70)
   pane.pdf_display.setCurrentIndex(1);self.assertIs(pane.stack.currentWidget(),pane.pdf)
   from PySide6.QtTest import QTest
   for _ in range(200):
    pane.grab();self.app.processEvents();QTest.qWait(5)
    if pane.pdf.text_ready():break
   self.assertIn('Formularwert 123',[word.text for word in pane.pdf.position_words[0]])
   pane.pdf_display.setCurrentIndex(2);self.assertIs(pane.stack.currentWidget(),pane.pdf)
   pane.grab();self.assertTrue(pane.pdf._show_text_layer)
   other=DocumentPreview(settings=settings,state_key='audit-preview');self.addCleanup(other.close);self.assertEqual(other.pdf_display.currentIndex(),2)
   pane.pdf_display.setCurrentIndex(0);self.assertFalse(pane.pdf._show_text_layer)
