"""No part of a window may appear as a window of its own while it is built."""

import os
from dataclasses import replace
from types import SimpleNamespace
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QObject
from PySide6.QtWidgets import QApplication, QVBoxLayout, QWidget

from document_search.config.settings import Config
from document_search.ui.condition_row import ConditionRow


class ShownWindows(QObject):
    def __init__(self):
        super().__init__()
        self.names = []

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.Show and isinstance(watched, QWidget) and watched.isWindow():
            self.names.append(type(watched).__name__)
        return False


class StrayWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.shown = ShownWindows()
        self.app.installEventFilter(self.shown)
        self.addCleanup(self.app.removeEventFilter, self.shown)

    def test_condition_row(self):
        from document_search.ui.special_condition import SpecialConditionRow

        condition = dict(field="SYNOMDAuthors", operator="contains", value="", end="")
        for row, shown in ((ConditionRow(condition), True), (ConditionRow(condition, removable=False), False),
                           (SpecialConditionRow(dict(special="kind", value="files")), True)):
            host = QWidget()
            self.addCleanup(host.deleteLater)
            QVBoxLayout(host).addWidget(row)
            self.assertEqual(row.remove.isVisibleTo(host), shown)
        self.assertEqual(self.shown.names, [])

    def test_reason_appears_once_it_has_a_parent(self):
        from document_search.ui.kit import Button
        from document_search.ui.theme import Reason, set_enabled

        host = QWidget()
        self.addCleanup(host.deleteLater)
        layout = QVBoxLayout(host)
        button = Button("Synthetic")
        layout.addWidget(button)
        host.show()
        self.shown.names.clear()
        set_enabled(button, False, "Synthetic reason")
        reason = Reason((button,))
        self.assertEqual(self.shown.names, [])
        layout.addWidget(reason)
        self.app.processEvents()
        self.assertEqual((reason.text(), reason.isVisible()), ("Synthetic reason", True))
        set_enabled(button, True)
        reason.refresh()
        self.assertTrue(reason.isHidden())

    def test_decision_dialog_with_text(self):
        from document_search.ui.kit import DecisionDialog

        dialog = DecisionDialog("Synthetic", "Synthetic text")
        self.addCleanup(dialog.deleteLater)
        self.assertFalse(dialog.text.isHidden())
        self.assertEqual(self.shown.names, [])


class LanguageSaveTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def saved(self, started, chosen):
        from document_search.ui.dialogs import SettingsDialog

        dialog = SettingsDialog(replace(Config(dsm_url="https://nas.example:5001", username="alice"), ui_language=started))
        self.addCleanup(dialog.deleteLater)
        dialog.ui_language.setCurrentIndex(dialog.ui_language.findData(chosen))
        with patch("document_search.i18n_language.QLocale.system", return_value=SimpleNamespace(uiLanguages=lambda: ["de-DE"])):
            dialog.save()
        return dialog.config.ui_language, dialog.restart_language

    def test_saving_another_language_restarts_the_app(self):
        self.assertEqual(self.saved("de", "en"), ("en", True))
        self.assertEqual(self.saved("auto", "en"), ("en", True))

    def test_saving_without_a_change_of_language_does_not_restart(self):
        self.assertEqual(self.saved("de", "de"), ("de", False))
        self.assertEqual(self.saved("auto", "de"), ("de", False))
