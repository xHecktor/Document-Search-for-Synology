"""Preview ports exercise each part without constructing MainWindow."""
import tempfile,unittest
from pathlib import Path
from PySide6.QtCore import QSettings
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication,QWidget,QLabel,QComboBox,QSpinBox,QPushButton,QLineEdit
from PySide6.QtTest import QTest

class PreviewPartsTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
 def setUp(self):
  self.directory=tempfile.TemporaryDirectory();self.addCleanup(self.directory.cleanup)
  self.settings=QSettings(str(Path(self.directory.name)/'display.ini'),QSettings.Format.IniFormat)
  self.host=QWidget();self.addCleanup(self.host.close)
 def test_toolbar_emits_intent_without_a_document_or_controller(self):
  from document_search.ui.preview.toolbar import PreviewToolbar
  tools=PreviewToolbar(self.host,settings=self.settings,display_key='synthetic/pdf')
  changed=[];tools.font_requested.connect(changed.append)
  tools.font_size.setValue(19);self.assertEqual(changed,[19])
  tools.configure('image',title='synthetic.png');self.assertFalse(tools.pdf_display_action.isVisible())
  tools.configure('pdf',pdf=True,title='synthetic.pdf');self.assertTrue(tools.pdf_display_action.isVisible())
 def test_text_part_selects_actual_matches_and_reports_the_count(self):
  from document_search.ui.preview.text_view import TextView
  part=TextView(self.host);counts=[];part.matches_changed.connect(lambda index,count:counts.append((index,count)))
  part.search(['Rechnung']);part.load('Rechnung\nNoch eine Rechnung','synthetic.txt')
  self.assertEqual(counts[-1],(0,2));part.move_match(1)
  self.assertEqual(part.text.textCursor().selectedText(),'Rechnung');self.assertEqual(counts[-1],(1,2))
  part.load('🙂 Gebühr, Proﬁl und Rech-\nnung', 'synthetic.txt', terms=['Gebühr', 'Profil', 'Rechnung'])
  self.assertEqual(counts[-1], (0, 3))
  self.assertEqual(part.text.textCursor().selectedText(), 'Gebühr')
  part.move_match(1)
  self.assertEqual(part.text.textCursor().selectedText(), 'Proﬁl')
  part.move_match(1)
  self.assertEqual(part.text.textCursor().selectedText(), 'Rech-\u2029nung')
 def test_image_part_reports_zoom_and_clears_its_owned_content(self):
  from document_search.ui.preview.image_view import ImageView
  part=ImageView(self.host);image=QImage(100,150,QImage.Format.Format_RGB32);image.fill(0xffffff)
  part.load(image);self.assertFalse(part.pixmap.isNull());part.action('actual')
  self.assertEqual(part.view.factor,1);part.clear();self.assertIsNone(part.pixmap)
 def test_pdf_part_accepts_only_its_fixed_controls_and_owns_loading(self):
  from document_search.ui.preview.pdf_view import PdfView,PdfControls
  from tests.test_pdf_viewer import pages_pdf
  zoom=QComboBox();zoom.addItem('Breite','width')
  controls=PdfControls(zoom,QSpinBox(),QSpinBox(),QLabel(),QPushButton(),QPushButton(),QLineEdit(),QLabel(),QComboBox())
  part=PdfView(controls,self.host);self.addCleanup(part.clear)
  part.load(pages_pdf([['Rechnung'],['Anhang']]),['Rechnung'],'')
  for _ in range(100):
   self.app.processEvents();QTest.qWait(5)
   if part.document.pageCount()==2 and part.search_model.count()==1:break
  self.assertEqual(part.document.pageCount(),2);self.assertEqual(part.search_model.count(),1)
  part.jump(1);self.assertEqual(part.pdf.pageNavigator().currentPage(),1)
 def test_details_emit_terms_and_snippet_requests_from_explicit_data(self):
  from document_search.ui.preview.details import PreviewDetails
  from document_search.search.models import SearchHit
  part=PreviewDetails(QLabel(),settings=self.settings,parent=self.host)
  terms=[];offsets=[];part.terms_changed.connect(terms.append);part.snippet_requested.connect(offsets.append)
  hit=SearchHit('synthetic.pdf','/synthetic/synthetic.pdf','',False,snippets=('Rechnung A','Rechnung B'))
  part.show_details(hit,None,'Rechnung');self.assertEqual(terms[-1],['Rechnung'])
  part.move_snippet(1);self.assertEqual(offsets,[1]);self.assertGreater(part.metadata.rowCount(),8)

 def test_open_state_of_the_match_area_is_taken_over_from_0470(self):
  from document_search.ui.preview.details import PreviewDetails
  # Version 0.47.0: settings.setValue('preview/fundstelle_expanded', value)
  self.settings.setValue('preview/fundstelle_expanded',False);self.settings.sync()
  self.assertFalse(PreviewDetails(QLabel(),settings=self.settings,parent=self.host).match_section.expanded)
  self.settings.sync();stored=QSettings(self.settings.fileName(),QSettings.Format.IniFormat)
  self.assertFalse(stored.contains('preview/fundstelle_expanded'))
  again=PreviewDetails(QLabel(),settings=stored,parent=self.host)
  self.assertFalse(again.match_section.expanded);again.match_section.set_expanded(True)
  self.assertTrue(PreviewDetails(QLabel(),settings=stored,parent=self.host).match_section.expanded)

 def test_nas_excerpt_scrolls_to_the_index_mark_after_each_navigation(self):
  from PySide6.QtWidgets import QVBoxLayout
  from document_search.search.content_spellings import snippet_marks
  from document_search.search.models import SearchHit
  from document_search.testlauf_wait import wait_ms
  from document_search.ui.preview.details import PreviewDetails
  from document_search.ui.preview.excerpt import span_rect

  part = PreviewDetails(QLabel(), settings=self.settings, parent=self.host)
  QVBoxLayout(self.host).addWidget(part.match_section)
  self.host.resize(500, 300)
  self.host.show()
  padding = 'Eine Zeile ohne Fund.\r\n' * 12
  fragments = tuple(map(snippet_marks, (
      'Rechnung zuerst.\r\n' + padding + 'Aktiv: «Rech»-\r\n«nung».' + padding,
      '«Rechnung» am Anfang.\r\n' + padding,
  )))
  hit = SearchHit('synthetic.pdf', '/synthetic.pdf', '', False, snippets=fragments)
  part.show_details(hit, None, 'Rechnung')
  wait_ms(20)
  self.assertEqual([role for _, role in part.excerpt.spans], ['find_match', 'find_active'])
  active, _ = part.excerpt.spans[-1]
  self.assertTrue(part.snippet.viewport().rect().contains(span_rect(part.snippet, active)))
  self.assertGreater(part.snippet.verticalScrollBar().value(), 0)
  part.move_snippet(1)
  wait_ms(20)
  self.assertEqual(part.snippet_counter.text(), '2 / 2')
  self.assertEqual(part.snippet.verticalScrollBar().value(), 0)

 def test_content_switcher_uses_fixed_widgets_and_emits_load_requests(self):
  from PySide6.QtWidgets import QStackedWidget
  from PySide6.QtPdf import QPdfDocument
  from document_search.ui.preview.content import PreviewContent,ContentControls
  from document_search.ui.pdf_viewer import PdfViewer
  from document_search.ui.pdf_search import PdfSearch
  from document_search.ui.image_preview import ImagePreview
  from document_search.ui.text_preview import TextPreview
  from document_search.preview.reader import Preview
  title=QLabel();notice=QLabel();stack=QStackedWidget();message=QLabel();text=TextPreview();pdf=PdfViewer();image=ImagePreview();document=QPdfDocument(self.host);search=PdfSearch(self.host)
  for widget in (message,text,pdf,image):stack.addWidget(widget)
  controls=ContentControls(title,notice,stack,message,text,pdf,image,document,search,QLineEdit(),QPushButton(),QPushButton(),QPushButton(),QPushButton(),QComboBox())
  part=PreviewContent(controls,settings=self.settings,display_key='synthetic/display',parent=self.host)
  states=[];part.state_changed.connect(states.append);part.text_requested.connect(lambda value,name:text.setPlainText(value));part.clear_requested.connect(text.clear)
  part.show_preview(Preview('text','Synthetic content'),'synthetic.txt')
  self.assertIs(stack.currentWidget(),text);self.assertEqual(states,['loading','loaded']);self.assertTrue(part.content_ready())
  part.show_message('Nothing selected');self.assertIs(stack.currentWidget(),message);self.assertEqual(text.toPlainText(),'')

 def test_pdf_display_wraps_as_a_whole_without_clipping_its_segments(self):
  from PySide6.QtWidgets import QVBoxLayout
  from document_search.ui.preview.toolbar import PreviewToolbar
  tools=PreviewToolbar(self.host,settings=self.settings,display_key='synthetic/pdf')
  layout=QVBoxLayout(self.host);layout.addLayout(tools.row);tools.configure('pdf',pdf=True,title='synthetic.pdf')
  self.host.resize(190,120);self.host.show();self.app.processEvents()
  self.assertEqual(tools.pdf_display.minimumSizeHint(),tools.pdf_display.sizeHint())
  if tools.pdf_display.isVisibleTo(self.host):
   for button in tools.pdf_display.buttons:self.assertGreaterEqual(button.width(),button.sizeHint().width())
  self.assertTrue(tools.hand_button.isVisibleTo(self.host))
  self.assertTrue(tools.text_button.isVisibleTo(self.host))

