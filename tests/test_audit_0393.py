import tempfile,unittest
from pathlib import Path
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication
from document_search.ui.pdf_audit_dialog import PdfAuditDialog
from document_search.ui.document_preview import DocumentPreview
from document_search.search.models import SearchHit

class AuditPreviewTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
 def test_empty_preview_and_functioning_inspector_and_detach(self):
  with tempfile.TemporaryDirectory() as folder:
   root=Path(folder);dialog=PdfAuditDialog(root/'audit.sqlite',QSettings(str(root/'layout.ini'),QSettings.Format.IniFormat));self.addCleanup(dialog.close);dialog.resize(1500,1000);dialog.show();area=dialog.page_preview;pane=area.preview;self.app.processEvents()
   self.assertEqual(pane.message.text(),pane.empty_message());self.assertTrue(pane.preview_frame.isVisible());self.assertTrue(pane.details.isHidden());self.assertTrue(pane.tools.details_action.isCheckable())
   for _ in range(8):self.app.processEvents()
   pane.show_details(SearchHit('synthetic.pdf','/synthetic/file.pdf','',False),None,'');pane.tools.details_action.setChecked(True);self.app.processEvents();pane.tabs.setCurrentIndex(1) if pane.tabs.isVisible() else None;self.assertTrue(pane.details.isVisible());pane.tools.details_action.setChecked(False);self.assertTrue(pane.details.isHidden())
   pane.detach_action.trigger();self.app.processEvents();self.assertIsNotNone(area.detached);self.assertIs(pane.window(),area.detached);area.detached.close();self.app.processEvents();self.assertIsNone(area.detached);self.assertIs(pane.parentWidget(),area.splitter)

if __name__=='__main__':unittest.main()
