"""One popup, explicit activation, complete drafts and no automatic NAS calls."""
from dataclasses import replace
from pathlib import Path
import unittest
from unittest.mock import patch
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from document_search.search.nas_query import NasQuery
from document_search.search.result_filters import ResultFilters
from tests import test_ui as fixture


class HistoryUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    wait=fixture.UiTests.wait
    def setUp(self):fixture.UiTests.setUp(self)
    def tearDown(self):fixture.UiTests.tearDown(self)
    def populate(self):
        for text in ('Erste synthetische Suche','Zweite synthetische Suche'):
            self.window.search_history.add_query(NasQuery(text=text,mode='name'),ResultFilters(),include_drive_shared=False)
    def test_arrow_opens_single_existing_popup_with_empty_input_and_filters_on_typing(self):
        w=self.window;self.populate();w.search_input.clear()
        with patch.object(w,'start_search') as start,patch.object(w.service,'search') as request:
            w.search_input.history_action.trigger();self.app.processEvents()
            self.assertTrue(w.completer.popup().isVisible());self.assertIs(w.search_input.completer(),w.completer)
            self.assertEqual(w.completer.items.rowCount(),3)
            self.assertIn('Zweite',w.completer.items.item(0).text())
            w.search_input.setText('Erste');w.refresh_suggestions()
            self.assertEqual(w.completer.items.rowCount(),2);self.assertIn('Erste',w.completer.items.item(0).text())
            self.assertIn('Erste',w.completer.items.item(0).toolTip())
            start.assert_not_called();request.assert_not_called()
    def test_typing_and_input_enter_do_not_activate_history_even_with_selection(self):
        w = self.window
        self.window.search_history.add_query(NasQuery(text='Reise', extensions='pdf'),
                                             ResultFilters(extensions='doc'))
        with patch.object(w.search_flow_part, 'start_search') as start:
            w.search_input.clear()
            w.open_search_history()
            self.app.processEvents()
            QTest.keyClicks(w.search_input, 'Rei')
            w.refresh_suggestions(history_only=True)
            popup = w.completer.popup()
            self.assertTrue(popup.isVisible())
            popup.setCurrentIndex(w.completer.completionModel().index(0, 0))
            QTest.keyClick(w.search_input, Qt.Key.Key_Return)
            start.assert_called_once()
            self.assertEqual(w.search_input.text(), 'Rei')
            self.assertEqual(w.filters.values(), ResultFilters())
            self.assertFalse(w.prepared_query().extensions)
            self.assertFalse(popup.isVisible())

    def test_keyboard_restore_keeps_all_parameters_and_never_sends_search(self):
        w=self.window
        query=NasQuery.from_dict(NasQuery(text='Vollständige synthetische Suche',mode='name',expand=True,exact_terms=('Beispiel',),where='folder',extensions='pdf').to_dict())
        filters=ResultFilters(folders=('/Beispiele/Ordner',),availability='online',text='Beispiel')
        w.search_history.add_query(query,filters,include_drive_shared=False);w.search_input.clear()
        from document_search.search.models import SearchHit
        w.model.append_rows([(SearchHit('Synthetisch.txt','/Beispiele/Synthetisch.txt','/Beispiele/Synthetisch.txt',False),None)])
        w.table.setCurrentIndex(w.proxy.index(0,0));w.preview_button.setChecked(True)
        # Auftrag 44 S: wartende Vorschau, die das Wiederherstellen anhalten muss. Mit 180 ms lief der Takt in der
        # Windows-CI unter Last ab, bevor der Verlauf offen war (Vorschau einmal aufgerufen).
        w.preview_timer.start(5000)
        with patch.object(w.service,'search') as search,patch.object(w.service,'drive_search') as drive,patch.object(w.service,'preview') as preview,patch.object(w.service,'directory') as directory,patch.object(w,'start_highlight') as highlight:
            QTest.keyClick(w.search_input,Qt.Key.Key_Down,Qt.KeyboardModifier.AltModifier);self.app.processEvents()
            popup=w.completer.popup();popup.setCurrentIndex(w.completer.completionModel().index(0,0))
            QTest.keyClick(popup,Qt.Key.Key_Return);self.app.processEvents();QTest.qWait(350);self.app.processEvents()
            self.assertEqual(w.prepared_query(),query);self.assertEqual(w.filters.values(),filters)
            self.assertFalse(w.drive.include_shared);self.assertEqual(w.config.include_drive_shared,self.config.include_drive_shared)
            self.assertFalse(popup.isVisible());self.assertFalse(w.preview_timer.isActive());search.assert_not_called();drive.assert_not_called();preview.assert_not_called();directory.assert_not_called();highlight.assert_not_called()
    def test_filter_only_history_and_legacy_text_remain_loadable_without_execution(self):
        w=self.window
        query=NasQuery(labels=('synthetic-label',),where='shared')
        w.search_history.add_query(query,ResultFilters());w.search_input.clear();w.open_search_history()
        index=w.completer.completionModel().index(0,0)
        self.assertIn('nur mit Filtern',index.data())
        w.accept_suggestion(index);self.assertEqual(w.prepared_query().labels,query.labels);self.assertEqual(w.search_input.text(),'')
        w.search_history.add('Älterer Begriff');w.open_search_history()
        w.accept_suggestion(w.completer.completionModel().index(0,0));self.assertEqual(w.search_input.text(),'Älterer Begriff')

    def test_migrated_string_history_uses_the_old_request_until_the_user_edits(self):
        w = self.window
        w.search_history.path.parent.mkdir(parents=True, exist_ok=True)
        w.search_history.path.write_text('["ODER(test;rein)"]', encoding='utf-8')
        w.open_search_history()
        w.accept_suggestion(w.completer.completionModel().index(0, 0))
        self.assertEqual(w.search_input.text(), r'\ODER(test\;rein)')
        self.assertEqual(w.prepared_query().search_text, 'ODER(test;rein)')
        w.search_input.selectAll()
        QTest.keyClicks(w.search_input, 'ODER(test;rein)')
        query = w.prepared_query()
        self.assertIsNone(query.legacy_text)
        self.assertEqual(query.keyword(query.search_text), '(test || rein)')
    def test_delete_key_removes_only_one_entry_and_clear_removes_all(self):
        w=self.window;self.populate();w.search_input.clear();w.open_search_history();self.app.processEvents()
        popup=w.completer.popup();popup.setCurrentIndex(w.completer.completionModel().index(0,0))
        QTest.keyClick(popup,Qt.Key.Key_Delete);self.app.processEvents()
        self.assertEqual(len(w.search_history.entries()),1);self.assertIn('Erste',w.search_history.load()[0])
        w.clear_history();self.assertFalse(w.search_history.path.exists());self.assertFalse(popup.isVisible())
    def test_disabled_history_is_never_displayed_or_restored_or_recorded(self):
        w=self.window;self.populate();w.search_input.clear();w.open_search_history()
        entry=w.completer.completionModel().index(0,0)
        w.config=replace(w.config,history_enabled=False);w.search_history.enabled=False
        w.open_search_history();self.assertFalse(w.completer.popup().isVisible())
        w.accept_suggestion(entry);self.assertEqual(w.search_input.text(),'')
        w.refresh_suggestions();self.assertFalse(any('Verlauf' in w.completer.items.item(i).text() for i in range(w.completer.items.rowCount())))
        before=w.search_history.path.read_bytes();w.search_history.add_query(NasQuery(text='Nicht aufzeichnen'),ResultFilters())
        self.assertEqual(w.search_history.path.read_bytes(),before)
    def test_same_text_different_modes_are_distinct_and_saved_searches_are_untouched(self):
        w=self.window
        w.saved_store.save_query('Dauerhaft',NasQuery(text='Synthetisch'),ResultFilters())
        before=w.saved_store.path.read_bytes()
        for mode in ('name','content'):w.search_history.add_query(NasQuery(text='Synthetisch',mode=mode),ResultFilters())
        w.search_input.clear();w.open_search_history();self.assertEqual(w.completer.items.rowCount(),3)
        w.accept_suggestion(w.completer.completionModel().index(0,0));self.assertEqual(w.mode.currentData(),'content')
        self.assertEqual(w.saved_store.path.read_bytes(),before)
    def test_long_expression_has_full_tooltip_and_does_not_enter_diagnostics(self):
        w=self.window;secret='SynthetischerVerlauf '+('LangerBegriff '*45)
        w.search_history.add_query(NasQuery(text=secret),ResultFilters());w.search_input.clear();w.open_search_history()
        self.assertIn(secret,w.completer.items.item(0).toolTip())
        from document_search import diagnostics
        log=diagnostics.configure(Path(self.directory.name)/'private-diagnostics')
        self.addCleanup(diagnostics.shutdown)
        w.open_search_history();w.refresh_suggestions(history_only=True)
        diagnostics.event('history_ui_checked',count=w.completer.items.rowCount())
        for handler in diagnostics.LOGGER.handlers:handler.flush()
        self.assertNotIn(secret,log.read_text(encoding='utf-8'));self.assertNotIn('search-history.json',log.read_text(encoding='utf-8'))

    def test_explicit_search_executes_restored_draft_and_records_its_source_option(self):
        w=self.window;w.config=replace(w.config,include_drive_shared=True)
        query=NasQuery.from_dict(NasQuery(text='Synthetische Suche',mode='name',extensions='pdf').to_dict())
        filters=ResultFilters(exclude_recycle=False)
        w.search_history.add_query(query,filters,include_drive_shared=False);w.search_input.clear();w.open_search_history()
        with patch.object(w.service,'search',wraps=w.service.search) as search,patch.object(w.service,'drive_search') as drive:
            w.accept_suggestion(w.completer.completionModel().index(0,0));search.assert_not_called()
            w.start_search();self.wait(lambda:not w.jobs and not w.loading)
            self.assertTrue(search.called);drive.assert_not_called()
        # Teil R7: ohne sichtbaren Knopf sucht auch eine Suche aus dem Verlauf mit ähnlichen Begriffen.
        import dataclasses
        self.assertEqual(w.search_state.active.query,dataclasses.replace(query,expand=True))
        self.assertEqual(w.proxy.filters,filters)
        self.assertFalse(w.search_history.entries()[0]['options']['include_drive_shared'])
        self.assertTrue(w.config.include_drive_shared)
