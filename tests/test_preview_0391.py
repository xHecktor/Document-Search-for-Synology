"""Rendering contracts from the native 0.39 review, synthetic documents only."""
import time,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from PySide6.QtCore import Qt,QSettings,QRectF
from PySide6.QtWidgets import QApplication,QWidget,QVBoxLayout,QTableWidgetItem
from PySide6.QtTest import QTest

class PreviewTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
 def test_words_on_one_baseline_share_median_height_including_outlier(self):
  from document_search.ui.preview.position_text import PositionedWord,line_word_metrics
  words=[PositionedWord('g',(10,90,30,10)),PositionedWord('H',(50,88,10,12)),PositionedWord('OCR',(70,70,30,30))]
  result=line_word_metrics(words);self.assertEqual({height for word,height in result},{12})
 def test_metadata_280px_keeps_value_majority_and_allows_substring_copy(self):
  from document_search.ui.metadata_form import MetadataForm
  with tempfile.TemporaryDirectory() as folder:
   pane=MetadataForm(settings=QSettings(str(Path(folder)/'layout.ini'),QSettings.Format.IniFormat));self.addCleanup(pane.close);pane.resize(280,500)
   pane.setRowCount(1);pane.setItem(0,0,QTableWidgetItem('Speichernachweis'));pane.setItem(0,1,QTableWidgetItem('Vierhundert Zeichen '*22));pane.show();self.app.processEvents()
   pane.expanded=True;pane.apply_group();label=pane.labels['Speichernachweis'];self.assertTrue(label.textInteractionFlags()&Qt.TextInteractionFlag.TextSelectableByMouse);label.setSelection(0,12);pane.copy_selection();self.assertEqual(self.app.clipboard().text(),'Vierhundert ')
 def test_page_list_resets_and_virtualizes_5000_rows(self):
  from document_search.ui.pdf_audit_pages import PageList
  model=SimpleNamespace(marks={},pages_for=lambda result:())
  audit=SimpleNamespace(model=model,refresh_result_count=lambda:None)
  pages=PageList(audit);self.addCleanup(pages.close)
  result=SimpleNamespace(path='synthetic.pdf',no_text=set(),image_pages=set(),sparse=set())
  start=time.perf_counter();pages.load(result,5000);elapsed=time.perf_counter()-start
  self.assertLess(elapsed,.3);self.assertFalse(any(pages.indexWidget(pages.proxy.index(row,2)) for row in range(5000)))
  pages.current_page(4);pages.load(result,20);self.assertEqual(pages.source.current,0)
  pages.clear();self.assertEqual(pages.source.current,0)
 def test_preview_toolbar_wraps_and_window_actions_are_unique(self):
  from document_search.ui.preview.toolbar import PreviewToolbar
  with tempfile.TemporaryDirectory() as folder:
   host=QWidget();self.addCleanup(host.close);layout=QVBoxLayout(host)
   tools=PreviewToolbar(host,settings=QSettings(str(Path(folder)/'layout.ini'),QSettings.Format.IniFormat),display_key='synthetic/pdf');layout.addLayout(tools.row)
   tools.configure('pdf',pdf=True,title='synthetic.pdf');host.show()
   for width in (480,640,900):
    host.resize(width,240);self.app.processEvents()
    self.assertTrue(tools.hand_button.isVisibleTo(host));self.assertTrue(tools.text_button.isVisibleTo(host));self.assertTrue(tools.local_search.isVisibleTo(host))
    actions=[action.text() for action in tools.tool_menu_button.menu().actions()]
    self.assertEqual(len(actions),len(set(actions)));self.assertNotIn('Öffnen',actions);self.assertIn('Werkzeugleiste',actions)
 def test_render_tiles_reach_target_resolution_at_rest(self):
  from document_search.ui.document_preview import DocumentPreview
  from document_search.preview.reader import Preview
  from tests.test_pdf_viewer import pages_pdf
  with tempfile.TemporaryDirectory() as folder:
   pane=DocumentPreview(settings=QSettings(str(Path(folder)/'layout.ini'),QSettings.Format.IniFormat));self.addCleanup(pane.close);pane.resize(900,750);pane.show()
   pane.show_preview(Preview('pdf',pages_pdf([['Synthetic scan comparison']])), 'synthetic.pdf');pane.pdf_display.setCurrentIndex(0);pane.pdf.setZoomFactor(.77)
   self.app.processEvents();QTest.qWait(500);self.app.processEvents()
   view=pane.pdf;visible=QRectF(view.viewport().rect());offset=view.verticalScrollBar().value();target=view.pages[0].translated(0,-offset)
   keys=[key for near,distance,key,clip,rect in view.tile_keys(0,target,visible,view.devicePixelRatioF()) if not near]
   self.assertTrue(keys);self.assertTrue(all(key in view.cache for key in keys),str((keys,list(view.cache))))

 def test_narrow_navigation_uses_separate_menu_and_never_hides_tools(self):
  from document_search.ui.preview.toolbar import PreviewToolbar
  with tempfile.TemporaryDirectory() as folder:
   host=QWidget();self.addCleanup(host.close);tools=PreviewToolbar(host,settings=QSettings(str(Path(folder)/'layout.ini'),QSettings.Format.IniFormat),display_key='narrow');tools.configure('pdf',pdf=True);tools.resize_navigation(330)
   self.assertFalse(tools.hand_button.isHidden());self.assertFalse(tools.text_button.isHidden());self.assertFalse(tools.match_next.isHidden());self.assertFalse(tools.next.isHidden());self.assertIn('page',tools.visibility_actions);self.assertIn('search',tools.visibility_actions)

 def test_snippet_three_fixed_baselines_fit_at_9_11_14_points(self):
  from PySide6.QtWidgets import QStyleOptionViewItem
  from document_search.ui.kit import Table
  from PySide6.QtGui import QFont,QFontMetrics
  from PySide6.QtCore import QRect
  from PySide6.QtGui import QPainter,QImage
  from document_search.ui.results_model import ResultsModel
  from document_search.ui.result_delegate import SnippetDelegate
  from document_search.search.models import SearchHit
  table=Table(fill=0);self.addCleanup(table.close);model=ResultsModel();model.append_rows([(SearchHit('Langer Dateiname mit vielen Angaben und Umlauten für die Fundstellenprüfung.pdf','/synthetic/a.pdf','',False,snippets=('Drei vollständige Fundstellenzeilen mit vielen Wörtern. '*12,)),None)]);table.setModel(model);delegate=SnippetDelegate(True,table)
  class RecordingPainter(QPainter):
   def drawText(self,*args):self.lines.append(args);return super().drawText(*args)
  for points in (9,11,14):
   option=QStyleOptionViewItem();option.initFrom(table);option.widget=table;option.font=QFont('DejaVu Sans',points);option.fontMetrics=QFontMetrics(option.font);option.rect=QRect(0,0,350,delegate.sizeHint(option,model.index(0,0)).height());image=QImage(350,option.rect.height(),QImage.Format.Format_ARGB32);image.fill(0);painter=RecordingPainter(image);painter.lines=[]
   try:delegate.paint(painter,option,model.index(0,0))
   finally:painter.end()
   lines=[line for line in painter.lines if isinstance(line[0],int)];self.assertEqual(len(lines),3);self.assertTrue(lines[0][2].endswith('…'));self.assertTrue(lines[-1][2].endswith('…'))
   for call in lines:self.assertLess(call[1]+option.fontMetrics.descent(),option.rect.bottom());self.assertLessEqual(option.fontMetrics.horizontalAdvance(call[2]),option.rect.width()-16)
 def test_fit_page_and_spread_have_no_neighbor_pixels_at_viewport_edges(self):
  from document_search.ui.document_preview import DocumentPreview
  from document_search.preview.reader import Preview
  from document_search.ui.theme import color
  from tests.test_pdf_viewer import pages_pdf
  with tempfile.TemporaryDirectory() as folder:
   pane=DocumentPreview(settings=QSettings(str(Path(folder)/'layout.ini'),QSettings.Format.IniFormat));self.addCleanup(pane.close);pane.resize(900,750);pane.show();pane.show_preview(Preview('pdf',pages_pdf([[f'Synthetic page {n}'] for n in range(5)])),'synthetic.pdf');pane.details_button.setChecked(False);pane.toggle_details(False);self.app.processEvents()
   for mode,cover,allowed in [('page',False,(2,)),('spread',False,(2,3)),('spread',True,(1,2))]:
    pane.pdf.set_layout(cover=cover);pane.restore_zoom(mode,100);pane.pdf.go_to(2);self.app.processEvents();pane.pdf.go_to(2);self.app.processEvents();image=pane.pdf.viewport().grab().toImage();view=pane.pdf;background=color(view,'pdf_background');rectangles=[view.pages[page].translated(-view.horizontalScrollBar().value(),-view.verticalScrollBar().value()) for page in allowed]
    self.assertEqual(set(view.last_frame_pages),set(allowed))
    dpr=image.devicePixelRatio()
    for y in (0,image.height()-1):
     for x in range(image.width()):
      if not any(rect.contains(x/dpr,y/dpr) for rect in rectangles):self.assertEqual(image.pixelColor(x,y),background,(mode,x,y))
