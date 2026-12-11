import unittest
from dataclasses import replace
from PySide6.QtWidgets import QApplication,QFormLayout
from shiboken6 import delete
from document_search.config.settings import Config
from document_search.ui.dialogs import SettingsDialog
from document_search.ui.kit import Form,Section
from document_search.ui.settings_diagnosis import friendly_error
from document_search.external_tools import ToolInfo
from document_search.ui.theme import component_state

class PolishTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
 def test_repeated_form_transfer_preserves_values_and_destruction(self):
  for _ in range(5):
   dialog=SettingsDialog(Config());dialog.show();self.app.processEvents();dialog.history_limit.setValue(314);self.assertEqual(dialog.collect_values()['history_limit'],314)
   self.assertTrue(dialog.tabs.findChildren(Form))
   for form in dialog.tabs.findChildren(QFormLayout):self.assertEqual(form.rowCount(),0)
   dialog.close();self.app.processEvents();delete(dialog)
 def test_program_update_and_missing_states_share_one_source(self):
  ready=ToolInfo('libreoffice',True,'25.2','synthetic.exe',functional=True,status='Bereit',available='25.8')
  self.assertEqual(component_state(ready),('warning','Update verfügbar'));self.assertEqual(component_state(replace(ready,installed=False)),('error','Fehlt'));self.assertEqual(component_state(ToolInfo('ghostscript',True)),('neutral','Nicht geprüft'))
 def test_diagnosis_never_exposes_technical_event_or_exception(self):
  row=friendly_error(('12:00','tool_install','ConfigurationError'));self.assertEqual(row[1],'Programme');self.assertNotIn('ConfigurationError',row[2]);self.assertNotIn('tool_install',row[2]);self.assertEqual(friendly_error(('12:00','unknown_internal','Traceback'))[2],'Unerwarteter Fehler (Protokoll öffnen)')

if __name__=='__main__':unittest.main()
