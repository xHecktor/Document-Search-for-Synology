import tempfile
from pathlib import Path
import unittest
from PySide6.QtCore import QSettings,Qt
from PySide6.QtWidgets import QApplication,QWidget,QVBoxLayout,QLabel,QTableWidget,QTableWidgetItem,QHeaderView,QSizePolicy,QSpinBox,QPushButton
from document_search.ui.theme import Section,apply_theme,interactive_table,ButtonRow

class LayoutTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
 def test_section_is_label_and_does_not_expand_into_free_height(self):
  section=Section('Sitzung');self.assertIsInstance(section.heading,QLabel)
  self.assertTrue(section.toggle.isHidden());self.assertEqual(section.sizePolicy().verticalPolicy(),QSizePolicy.Policy.Maximum)
 def test_table_interactive_fills_one_column_and_restores_user_widths(self):
  with tempfile.TemporaryDirectory() as folder:
   settings=QSettings(str(Path(folder)/'layout.ini'),QSettings.Format.IniFormat)
   table=QTableWidget(2,3);table.resize(700,250);table.setHorizontalHeaderLabels(['Datei','Ordner','Zustand'])
   interactive_table(table,fill=0,key='synthetic',settings=settings);table.show();self.app.processEvents()
   header=table.horizontalHeader();header.resizeSection(1,183);self.app.processEvents()
   self.assertEqual(header.sectionSize(1),183)
   self.assertGreater(sum(header.sectionSize(c) for c in range(3)),table.viewport().width())
   for c in range(3):self.assertEqual(header.sectionResizeMode(c),QHeaderView.ResizeMode.Interactive)
   other=QTableWidget(0,3);other.resize(700,250);interactive_table(other,fill=0,key='synthetic',settings=settings);other.show();self.app.processEvents()
   self.assertEqual(other.columnWidth(1),183);table.close();other.close()
 def test_arrows_removed_and_one_primary_in_window(self):
  window=QWidget();layout=QVBoxLayout(window);spin=QSpinBox();layout.addWidget(spin)
  from document_search.ui.kit import Button
  layout.addWidget(ButtonRow(Button('Prüfen')));layout.addWidget(ButtonRow(Button('Speichern',primary=True)))
  apply_theme(window)
  self.assertEqual(spin.buttonSymbols(),QSpinBox.ButtonSymbols.NoButtons)
  for row in window.findChildren(ButtonRow):
   self.assertEqual(sum(bool(getattr(b,'primary',False)) for b in row.findChildren(QPushButton)),1)
 def test_no_standard_input_dialog_in_ui(self):
  root=Path(__file__).resolve().parents[1]/'document_search/ui'
  self.assertEqual([], [str(p) for p in root.rglob('*.py') if 'QInput'+'Dialog' in p.read_text(encoding='utf-8')])
 def test_capture_guard_detects_clipping_overlap_and_competing_primary_buttons(self):
  import sys
  sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
  from layout_capture_guard import layout_errors
  window=QWidget();window.resize(500,180);layout=QVBoxLayout(window)
  a=QPushButton('Speichern');b=QPushButton('Starten')
  for button in (a,b):button.setFixedWidth(100);button.setProperty('primary',True);layout.addWidget(button)
  window.show();self.app.processEvents()
  self.assertTrue(any('Mehrere gefüllte' in error for error in layout_errors(window)))
  b.setProperty('primary',False);b.move(a.pos())
  self.assertTrue(any('Überlappung' in error for error in layout_errors(window)))
  b.move(-20,50)
  self.assertTrue(any('Abgeschnitten' in error for error in layout_errors(window)))
  window.close()
 def test_settings_and_saved_tables_are_manually_resizable(self):
  from tests.main_parts_fixture import composition
  from document_search.ui.dialogs import SettingsDialog
  from document_search.ui.saved_search_dialog import SavedSearchDialog
  from PySide6.QtWidgets import QTableView,QCalendarWidget
  w=composition(self);settings=SettingsDialog(w.config,w)
  saved=SavedSearchDialog(w.saved_store,w.prepared_query(),w.filters.values(),parent=w,history=w.search_history)
  self.addCleanup(settings.close);self.addCleanup(saved.close)
  for dialog in (w,settings,saved):
   for table in dialog.findChildren(QTableView):
    if isinstance(table.parentWidget(),QCalendarWidget):continue
    header=table.horizontalHeader()
    for column in range(header.count()):
     self.assertEqual(header.sectionResizeMode(column),QHeaderView.ResizeMode.Interactive,(type(table).__name__,column))
