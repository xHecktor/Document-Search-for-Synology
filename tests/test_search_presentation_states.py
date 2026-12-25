"""Counts, footer and notices of the search for states that need no window (``ui/main/search_presentation.py``)."""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication, QLabel, QProgressBar, QPushButton

from document_search.i18n import using_region
from document_search.search.counts import NativeCounts
from document_search.search.models import SearchHit
from document_search.search.nas_query import NasQuery
from document_search.search.result_filters import ResultFilters
from document_search.ui.main.search_presentation import (
    SearchPresentation, SearchPresentationActions, SearchPresentationControls)
from document_search.ui.main.state import LegacyServices, QueryState, SearchProgress


def hit(index, **values):
    values = dict(dict(is_dir=False, source='universal'), **values)
    return SearchHit(f'File-{index}', f'/share/File-{index}', '', values.pop('is_dir'), **values)


class Bar(QObject):
    syntax_blocked_changed = Signal()
    syntax_blocked = False

    def set_searching(self, value):
        self.searching = value


class PresentationCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.enterContext(using_region('en_US'))
        self.progress = SearchProgress(last_results=self.results(), original_total=5)
        self.progress.search_variants = (SimpleNamespace(limit=None),)
        self.services = LegacyServices()
        self.query_state = QueryState()
        self.running = False
        self.offline = False
        proxy = SimpleNamespace(visible_hits=0, filters=ResultFilters(), nas_predicate=None,
                                inner=SimpleNamespace(excluded_variants=set(), sortColumn=lambda: -1))
        controls = {name: Mock(name=name) for name in SearchPresentationControls.__dataclass_fields__}
        controls.update(
            cancel_button=QPushButton(), more_button=QPushButton(), next_button=QPushButton(),
            search_button=QPushButton(), load_state=QLabel(), empty_notice=QLabel(), filter_scope_notice=QLabel(),
            status=QLabel(), total=QLabel(), results_heading=QLabel(), progress=QProgressBar(), search_bar=Bar(),
            model=SimpleNamespace(rows=[], photo_primary={}, logical_count=0), proxy=proxy,
            nas_filters=SimpleNamespace(base=NasQuery()),
            result_status=SimpleNamespace(present=Mock(), extra=''),
            search_state=SimpleNamespace(active=SimpleNamespace(query=NasQuery(text='report'))),
            connection_notice=SimpleNamespace(present=Mock(), blocked=False))
        controls['filters'].scope = QLabel()
        for widget in controls.values():
            if hasattr(widget, 'deleteLater') and not isinstance(widget, Mock):
                self.addCleanup(widget.deleteLater)
        self.controls = SimpleNamespace(**controls)
        self.related = Mock()
        self.related.spellings_pending.return_value = False
        self.related.spelling_extra_files.return_value = 0
        self.related.spelling_minimum.return_value = False
        self.related.load_step.return_value = 0
        self.related.status_details.return_value = '|details'
        self.related.summary_total.side_effect = lambda count, total, more: (total, more)
        self.related.spelling_wait_text.return_value = 'waiting for spellings'
        self.calls = Mock()
        context = SimpleNamespace(
            runtime=SimpleNamespace(), tasks=SimpleNamespace(action_id=None), services=self.services,
            query_state=self.query_state, search_progress=self.progress)
        actions = {name: getattr(self.calls, name) for name in SearchPresentationActions.__dataclass_fields__}
        actions.update(search_running=lambda: self.running, is_offline=lambda: self.offline,
                       entry_filter_scope_sentence=lambda: self.part.filter_scope_sentence(),
                       entry_count_presentation=lambda: self.part.count_presentation())
        self.runtime = context.runtime
        self.part = SearchPresentation(self.controls, context, SearchPresentationActions(**actions), self.related)

    def results(self, *, next_offset=None, total=5, failures=()):
        return SimpleNamespace(page=SimpleNamespace(next_offset=next_offset, total=total), account_failures=failures)

    def rows(self, *hits):
        self.controls.model.rows = [(item, None) for item in hits]
        self.controls.model.logical_count = self.controls.proxy.visible_hits = len(hits)

    def drive(self, **values):
        values = dict(dict(enabled=True, available=True, running=False, complete=True, incomplete=False,
                           status='drive status', end_message='', outcome_caption=lambda: 'drive outcome',
                           update_sections=Mock()), **values)
        self.services.drive = SimpleNamespace(**values)
        return self.services.drive


class CountTests(PresentationCase):
    def test_loaded_results_are_counted_by_source_and_kind(self):
        self.drive()
        self.rows(hit(1), hit(2), hit(3, is_dir=True), hit(4, source='drive'), hit(5, source='drive', is_dir=True))
        view = self.part.count_presentation()
        self.assertEqual((view.files, view.folders, view.drive_files, view.drive_folders, view.visible), (2, 1, 1, 1, 5))
        self.assertEqual((view.drive_enabled, view.drive_complete, view.drive_status, view.drive_state),
                         (True, True, 'drive status', 'drive outcome'))
        self.assertIsNone(view.native_file)

    def test_area_decides_whether_universal_search_counts(self):
        cases = ((NasQuery(text='report'), True, 'Shared with me'),
                 (NasQuery(text='report', where='shared'), False, 'Shared with me'),
                 (NasQuery(text='report', where='mydrive'), False, 'Synology Drive (My Files)'),
                 (NasQuery(labels=('label',)), False, 'Synology Drive (all areas)'),
                 (NasQuery(photos=True), False, 'Shared with me'),
                 (NasQuery(text='report', photos=True), True, 'Shared with me'))
        self.progress.native_counts = NativeCounts(9, 9, 0, 0, 0)
        for query, universal, scope in cases:
            with self.subTest(query=query):
                self.controls.search_state.active.query = query
                view = self.part.count_presentation()
                self.assertEqual((view.universal_applicable, view.drive_scope), (universal, scope))
                self.assertEqual(view.native_file, 9 if universal else None)

    def test_without_a_search_the_filters_decide_and_nothing_counts_as_searched(self):
        self.controls.search_state.active = None
        self.controls.nas_filters.base = NasQuery(where='mydrive')
        view = self.part.count_presentation()
        self.assertEqual((view.searched, view.universal_applicable), (False, False))

    def test_native_count_drops_files_of_several_accounts_and_photo_pairs(self):
        self.progress.native_counts = NativeCounts(9, 9, 0, 0, 0)
        self.rows(hit(1, universal_accounts=('a', 'b', 'c')), hit(2, is_dir=True, universal_accounts=('a', 'b')), hit(3))
        self.assertEqual(self.part.count_presentation().native_file, 9)
        self.runtime.account_search = object()
        self.assertEqual(self.part.count_presentation().native_file, 7)
        self.progress.native_counts = NativeCounts(1, 1, 0, 0, 0)
        self.assertEqual(self.part.count_presentation().native_file, 0)

    def test_spellings_extend_or_delay_the_native_count(self):
        self.progress.native_counts, self.progress.count_state = NativeCounts(9, 9, 0, 0, 0), 'confirmed'
        self.related.spelling_extra_files.return_value = 3
        self.related.spelling_minimum.return_value = True
        view = self.part.count_presentation()
        self.assertEqual((view.native_file, view.native_minimum, view.count_state, view.loading),
                         (12, True, 'confirmed', False))
        self.related.spellings_pending.return_value = True
        view = self.part.count_presentation()
        self.assertEqual((view.native_file, view.native_minimum, view.count_state, view.loading),
                         (None, False, 'pending', True))

    def test_lower_bound_only_before_the_count_request(self):
        self.rows(hit(1), hit(2, variant_index=1), hit(3, is_dir=True), hit(4, source='drive'))
        self.assertIsNone(self.part.count_presentation().native_lower_bound)
        self.progress.count_state = 'pending'
        self.assertEqual(self.part.count_presentation().native_lower_bound, 1)
        self.progress.count_id = 4
        self.assertIsNone(self.part.count_presentation().native_lower_bound)

    def test_universal_state_and_completeness(self):
        plain = dict(universal_error='', loading=False, prefetch_pending=False, search_aborted=False,
                     end_state='not_observed', stalled_offset=None, server_warning=False, expansion_limited=False,
                     memory_full=False, nas_end=None, step_done=False, paused=False, expansion_waiting=False)
        cases = (  # changed values; state, open, loading, incomplete, completed
            ({}, 'not yet confirmed', True, False, False, False),
            ({'universal_error': 'error', 'loading': True}, 'failed', True, True, False, False),
            ({'loading': True}, 'in progress', True, True, False, False),
            ({'prefetch_pending': True}, 'in progress', True, True, False, False),
            ({'search_aborted': True}, 'canceled', True, False, True, False),
            ({'search_aborted': True, 'end_state': 'observed'}, 'complete', False, False, True, False),
            ({'stalled_offset': 0}, 'limited', True, False, True, False),
            ({'server_warning': True}, 'limited', True, False, True, False),
            ({'expansion_limited': True, 'end_state': 'observed'}, 'limited', True, False, False, False),
            ({'expansion_waiting': True, 'end_state': 'observed'}, 'complete', False, False, False, False),
            ({'memory_full': True}, 'limited', True, False, True, False),
            ({'nas_end': 0}, 'limited', True, False, True, False),
            ({'step_done': True}, 'limited', True, False, False, False),
            ({'paused': True}, 'limited', True, False, True, False),
            ({'paused': True, 'end_state': 'observed'}, 'complete', False, False, False, True),
            ({'end_state': 'observed'}, 'complete', False, False, False, True),
        )
        for changes, *expected in cases:
            with self.subTest(changes=changes):
                for name, value in dict(plain, **changes).items():
                    setattr(self.progress, name, value)
                view = self.part.count_presentation()
                self.assertEqual([view.universal_state, view.universal_open, view.loading, view.incomplete,
                                  view.completed], expected)

    def test_drive_and_photos_keep_the_search_open(self):
        self.progress.end_state = 'observed'
        for values, loading, incomplete in (({}, False, False), ({'running': True}, True, False),
                                            ({'incomplete': True}, False, True)):
            with self.subTest(values=values):
                self.drive(**values)
                view = self.part.count_presentation()
                self.assertEqual((view.loading, view.incomplete, view.completed),
                                 (loading, incomplete, not (loading or incomplete)))
        self.drive(enabled=True, available=False)
        self.assertFalse(self.part.count_presentation().incomplete)
        self.progress.photos_id = 3
        self.assertTrue(self.part.count_presentation().loading)
        self.progress.photos_id = None
        for outcome, incomplete in (('incomplete', True), ('failed', True), ('complete', False)):
            self.progress.photos_outcome = outcome
            self.assertEqual(self.part.count_presentation().incomplete, incomplete)

    def test_photos_are_counted_only_with_a_photos_state(self):
        self.rows(hit(1, from_photos=True), hit(2, source='photos', from_photos=True))
        self.assertEqual(self.part.count_presentation().photos_matches, 0)
        self.progress.photos_status = 'complete'
        view = self.part.count_presentation()
        self.assertEqual((view.photos_status, view.photos_files, view.photos_matches), ('complete', 1, 2))

    def test_failed_accounts_are_named(self):
        self.progress.last_results = self.results(failures=('first', 'second'))
        self.progress.end_state = 'observed'
        view = self.part.count_presentation()
        self.assertEqual(view.count_error, 'Search incomplete for first, second')
        self.assertEqual((view.incomplete, view.completed, view.universal_state), (True, False, 'limited'))

    def test_active_result_filters_and_hidden_related_results(self):
        self.controls.proxy.filters = ResultFilters(text='x', exclude_recycle=True)
        self.controls.proxy.nas_predicate = object()
        names = self.part.count_presentation().local_filters
        self.assertEqual(len(names), 3)
        self.assertEqual(names[1:], ('Hide recycle bin', 'changed search filters on loaded results'))
        self.rows(hit(1), hit(2, variant_index=1), hit(3, variant_matches=(0, 1)), hit(4, source='drive', variant_index=1))
        self.assertEqual(self.part.count_presentation().related_hidden, 0)
        self.controls.proxy.inner.excluded_variants = {1}
        self.assertEqual(self.part.count_presentation().related_hidden, 1)


class LoadControlTests(PresentationCase):
    def notice(self):
        label = self.controls.empty_notice
        return label.property('emptyReason'), label.text()

    def test_empty_area_names_the_reason(self):
        self.part.update_load_controls()
        self.assertEqual(self.notice(), ('no_results', 'No documents found. Change the search text or broaden the filters.'))
        self.progress.search_aborted = True
        self.part.update_load_controls()
        self.assertEqual(self.notice()[0], 'aborted')
        self.assertTrue(self.controls.connection_notice.present.call_args.kwargs['aborted'])
        self.related.spellings_pending.return_value = True
        self.part.update_load_controls()
        self.assertEqual(self.notice(), ('spellings', 'waiting for spellings'))
        shown = self.controls.connection_notice.present.call_args.kwargs
        self.assertEqual((shown['loading'], shown['aborted'], shown['initial']), (True, False, False))
        self.related.spellings_pending.return_value = False
        self.progress.search_aborted, self.progress.last_results, self.progress.loading = False, None, True
        self.part.update_load_controls()
        self.assertEqual(self.notice(), ('loading', ''))
        self.progress.loading = False
        self.rows(hit(1))
        self.part.update_load_controls()
        self.assertEqual(self.notice(), ('', ''))
        self.controls.proxy.visible_hits = 0
        self.part.update_load_controls()
        self.assertEqual(self.notice(), ('filtered', 'No results match the current result filters. Reset the result filters.'))

    def test_running_drive_search_clears_the_empty_notice(self):
        drive = self.drive(running=True)
        self.part.update_load_controls()
        self.assertEqual(self.notice(), ('no_results', ''))
        self.assertTrue(self.controls.cancel_button.isEnabled())
        self.related.spellings_pending.return_value = True
        self.part.update_load_controls()
        self.assertEqual(self.notice(), ('spellings', 'waiting for spellings'))
        drive.update_sections.assert_called_with(presentation=self.controls.result_status.present.call_args.kwargs['presentation'])

    def test_scope_notice_for_filters_and_sorting(self):
        label = self.controls.filter_scope_notice
        self.rows(hit(1), hit(2))
        self.part.update_load_controls()
        self.assertTrue(label.isHidden())
        self.controls.proxy.inner.sortColumn = lambda: 2
        self.part.update_load_controls()
        self.assertEqual(label.property('scopeState'), ('sorted', 2, 5))
        self.assertFalse(label.isHidden())
        self.assertIn('Load all', label.property('scope_text'))
        self.controls.proxy.filters = ResultFilters(text='x')
        self.progress.nas_end = 2
        self.part.update_load_controls()
        self.assertEqual(label.property('scopeState'), ('filtered', 2, 5))
        self.assertNotIn('Load all', label.property('scope_text'))
        self.progress.original_total = 2
        self.part.update_load_controls()
        self.assertIsNone(label.property('scopeState'))
        self.assertTrue(label.isHidden())
        self.controls.proxy.filters = ResultFilters()
        self.progress.original_total, self.progress.excluded_variants = 9, {1}
        self.part.update_load_controls()
        self.assertEqual(label.property('scopeState'), ('filtered', 2, 9))

    def test_finished_counts_are_stored_once(self):
        self.query_state._history_pending_identity = 'identity'
        self.query_state.active_saved_name = 'saved'
        self.rows(hit(1))
        self.part.update_load_controls()
        self.controls.search_history.set_count.assert_not_called()
        self.progress.end_state = 'observed'
        self.drive(complete=False)
        self.part.update_load_controls()
        self.controls.search_history.set_count.assert_not_called()
        self.controls.saved_store.record_use.assert_called_once_with('saved', 1, increment=False)
        self.services.drive.complete = True
        self.controls.search_history.set_count.side_effect = OSError
        self.part.update_load_controls()
        self.part.update_load_controls()
        self.controls.search_history.set_count.assert_called_once_with('identity', 1)
        self.controls.saved_store.record_use.assert_called_once()
        self.assertIsNone(self.query_state._history_pending_identity)

    def test_progress_bar_with_and_without_a_percentage(self):
        bar = self.controls.progress
        self.rows(hit(1), hit(2, is_dir=True))
        self.progress.loading = True
        self.part.update_load_controls()
        self.assertEqual((bar.maximum(), bar.format(), bar.isHidden()), (0, 'Loading in progress', False))
        self.progress.native_counts = NativeCounts(4, 4, 0, 0, 0)
        self.part.update_load_controls()
        self.assertEqual((bar.maximum(), bar.value()), (4, 1))
        self.assertIn('%v / 4', bar.format())
        self.progress.loading, self.progress.native_counts = False, None
        self.part.update_load_controls()
        self.assertEqual((bar.maximum(), bar.value(), bar.isHidden()), (1, 1, True))

    def test_details_and_status_after_the_end(self):
        self.rows(hit(1))
        self.progress.end_state = 'observed'
        self.progress.native_counts = NativeCounts(4, 4, 0, 0, 0)
        self.progress.universal_error = 'reason'
        self.progress.last_results = self.results(failures=('first',))
        self.controls.model.logical_count = 3
        self.part.update_load_controls()
        shown = self.controls.result_status.present.call_args.kwargs
        self.assertEqual((shown['mismatch'], shown['files'], shown['total'], shown['loading']), (True, 1, 5, False))
        self.assertEqual(self.controls.result_status.extra,
                         '\nUniversal Search, error: reason\nSearch incomplete for first\nEnd of results observed from '
                         'an empty page; native result count is evaluated independently.|details')
        self.assertEqual(self.controls.status.text(), 'Search complete.')
        self.calls.maybe_probe_related.assert_called_once_with()
        self.controls.proxy.inner.excluded_variants = {0}
        self.part.update_load_controls()
        self.assertEqual(self.controls.status.text(), '3 result(s), including 1 hidden by Related terms')

    def test_offline_replaces_the_results_and_the_way_back(self):
        self.controls.connection_notice.blocked = True
        self.offline = True
        self.part.update_load_controls()
        self.calls.show_offline.assert_called_once_with()
        self.calls.restore_results_workspace.assert_not_called()
        self.offline = False
        self.part.update_load_controls()
        self.calls.restore_results_workspace.assert_called_once_with()

    def test_buttons_follow_the_loading_state(self):
        more, following, cancel = self.controls.more_button, self.controls.next_button, self.controls.cancel_button
        self.related.load_step.return_value = 500
        self.progress.last_results = self.results(next_offset=2)
        self.part.update_load_controls()
        self.assertEqual((more.isHidden(), more.text(), following.isHidden(), following.text()),
                         (False, 'Load all', False, 'Next 500'))
        self.assertFalse(cancel.isEnabled())
        self.progress.stalled_offset = 2
        self.part.update_load_controls()
        self.assertEqual((more.text(), more.property('loadCommand'), following.isHidden()), ('Retry', 'retry', True))
        self.running = self.progress.loading = True
        self.controls.search_button.setEnabled(False)
        self.part.update_load_controls()
        self.assertTrue(more.isHidden())
        self.assertTrue(cancel.isEnabled())
        self.assertTrue(self.controls.search_button.isEnabled())
        self.assertTrue(self.controls.search_bar.searching)


del PresentationCase

if __name__ == '__main__':
    unittest.main()
