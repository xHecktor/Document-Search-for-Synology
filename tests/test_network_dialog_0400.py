import unittest
from unittest.mock import patch
from PySide6.QtWidgets import QApplication
from document_search.config.settings import Config
from document_search.ui.dialogs import SettingsDialog
from document_search.ui.network_shares_dialog import NetworkSharesDialog
from document_search.drive.windows_shares import Connection
from tests.test_windows_shares_0400 import FakeWindows
from document_search.ui.message_dialog import MessageDialog,StandardButton
class DialogWindows(FakeWindows):
    def free_letters(self):return ('Y:','X:')
class NetworkDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def dialog(self):
        settings=SettingsDialog(Config(dsm_url='https://nas.invalid',username='synthetic'));self.addCleanup(settings.close)
        settings.tabs.set_page('storage');backend=DialogWindows();dialog=NetworkSharesDialog(settings,prefix='/music',backend=backend);self.addCleanup(dialog.close)
        return settings,backend,dialog
    def test_letter_default_and_explicit_replacement(self):
        settings,backend,dialog=self.dialog()
        self.assertFalse(dialog.use_app.isChecked());self.assertFalse(dialog.connect_button.isEnabled())
        dialog.present((),None,{'Z:':'Gemerkte Verbindung'})
        self.assertEqual(dialog.letter.currentData(),'Y:')
        dialog.connect_share();self.assertEqual(backend.calls[-1],('connect',r'\\nas.invalid\music','Y:'))
        self.assertEqual(settings.mappings.rowCount(),0)
        settings.add_mapping('/music',r'\\nas.invalid\music\keep','SMB')
        dialog.confirm=lambda *args:(False,False);dialog.use_app.setChecked(True)
        self.assertEqual(settings.mapping_root(0),r'\\nas.invalid\music\keep')
    def test_disconnect_and_remove_affected_mapping_are_separate_choices(self):
        settings,backend,dialog=self.dialog();settings.add_mapping('/music',r'\\nas.invalid\music','SMB');dialog.present(backend.rows,None)
        dialog.confirm=lambda *args:(False,False);dialog.disconnect_selected();self.assertFalse(backend.calls)
        dialog.confirm=lambda *args:(True,False);dialog.disconnect_selected();self.assertEqual(settings.mappings.rowCount(),1)
        dialog.present(backend.rows,None);dialog.confirm=lambda *args:(True,True);dialog.disconnect_selected();self.assertEqual(settings.mappings.rowCount(),0)
    def test_preselected_share_survives_inventory_of_another_share(self):
        settings,backend,dialog=self.dialog()
        dialog.present((Connection(r'\\nas.invalid\home','Z:'),),None)
        self.assertEqual(dialog.prefix(),'/music');self.assertFalse(dialog.disconnect_button.isEnabled())

    def test_stale_rows_for_another_address_cannot_be_disconnected(self):
        settings,backend,dialog=self.dialog();dialog.present(backend.rows,None)
        dialog.address.setCurrentText('other.invalid');dialog.confirm=lambda *args:(True,True)
        dialog.disconnect_selected();self.assertFalse(backend.calls)

    def test_message_checkbox_starts_unchecked_and_returns_state(self):
        dialog=MessageDialog(None,'Synthetische Rückfrage','Synthetischer Hinweis',StandardButton.Yes|StandardButton.Cancel,checkbox_text='Optional')
        self.addCleanup(dialog.close);self.assertFalse(dialog.checkbox_checked());dialog.checkbox.setChecked(True);self.assertTrue(dialog.checkbox_checked())
    def test_drive_annotation_keeps_saved_target_as_unc(self):
        from document_search.drive.share_probe import ShareProbe
        settings,backend,dialog=self.dialog();settings.add_mapping('/music',r'\\nas.invalid\music','SMB')
        settings.mapping_checked('/music',r'\\nas.invalid\music',ShareProbe('ready','Z:'))
        self.assertEqual(settings.mappings.item(0,1).text(),r'\\nas.invalid\music (Z:)')
        self.assertEqual(settings.collect_values()['smb_mappings'][0]['windows_root'],r'\\nas.invalid\music')
    def test_storage_removal_confirmation_keeps_or_disconnects_windows_explicitly(self):
        from document_search.ui.message_dialog import StandardButton
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QDialog
        class Answer:
            chosen=StandardButton.Yes
            def exec(self):return QDialog.DialogCode.Accepted
            def checkbox_checked(self):return self.checked
        for checked in (False,True):
            settings,backend,dialog=self.dialog();settings.add_mapping('/music',r'\\nas.invalid\music','SMB');settings.mappings.setCurrentCell(0,0)
            answer=Answer();answer.checked=checked
            with patch('document_search.ui.message_dialog.MessageDialog',return_value=answer),patch('document_search.drive.windows_shares.WindowsShares',return_value=backend):settings.remove_mapping()
            self.assertEqual(settings.mappings.rowCount(),0)
            self.assertEqual(bool(backend.calls),checked)
        settings,backend,dialog=self.dialog();settings.add_mapping('/music',r'\\nas.invalid\music','SMB');settings.add_mapping('/music/sub',r'\\nas.invalid\music\sub','SMB');settings.mappings.setCurrentCell(0,0)
        answer=Answer();answer.checked=False
        with patch('document_search.ui.message_dialog.MessageDialog',return_value=answer) as prompt,patch('document_search.drive.windows_shares.WindowsShares',return_value=backend):settings.remove_mapping()
        self.assertEqual(prompt.call_args.kwargs['checkbox_text'],'');self.assertFalse(backend.calls)
        settings.add_mapping('/photo',r'\\nas.invalid\photo','SMB');row=settings.mappings.rowCount()-1;settings.mappings.item(row,0).setData(Qt.ItemDataRole.UserRole,'detected');settings.mappings.setCurrentCell(row,0)
        with patch('document_search.ui.message_dialog.MessageDialog',return_value=answer):settings.remove_mapping()
        self.assertEqual(settings.mappings.item(row,3).text(),'Nicht zugeordnet');self.assertEqual(settings.mapping_root(row),'')
