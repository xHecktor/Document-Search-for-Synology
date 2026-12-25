"""Help menu: choose the interface language with the rules of Settings › General."""

import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PySide6.QtWidgets import QApplication, QDialog, QMenu

from document_search import i18n
from document_search.errors import SearchError
from document_search.ui.language_menu import add_language_menu
from document_search.ui.message_dialog import MessageDialog, StandardButton
from document_search.ui.settings_pages import ensure_page
from tests.main_parts_fixture import composition


class LanguageMenuNameTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_name_shows_both_languages_and_language_names_stay_untranslated(self):
        window = SimpleNamespace(config=SimpleNamespace(ui_language="auto"))
        for language, title, automatic in (("en", "Language / Sprache", "Automatic"),
                                           ("de", "Sprache / Language", "Automatisch")):
            with self.subTest(language=language), i18n.using_language(self.app, language):
                parent = QMenu()
                menu = add_language_menu(window, parent)
                self.assertEqual(menu.title(), title)
                self.assertEqual([action.text() for action in menu.actions()], [automatic, "English", "Deutsch"])
                parent.deleteLater()


class LanguageMenuTests(unittest.TestCase):
    def setUp(self):
        self.window = composition(self)
        self.store = self.window.settings_store
        # "auto" is saved, and the system reports English.
        for patcher in (
            patch("document_search.i18n_language.QLocale.system",
                  return_value=SimpleNamespace(uiLanguages=lambda: ["en-US"])),
            patch.object(MessageDialog, "exec", lambda dialog: self.answer(dialog)),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = patch("document_search.language_session.restart")
        self.restart = patcher.start()
        self.addCleanup(patcher.stop)
        self.questions = []
        self.reply = StandardButton.Yes
        self.store.save(self.window.config)
        self.saved = json.loads(self.store.path.read_text(encoding="utf-8"))

    def answer(self, dialog):
        self.questions.append((dialog.message.text(), [button.text() for button in dialog.buttons.values()]))
        if callable(self.reply):
            self.reply(dialog)
        else:
            dialog.choose(self.reply)
        return QDialog.DialogCode.Accepted

    def choose(self, value):
        next(action for action in self.window.language_menu.actions() if action.data() == value).trigger()

    def checked(self):
        return [action.data() for action in self.window.language_menu.actions() if action.isChecked()]

    def on_disk(self):
        return json.loads(self.store.path.read_text(encoding="utf-8"))

    def assert_unchanged(self):
        self.assertEqual(self.on_disk(), self.saved)
        self.assertEqual(self.window.config.ui_language, "auto")
        self.assertEqual(self.checked(), ["auto"])
        self.restart.assert_not_called()

    def test_submenu_stands_before_the_update_check(self):
        actions = self.window.application_menus[-1].actions()
        index = actions.index(self.window.language_menu.menuAction())
        self.assertTrue(actions[index - 1].isSeparator())
        self.assertEqual(actions[index + 1].text(), "Check for updates …")

    def test_check_mark_follows_the_saved_settings(self):
        self.assertEqual(self.checked(), ["auto"])
        dialog = self.window.prepare_settings("general")
        ensure_page(dialog, "general")
        options = [(dialog.ui_language.itemText(i), dialog.ui_language.itemData(i))
                   for i in range(dialog.ui_language.count())]
        self.assertEqual(options, [(a.text(), a.data()) for a in self.window.language_menu.actions()])
        dialog.ui_language.setCurrentIndex(dialog.ui_language.findData("de"))
        dialog.save()
        self.window.finish_settings(dialog, QDialog.DialogCode.Accepted)
        self.restart.assert_called_once_with(self.window)
        self.window.language_menu.aboutToShow.emit()
        self.assertEqual(self.checked(), ["de"])

    def test_the_checked_language_does_nothing(self):
        with patch.object(self.store, "save") as save:
            self.choose("auto")
        save.assert_not_called()
        self.assertEqual(self.questions, [])
        self.assert_unchanged()

    def test_cancel_changes_nothing(self):
        self.reply = StandardButton.Cancel
        self.choose("de")
        self.assertEqual(len(self.questions), 1)
        self.assertEqual(sorted(self.questions[0][1]), ["Cancel", "Restart now"])
        self.assert_unchanged()

    def test_consent_saves_only_the_language_and_restarts_once(self):
        self.choose("de")
        self.assertEqual(len(self.questions), 1)
        self.assertEqual(self.on_disk(), {**self.saved, "ui_language": "de"})
        self.assertEqual(self.window.config.ui_language, "de")
        self.assertIs(self.window.service.config, self.window.config)
        self.assertEqual(self.checked(), ["de"])
        self.restart.assert_called_once_with(self.window)

    def test_same_language_under_another_preference_is_saved_without_a_restart(self):
        self.choose("en")
        self.assertEqual(self.questions, [])
        self.assertEqual(self.on_disk(), {**self.saved, "ui_language": "en"})
        self.assertEqual(self.checked(), ["en"])
        self.restart.assert_not_called()
        self.assertEqual(self.window.status.text(), "Settings saved.")

    def test_a_running_action_blocks_the_change(self):
        self.window._tasks.action_id = 7
        self.addCleanup(setattr, self.window._tasks, "action_id", None)
        self.choose("de")
        self.choose("en")
        self.assertEqual(self.questions, [])
        self.assertEqual(self.window.status.text(), "Finish the current connection action first.")
        self.assert_unchanged()

    def test_an_action_that_starts_during_the_question_blocks_too(self):
        def consent(dialog):
            self.window._tasks.action_id = 7
            dialog.choose(StandardButton.Yes)

        self.reply = consent
        self.addCleanup(setattr, self.window._tasks, "action_id", None)
        self.choose("de")
        self.assertEqual(len(self.questions), 1)
        self.assert_unchanged()

    def test_a_closing_window_blocks_the_change(self):
        self.window.closing = True
        try:
            self.choose("de")
        finally:
            self.window.closing = False
        self.assertEqual(self.questions, [])
        self.assert_unchanged()

    def test_failed_saving_keeps_the_language_and_does_not_restart(self):
        with patch.object(self.store, "save", side_effect=OSError()):
            self.choose("de")
        self.assertEqual(self.window.status.text(), "Could not save settings.")
        self.assert_unchanged()

    def test_failed_restart_shows_the_message_of_the_settings(self):
        self.restart.side_effect = SearchError("Synthetic")
        self.choose("de")
        self.assertEqual(self.window.status.text(), "The app could not restart.")
        self.assertEqual(self.checked(), ["de"])

    def test_step_of_the_test_run(self):
        from document_search.test_run_44_43_a import language_menu_step

        runner = SimpleNamespace(window=self.window, extra={})
        with patch.object(MessageDialog, "exec", QDialog.exec):
            language_menu_step(runner)
        self.assertEqual((runner.extra["chosen"], runner.extra["checked_after_cancel"]), ("de", ["auto"]))
        self.assert_unchanged()
        with patch.object(MessageDialog, "exec", lambda dialog: dialog.choose(StandardButton.Yes)), \
                self.assertRaisesRegex(AssertionError, "saved in spite of Cancel"):
            language_menu_step(runner)


if __name__ == "__main__":
    unittest.main()
