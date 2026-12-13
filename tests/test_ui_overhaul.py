"""Acceptance checks for the unified workspace; all NAS answers are synthetic."""
from dataclasses import replace
import json
import unittest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QDialogButtonBox
from tests import test_ui
from tests.waiting import wait_for_stable
from document_search.search.nas_query import NasQuery
from document_search.search.result_filters import ResultFilters
from document_search.search.criteria import encode
from document_search.drive.paths import Availability, ResolvedPath, access_routes
from document_search.ui.criteria_dialog import CriteriaDialog
from document_search.ui.saved_search_dialog import SavedSearchDialog


class WorkspaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
    setUp = test_ui.UiTests.setUp
    tearDown = test_ui.UiTests.tearDown
    wait = test_ui.UiTests.wait

    def test_five_menus_and_one_settings_entry_without_header(self):
        import gc

        w = self.window
        gc.collect()
        self.assertEqual([a.text().replace('&','') for a in w.menuBar().actions()],
                         ['File', 'Search', 'View', 'Tools', 'Help'])
        self.assertTrue({'display', 'preview_options'} <= {
            action.data() for action in w.application_menus[2].actions() if action.menu()
        })
        self.assertFalse(w.settings_button.isVisible())
        self.assertFalse(w.tools_button.isVisible())
        self.assertTrue(w.statusBar().isAncestorOf(w.account_controls.button))
        self.assertTrue(w.connection_button.isHidden())
        self.assertTrue(all(not a.isEnabled() for a in w.file_actions))
        self.assertFalse(hasattr(w, 'developer_action'))
        self.assertEqual(w.connection.presentation.state, 'connected')
        self.assertFalse(w.cancel_button.isVisible())
        self.assertFalse(hasattr(w.search_bar,'expand_toggle'))

    def test_saved_menu_restores_everything_without_a_request_and_tracks_changes(self):
        w = self.window
        condition = {'field':'SYNOMDExtension', 'operator':'exact','value':'pdf','end':''}
        query = NasQuery(text='invoice', mode='content', expand=True, exact_terms=('Alice',), where='folder',
                         extra_criteria=({'group':[condition,dict(condition,value='docx')]},))
        filters = ResultFilters(text='2026', availability='online', folders=('/home/Drive',), match_source='content')
        w.saved_store.save_query('Invoices', query, filters)
        w.fill_saved_menu()
        w.saved_load_menu.actions()[0].trigger()
        self.assertEqual(w.prepared_query(), query)
        self.assertEqual(w.filters.values(), filters)
        self.assertEqual(self.transport.requests, [])
        self.assertIn('Invoices', w.saved_button.text())
        self.assertNotIn('*', w.saved_button.text())
        w.filters.text.setText('changed')
        self.assertIn('*', w.saved_button.text())
        w.filters.text.setText('2026')
        self.assertNotIn('*', w.saved_button.text())
        dialog = SavedSearchDialog(w.saved_store, query, filters, w)
        dialog.list.setCurrentRow(0)
        self.assertIn('Suchfilter (nächste Suche)', dialog.list.item(0,1).toolTip())
        self.assertIn('Lokale Ergebnisfilter', dialog.list.item(0,1).toolTip())
        self.assertIn('2026', dialog.list.item(0,1).toolTip())
        dialog.close()

    def test_many_chips_keep_actions_fixed_and_can_expand_without_changing_logic(self):
        w = self.window
        w.resize(760, 650)
        self.app.processEvents()
        w.nas_filters.set_conditions(())
        self.app.processEvents()
        before = [b.mapTo(w, b.rect().topLeft()) for b in
                  (w.refine_button,w.all_filters_button,w.saved_button)]
        conditions = tuple(dict(field='SYNOMDTitle',operator='contains',value=f'item {i}',end='') for i in range(30))
        w.nas_filters.set_conditions(conditions)
        bar = w.chip_bar
        wait_for_stable(lambda: tuple(chip.geometry() for chip in bar.chips),
                        ready=lambda: bool(bar.chips) and bar.expand_button.isVisible())
        after = [b.mapTo(w, b.rect().topLeft()) for b in
                 (w.refine_button,w.all_filters_button,w.saved_button)]
        self.assertEqual(before, after)
        self.assertTrue(any(not c.isVisible() for c in bar.chips))
        self.assertIn('ausgeblendet', bar.expand_button.text())
        original = w.prepared_query()
        bar.expand_button.click()
        self.assertTrue(all(c.isVisible() for c in bar.chips))
        self.assertEqual(w.prepared_query(), original)
        self.assertEqual(self.transport.requests, [])

    def test_native_view_keeps_widgets_groups_values_and_structure_undo(self):
        conditions = ({'field':'SYNOMDExtension','operator':'exact','value':'pdf, docx','end':''},
                      {'group':[{'field':'SYNOMDTitle','operator':'contains','value':'Alpha','end':''},
                                {'field':'SYNOMDAuthors','operator':'contains','value':'Beta','end':''}]})
        dialog = CriteriaDialog(conditions, self.window)
        dialog.show()
        self.app.processEvents()
        rows = dialog.rows()
        original = dialog.conditions()
        dialog.view_selector.setCurrentIndex(1)
        self.assertEqual(dialog.rows(), rows)
        self.assertEqual(dialog.conditions(), original)
        self.assertIn('SYNOMDExtension', dialog.native_preview.toPlainText())
        self.assertFalse(dialog.scroll.isVisible())
        self.assertTrue(dialog.native_preview.isVisible())
        self.assertEqual(json.loads(dialog.native_preview.toPlainText()),[encode(x) for x in original])
        # Editing the same row updates the real encoding immediately, including
        # validation; switching presentation must keep this changed state.
        rows[1].value.editor.setText('Updated Alpha')
        changed = dialog.conditions()
        self.assertNotEqual(changed, original)
        self.wait(lambda: 'Updated' in dialog.native_preview.toPlainText())
        self.assertEqual(json.loads(dialog.native_preview.toPlainText()),[encode(x) for x in changed])
        rows[1].value.editor.setText('')
        self.wait(lambda: 'Noch nicht gültig' in dialog.native_preview.toPlainText())
        self.assertIn('Noch nicht gültig', dialog.native_preview.toPlainText())
        rows[1].value.editor.setText('Updated Alpha')
        dialog.view_selector.setCurrentIndex(0)
        self.assertEqual(dialog.conditions(), changed)
        dialog.reject()
        self.assertEqual(self.transport.requests, [])

    def test_local_filter_choices_are_unambiguous(self):
        f = self.window.filters
        self.assertEqual([f.availability.itemData(i) for i in range(f.availability.count())],
                         ['all','synology_pinned','local_available','online','smb','app_cache','unknown'])
        self.assertEqual(f.match_source.available, {'name', 'content', 'unknown'})
        self.assertEqual(f.match_source.checked_values(), ())
        self.assertEqual(f.values().match_source, 'all')
        self.assertFalse(hasattr(f, 'local_only'))
        before = self.window.prepared_query()
        f.availability.setCurrentIndex(f.availability.findData("online"))
        f.match_source.checkboxes['name'].click()
        f.match_source.checkboxes['content'].click()
        self.assertEqual(f.values().match_source, ('name', 'content'))
        self.assertEqual(self.window.prepared_query(), before)
        self.assertEqual(self.transport.requests, [])

    def test_preview_menu_is_permanent_and_selection_bar_is_contextual(self):
        batch = self.window.batch
        self.assertTrue(batch.all_button.isVisible())
        self.assertEqual([a.text() for a in batch.all_button.menu().actions() if not a.property('uiReason')],
                         ['For selected results', 'For all displayed results'])
        self.assertFalse(batch.selection_bar.isVisible())
        self.assertFalse(batch.selected_preview_action.isEnabled())

    def test_loaded_results_with_filters_fit_a_small_window_and_keep_counts_visible(self):
        from tests.test_client import page, hit
        self.transport.responses = [page([hit()])]
        self.window.search_input.setText('invoice')
        self.window.start_search()
        self.wait(lambda: not self.window.jobs and not self.window.prefetch_pending)
        self.window.nas_filters.set_conditions(tuple(dict(field='SYNOMDTitle', operator='contains',value='Condition '+str(i),end='') for i in range(20)))
        self.window.preview_button.setChecked(False)
        self.window.filter_button.setChecked(False)
        self.app.processEvents()
        self.window.resize(640, 360)
        wait_for_stable(lambda: (self.window.size(), self.window.minimumSizeHint(),
                                 self.window.results_heading.geometry(), self.window.chip_bar.geometry()),
                        ready=self.window.chip_bar.expand_button.isVisible)
        self.assertLessEqual(self.window.height(),360)
        self.assertLessEqual(self.window.width(),640)
        self.assertGreater(self.window.results_heading.width(),0)
        self.assertTrue(self.window.chip_bar.expand_button.isVisible())

    def test_demo_search_never_claims_a_real_dsm_session(self):
        from document_search.ui.main_window import MainWindow
        from document_search.ui.demo import DemoService
        from document_search.config.settings import Config, SettingsStore
        from pathlib import Path
        from shiboken6 import delete

        config = Config()
        demo = MainWindow(config, SettingsStore(Path(self.directory.name)/'demo.json'),service=DemoService(config),demo=True)
        try:
            demo.show(); demo.search_input.setText('invoice'); demo.start_search()
            self.wait(lambda: not demo.jobs and not demo.prefetch_pending,10)
            self.assertIn('no NAS connection', demo.account_controls.button.toolTip())
            self.assertTrue(demo.account_controls.button.isVisible())
        finally:
            test_ui.UiTests.close_window(self, demo)
            self.assertIsNone(demo._close_coordinator.trace_file)
            delete(demo)


class AccessEvidenceTests(unittest.TestCase):
    def test_candidates_do_not_claim_smb_reachability_and_can_coexist(self):
        remote = ResolvedPath(r'\\nas\docs\a.pdf',False,smb_candidates=(r'\\nas\docs\a.pdf',))
        self.assertEqual(access_routes(remote), frozenset())
        self.assertEqual(access_routes(replace(remote,smb_verified=True)), {'smb'})
        local = ResolvedPath(r'C:\Drive\a.pdf',True,smb_candidates=remote.smb_candidates,smb_verified=True)
        self.assertEqual(access_routes(local), {'local','smb'})
        self.assertEqual(access_routes(replace(local,availability=Availability.ONLINE)), {'online','smb'})
        self.assertEqual(access_routes(None), frozenset())

    def test_older_local_only_flag_has_only_one_canonical_availability(self):
        from document_search.errors import ConfigurationError
        local = ResultFilters(local_only=True)
        self.assertEqual(local.availability, 'local')
        self.assertFalse(local.local_only)
        with self.assertRaises(ConfigurationError):
            ResultFilters(local_only=True,availability='smb')

    def test_readable_nas_only_is_distinct_from_unknown_or_windows_placeholder(self):
        from document_search.search.models import SearchHit
        from tests.test_client import hit
        item = SearchHit.from_payload(hit())
        self.assertTrue(ResultFilters().matches(item,None))
        for key in ('local','smb','local_available','synology_pinned','app_cache','unknown'):
            self.assertFalse(ResultFilters(availability=key).matches(item,None))
        self.assertTrue(ResultFilters(availability='online').matches(item,None))
        self.assertTrue(ResultFilters(availability='nas').matches(item,None))
        self.assertTrue(ResultFilters(availability='browser').matches(item,None))
        self.assertTrue(ResultFilters(availability='unknown').matches(replace(item,readable=False),None))
        self.assertTrue(ResultFilters().matches(replace(item,match_source='unknown'),None))
        self.assertFalse(ResultFilters(match_source='name').matches(replace(item,match_source='unknown'),None))
