"""Real Qt folder navigation with synthetic NAS responses and real worker tasks."""

import threading
import time
import unittest
from unittest.mock import patch
from PySide6.QtCore import QThreadPool, QEvent, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget, QDialog

from document_search.config.settings import Config
from document_search.errors import ConfigurationError
from document_search.ui.dialogs import SettingsDialog
from document_search.ui.nas_folder_dialog import NasFolderDialog
from document_search.ui.storage_controller import StorageController


class FolderService:
    def __init__(self):
        self.calls = []
        self.denied = True
        self.release = None

    def locations(self, event):
        self.calls.append(("shares", threading.get_ident()))
        if self.release:
            self.release.wait(3)
        return tuple(dict(path="/" + name, name=name) for name in ("home", "photo"))

    def folders(self, path, event, offset=0):
        self.calls.append(((path, offset), threading.get_ident()))
        if path == "/photo" and self.denied:
            raise ConfigurationError("Synthetisch: keine Berechtigung.")
        names = {( "/home", 0): ("Drive", "Photos"),
                 ("/home", 2): ("Extra",),
                 ("/home/Drive", 0): ("Projects",)}.get((path, offset), ())
        return dict(folders=tuple(dict(path=path + "/" + name, name=name) for name in names),
                    next_offset=2 if (path, offset) == ("/home", 0) else None)


class Host(QWidget):
    def __init__(self):
        super().__init__()
        self.config = Config(dsm_url="https://nas.example.invalid", username="synthetic")
        self.settings_dialog = SettingsDialog(self.config, self)
        self.service = FolderService()
        self.request_id = 0
        self.jobs = {}
        self.pool = QThreadPool(self)
        self.closing = False

    def finished(self, identifier):
        self.jobs.pop(identifier, None)


class NasFoldersUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.host = Host()
        self.controller = StorageController(self.host)
        self.browser = NasFolderDialog(self.host.service, self.controller.run,
                                       self.controller.cancel_task, self.host.settings_dialog)

    def wait(self, predicate):
        deadline = time.monotonic() + 5
        while not predicate() and time.monotonic() < deadline:
            self.app.processEvents()
            QTest.qWait(5)
        self.assertTrue(predicate())

    def tearDown(self):
        if self.host.service.release:
            self.host.service.release.set()
        self.browser.reject()
        self.wait(lambda: not self.host.jobs)
        self.host.close()
        self.host.deleteLater()
        self.app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.app.processEvents()

    def roots(self):
        self.browser.show()
        self.wait(lambda: self.browser.tree.topLevelItemCount() == 2)
        return self.browser.tree.topLevelItem(0), self.browser.tree.topLevelItem(1)

    def test_lazy_navigation_pagination_and_selection_run_off_gui_thread(self):
        home, photo = self.roots()
        self.assertEqual([call for call, _ in self.host.service.calls], ["shares"])
        home.setExpanded(True)
        self.wait(lambda: home.childCount() == 3)
        drive = home.child(0)
        self.assertEqual(drive.text(0), "Drive")
        self.assertEqual(len(self.host.service.calls), 2)
        self.browser.activate(home.child(2), 0)
        self.wait(lambda: home.child(2).text(0) == "Extra")
        drive.setExpanded(True)
        self.wait(lambda: drive.child(0).text(0) == "Projects")
        self.browser.tree.setCurrentItem(drive.child(0))
        self.assertEqual(self.browser.selected_path(), "/home/Drive/Projects")
        self.assertTrue(all(thread != threading.get_ident() for _, thread in self.host.service.calls))
        self.assertEqual(self.host.settings_dialog.collect().local_mappings, ())
        self.assertFalse(any("sharedwithme" in str(call) for call, _ in self.host.service.calls))

    def test_denied_folder_is_retryable_without_losing_visible_roots(self):
        home, photo = self.roots()
        self.browser.tree.setCurrentItem(photo)
        photo.setExpanded(True)
        self.wait(lambda: "Berechtigung" in self.browser.status.text())
        self.assertEqual(self.browser.tree.topLevelItemCount(), 2)
        self.host.service.denied = False
        self.browser.retry.click()
        self.wait(lambda: photo.childCount() == 0)
        self.assertEqual(self.browser.selected_path(), "/photo")

    def test_cancel_ignores_late_nas_response(self):
        self.host.service.release = threading.Event()
        self.browser.show()
        self.wait(lambda: bool(self.host.jobs))
        tasks = list(self.host.jobs.values())
        self.browser.reject()
        self.assertTrue(all(task.cancelled.is_set() for task in tasks))
        self.host.service.release.set()
        self.wait(lambda: not self.host.jobs)
        self.assertEqual(self.browser.tree.topLevelItemCount(), 0)

    def guided(self, target):
        with patch("document_search.ui.nas_folder_dialog.NasFolderDialog") as browser, patch(
            "document_search.ui.storage_controller.QFileDialog.getExistingDirectory", return_value=target
        ) as choose:
            browser.return_value.exec.return_value = QDialog.DialogCode.Accepted
            browser.return_value.selected_path.return_value = "/team/Project"
            self.controller.browse()
            return choose

    def test_guided_mapping_requires_explicit_windows_selection_then_save(self):
        self.guided("")
        settings = self.host.settings_dialog
        self.assertEqual(settings.mappings.rowCount(), 0)
        self.guided(r"C:\Drive\Shared with me\Project")
        mapping = settings.collect().local_mappings[0]
        self.assertEqual(mapping.share_prefix, "/team/Project")
        self.assertEqual(mapping.windows_root, r"C:\Drive\Shared with me\Project")
        self.assertEqual(self.host.config.local_mappings, ())
        choose = self.guided(r"C:\Wrong")
        choose.assert_not_called()
        self.assertEqual(settings.collect().local_mappings[0], mapping)


if __name__ == "__main__":
    unittest.main()
