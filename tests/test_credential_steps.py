"""Removing saved sign-ins signs out every session on its own NAS."""
import unittest
from unittest.mock import Mock, patch

from PySide6.QtWidgets import QApplication

from document_search.auth.credential_metadata import CredentialMetadata, namespace
from document_search.ui.credential_panel import CredentialPanel
from document_search.ui.dialogs import SettingsDialog
from document_search.ui.message_dialog import MessageBox
from tests import test_ui as fixture

OTHER = ('https://other.example', 'other')


class CredentialStepTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    setUp = fixture.UiTests.setUp
    tearDown = fixture.UiTests.tearDown
    wait = fixture.UiTests.wait

    def entry(self, account, kind, **values):
        return CredentialMetadata(namespace(*account) + '/' + kind, 1, kind, *account, mapped=True, **values)

    def panel(self, *entries):
        window = self.window
        self.backend = Mock()
        self.backend.enumerate.return_value = entries
        with patch.object(CredentialPanel, 'reload'):
            dialog = SettingsDialog(window.config, window)
            dialog.tabs.set_page('connection')
        self.addCleanup(dialog.close)
        panel = dialog.credentials
        panel.factory = lambda: self.backend
        dialog.show()
        self.wait(lambda: panel.loaded and panel.active is None)
        return panel

    def test_removing_everything_signs_out_each_account(self):
        window = self.window
        current = (window.config.dsm_url, window.config.username)
        panel = self.panel(self.entry(current, 'session'), self.entry(current, 'device'), self.entry(OTHER, 'session'))
        with patch.object(MessageBox, 'question', return_value=MessageBox.StandardButton.Yes), \
                patch.object(window, 'cancel_search') as cancel, patch.object(window, 'set_connection_status') as status, \
                patch.object(window.service, 'logout') as logout, \
                patch('document_search.search.service.DocumentService') as service:
            panel.remove(True)
            self.wait(lambda: panel.active is None)
        cancel.assert_called_once_with()
        status.assert_called_once_with('logged_out')
        logout.assert_called_once_with()
        config, = service.call_args.args
        self.assertEqual((config.dsm_url, config.username), OTHER)
        service.return_value.logout.assert_called_once_with()
        service.return_value.close.assert_called_once_with()
        self.assertEqual(self.backend.delete.call_count, 3)

    def test_removing_the_session_of_this_account_needs_no_question(self):
        current = (self.window.config.dsm_url, self.window.config.username)
        panel = self.panel(self.entry(current, 'session'), self.entry(OTHER, 'session'))
        with patch.object(MessageBox, 'question') as question, patch.object(self.window.service, 'logout') as logout:
            panel.remove(False, 'session')
            self.wait(lambda: panel.active is None)
        question.assert_not_called()
        logout.assert_called_once_with()
        self.backend.delete.assert_called_once()

    def test_list_of_other_sign_ins(self):
        current = (self.window.config.dsm_url, self.window.config.username)
        panel = self.panel(self.entry(current, 'device'), self.entry(OTHER, 'session', created='no date'), self.entry(OTHER, 'password'),
                           CredentialMetadata('SynologyDocumentSearch/GitHub/token', 1, 'github_token'))
        table = panel.other_table
        self.assertEqual([[table.item(row, column).text() for column in range(6)] for row in range(table.rowCount())], [
            [*OTHER, 'Session', 'Unknown', 'Use', 'Remove'],
            [*OTHER, 'Password', 'Unknown', 'Use', 'Remove']])
        with patch.object(MessageBox, 'question', return_value=MessageBox.StandardButton.Yes), \
                patch('document_search.search.service.DocumentService') as service:
            panel.other_action(0, 5)
            self.wait(lambda: panel.active is None)
        service.return_value.logout.assert_called_once_with()
        service.return_value.close.assert_called_once_with()


if __name__ == '__main__':
    unittest.main()
