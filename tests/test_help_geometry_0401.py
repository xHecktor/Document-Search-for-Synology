import unittest
from unittest.mock import patch
from PySide6.QtWidgets import QApplication,QWidget,QLineEdit
from document_search import i18n
from document_search.ui.search_help import SearchHelpPopup,rows
from document_search.ui.kit import HelpList,CodeLabel
class GeometryRegression(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def test_tall_parent_and_resize(self):
        window=QWidget();window.resize(1700,900);parent=QWidget(window);parent.resize(1700,1800)
        anchor=QLineEdit(parent);anchor.setGeometry(20,110,900,28);popup=SearchHelpPopup(parent)
        window.show()
        with patch('document_search.diagnostics.event') as log:
            popup.toggle_below(anchor)
            for _ in range(4):self.app.processEvents()
            bottom=popup.mapTo(window,popup.rect().bottomLeft()).y()
            self.assertLessEqual(bottom,860)
            self.assertTrue(popup.scroll.verticalScrollBar().maximum()>0)
            self.assertIsInstance(popup.scroll,HelpList)
            self.assertEqual(log.call_args.args[0],'search_help_geometry')
            window.resize(1000,700)
            for _ in range(4):self.app.processEvents()
            self.assertLessEqual(popup.mapTo(window,popup.rect().bottomLeft()).y(),660)
        window.close()
    def test_notes(self):
        expected={'Rechn*':'','Mai?':'','"Vertrag Miete"':'ein Datum darin bleibt Text'}
        with i18n.using_language(self.app,'de'):
            found={pattern:note for pattern,meaning,note,*_ in rows() if pattern in expected}
        self.assertEqual(found,expected)

    def test_diagnostic_fields_survive_sanitizer(self):
        import json
        window=QWidget();window.resize(1700,900);anchor=QLineEdit(window);anchor.setGeometry(20,110,700,28)
        popup=SearchHelpPopup(window);window.show()
        with patch('document_search.diagnostics.LOGGER.info') as info:
            popup.toggle_below(anchor)
            for _ in range(4):self.app.processEvents()
            record=json.loads(info.call_args.args[0])
            self.assertIn('window_geometry',record);self.assertIn('anchor_geometry',record);self.assertIn('popup_geometry',record)
            self.assertTrue(record['scrollbar']);self.assertGreater(record['content_height'],300)
        window.close()
    def test_wrapped_notes_fit_at_both_widths(self):
        for width in (720,440):
            window=QWidget();window.resize(1000,900);popup=SearchHelpPopup(window);popup.resize(width,700);window.show();popup.show()
            for _ in range(4):self.app.processEvents()
            for entry in popup.help_rows:
                note=entry['note']
                if note.text():self.assertGreaterEqual(note.height(),note.heightForWidth(note.width()))
            window.close()
