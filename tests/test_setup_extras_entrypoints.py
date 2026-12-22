from PySide6.QtCore import Qt
"""Installer wiring, startup isolation and settings share the existing backends."""
from dataclasses import replace
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock,patch
from PySide6.QtCore import QRect
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication,QMessageBox,QLabel
from document_search.ui.message_dialog import MessageBox as QMessageBox
from document_search.external_tools import ToolInfo
from document_search.ui.dialogs import SettingsDialog
from document_search.ui.setup_assistant import SetupAssistant
from tests import test_ui as fixture

ROOT=Path(__file__).resolve().parents[1]


class InstallerWiringTests(unittest.TestCase):
    def test_installer_only_offers_core_shortcut_and_normal_start(self):
        source=(ROOT/'packaging/installer.iss').read_text(encoding='utf-8-sig')
        self.assertIn('UsePreviousTasks=no',source)
        self.assertIn('PrivilegesRequiredOverridesAllowed=dialog',source)
        tasks=source.split('[Tasks]',1)[1].split('[Files]',1)[0]
        self.assertEqual([line.split(';')[0] for line in tasks.splitlines() if line.startswith('Name:')],['Name: desktopicon'])
        self.assertNotIn('extra_',tasks);self.assertNotIn('--setup-extras',source)
        for name in ('ExtrasInfoPage','ExtraArguments','HasExtras','NoExtras','Optionale Zusatzprogramme'):
            self.assertNotIn(name,source)
        runs=source.split('[Run]',1)[1].split('[Code]',1)[0]
        self.assertEqual(runs.count('Filename:'),1)
        self.assertIn('Description: {cm:LaunchApplication};',runs)
        messages = source.split('[CustomMessages]', 1)[1].split('[Tasks]', 1)[0].splitlines()
        self.assertIn('german.LaunchApplication=Document Search for Synology starten', messages)
        self.assertIn('english.LaunchApplication=Launch Document Search for Synology', messages)
        self.assertIn('nowait postinstall skipifsilent',runs)
        self.assertNotIn('winget.exe',source);self.assertNotIn('uv.exe',source)
        self.assertNotIn('[UninstallRun]',source)
        cleanup=source.split('[UninstallDelete]',1)[1].split('\n[',1)[0]
        entries=[line.strip() for line in cleanup.splitlines() if line.strip() and not line.lstrip().startswith(';')]
        self.assertEqual(entries,['Type: files; Name: \"{app}\\installation.json\"'])
        files=source.split('[Files]',1)[1].split('[InstallDelete]',1)[0]
        self.assertEqual(files.count('Source:'),1)


class SetupEntryUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    wait=fixture.UiTests.wait
    def setUp(self):fixture.UiTests.setUp(self)
    def tearDown(self):
        self.window.tool_updates.cancel();self.wait(lambda:not self.window.tool_updates.busy)
        fixture.UiTests.tearDown(self)

    def test_settings_rubric_includes_app_and_readonly_refresh_is_not_an_edit(self):
        w=self.window;dialog=SettingsDialog(w.config,w)
        self.assertIn('Programs and updates',[dialog.tabs.tabText(i) for i in range(dialog.tabs.count())])
        self.assertEqual(dialog.extra_components.keys,['group:programs','synology','libreoffice','tesseract','ocrmypdf','paddleocr','ghostscript','abbyy','group:dictionaries','dictionary','office-dictionaries','hunspell','wordlists'])
        self.assertEqual(dialog.changed_notice.text(),'No unsaved changes.')
        w.tool_updates.states['libreoffice']=ToolInfo('libreoffice',True,'25.2.0',source='WinGet-Zuordnung',status='Aktuell',validated=True)
        w.tool_updates.changed.emit();self.app.processEvents()
        self.assertEqual(dialog.extra_components.table.item(dialog.extra_components.keys.index('libreoffice'),1).text(),'25.2.0')
        self.assertEqual(dialog.changed_notice.text(),'No unsaved changes.')
        self.assertEqual(dialog.collect(),w.config)
        dialog.close()

    def test_unsaved_settings_are_preserved_before_an_install_action(self):
        w=self.window;dialog=SettingsDialog(w.config,w);dialog.office.setText('synthetic-unsaved-program')
        with patch('document_search.ui.message_dialog.MessageDialog.exec',return_value=0) as prompt:
            dialog.setup_extra('tesseract')
        prompt.assert_called_once();self.assertFalse(hasattr(dialog,'requested_tool'))
        self.assertEqual(dialog.office.text(),'synthetic-unsaved-program');self.assertFalse(w.tool_updates.busy)
        dialog.close()

    def test_saved_settings_forward_exact_component_selection_without_a_second_backend(self):
        w=self.window;dialog=SettingsDialog(w.config,w)
        with patch.object(w.tool_updates,'request') as request:
            dialog.setup_extra('tesseract')
            request.assert_called_once_with('tesseract')
        self.assertFalse(w.tool_updates.busy)
        self.assertEqual(w.config.tesseract_executable,'')
        dialog.close()

    def test_legacy_setup_opens_program_step_with_readonly_selection(self):
        w=self.window
        with patch.object(w.tool_updates,'request') as request:
            dialog=w.open_setup_extras(('libreoffice','tesseract'))
            self.assertIsInstance(dialog,SetupAssistant)
            self.assertEqual(dialog.stack.currentIndex(),3)
            self.assertTrue(dialog.boxes['libreoffice'].isChecked())
            self.assertTrue(dialog.boxes['tesseract'].isChecked())
            request.assert_not_called();dialog.close()

    def test_setup_cli_disables_session_and_does_not_start_any_installation(self):
        import main
        window=Mock()
        with tempfile.TemporaryDirectory() as folder:
            args=['main.py','--settings',str(Path(folder)/'settings.json'),'--setup-extras=ocrmypdf,tesseract']
            with patch('sys.argv',args),patch.object(main,'QApplication',return_value=self.app),patch.object(main,'MainWindow',return_value=window) as ctor,patch.object(QApplication,'exec',return_value=0):
                self.assertEqual(main.main(),0)
        self.assertFalse(ctor.call_args.kwargs['check_session_on_start'])
        self.assertFalse(ctor.call_args.kwargs['auto_check_updates'])
        window.open_setup_extras.assert_called_once_with(('tesseract','ocrmypdf'))
        window.show.assert_called_once()

    def test_setup_cli_cannot_be_mixed_with_automated_test_or_demo(self):
        import main
        with patch('sys.argv',['main.py','--demo','--setup-extras=libreoffice']),patch('sys.stderr',new_callable=io.StringIO),patch.object(main,'MainWindow') as ctor:
            with self.assertRaises(SystemExit) as exit_:main.main()
        self.assertEqual(exit_.exception.code,2);ctor.assert_not_called()

class ContinueSettingsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def test_save_applies_connection_before_program_action_and_discard_keeps_it(self):
        from tests.main_parts_fixture import composition
        from document_search.ui.message_dialog import StandardButton
        for choice in (StandardButton.Save,StandardButton.Discard):
            with self.subTest(choice=choice):
                owner=composition(self);original=owner.config;dialog=owner.prepare_settings();self.addCleanup(dialog.close)
                dialog.url.setText('https://changed.example.invalid');dialog.connection_timer.stop()
                def choose(prompt):prompt.chosen=choice;return 1
                with patch('document_search.ui.message_dialog.MessageDialog.exec',new=choose),patch.object(owner.tool_updates,'request') as request,patch.object(owner,'open_update_dialog'),patch.object(owner._runtime,'service_factory',return_value=owner.service) as factory:
                    dialog.setup_extra('libreoffice');request.assert_not_called()
                    owner.finish_settings(dialog,dialog.result());request.assert_called_once_with('libreoffice')
                    if choice==StandardButton.Save:
                        self.assertEqual(owner.config.dsm_url,'https://changed.example.invalid');factory.assert_called_once()
                        self.assertEqual(owner.settings_store.load().dsm_url,'https://changed.example.invalid')
                    else:self.assertEqual(owner.config,original);factory.assert_not_called()
    def test_failed_save_does_not_start_program_action(self):
        from tests.main_parts_fixture import composition
        from document_search.ui.message_dialog import StandardButton
        owner=composition(self);dialog=owner.prepare_settings();self.addCleanup(dialog.close)
        dialog.url.setText('https://changed.example.invalid');dialog.connection_timer.stop()
        def choose(prompt):prompt.chosen=StandardButton.Save;return 1
        with patch('document_search.ui.message_dialog.MessageDialog.exec',new=choose),patch.object(owner.settings_store,'save',side_effect=OSError('synthetic failure')),patch.object(owner.tool_updates,'request') as request:
            dialog.setup_extra('tesseract');owner.finish_settings(dialog,dialog.result());request.assert_not_called()
        self.assertIn('Could not save settings',owner.status.text())
