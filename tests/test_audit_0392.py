import tempfile,unittest
from pathlib import Path
from PySide6.QtCore import QSettings,QPoint
from PySide6.QtWidgets import QApplication
from document_search.ui.pdf_audit_dialog import PdfAuditDialog
from document_search.ui.theme import apply_theme
from document_search.preview.reader import Preview
from tests.test_preview_position_0390 import positioned_pdf

class AuditTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
 def test_compact_toolbar_and_free_height_belong_to_preview(self):
  with tempfile.TemporaryDirectory() as folder:
   root=Path(folder);dialog=PdfAuditDialog(root/'audit.sqlite',QSettings(str(root/'layout.ini'),QSettings.Format.IniFormat));self.addCleanup(dialog.close)
   dialog.sections[0].set_expanded(False);dialog.show();dialog.resize(1400,1180)
   preview=dialog.page_preview.preview;apply_theme(dialog)
   for _ in range(8):self.app.processEvents()
   dialog.fit_steps()
   tools=preview.tools;tools.configure("pdf",pdf=True,title="Rechnung.pdf")
   for _ in range(3):self.app.processEvents()
   self.assertEqual(tools.zoom.currentData(),'page')
   self.assertFalse(tools.local_search.isVisible());self.assertFalse(tools.page_input.isVisible())
   self.assertFalse(tools.zoom_percent.isVisible())
   self.assertTrue(tools.hand_button.isVisible());self.assertTrue(tools.text_button.isVisible())
   self.assertGreaterEqual(preview.minimumWidth(),320)
   self.assertNotIn('Öffnen',[action.text() for action in tools.tool_menu_button.menu().actions()])
   self.assertGreater(dialog.sections[1].height(),dialog.sections[2].height())
   self.assertTrue(dialog.ocr_button.property('primary'))
   for edit in dialog.placement.suffixes+[dialog.placement.subfolder]:self.assertEqual(edit.maximumWidth(),240)
   from document_search.ocr.exchange import ReturnRow
   dialog.ocr_route.setCurrentIndex(1);dialog.exchange.show_rows(tuple(ReturnRow('Ein langer synthetischer Dateiname.pdf','ready',source=str(i)) for i in range(5)))
   for _ in range(8):self.app.processEvents()
   table=dialog.exchange.table
   self.assertGreaterEqual(table.viewport().height(),sum(table.rowHeight(i) for i in range(5)))
