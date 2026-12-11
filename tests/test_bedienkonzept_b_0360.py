"""Menu and topic navigation acceptance for the 0.36 settings structure."""
import unittest
from unittest.mock import patch
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QMenu
from document_search.config.settings import Config
from document_search.ui.dialogs import SettingsDialog
from tests import test_ui as fixture


class NavigationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
    setUp = fixture.UiTests.setUp
    tearDown = fixture.UiTests.tearDown
    wait = fixture.UiTests.wait

    def test_menus_and_shortcuts_have_one_visible_home(self):
        menu_actions = self.window.menuBar().actions()
        menus = {action.text().replace('&',''):action.menu() for action in menu_actions}
        self.assertEqual(list(menus), ['Datei','Suche','Ansicht','Werkzeuge','Hilfe'])
        text = lambda menu:[action.text() for action in menu.actions() if not action.isSeparator()]
        self.assertEqual(text(menus['Suche']), ['Suchen','Suche abbrechen','Aktuelle Suche speichern …',
            'Geladene Suche aktualisieren','Meine Suchen …','Suchen in'])  # Teil R7: Suchart über das Menü
        filters = next(action for action in menus['Ansicht'].actions() if action.text() == 'Trefferfilter')
        self.assertEqual(filters.shortcut().toString(), 'Ctrl+Shift+F')
        self.assertTrue(filters.isCheckable())
        self.assertNotIn('Sitzungsdauer messen …',text(menus['Werkzeuge']))
        self.assertIn('Symbole erklären …',text(menus['Hilfe']))
        for key in ('F5','Esc','Ctrl+S','Ctrl+Shift+F','Ctrl+,'):
            actions = self.window.findChildren(__import__('PySide6.QtGui',fromlist=['QAction']).QAction)
            self.assertEqual(sum(a.shortcut().toString() == key for a in actions),1,key)

    def test_file_actions_have_the_same_order_in_both_places(self):
        from document_search.ui.file_menu import populate
        from tests.test_client import hit
        from document_search.search.models import SearchHit
        # Use the repository's API parser for a synthetic, unmapped result.
        item = SearchHit.from_payload(hit('Synthetisch.pdf'))
        menu = QMenu(self.window)
        expected = ['Öffnen','Im Ordner zeigen','Herunterladen','Mit OCR verarbeiten …','Kopieren','Dateiinformationen']
        self.assertEqual([a.text() for a in populate(self.window,menu,((item,None),))],expected)
        context = self.window.result_context_menu(item,None)
        actual = [a.text() for a in context.actions() if not a.isSeparator()][:6]
        self.assertEqual(actual,expected)

    def test_settings_pages_move_existing_values_and_preserve_collect(self):
        dialog = SettingsDialog(self.window.config,self.window)
        self.addCleanup(dialog.close)
        self.assertEqual([dialog.tabs.tabText(i) for i in range(dialog.tabs.count())],
            ['Verbindung','Konten','Speicherorte','Suche','Photos','Dateien und Downloads',
             'Dokumentenverarbeitung','Programme und Updates','Diagnose und Entwicklung'])
        self.assertEqual(dialog.collect(),self.window.config)
        for key, control in [('connection',dialog.timeout),('connection',dialog.drive_web_url),
                ('files',dialog.doubleclick_action),('files',dialog.download_keep_days),
                ('search',dialog.load_step)]:
            dialog.tabs.set_page(key)
            self.assertTrue(dialog.tabs.stack.currentWidget().isAncestorOf(control))
        self.assertTrue(dialog.keep_connection.isEnabled())
        self.assertIn('Wirkt',dialog.session_measure_status.word.text())
        self.assertFalse(hasattr(dialog,"dsm_idle_minutes"))
        self.assertFalse(dialog.logout_on_exit.isChecked())
        self.assertEqual(dialog.windowModality(),Qt.WindowModality.WindowModal)
        self.assertTrue(dialog.windowFlags() & Qt.WindowType.Window)
        self.assertTrue(dialog.windowFlags() & Qt.WindowType.WindowMaximizeButtonHint)

    def test_update_access_uses_settings_and_same_application_list(self):
        with patch.object(self.window,'check_updates'):
            self.window.open_update_dialog()
            dialog = self.window.settings_dialog
            self.addCleanup(dialog.close)
            self.assertIs(dialog,self.window.update_dialog)
            self.assertEqual(dialog.tabs.stack.currentWidget().property('pageKey'),'programs')
            self.assertIn('synology',dialog.extra_components.keys)
            self.window.open_update_dialog()
            self.assertIs(self.window.settings_dialog,dialog)
            self.assertEqual(self.transport.requests,[])

    def test_storage_discovery_waits_until_storage_page_is_selected(self):
        with patch.object(self.window.storage,'opened') as opened:
            dialog=self.window.prepare_settings('programs')
            self.addCleanup(dialog.close)
            opened.assert_not_called()
            dialog.show();dialog.tabs.set_page('storage')
            self.wait(lambda:opened.call_count==1)
            opened.assert_called_once_with(dialog)

    def test_logout_on_exit_is_optional_and_runs_once_on_worker(self):
        from dataclasses import replace
        import threading
        owner=threading.get_ident()
        calls=[]
        self.window.config=replace(self.window.config,logout_on_exit=True)
        with patch.object(self.service,'logout',side_effect=lambda:calls.append(threading.get_ident())):
            self.window.close()
            self.window.close()
            self.wait(lambda:self.window.closing and not self.window.isVisible(),timeout=5)
        self.assertEqual(len(calls),1)
        self.assertNotEqual(calls[0],owner)

    def test_download_folder_choice_precedes_any_content_read(self):
        from dataclasses import replace
        import threading
        from pathlib import Path
        from document_search.errors import ConfigurationError
        from document_search.search.models import SearchHit
        from document_search.drive.paths import ResolvedPath
        item=SearchHit('Synthetisch.pdf','/Synthetisch/Beispiel.pdf','',False)
        self.service.config=replace(self.config,download_destination='ask')
        with patch.object(self.service,'obtain_file') as obtain:
            with self.assertRaises(ConfigurationError):
                self.service.download_to_folder(item,threading.Event())
            obtain.assert_not_called()
        target=Path(self.directory.name)/'Ziel'
        with patch.object(self.service,'obtain_file',return_value=ResolvedPath('synthetic.pdf',True)), \
                patch('document_search.downloads.copy_to_downloads',return_value=target/'Synthetisch.pdf') as copy:
            self.assertEqual(self.service.download_to_folder(item,threading.Event(),destination=target),target/'Synthetisch.pdf')
            self.assertEqual(copy.call_args.args[1],target)


class PreferenceTests(unittest.TestCase):
    def test_old_fixed_download_folder_is_retained_with_new_default_flags(self):
        config = Config.from_settings({'download_directory':'C:/Synthetisch/Downloads'})
        self.assertEqual(config.download_destination,'folder')
        self.assertFalse(config.logout_on_exit)
        self.assertTrue(config.check_updates_on_start)
        self.assertEqual(Config.from_settings(config.to_settings()),config)
        self.assertEqual(Config.from_settings({}).download_destination,'windows')
