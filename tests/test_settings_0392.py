import unittest
from unittest.mock import patch
from dataclasses import replace
from PySide6.QtWidgets import QApplication,QPushButton,QLabel
from PySide6.QtCore import Qt
from document_search.ui.dialogs import SettingsDialog
from document_search.ui.theme import apply_theme,StatusDot
from tests.main_parts_fixture import composition
from scripts.capture_0390_cases import synthetic_task

class SettingsTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
 def test_empty_errors_and_two_task_details_keep_bound_reserve(self):
  window=composition(self);window.tool_updates.check=lambda *args,**kwargs:None
  first=synthetic_task();window.tool_updates.abbyy_tasks=(first,replace(first,name='Zweite Aufgabe'))
  with patch('document_search.diagnostics.recent_errors',return_value=()):
   dialog=SettingsDialog(window.config,window);self.addCleanup(dialog.close);dialog.tabs.set_page('diagnosis');dialog.show();apply_theme(dialog);self.app.processEvents();dialog.refresh_diagnosis()
   self.assertTrue(dialog.errors_table.isHidden());self.assertEqual(dialog.errors_empty.text(),'Keine Fehler in den letzten 7 Tagen.')
   # Auftrag 45 P5: „Diagnose teilen“ teilt auch den Zustand und bleibt ohne Fehler bedienbar.
   share=dialog.findChild(QPushButton,'diagnosisShareButton')
   self.assertIsNotNone(share);self.assertTrue(share.isEnabled());self.assertFalse(dialog.diagnosis_share_full.isChecked())
   dialog.tabs.set_page('processing');tasks=dialog.processing_tasks
   self.assertEqual([row.label for row in tasks.form.visible_rows],['Eingang','Ausgabe','Zeitplan','Unterordner','Aufteilung','Format','Ausgabename','OCR-Sprachen','Bildkompression','Kontingent','Gelesen'])
   self.assertEqual(tasks.table.item(0,2).checkState(),Qt.CheckState.Checked);self.assertEqual(tasks.table.item(1,2).checkState(),Qt.CheckState.Unchecked)
   self.assertEqual(tasks.table.item(1,2).toolTip(),'Als Standard verwenden')
   tasks.clicked(1,2);self.app.processEvents();dialog.abbyy_page_reserve.setValue(4000);tasks.show_task(0);self.app.processEvents()
   self.assertEqual(dialog.abbyy_page_reserve.value(),4000);self.assertTrue(dialog.abbyy_page_reserve.isVisibleTo(dialog))
   self.assertEqual(dialog.external_ocr_result_directory.placeholderText(),'Wie Übergabeordner')
   nav=dialog.tabs.navigation;self.assertGreaterEqual(nav.sizeHintForRow(0),nav.fontMetrics().lineSpacing()+14)
