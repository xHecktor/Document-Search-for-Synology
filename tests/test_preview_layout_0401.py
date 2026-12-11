import unittest
from PySide6.QtWidgets import QApplication
from document_search.ui.document_preview import DocumentPreview
class PreviewLayout(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def test_wide_bottom_and_return(self):
        preview=DocumentPreview();preview.set_information_mode('auto',save=False);preview.resize(1600,600);preview.show();self.app.processEvents()
        preview.set_layout('bottom');self.assertTrue(preview.tabs.isHidden())
        preview.resize(700,600);self.app.processEvents();preview.set_layout('bottom')
        self.assertFalse(preview.tabs.isHidden());saved=preview._wide_sizes
        preview.tabs.setCurrentIndex(1);preview.resize(1600,600);self.app.processEvents();preview.set_layout('right')
        self.assertFalse(preview.preview_frame.isHidden());self.assertEqual(preview.splitter.widget(0),preview.preview_frame)
        self.assertEqual(len(saved),2);preview.close()
    def test_menu_flat(self):
        preview=DocumentPreview();self.addCleanup(preview.close)
        actions=preview.tools.groups_menu.actions()
        self.assertTrue(all(a.menu() is None for a in actions))
        self.assertNotIn('Nach oben',[a.text() for a in actions])
