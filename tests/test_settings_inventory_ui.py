import unittest
from PySide6.QtWidgets import QApplication
from document_search.config.settings import Config
from document_search.ui.dialogs import SettingsDialog
from document_search.drive.inventory import InventorySnapshot
from document_search.drive.discovery import LocalLocation


class SettingsInventoryUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_detected_share_never_becomes_mapping_without_explicit_target_and_cancel_does_not_persist(
        self,
    ):
        config = Config(dsm_url="https://nas.example.invalid", username="synthetic")
        dialog = SettingsDialog(config)
        snapshot = InventorySnapshot(
            (
                dict(
                    path="/photo",
                    status="Neu erkannt",
                    source="synthetic FileStation fixture",
                ),
            ),
            (LocalLocation(r"D:\Drive", "local", "synthetic"),),
            False,
        )
        dialog.apply_inventory(snapshot)
        self.assertEqual(dialog.mappings.rowCount(), 1)
        self.assertFalse(hasattr(dialog,"drive_banner_host"))
        self.assertEqual(dialog.mappings.item(0, 3).text(), "Neu erkannt")
        self.assertEqual(dialog.collect().local_mappings, ())
        dialog.mappings.item(0, 1).setText(r"D:\Pictures")
        dialog.set_mapping_kind(0,'Lokal')
        self.assertEqual(
            dialog.collect().local_mappings[0].windows_root, r"D:\Pictures"
        )
        dialog.reject()
        self.assertEqual(config.local_mappings, ())
        dialog.close()

    def test_responsive_navigation_changes_page_without_horizontal_tabs(self):
        dialog = SettingsDialog(Config())
        dialog.resize(620, 400)
        dialog.show()
        self.app.processEvents()
        self.assertTrue(dialog.tabs.picker.isVisible())
        self.assertFalse(dialog.tabs.navigation.isVisible())
        dialog.tabs.picker.setCurrentIndex(4)
        self.assertEqual(dialog.tabs.stack.currentIndex(), 4)
        dialog.resize(950, 650)
        self.app.processEvents()
        self.assertTrue(dialog.tabs.navigation.isVisible())
        self.assertFalse(dialog.tabs.picker.isVisible())
        dialog.close()
