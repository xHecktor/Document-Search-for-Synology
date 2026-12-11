import tempfile
import threading
from pathlib import Path
import unittest
from unittest.mock import Mock,patch
from PySide6.QtWidgets import QApplication,QPushButton,QLabel
from PySide6.QtTest import QTest
from document_search.ui.main.connection import ConnectionController,ConnectionControls
from document_search.ui.main.runtime import Runtime
from document_search.config.settings import Config
from document_search.errors import AuthenticationError
from tests.main_parts_fixture import composition

class SettingsTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
 def test_settings_open_clean_and_have_no_appearance_or_manual_connection_check(self):
  from document_search.ui.dialogs import SettingsDialog
  from document_search.ui.theme import Section
  w=composition(self);dialog=SettingsDialog(w.config,w);dialog.show();self.addCleanup(dialog.close);self.app.processEvents()
  self.assertNotIn('Darstellung',[dialog.tabs.tabText(i) for i in range(dialog.tabs.count())])
  self.assertEqual(dialog.changed_notice.text(),'Keine ungespeicherten Änderungen.');self.assertFalse(dialog.save_button.isEnabled())
  dialog.tabs.set_page('connection');self.app.processEvents()
  captions=[b.text() for b in dialog.findChildren(QPushButton) if b.isVisible()]
  self.assertNotIn('Verbindung prüfen',captions)
  self.assertEqual([section.title for section in dialog.credentials.findChildren(Section)],['Anmeldung merken','Verwaiste Anmeldungen'])
  self.assertEqual(set(dialog.credentials.states),{'Passwort','Gerätevertrauen','Sitzung'})
  probe=Mock()
  with patch.object(w._runtime,'service_factory',probe):
   dialog.url.setText('https://changed.example.invalid')
   for _ in range(100):
    if probe.return_value.check_connection.called:break
    QTest.qWait(20)
   probe.assert_called_once()
   self.assertEqual(probe.call_args.args[0].dsm_url,'https://changed.example.invalid')
   probe.return_value.check_connection.assert_called_once()
  dialog.tabs.set_page('diagnosis');self.app.processEvents()
  page=dialog.tabs.widget(dialog.tabs.currentIndex()).widget()
  sections=page.findChildren(__import__('document_search.ui.kit',fromlist=['Section']).Section)
  self.assertEqual([s.title_label.text() for s in sections if s.parentWidget() is page],['Zustand','Protokolle','Entwicklung'])
  logs=next(s for s in sections if s.title_label.text()=='Protokolle')
  errors=next(s for s in sections if s.title_label.text()=='Letzte Fehler')
  from PySide6.QtCore import QPoint
  self.assertTrue(logs.isAncestorOf(errors));self.assertLess(errors.mapTo(logs,QPoint()).y(),dialog.logging_enabled.mapTo(logs,QPoint()).y())
  self.assertFalse(any(b.property('primary') for b in page.findChildren(QPushButton)))
 def test_otp_is_requested_after_dsm_403_and_404_stops_login(self):
  from PySide6.QtWidgets import QWidget,QToolButton
  parent=QWidget();self.addCleanup(parent.close);service=Mock()
  service.login.side_effect=[AuthenticationError(403),AuthenticationError(404)]
  controller=ConnectionController(Runtime(Config(two_factor=False),None,service,None),ConnectionControls(QToolButton(),(),parent))
  controller.otp_requested.disconnect();challenges=[]
  def answer(challenge):challenges.append(challenge);challenge.code='123456';challenge.done.set()
  controller.otp_requested.connect(answer)
  with self.assertRaises(AuthenticationError) as error:
   controller.login_automatically(service,'synthetic',threading.Event(),True,True)
  self.assertEqual(error.exception.code,404)
  self.assertEqual([call.args[1] for call in service.login.call_args_list],[None,'123456'])
  self.assertEqual(len(challenges),1)
 def test_optional_dictionary_and_shared_app_details(self):
  from document_search.ui.dialogs import SettingsDialog
  w=composition(self);dialog=SettingsDialog(w.config,w);self.addCleanup(dialog.close);dialog.show();dialog.tabs.set_page('programs');self.app.processEvents()
  table=dialog.extra_components
  self.assertIn('dictionary',table.keys)
  for key in ('synology','tesseract','dictionary'):
   table.table.setCurrentCell(table.keys.index(key),0);self.app.processEvents()
   self.assertTrue(table.details.isVisible());self.assertTrue(table.primary_action.isVisible())
   self.assertIn('Version',table.details.values);self.assertIn('Pfad',table.details.values)
  table.table.setCurrentCell(table.keys.index('tesseract'),0)
  self.assertIn('Versionshinweise beim Hersteller',table.change_text.toPlainText())
 def test_dictionary_download_is_single_flight_and_error_is_visible_in_programs(self):
  from document_search.ui.dialogs import SettingsDialog
  w=composition(self);flow=w.search_flow_part;dictionary=w._runtime.dictionary
  dialog=SettingsDialog(w.config,w);self.addCleanup(dialog.close);dialog.tabs.set_page('programs');dialog.show()
  table=dialog.extra_components;table.table.setCurrentCell(table.keys.index('dictionary'),0)
  with patch.object(flow.related,'related_task') as start:
   flow.download_dictionary();flow.download_dictionary();start.assert_called_once()
   table.refresh();self.assertFalse(table.primary_action.isEnabled());self.assertEqual(dictionary.state(),'Wird geprüft')
  flow.failed(0,'dictionary_download','Synthetischer Downloadfehler',False)
  table.refresh();self.assertEqual(dictionary.state(),'Fehler');self.assertTrue(table.primary_action.isEnabled())
  self.assertIn('Synthetischer Downloadfehler',table.details.text())
