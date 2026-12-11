"""Tall-page wheel boundaries and live toolbar drag feedback."""
from PySide6.QtCore import QPoint,QPointF,Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest
import unittest
from PySide6.QtWidgets import QApplication
from tests import test_preview_0397 as fixture

class Preview0398Tests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
 pane=fixture.Preview0397Tests.pane
 def test_wheel_moves_tall_pages_at_both_edges(self):
  pane=self.pane();view=pane.pdf;view.set_layout(continuous=False,double=False)
  pane.restore_zoom('custom',200);self.app.processEvents()
  bar=view.verticalScrollBar();self.assertGreater(bar.maximum(),0)
  def wheel(delta,pixel=False):
   event=QWheelEvent(QPointF(50,50),QPointF(50,50),QPoint(0,delta) if pixel else QPoint(),QPoint() if pixel else QPoint(0,delta),Qt.MouseButton.NoButton,Qt.KeyboardModifier.NoModifier,Qt.ScrollPhase.NoScrollPhase,False)
   view.wheelEvent(event);self.app.processEvents()
  bar.setValue(0);wheel(-120)
  self.assertEqual(view._nav.page,1);self.assertEqual(bar.value(),1)
  wheel(40,True);self.assertEqual(view._nav.page,0);self.assertEqual(bar.value(),0)

 def test_cover_starts_unselected_and_window_keeps_inactive_tooltips(self):
  pane=self.pane();self.assertFalse(pane.tools.layout_buttons['cover'].isChecked())
  from document_search.ui.theme import apply_theme
  apply_theme(pane.window());self.assertTrue(pane.window().testAttribute(Qt.WidgetAttribute.WA_AlwaysShowToolTips))
 def test_escape_restores_drag_order_and_opacity(self):
  pane=self.pane();bar=pane.tools.toolbar;pane.tools.customize_action.setChecked(True)
  original=list(bar.drag_order);group=pane.tools.groups['search'];target=pane.tools.groups['view']
  end=group.mapFromGlobal(target.mapToGlobal(QPoint(1,1)))
  QTest.mousePress(group,Qt.MouseButton.LeftButton,pos=group.rect().center());QTest.mouseMove(group,end)
  self.assertAlmostEqual(group.graphicsEffect().opacity(),0.4);self.assertTrue(bar.drag_image.isVisible())
  bar.set_customizing(False);QTest.qWait(150)
  self.assertEqual(bar.drag_order,original);self.assertIsNone(group.graphicsEffect());self.assertFalse(bar.drag_image.isVisible())
