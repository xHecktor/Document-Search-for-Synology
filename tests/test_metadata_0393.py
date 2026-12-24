import tempfile,unittest
from pathlib import Path
from PySide6.QtCore import QSettings
from PySide6.QtGui import QKeySequence
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication,QLabel
from document_search.ui.document_preview import DocumentPreview
from document_search.search.models import SearchHit

class MetadataTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
 def test_empty_configuration_and_extreme_saved_widths_are_bounded(self):
  for saved in (None,[899,1],[1,899]):
   with self.subTest(saved=saved),tempfile.TemporaryDirectory() as folder:
    settings=QSettings(str(Path(folder)/'layout.ini'),QSettings.Format.IniFormat)
    if saved:settings.setValue('splitters/main-preview/details',saved)
    pane=DocumentPreview(settings=settings);self.addCleanup(pane.close);pane.resize(1000,750);pane.show();pane.show_details(SearchHit('synthetic.pdf','/synthetic/long_path/file.pdf','',False),None,'');self.app.processEvents();pane.clamp_details();self.app.processEvents()
    width=pane.splitter.sizes()[1];self.assertGreaterEqual(width,260);self.assertLessEqual(width,(pane.splitter.width()-pane.splitter.handleWidth())*.45+1)
    for form in pane.metadata.forms:
     if form.rows:
      self.assertTrue(all(row.label.width()<=pane.details.width()*.4+1 for row in form.rows))
 def test_preview_uses_remaining_height_with_a_notice(self):
  pane=DocumentPreview();self.addCleanup(pane.close);pane.resize(640,900);pane.show();pane.notice.setText("Synthetischer Hinweis");self.app.processEvents()
  self.assertLess(pane.notice.height(),60);self.assertGreater(pane.splitter.height(),600)
 def test_select_copy_and_full_paths_without_horizontal_scroll(self):
  with tempfile.TemporaryDirectory() as folder:
   pane=DocumentPreview(settings=QSettings(str(Path(folder)/'layout.ini'),QSettings.Format.IniFormat));self.addCleanup(pane.close);pane.resize(1000,750);pane.show();path='/synthetic/'+('long_name/folder/'*12)+'file.pdf';pane.show_details(SearchHit('synthetic.pdf',path,'',False,metadata=(('Author','Labor für Größe €'),)),None,'');self.app.processEvents()
   form=pane.metadata;label=form.labels['Author'];self.assertIsInstance(label,QLabel);label.setSelection(6,3);label.setFocus();QTest.keySequence(label,QKeySequence.StandardKey.Copy);self.assertEqual(self.app.clipboard().text(),'für')
   self.assertEqual(form.labels['NAS folder'].full_path,path.rsplit('/',1)[0]+'/')
   self.assertFalse(pane.metadata_scroll.horizontalScrollBar().isVisible())

if __name__=='__main__':unittest.main()


class PreviewStartupTests(unittest.TestCase):
    def test_resize_and_clamp_during_construction(self):
        from unittest.mock import patch
        from PySide6.QtCore import QSize
        from PySide6.QtGui import QResizeEvent
        from PySide6.QtWidgets import QApplication
        from document_search.ui.document_preview import DocumentPreview

        app = QApplication.instance() or QApplication([])
        pane = DocumentPreview(deferred=True)
        self.addCleanup(pane.deleteLater)
        for _ in pane.build_steps():
            if hasattr(pane, 'splitter'):
                break
        self.assertFalse(pane._preview_ready)
        event = QResizeEvent(QSize(700, 450), QSize(800, 500))
        with patch('document_search.ui.document_preview.QTimer.singleShot') as schedule:
            pane.resizeEvent(event)
            pane.clamp_details()
            schedule.assert_not_called()
        for _ in pane.build_steps():
            pass
        self.assertTrue(pane._preview_ready)
        app.processEvents()
