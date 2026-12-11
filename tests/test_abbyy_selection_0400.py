import unittest
from pathlib import Path
from unittest.mock import patch
from PySide6.QtWidgets import QApplication
from document_search.ui.dialogs import SettingsDialog
from document_search.ocr.abbyy_tasks import TaskFile
from tests.main_parts_fixture import composition
class AbbyySelectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def test_automatic_first_task_is_saved_without_dirty_program_action(self):
        owner=composition(self);owner.tool_updates.abbyy_tasks=(TaskFile(Path('synthetic.xml'),'Synthetic task',valid=True),)
        dialog=SettingsDialog(owner.config,owner);self.addCleanup(dialog.close);owner.settings_dialog=dialog
        with patch.object(owner.tool_updates,'check') as check:
            dialog.tabs.set_page('processing')
        self.assertEqual(owner.settings_store.load().abbyy_task_name,'Synthetic task')
        self.assertEqual(dialog.config.abbyy_task_name,'Synthetic task');self.assertEqual(dialog.collect_values()['abbyy_task_name'],'Synthetic task')
        dialog.update_dirty();self.assertFalse(dialog.save_button.isEnabled());self.assertTrue(check.called)
