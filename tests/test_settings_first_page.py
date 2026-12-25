"""Steps of the test run that need the settings page "Connection", which is no longer the first one."""
import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from document_search.config.settings import Config
from document_search.testlauf_nachtrag_n import _FakeService
from document_search.ui.dialogs import SettingsDialog


class SettingsFirstPageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_nas_devices_builds_its_page_on_first_use(self):
        dialog = SettingsDialog(Config(dsm_url="https://nas.example.invalid:5001", username="muster"))
        self.addCleanup(dialog.deleteLater)
        self.assertNotIn("connection", dialog._built_pages)
        self.assertTrue(dialog.nas_devices.devices)
        self.assertIn("connection", dialog._built_pages)

    def test_nas_management_step_passes(self):
        from document_search import i18n
        from document_search.testlauf_0441 import nas_management_step

        # As the test run runs a plan without its own language.
        previous = getattr(self.app, "_sds_language", None) or "en"
        i18n.install_translations(self.app, "de")
        self.addCleanup(i18n.install_translations, self.app, previous)
        self.assertTrue(nas_management_step()["letzte_nas_geschuetzt"])

    def test_stand_in_service_answers_the_storage_refresh(self):
        original = type("Service", (), {"resolver": object()})()
        self.assertIs(_FakeService(original).resolver, original.resolver)


if __name__ == "__main__":
    unittest.main()
