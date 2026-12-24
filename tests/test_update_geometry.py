import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch
from PySide6.QtCore import QRect, QSize, QUrl
from PySide6.QtWidgets import QApplication, QMainWindow

from document_search.ui.window_geometry import plausible, repair_restored_geometry
from document_search.ui.main_window import MainWindow
from document_search.config.settings import Config, SettingsStore
from document_search.installer_updates import RELEASE_PAGE
from tests import test_ui as fixture


class UpdateGeometryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_geometry_screen_changes_negative_coordinates_and_logical_scaling(self):
        for width, height in ((1920, 1080), (1536, 864), (1280, 720), (960, 540)):
            screens = [QRect(0, 0, width, height), QRect(-width, 0, width, height)]
            with self.subTest(screen=(width, height)):
                self.assertTrue(plausible(QRect(-width+20, 10, 700, 400), QSize(640, 360), screens))
                self.assertFalse(plausible(QRect(0, 0, 700, 100), QSize(640, 360), screens))
                self.assertFalse(plausible(QRect(10000, 10000, 700, 400), QSize(640, 360), screens))
                self.assertFalse(plausible(QRect(0, 0, 9000, 7000), QSize(640, 360), screens))

    def test_repair_invalid_and_preserve_valid_normal_geometry(self):
        window = QMainWindow()
        try:
            window.setGeometry(9000, 9000, 200, 90)
            self.assertTrue(repair_restored_geometry(window, QSize(1000, 700), screens=[QRect(0, 0, 1280, 720)]))
            self.assertGreaterEqual(window.width(), 640)
            self.assertGreaterEqual(window.height(), 360)
            self.assertTrue(QRect(0, 0, 1280, 720).contains(window.geometry()))
            before = window.geometry()
            self.assertFalse(repair_restored_geometry(window, QSize(700, 500), screens=[QRect(0, 0, 1280, 720)]))
            self.assertEqual(window.geometry(), before)
        finally:
            window.close()

    wait = fixture.UiTests.wait

    def test_private_current_error_and_available_updates_have_one_surface(self):
        self.directory = tempfile.TemporaryDirectory()
        self.window = MainWindow(Config(), SettingsStore(Path(self.directory.name)/"settings.json"), demo=True)
        window = self.window
        try:
            window.show()
            with patch.object(window, "check_updates"):
                window.open_update_dialog()
            dialog = window.update_dialog
            for state in ("private", "offline", "current", "available", "no_release", "incomplete", "timeout", "rate_limited"):
                window.show_update_state(state, "9.9.9")
                self.app.processEvents()
                self.assertEqual(window.update_notice.isVisible(), state == "available")
                self.assertFalse(hasattr(window, "update_button"))
                self.assertEqual(dialog.install.isEnabled(), state == "available")
                if state == "private":
                    self.assertEqual("Release page", dialog.release.text())
                    self.assertIn("private", dialog.status.text())
                    self.assertNotIn("up to date", dialog.status.text())
                    with patch("PySide6.QtGui.QDesktopServices.openUrl") as opened:
                        dialog.release.click()
                        opened.assert_called_once_with(QUrl(RELEASE_PAGE))
                if state == "offline":
                    self.assertIn("Cannot check", dialog.status.text())
        finally:
            fixture.UiTests.tearDown(self)
