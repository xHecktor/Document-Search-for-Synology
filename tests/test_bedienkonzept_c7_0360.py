"""History retention migration, confirmed counts and one My Searches window."""
from datetime import datetime,timezone,timedelta
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from PySide6.QtCore import Qt
from document_search.ui.field_dialog import FieldDialog
from document_search.config.settings import Config
from document_search.search.suggestions import SearchHistory
from document_search.search.nas_query import NasQuery
from document_search.search.result_filters import ResultFilters
from document_search.ui.saved_search_dialog import SavedSearchDialog
from tests import test_ui as fixture


class HistoryRetentionTests(unittest.TestCase):
    def setUp(self):
        temporary=tempfile.TemporaryDirectory();self.addCleanup(temporary.cleanup)
        self.path=Path(temporary.name)/'search-history.json';self.history=SearchHistory(self.path)
    def test_default_200_entries_and_count_update_do_not_reorder_or_duplicate(self):
        self.assertEqual((Config().history_limit,Config().history_days),(200,180))
        identities=[]
        for index in range(205):identities.append(self.history.add_query(NasQuery(text='Synthetisch '+str(index)),ResultFilters()))
        self.assertEqual(len(self.history.entries()),200)
        before=self.history.load();self.history.set_count(identities[-2],17)
        self.assertEqual(self.history.load(),before);self.assertEqual(self.history.entries()[1]['hit_count'],17)
        self.history.add_query(NasQuery(text='Synthetisch 203'),ResultFilters())
        self.assertEqual(len(self.history.entries()),200)
    def test_old_dates_are_preserved_on_migration_and_backup_is_exact(self):
        self.history.add_query(NasQuery(text='Altbestand'),ResultFilters())
        entry=self.history.entries()[0];entry['created_at']='2020-01-01T12:00:00+00:00'
        self.path.write_text(json.dumps({'schema':2,'entries':[entry]}), encoding='utf-8');before=self.path.read_bytes()
        self.assertEqual(self.history.load(),['Altbestand']);self.assertEqual(self.path.read_bytes(),before)
        self.history.write(self.history.entries())
        self.assertEqual(self.history.load(),['Altbestand'])
        self.assertEqual(self.path.with_name(self.path.name+'.v0351.bak').read_bytes(),before)
        migrated=json.loads(self.path.read_text(encoding='utf-8'));migrated['migrated_at']=(datetime.now(timezone.utc)-timedelta(days=181)).isoformat()
        self.path.write_text(json.dumps(migrated), encoding='utf-8');self.assertEqual(self.history.entries(),[])
        self.history.add_query(NasQuery(text='Neuer Eintrag'),ResultFilters());self.assertEqual(self.history.load(),['Neuer Eintrag'])
        self.history.clear();self.assertFalse(self.path.exists());self.assertFalse(self.path.with_name(self.path.name+'.v0351.bak').exists())


class MySearchesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=fixture.QApplication.instance() or fixture.QApplication([])
    setUp=fixture.UiTests.setUp
    tearDown=fixture.UiTests.tearDown
    wait=fixture.UiTests.wait
    def dialog(self):
        w=self.window
        dialog=SavedSearchDialog(w.saved_store,w.prepared_query(),w.filters.values(),w,history=w.search_history,tab='history')
        dialog.history_load_requested.connect(w.load_history_entry)
        dialog.history_search_requested.connect(lambda entry:w.load_history_entry(entry,execute=True))
        self.addCleanup(dialog.close);dialog.show();self.app.processEvents();return dialog
    def test_history_tab_displays_sources_filters_counts_and_loads_without_search(self):
        w=self.window
        query=NasQuery.from_dict(NasQuery(text='Synthetisch',mode='name',extensions='pdf').to_dict())
        filters=ResultFilters(availability='online')
        identity=w.search_history.add_query(query,filters,include_drive_shared=False);w.search_history.set_count(identity,42)
        dialog=self.dialog();page=dialog.history_page
        self.assertEqual(dialog.windowTitle(),'Meine Suchen');self.assertEqual(dialog.tabs.count(),2)
        self.assertEqual(dialog.tabs.currentIndex(),1);self.assertEqual(page.table.rowCount(),2)
        self.assertEqual(page.table.item(1,2).text(),'1 ×');self.assertEqual(page.table.item(1,4).text(),'42')
        self.assertIn('PDF',page.table.item(1,1).toolTip().upper())
        with patch.object(w,'start_search') as start,patch.object(w.service,'search') as nas:
            page.table.selectRow(1);page.load(False)
            from dataclasses import replace  # Teil R7: Verlauf lädt mit ähnlichen Begriffen (Knopf ausgeblendet, an)
            self.assertEqual(w.prepared_query(),replace(query,expand=True));self.assertEqual(w.filters.values(),filters)
            self.assertFalse(w.history_drive_shared);start.assert_not_called();nas.assert_not_called()
    def test_quick_list_has_ten_entries_and_all_footer_opens_history_without_erasing_text(self):
        w=self.window
        for index in range(14):w.search_history.add_query(NasQuery(text='Synthetisch '+str(index)),ResultFilters())
        w.search_input.clear();w.open_search_history()
        self.assertEqual(w.completer.items.rowCount(),11)
        footer=w.completer.completionModel().index(10,0);self.assertEqual(footer.data(),'Alle anzeigen …')
        w.search_input.setText('Behalten')
        self.assertEqual(w.completer.pathFromIndex(footer),'Behalten')
        with patch.object(w.query_bar_part,'manage_saved_searches') as manage:
            w.accept_suggestion(footer);manage.assert_called_once_with('history')
        self.assertEqual(w.search_input.text(),'Behalten')
    def test_history_can_be_saved_with_its_source_option_and_executed_explicitly(self):
        w=self.window;w.search_history.add_query(NasQuery(text='Aus Verlauf'),ResultFilters(),include_drive_shared=False)
        dialog=self.dialog();page=dialog.history_page;page.table.selectRow(1)
        with patch.object(FieldDialog,'getText',return_value=('Gemerkte Suche',True)):
            page.star(1)
        saved=w.saved_store.documents()['Gemerkte Suche'];self.assertFalse(saved['options']['include_drive_shared'])
        w.load_saved_search(saved);self.assertFalse(w.history_drive_shared)
        with patch.object(w,'start_search') as start:
            page.load(True);start.assert_called_once_with()
    def test_partial_counts_stay_unknown_until_both_sources_are_complete(self):
        from document_search.search.count_presentation import CountPresentation
        w=self.window
        identity=w.search_history.add_query(NasQuery(text='Zählung'),ResultFilters())
        w._history_pending_identity=identity
        partial=CountPresentation(3,1,drive_files=2,drive_enabled=True,completed=True,drive_complete=False)
        with patch.object(w.search_flow_part,'count_presentation',return_value=partial):w.update_load_controls()
        self.assertNotIn('hit_count',w.search_history.entries()[0])
        from dataclasses import replace
        with patch.object(w.search_flow_part,'count_presentation',return_value=replace(partial,drive_complete=True)):w.update_load_controls()
        self.assertEqual(w.search_history.entries()[0]['hit_count'],6)

    def test_retention_preferences_roundtrip_without_exposing_clear_in_settings(self):
        from document_search.ui.dialogs import SettingsDialog
        from PySide6.QtWidgets import QPushButton
        dialog=SettingsDialog(self.window.config,self.window);self.addCleanup(dialog.close)
        dialog.history_limit.setValue(300);dialog.history_days.setValue(90)
        self.assertEqual(dialog.collect().history_limit,300);self.assertEqual(dialog.collect().history_days,90)
        self.assertFalse(any(button.text()=='Suchverlauf vollständig löschen' for button in dialog.findChildren(QPushButton)))
