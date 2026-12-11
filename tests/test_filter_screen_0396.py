"""The complete field catalog stays inside a 1366 × 768 work area."""
import unittest
from unittest.mock import patch
from PySide6.QtCore import QRect,Qt,QPoint
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
from document_search.ui.nas_query_dialog import NasQueryDialog
from document_search.search.nas_query import NasQuery
from document_search.search.criteria import FIELDS


class FilterScreenTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def test_scroll_keeps_search_fixed_keyboard_selection_and_escape(self):
        dialog=NasQueryDialog(NasQuery(extra_criteria=({'field':'SYNOMDExtension','operator':'exact','value':'pdf','end':''},)))
        self.addCleanup(dialog.close);dialog.resize(1100,600);dialog.move(30,100);dialog.show();self.app.processEvents()
        field=dialog.rows()[0].field;area=QRect(0,0,1366,768)
        with patch('document_search.ui.filter_picker.available_geometry',return_value=area):
            field.showPopup();self.app.processEvents();popup=field.field_popup;self.addCleanup(popup.close)
            popup.setFont(QFont("DejaVu Sans",14));popup.narrow('');popup.fit_popup();self.app.processEvents()
            self.assertEqual({button.field for button in popup.options},set(FIELDS));self.assertLessEqual(popup.height(),720);self.assertTrue(area.contains(popup.geometry()))
            self.assertGreater(popup.scroll.verticalScrollBar().maximum(),0)
            fixed=popup.search.mapToGlobal(QPoint(0,0));popup.set_current(len(popup.options)-1);self.app.processEvents()
            self.assertGreater(popup.scroll.verticalScrollBar().value(),0);self.assertEqual(popup.search.mapToGlobal(QPoint(0,0)),fixed)
            popup.search.setText('kamera');self.app.processEvents();self.assertEqual(len(popup.options),2)
            first=popup.current_index;QTest.keyClick(popup.search,Qt.Key.Key_Down);self.assertEqual(popup.current_index,first+1)
            chosen=popup.options[popup.current_index].field;QTest.keyClick(popup.search,Qt.Key.Key_Return);self.assertEqual(field.currentData(),chosen);self.assertFalse(popup.isVisible())
            field.showPopup();QTest.keyClick(popup.search,Qt.Key.Key_Escape);self.assertFalse(popup.isVisible())
