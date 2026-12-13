"""Continuous spread geometry, tooltip coverage and deliberate toolbar movement."""
import unittest,tempfile
from pathlib import Path
from PySide6.QtCore import QEvent,QSettings,Qt,QPoint
from PySide6.QtGui import QHelpEvent
from PySide6.QtWidgets import QApplication,QAbstractButton,QToolTip,QWidget,QVBoxLayout
from PySide6.QtTest import QTest
from document_search.ui.document_preview import DocumentPreview
from document_search.ui.preview.toolbar import PreviewToolbar
from document_search.preview.reader import Preview
from tests.test_pdf_viewer import pages_pdf

class Preview0397Tests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
 def pane(self):
  temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
  pane=DocumentPreview(settings=QSettings(temp.name+'/layout.ini',QSettings.Format.IniFormat));self.addCleanup(pane.close)
  pane.resize(480,800);pane.show();pane.show_preview(Preview('pdf',pages_pdf([[f'Synthetic page {n}'] for n in range(5)])),'synthetic.pdf');pane.details_button.setChecked(False);self.app.processEvents();return pane
 def test_all_three_switches_fit_spreads_with_24_pixel_row_gap(self):
  pane=self.pane();view=pane.pdf
  for mode in ('page','width'):
   view.set_layout(continuous=True,double=True,cover=True);pane.restore_zoom(mode,100);self.app.processEvents()
   self.assertEqual(view.page_groups(),[(0,),(1,2),(3,4)])
   for rect in view.pages:
    self.assertGreaterEqual(rect.left(),0);self.assertLessEqual(rect.right(),view.viewport().width()+1)
   self.assertAlmostEqual(view.pages[1].top()-view.pages[0].bottom(),24,delta=1)
   self.assertAlmostEqual(view.pages[3].top()-view.pages[1].bottom(),24,delta=1)
   self.assertGreater(view.pages[0].left(),view.pages[1].left())
   self.assertAlmostEqual(view.pages[0].left(),view.pages[2].left(),delta=1)
 def test_tooltips_after_wrap_click_and_focus_change_including_disabled(self):
  pane=self.pane();tools=pane.tools
  for phase in range(3):
   if phase==1:tools.layout_buttons['continuous'].click()
   if phase==2:pane.pdf.setFocus();self.app.processEvents()
   for button in tools.toolbar.findChildren(QAbstractButton):
    if not button.isVisibleTo(pane):continue
    self.assertTrue(button.toolTip(),(phase,type(button).__name__,button.text()))
    event=QHelpEvent(QEvent.Type.ToolTip,button.rect().center(),button.mapToGlobal(button.rect().center()))
    self.app.sendEvent(button,event);self.assertTrue(event.isAccepted(),button.toolTip())
    self.assertEqual(QToolTip.text(),button.toolTip());QToolTip.hideText()
  self.assertIn('requires two-page view',tools.layout_buttons['cover'].toolTip())
 def test_customization_drag_persists_and_escape_exits(self):
  pane=self.pane();tools=pane.tools;bar=tools.toolbar
  original=list(tools.order);bar.drop_group('search','view');self.assertEqual(tools.order,original)
  tools.customize_action.setChecked(True);self.assertTrue(bar.customizing)
  group=tools.groups['search'];target=tools.groups[tools.order[0]];start=group.rect().center();end=group.mapFromGlobal(target.mapToGlobal(QPoint(1,1)))
  QTest.mousePress(group,Qt.MouseButton.LeftButton,pos=start);QTest.mouseMove(group,end,delay=10)
  self.assertTrue(bar.drag_image.isVisible())
  QTest.mouseRelease(group,Qt.MouseButton.LeftButton,pos=end);self.assertEqual(tools.order[0],'search')
  self.assertEqual(pane.display_settings.value(tools.preference_key+'order'),tools.order)
  pane.activateWindow();self.app.processEvents();bar.setFocus();QTest.keyClick(bar,Qt.Key.Key_Escape);self.app.processEvents();self.assertFalse(bar.customizing);self.assertFalse(tools.customize_action.isChecked())

 def test_wide_cover_counts_its_empty_slot_but_not_when_hidden(self):
  import io
  from pypdf import PdfWriter
  pane=self.pane();writer=PdfWriter()
  for index in range(5):writer.add_blank_page(width=900 if index==0 else 595,height=842)
  output=io.BytesIO();writer.write(output)
  pane.show_preview(Preview('pdf',output.getvalue()),'synthetic mixed pages.pdf')
  pane.pdf.set_layout(continuous=True,double=True,cover=True);pane.restore_zoom('width',100);self.app.processEvents()
  for rect in pane.pdf.pages:self.assertLessEqual(rect.right(),pane.pdf.viewport().width()+1)
  pane.pdf.set_layout(continuous=False);pane.pdf.go_to(1);self.app.processEvents()
  for index in (1,2):self.assertLessEqual(pane.pdf.pages[index].right(),pane.pdf.viewport().width()+1)
