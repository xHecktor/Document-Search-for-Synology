"""One aligned search row, stable primary button and empty-field history access."""
import unittest
from unittest.mock import patch
from PySide6.QtCore import Qt,QPoint
from PySide6.QtTest import QTest
from tests import test_ui as fixture


class SearchBarTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=fixture.QApplication.instance() or fixture.QApplication([])
    setUp=fixture.UiTests.setUp
    tearDown=fixture.UiTests.tearDown
    wait=fixture.UiTests.wait
    def test_search_mode_primary_and_my_searches_align_and_do_not_change_width(self):
        w=self.window;w.resize(1280,800);self.app.processEvents()
        controls=(w.search_input,w.mode,w.search_button,w.saved_button)
        self.assertEqual(len({control.height() for control in controls}),1)
        positions=[control.mapTo(w,QPoint(0,0)).y() for control in controls]
        self.assertLessEqual(max(positions)-min(positions),1)
        self.assertEqual(w.saved_button.text(),'Meine Suchen')
        from document_search.ui.kit import MenuButton
        self.assertIsInstance(w.saved_button,MenuButton)
        width=w.search_button.width()
        for searching,dirty in ((True,False),(False,True),(False,False)):
            w.search_bar.set_searching(searching);w.search_bar.set_dirty(dirty);self.app.processEvents()
            self.assertEqual(w.search_button.width(),width)
        self.assertFalse(hasattr(w.search_bar,'expand_toggle'));self.assertNotIn(w.expand_check,w.mode.menu_.actions());self.assertEqual(w.expand_check.text(),'Ähnliche Begriffe')
    def test_empty_field_click_and_arrow_load_the_same_history_popup(self):
        w=self.window;w.search_history.add('Synthetische Anfrage');w.search_input.clear()
        QTest.mouseClick(w.search_input,Qt.MouseButton.LeftButton)
        self.wait(lambda:w.completer.popup().isVisible())
        self.assertTrue(w.completer.history_mode);w.completer.popup().hide()
        w.search_input.history_action.trigger();self.app.processEvents()
        self.assertTrue(w.completer.popup().isVisible());self.assertIn('Letzte Suchen',w.search_input.history_action.toolTip())

    def test_dirty_caption_tracks_available_width_without_losing_state(self):
        w=self.window
        w.resize(1280,800);self.app.processEvents()
        w.search_bar.set_dirty(True);self.app.processEvents()
        self.assertEqual(w.search_button.text(),'Suche aktualisieren')
        w.resize(640,360);self.app.processEvents()
        self.assertEqual(w.search_button.text(),'Neu suchen')
        w.resize(1280,800);self.app.processEvents()
        self.assertEqual(w.search_button.text(),'Suche aktualisieren')
