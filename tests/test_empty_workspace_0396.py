"""N3: real searches and exclusive full-height result/empty pages."""
import unittest
from PySide6.QtWidgets import QStackedWidget
from tests import test_ui as fixture
from tests.test_client import page,hit


class EmptyWorkspaceTests(unittest.TestCase):
    setUpClass=classmethod(fixture.UiTests.setUpClass.__func__)
    setUp=fixture.UiTests.setUp
    tearDown=fixture.UiTests.tearDown
    wait=fixture.UiTests.wait
    def search_rows(self,rows):
        self.transport.responses=[page(rows)]
        self.window.search_input.setText('synthetic-empty-state');self.window.start_search()
        self.wait(lambda:not self.window.jobs and not self.window.prefetch_pending)
        self.app.processEvents()
    def assert_empty_geometry(self):
        w=self.window;notice=w.connection_notice;stack=notice.body_stack
        self.assertIsInstance(stack,QStackedWidget);self.assertIs(stack.currentWidget(),notice.empty_scroll)
        self.assertFalse(w.table.isVisible());self.assertFalse(w.tiles.stack.isVisible())
        self.assertTrue(notice.empty.isVisible())
        self.assertAlmostEqual(notice.empty_scroll.height(),stack.contentsRect().height(),delta=2)
        self.assertAlmostEqual(notice.empty.height(),notice.empty_scroll.viewport().height(),delta=2)
    def test_first_steps_are_a_full_stack_page_without_zero_filter_lists(self):
        w=self.window;notice=w.connection_notice
        self.assertIs(notice.body_stack.currentWidget(),notice.start_scroll)
        self.assertTrue(w.start_panel.isVisible());self.assertFalse(w.table.isVisible())
        self.assertAlmostEqual(notice.start_scroll.height(),notice.body_stack.contentsRect().height(),delta=2)
        self.assertEqual(w.filters.empty_hint.text(),'Filter erscheinen nach der ersten Suche.')
        self.assertFalse(w.filters.body_widget.isVisible());self.assertFalse(w.filters.reset_button.isVisible())
    def test_zero_hit_search_uses_whole_result_height_and_filter_hint(self):
        self.search_rows([]);self.assert_empty_geometry()
        self.assertEqual(self.window.connection_notice.empty.title.text(),'Keine Treffer')
        self.assertEqual(self.window.filters.empty_hint.text(),'Keine Treffer zum Filtern.')
        self.assertFalse(self.window.filters.body_widget.isVisible())
        empty=self.window.connection_notice.empty
        self.assertAlmostEqual((empty.symbol.y()+empty.text.y()+empty.text.height())/2,empty.rect().center().y(),delta=2)
        self.assertAlmostEqual(empty.text.geometry().center().x(),empty.rect().center().x(),delta=2)
    def test_active_filters_survive_a_zero_loaded_result_and_can_be_reset(self):
        w=self.window;w.filters.text.setText('synthetic-filter');self.search_rows([])
        self.assertEqual(w.filters.text.text(),'synthetic-filter');self.assertTrue(w.filters.empty_reset_button.isVisible())
        self.assertTrue(w.filters.active_bar.isVisible());self.assertFalse(w.filters.body_widget.isVisible())
        w.filters.empty_reset_button.click();self.wait(lambda:not w.filters.current.text and not w.filters.empty_reset_button.isVisible())
        self.assertFalse(w.filters.empty_reset_button.isVisible());self.assert_empty_geometry()
    def test_filters_remain_editable_and_reset_restores_loaded_rows(self):
        w=self.window;self.search_rows([hit('Synthetic.pdf','/Synthetic/Synthetic.pdf')])
        w.filters.text.setText('no-such-synthetic-name');self.wait(lambda:w.proxy.visible_hits==0)
        self.assert_empty_geometry();self.assertTrue(w.filters.body_widget.isVisible());self.assertTrue(w.filters.reset_button.isVisible())
        self.assertEqual(w.filters.text.text(),'no-such-synthetic-name');self.assertTrue(w.filters.active_bar.isVisible())
        w.filters.reset_button.click();self.wait(lambda:w.proxy.visible_hits==1)
        self.assertTrue(w.table.isVisible());self.assertFalse(w.connection_notice.empty_scroll.isVisible())
    def test_offline_empty_uses_full_page_but_cached_rows_keep_banner_and_table(self):
        w=self.window;w.set_connection_status('DSM nicht erreichbar');self.app.processEvents();self.assert_empty_geometry()
        self.assertTrue(w.reconnect_button.isVisible());self.assertEqual(w.connection_notice.empty.title.text(),'Verbindung unterbrochen')
        w.set_connection_status('Verbunden');self.search_rows([hit('Synthetic.pdf','/Synthetic/Synthetic.pdf')])
        w.set_connection_status('DSM nicht erreichbar');self.app.processEvents()
        self.assertTrue(w.connection_notice.banner.isVisible());self.assertTrue(w.table.isVisible());self.assertFalse(w.connection_notice.empty_scroll.isVisible())
        self.assertEqual(len(w.model.rows),1)
        w.filters.text.setText('no-such-cached-name');self.wait(lambda:w.proxy.visible_hits==0)
        self.assert_empty_geometry();self.assertTrue(w.connection_notice.banner.isVisible());self.assertEqual(len(w.model.rows),1)
    def test_view_changes_never_reveal_an_empty_table_or_tiles(self):
        self.search_rows([]);w=self.window
        for mode in ('compact','snippets','tiles_medium','tiles_large'):
            w.set_result_view(mode);self.app.processEvents();self.assert_empty_geometry()
