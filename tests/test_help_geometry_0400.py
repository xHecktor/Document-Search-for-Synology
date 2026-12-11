"""Search help fits narrow and large windows with one content scrollbar."""
import unittest
from PySide6.QtWidgets import QApplication,QWidget,QLineEdit,QScrollArea
from document_search.ui.search_help import SearchHelpPopup
class HelpGeometryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def test_sizes_and_footer(self):
        for width,height in ((640,560),(1600,1000)):
            window=QWidget();window.resize(width,height);anchor=QLineEdit(window);anchor.setGeometry(20,20,width-40,28)
            popup=SearchHelpPopup(window);window.show();popup.toggle_below(anchor);self.app.processEvents()
            self.assertEqual(popup.width(),min(720,width-40));self.assertEqual(len(popup.findChildren(QScrollArea)),1)
            self.assertEqual(popup.scroll.horizontalScrollBar().maximum(),0)
            self.assertTrue(popup.rect().contains(popup.filters_link.mapTo(popup,popup.filters_link.rect().bottomRight())))
            self.assertLessEqual(popup.geometry().bottom(),height-38);window.close();popup.deleteLater();window.deleteLater()
