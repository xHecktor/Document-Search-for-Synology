"""Column boundaries are independent; only container resizing changes fill."""
import tempfile,unittest
from pathlib import Path
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication,QTableWidget,QTableView,QWidget,QCalendarWidget
from document_search.ui.theme import interactive_table

class ColumnTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
 def test_drag_changes_one_column_resize_changes_only_fill(self):
  with tempfile.TemporaryDirectory() as folder:
   table=QTableWidget(0,4);table.resize(850,250);self.addCleanup(table.close)
   interactive_table(table,fill=1,settings=QSettings(str(Path(folder)/'layout.ini'),QSettings.Format.IniFormat));table.show();self.app.processEvents()
   before=[table.columnWidth(c) for c in range(4)];table.setColumnWidth(2,185);self.app.processEvents()
   self.assertEqual([table.columnWidth(c) for c in (0,1,3)],[before[c] for c in (0,1,3)])
   table.resize(750,250);self.app.processEvents()
   self.assertEqual([table.columnWidth(c) for c in (0,2,3)],[before[0],185,before[3]])
   self.assertEqual(table.columnWidth(1),before[1]-100-(185-before[2]))
 def test_all_application_tables_declare_fill(self):
  from tests.main_parts_fixture import composition
  from document_search.ui.dialogs import SettingsDialog
  from document_search.ui.pdf_audit_dialog import PdfAuditDialog
  from document_search.ui.saved_search_dialog import SavedSearchDialog
  window=composition(self);settings=SettingsDialog(window.config,window);self.addCleanup(settings.close)
  with tempfile.TemporaryDirectory() as folder:
   audit=PdfAuditDialog(Path(folder)/'audit.sqlite',QSettings(str(Path(folder)/'layout.ini'),QSettings.Format.IniFormat));self.addCleanup(audit.close)
   saved=SavedSearchDialog(window.saved_store,window.prepared_query(),window.filters.values(),parent=window,history=window.search_history);self.addCleanup(saved.close)
   for host in (window,settings,audit,saved):
    for table in host.findChildren(QTableView):
     if isinstance(table.parentWidget(),QCalendarWidget):continue
     self.assertIsNotNone(table.property('fillColumn'),type(table).__name__)
