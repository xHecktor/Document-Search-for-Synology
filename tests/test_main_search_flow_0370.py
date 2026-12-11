import unittest
from unittest.mock import Mock
from tests.main_parts_fixture import part,composition
from document_search.ui.main.search_flow import SearchFlow,SearchFlowControls

class SearchFlowTests(unittest.TestCase):
    def setUp(self):
        self.part,self.parent=part(SearchFlow,SearchFlowControls);self.addCleanup(self.parent.close)
        self.part.busy_requested.connect(lambda request:request.resolve(None))
    def test_stale_count_is_not_applied(self):
        self.part.search_progress.count_id=3;self.part.search_progress.query_generation=2
        self.assertTrue(self.part.completed(1, 'native_counts', object()))
        self.assertIsNone(self.part.search_progress.native_counts)
        self.assertEqual(self.part.search_progress.count_id,3)
    def test_failed_fetch_keeps_loaded_results_and_records_resume_position(self):
        self.part.search_progress.fetch_id=3;self.part.search_progress.fetch_offset=20
        self.part.fail_action(3,'fetch','Synthetischer Fehler',False)
        self.assertEqual(self.part.search_progress.stalled_offset,20)
        self.assertIsNone(self.part.search_progress.fetch_id)
        self.part.controls.model.clear.assert_not_called()
    def test_finished_task_releases_only_its_context(self):
        self.part.tasks.jobs={3:Mock(kind='fetch'),4:Mock(kind='preview')}
        self.part.services.open_preview=Mock(contexts={3:object(),4:object()})
        refresh_facets = Mock()
        self.part.refresh_facets_requested.connect(
            lambda request: request.evaluate(lambda: refresh_facets(*request.args, **request.kwargs)))
        self.part.finished(3)
        refresh_facets.assert_called_once_with(flush_pending=True)
        self.assertEqual(set(self.part.tasks.jobs),{4})
        self.assertEqual(set(self.part.services.open_preview.contexts),{4})
    def test_composition_connects_success_to_connection_state(self):
        window=composition(self);window.search_flow_part.connection_confirmed.emit()
        self.assertEqual(window.connection_button.property('connectionState'),'connected')

    def test_deleting_related_panel_cancels_its_queued_preview(self):
        from PySide6.QtWidgets import QApplication
        from shiboken6 import delete,isValid
        timer=self.part.related.preview_timer;timer.start(0)
        delete(self.part.controls.filters.related_panel)
        QApplication.instance().processEvents()
        self.assertFalse(isValid(timer))
