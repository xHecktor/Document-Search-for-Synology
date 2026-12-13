import unittest
from unittest.mock import patch
from PySide6.QtWidgets import QApplication,QWidget,QLineEdit
from tests import test_ui as fixtures
from tests.test_ui import hit,page
from document_search.ui.search_help import SearchHelpPopup

class Availability0402(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    setUp=fixtures.UiTests.setUp
    tearDown=fixtures.UiTests.tearDown
    wait=fixtures.UiTests.wait
    search=fixtures.UiTests.search
    def test_two_states_end_search_without_blocking_controls(self):
        self.transport.responses=[page([hit('Example.pdf','/home/Drive/Example.pdf')])]
        selection = ('synology_pinned', 'online')
        with patch('document_search.diagnostics.event') as log:
            self.window.filters.availability.set_values(selection)
            self.window.filters.notify();self.search()
            self.wait(lambda: not self.window.filter_timer.isActive()
                      and self.window.proxy.filters.availability == selection)
            self.assertEqual(self.window.model.rowCount(), 1)
            self.assertTrue(self.window.progress.isHidden())
            self.assertTrue(self.window.search_input.isEnabled())
            self.assertTrue(self.window.search_input.help_action.isEnabled())
            self.assertIn('Always available locally, Online only',self.window.filters.scope.text())
            self.assertFalse(any(call.args[0]=='ui_exception' for call in log.call_args_list))
    def test_scope_failure_cannot_keep_progress_running(self):
        flow=self.window.search_flow_part
        self.window.progress.show()
        with patch.object(flow,'filter_scope_sentence',side_effect=KeyError('synthetic')),patch('document_search.diagnostics.event') as log:
            self.window.update_load_controls()
            self.assertTrue(self.window.progress.isHidden())
            self.assertEqual(self.window.filters.scope.text(),'')
            self.assertEqual(log.call_args.args[0],'ui_exception')

class HelpHeight0402(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def test_tall_window_does_not_stretch_past_intrinsic_content(self):
        window=QWidget();window.resize(1700,2600);anchor=QLineEdit(window);anchor.setGeometry(20,110,700,28)
        popup=SearchHelpPopup(window);window.show();popup.toggle_below(anchor)
        for _ in range(4):self.app.processEvents()
        maximum=popup.content_height()+popup.chrome_height(popup.width())
        self.assertLessEqual(popup.height(),maximum)
        self.assertLess(popup.height(),1300)
        window.close()
