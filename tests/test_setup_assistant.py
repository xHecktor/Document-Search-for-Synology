"""Assistant transitions use real services with synthetic DSM transport."""
from dataclasses import replace
import unittest
from unittest.mock import patch
from PySide6.QtCore import Qt
from tests import test_ui as fixture
from document_search.ui.setup_assistant import SetupAssistant
from document_search.config.settings import Config
from document_search.drive.share_probe import ShareProbe


class SetupAssistantTests(unittest.TestCase):
    setUpClass=classmethod(fixture.UiTests.setUpClass.__func__)
    wait=fixture.UiTests.wait

    def setUp(self):
        fixture.UiTests.setUp(self)
        self.window.service_factory=lambda config:self.service
        self.dialog=None
        # These scenarios use synthetic mappings and exercise the assistant's
        # transitions. A real Windows path probe can outlive their teardown.
        probe = patch('document_search.ui.storage_controller.probe_share',
                      return_value=ShareProbe('ready', 'C:'))
        probe.start()
        self.addCleanup(probe.stop)

    def tearDown(self):
        if self.dialog:
            self.dialog.inspect_only=True;self.dialog.close()
        fixture.UiTests.tearDown(self)

    def open(self,**kwargs):
        self.dialog=SetupAssistant(self.window,**kwargs);self.dialog.show();return self.dialog

    def test_connection_and_login_gate_navigation_with_fake_transport(self):
        self.service.vault().invalidate_session()
        dialog=self.open();dialog.url.setText('https://synthetic.example.invalid/')
        self.assertFalse(dialog.next_button.isEnabled());dialog.next();self.assertEqual(dialog.stack.currentIndex(),0)
        self.assertFalse(dialog.navigation.item(2).flags()&Qt.ItemFlag.ItemIsEnabled)
        self.transport.responses=[dict(success=True,data={'SYNO.API.Auth':dict(minVersion=1,maxVersion=7),'SYNO.Finder.FileIndexing.Search':dict(minVersion=1,maxVersion=2)})]
        dialog.check_connection();self.wait(lambda:dialog.pending is None)
        self.assertTrue(dialog.next_button.isEnabled());dialog.next()
        self.assertEqual(dialog.stack.currentIndex(),1);self.assertFalse(dialog.next_button.isEnabled())
        self.transport.responses=[dict(success=True,data=dict(sid='synthetic-session'))]
        dialog.credentials.password.setText('synthetic-password');dialog.login();self.wait(lambda:dialog.pending is None)
        self.assertTrue(dialog.logged_in);self.assertEqual(dialog.credentials.password.text(),'')
        with patch.object(dialog.storage_page,'opened'):
            dialog.next()
        self.assertEqual(dialog.stack.currentIndex(),2)
        dialog.close();self.dialog=None
        reopened=self.open()
        self.assertEqual(reopened.url.text(),'https://synthetic.example.invalid')
        self.assertEqual(reopened.username.text(),'tester');self.assertEqual(reopened.completed_steps,{0,1,4})
        self.assertEqual(self.window.settings_store.load().dsm_url,'https://synthetic.example.invalid')

    def test_two_factor_code_is_requested_only_after_dsm_and_never_saved(self):
        config = self.window.config
        self.window.layout_settings.setValue('setup/checked_identity', [config.dsm_url, config.username])
        dialog=self.open();dialog.go_to(1,force=True)
        self.assertFalse(dialog.credentials.otp.isVisible())
        self.transport.responses=[dict(success=False,error=dict(code=403)),dict(success=True,data=dict(sid='synthetic-session'))]
        dialog.credentials.password.setText('synthetic-password');dialog.login()
        self.wait(lambda:dialog.challenge is not None)
        self.assertTrue(dialog.credentials.otp.isVisible());self.assertFalse(dialog.next_button.isEnabled())
        dialog.credentials.otp.setText('123456');dialog.login();self.wait(lambda:dialog.pending is None)
        self.assertTrue(dialog.logged_in);self.assertFalse(dialog.credentials.otp.text())
        self.assertNotIn('123456',self.window.settings_store.path.read_text(encoding='utf-8'))

    def test_program_selection_never_requests_installation_before_finish(self):
        with patch.object(self.window.tool_updates,'request') as request,patch.object(self.window.tool_updates,'check_all') as check:
            dialog=self.open(selected=('libreoffice','tesseract'),step=3)
            self.assertEqual(dialog.stack.currentIndex(),3)
            self.assertTrue(dialog.boxes['libreoffice'].isChecked());self.assertTrue(dialog.boxes['tesseract'].isChecked())
            dialog.next();self.assertEqual(dialog.stack.currentIndex(),4)
            request.assert_not_called();check.assert_not_called()
            from document_search.ui.setup_programs import SetupPrograms
            self.window.setup_programs=SetupPrograms(self.window)
            with patch.object(self.window.setup_programs,'start') as start:
                dialog.next();self.app.processEvents();start.assert_called_once()
            self.assertEqual(self.window.setup_programs.selected,{'libreoffice','tesseract'})

    def test_storage_and_program_checks_follow_the_current_state(self):
        from document_search.external_tools import ToolInfo
        from document_search.ui.setup_assistant import STEP_STATE_ROLE

        dialog = self.open(selected=('ghostscript',), step=3, inspect_only=True)
        state = lambda index: dialog.navigation.item(index).data(STEP_STATE_ROLE)
        self.assertEqual(state(2), 'offen')
        self.assertEqual(state(3), 'offen')
        self.window.tool_updates.states['ghostscript'] = ToolInfo('ghostscript', True, status='Vorhanden')
        self.window.tool_updates.changed.emit()
        self.assertEqual(state(3), 'fertig')
        self.assertTrue(dialog.boxes['ghostscript'].isHidden())
        self.assertFalse(dialog.boxes['ghostscript'].isChecked())
        self.window.tool_updates.states['ghostscript'] = ToolInfo('ghostscript', True, status='Fehler')
        self.window.tool_updates.changed.emit()
        self.assertEqual(state(3), 'warnung')

        storage = dialog.storage_page
        path = str(self.window.settings_store.path.parent / 'Synthetisch')
        storage.add_mapping('/Synthetisch', path, 'Lokal')
        storage.mapping_checked('/Synthetisch', path, True)
        self.assertEqual(state(2), 'fertig')
        storage.mapping_checked('/Synthetisch', path, False)
        self.assertEqual(state(2), 'warnung')

    def test_close_preserves_storage_and_reopen_uses_shared_table(self):
        dialog=self.open(step=2);dialog.storage_page.add_mapping('/Synthetic',r'C:\Synthetic','Lokal')
        dialog.close();self.dialog=None
        reopened=self.open(step=2)
        self.assertEqual(reopened.storage_page.mapping_root(0),r'C:\Synthetic')
        self.assertEqual(reopened.storage_page.mappings.rowCount(),1)

    def test_empty_connection_can_close_and_reopen_without_unlocking_next(self):
        self.window.config=Config.from_settings({});self.service.config=self.window.config
        dialog=self.open();self.assertFalse(dialog.next_button.isEnabled());self.assertTrue(dialog.close())

    def test_inspection_closes_without_settings_or_provider_calls(self):
        with patch.object(self.window.settings_store,'save') as save,patch.object(self.window.tool_updates,'request') as request:
            dialog=self.open(step=3,inspect_only=True);dialog.close();save.assert_not_called();request.assert_not_called()

    def test_all_testlauf_steps_are_read_only_and_mask_password(self):
        from document_search.testlauf_setup import setup_data
        from document_search.testlauf import validate_plan
        for index in range(1,6):
            validate_plan(dict(version=1,schritte=[dict(aktion='oberflaeche',bereich='einrichtungshilfe',schritt=index)]))
            with patch.object(self.window.settings_store,'save') as save,patch.object(self.window.tool_updates,'request') as request:
                dialog=self.window.open_setup_assistant(step=index-1,inspect_only=True);self.dialog=dialog
                dialog.credentials.password.setText('synthetic-secret');self.app.processEvents()
                values=setup_data(dialog)
                self.assertEqual(values['schritt'],index)
                self.assertNotIn('synthetic-secret',str(values));self.assertEqual(len(values['schritte']),5)
                if index==4:self.assertEqual(len(values['programme']),5)
                dialog.close();save.assert_not_called();request.assert_not_called()

    def test_testlauf_rejects_invalid_step_and_cross_area_parameters(self):
        from document_search.testlauf import validate_plan
        from document_search.errors import ConfigurationError
        for value in (None,0,6,True,'2'):
            with self.subTest(value=value),self.assertRaises(ConfigurationError):
                validate_plan(dict(version=1,schritte=[dict(aktion='oberflaeche',bereich='einrichtungshilfe',schritt=value)]))
        with self.assertRaises(ConfigurationError):
            validate_plan(dict(version=1,schritte=[dict(aktion='oberflaeche',bereich='suchhilfe',schritt=1)]))

    def test_old_installer_selection_is_retained_when_connection_missing(self):
        self.window.config=Config.from_settings({});self.service.config=self.window.config
        self.dialog=self.window.open_setup_extras(('libreoffice','tesseract'))
        self.assertEqual(self.dialog.stack.currentIndex(),0)
        self.assertTrue(self.dialog.boxes['libreoffice'].isChecked());self.assertTrue(self.dialog.boxes['tesseract'].isChecked())

    def test_startup_without_address_only_opens_assistant_and_demo_does_not(self):
        from document_search.ui.main_window import MainWindow
        from tests.fakes import FakeToolCatalog
        for configured,demo in ((False,False),(True,False),(False,True)):
            with self.subTest(configured=configured,demo=demo):
                config=self.config if configured else Config.from_settings({})
                other=MainWindow(config,self.window.settings_store,service=self.service,demo=demo,
                                 tool_catalog=FakeToolCatalog(),check_session_on_start=True)
                with patch.object(other,'open_setup_assistant') as opened,patch.object(other,'start') as start:
                    self.app.processEvents()
                    self.assertEqual(opened.call_count,int(not configured and not demo))
                    self.assertEqual(start.call_count,int(configured and not demo))
                other.close();self.wait(lambda:other.closing and not other.isVisible())

    def test_help_menu_opens_assistant(self):
        menu=self.window.application_menus[-1]
        action=next(action for action in menu.actions() if action.text()=='Einrichtungshilfe …')
        # The menu shares the production public method used by the testlauf.
        action.trigger();self.dialog=self.window.setup_assistant
        self.assertTrue(self.dialog.isVisible())

    def test_close_keeps_incomplete_address_as_draft_without_unlocking_steps(self):
        self.window.config=Config.from_settings({});self.service.config=self.window.config
        dialog=self.open();dialog.url.setText('https://');dialog.username.setText('synthetic-user')
        self.assertTrue(dialog.close());self.dialog=None
        reopened=self.open()
        self.assertEqual(reopened.url.text(),'https://');self.assertEqual(reopened.username.text(),'synthetic-user')
        self.assertFalse(reopened.next_button.isEnabled())
        self.assertFalse(self.window.config.dsm_url)

    def test_demo_help_can_be_opened_without_a_credential_store(self):
        from document_search.ui.demo import DemoService
        self.window.service=DemoService(self.config)
        self.dialog=self.open(inspect_only=True)
        self.assertTrue(self.dialog.isVisible())

    def test_ghostscript_delegates_to_existing_tool_controller_only_when_started(self):
        from document_search.ui.setup_programs import SetupPrograms
        from document_search.external_tools import ToolInfo
        controller=self.window.tool_updates
        controller.states['ghostscript']=ToolInfo('ghostscript',False,status='Fehlt',action='Einrichten')
        runner=SetupPrograms(self.window);runner.selected={'ghostscript'}
        with patch.object(controller,'request') as request:
            request.assert_not_called();runner.start();request.assert_called_once_with('ghostscript');runner.stop()
        controller.states['ghostscript']=ToolInfo('ghostscript',True,validated=True,status='Vorhanden',action='Aktualisieren')
        with patch.object(controller,'request') as request:
            runner.start();request.assert_not_called();self.assertFalse(runner.running)

    def test_closing_main_window_preserves_storage_edits(self):
        dialog=self.open(step=2);dialog.storage_page.add_mapping('/Synthetic',r'C:\Synthetic','Lokal')
        self.window.closing=True
        try:
            dialog.close()
            self.assertEqual(self.window.settings_store.load().local_mappings[0].share_prefix,'/Synthetic')
        finally:self.window.closing=False
