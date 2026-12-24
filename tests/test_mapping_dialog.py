"""Guided mapping requires explicit paths and rejects stale background results."""
import unittest
from unittest.mock import Mock, patch
from PySide6.QtWidgets import QApplication, QDialog, QDialogButtonBox
from document_search.config.settings import Config
from document_search.ui.mapping_dialog import MappingDialog


class MappingDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.window = QDialog()
        self.window.storage = Mock()
        self.window.storage.config = Config()
        self.window.storage.run.return_value = 7
        self.settings = QDialog(self.window)
        self.dialog = MappingDialog(self.settings)
        self.dialog.show()
        self.app.processEvents()
        # Building the dialog already queries the Windows connections without a path; count only after that.
        self.dialog.finish_contents()
        self.app.processEvents()
        self.window.storage.run.reset_mock()
        self.apply = self.dialog.buttons.button(QDialogButtonBox.StandardButton.Apply)

    def tearDown(self):
        self.dialog.reject()
        self.settings.close()
        self.window.close()
        self.app.processEvents()

    def test_manual_mapping_is_explicit_and_invalid_paths_cannot_be_committed(self):
        self.assertFalse(self.apply.isEnabled())
        self.dialog.prefix.setText('/home/Drive')
        self.dialog.root.setText('relative')
        self.dialog.manual.setChecked(True)
        with patch('document_search.ui.mapping_dialog.MessageBox.warning') as warning:
            self.apply.click()
            warning.assert_called_once()
        self.assertTrue(self.dialog.isVisible())
        self.dialog.root.setText(r'C:\Drive')
        self.apply.click()
        self.assertEqual(self.dialog.result(), QDialog.DialogCode.Accepted)
        self.assertEqual([call.args[0] for call in self.window.storage.run.call_args_list],["mapping_connections"])

    def test_successful_background_check_is_invalidated_by_target_change(self):
        self.dialog.prefix.setText('/home/Drive')
        self.dialog.root.setText(r'C:\Drive')
        self.dialog.check()
        self.assertEqual([call.args[0] for call in self.window.storage.run.call_args_list],["mapping_connections","mapping_wizard"])
        self.assertFalse(self.apply.isEnabled())
        self.dialog.completed(7,'mapping_wizard',True)
        self.assertTrue(self.apply.isEnabled())
        self.dialog.root.setText(r'C:\Other')
        self.assertFalse(self.apply.isEnabled())
        self.dialog.completed(7,'mapping_wizard',True)
        self.assertFalse(self.apply.isEnabled())

    def test_cancel_invalidates_a_running_check_and_does_not_accept_late_success(self):
        self.dialog.prefix.setText('/team')
        self.dialog.root.setText(r'\\nas\team')
        self.dialog.kind.setCurrentIndex(1)
        self.assertEqual(self.dialog.root.text(),'')
        self.dialog.root.setText(r'\\nas\team')
        self.dialog.check()
        self.dialog.reject()
        self.window.storage.cancel_task.assert_called_with(7)
        self.dialog.completed(7,'mapping_wizard',True)
        self.assertEqual(self.dialog.result(), QDialog.DialogCode.Rejected)
        self.assertFalse(self.dialog.checked)

    def test_readable_network_path_enables_apply_without_session_permission(self):
        import threading
        from document_search.drive.windows_shares import WindowsShares,Connection,WindowsShareError
        from document_search.drive.share_probe import probe_share
        self.dialog.prefix.setText('/web_packages');self.dialog.kind.setCurrentIndex(1)
        self.dialog.root.setText(r'\\nas.invalid\web_packages');self.dialog.check()
        backend=WindowsShares();row=Connection(self.dialog.root.text(),'V:')
        with patch.object(backend,'native_connections',return_value=(row,)),patch.object(backend,'sessions',side_effect=WindowsShareError(5)):
            probe=probe_share(row.remote,threading.Event(),backend=backend,reader=lambda *args:None)
        self.dialog.completed(7,'mapping_wizard',probe)
        self.assertTrue(self.apply.isEnabled());self.assertTrue(self.dialog.checked)
        self.assertIn('reachable',self.dialog.note.text());self.assertFalse(self.dialog.manual.isChecked())
