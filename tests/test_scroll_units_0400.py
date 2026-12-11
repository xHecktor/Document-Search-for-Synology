"""Page scrollbars keep document units across wheel/font metric updates."""
import unittest
from PySide6.QtWidgets import QApplication,QAbstractScrollArea,QStyle,QStyleOptionSlider
from PySide6.QtCore import QEvent,Qt,QSizeF,QPoint,QPointF
from PySide6.QtGui import QWheelEvent,QFont
from document_search.ui.pdf_viewer import PdfViewer
from document_search.ui.scrolling import update_scroll_steps,scroll_wheel

class ScrollUnitsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def test_nineteen_pages_keep_small_thumb_after_wheel_and_font(self):
        view=PdfViewer();self.addCleanup(view.close);view.resize(700,700)
        view.page_sizes=[QSizeF(595,842)]*19;view.continuous=False;view.relayout(fit=True);view.show();self.app.processEvents()
        bar=view.verticalScrollBar()
        event=QWheelEvent(QPointF(20,20),QPointF(20,20),QPoint(),QPoint(0,-120),Qt.MouseButton.NoButton,Qt.KeyboardModifier.NoModifier,Qt.ScrollPhase.ScrollUpdate,False)
        scroll_wheel(view,event);font=QFont(view.font());font.setPointSize(14);view.setFont(font);update_scroll_steps(view)
        self.assertEqual(bar.pageStep(),1);self.assertEqual(bar.singleStep(),1)
        option=QStyleOptionSlider();bar.initStyleOption(option)
        thumb=bar.style().subControlRect(QStyle.ComplexControl.CC_ScrollBar,option,QStyle.SubControl.SC_ScrollBarSlider,bar)
        self.assertLessEqual(thumb.height(),bar.height()/10)
        view.continuous=True;view.relayout();update_scroll_steps(view)
        self.assertEqual(bar.pageStep(),view.viewport().height())
    def test_pixel_area_uses_viewport_height(self):
        view=QAbstractScrollArea();self.addCleanup(view.close);view.resize(400,300);update_scroll_steps(view)
        self.assertEqual(view.verticalScrollBar().pageStep(),view.viewport().height())
