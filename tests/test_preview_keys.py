"""Keys of the preview: only its own shortcuts are taken."""
import unittest
from unittest.mock import patch

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QApplication, QWidget

from document_search.ui.preview_pane import PreviewPane

NONE, CONTROL, SHIFT = Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.ShiftModifier


class PreviewKeyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.pane = PreviewPane()
        self.addCleanup(self.pane.close)
        self.input = self.pane.input_routing

    def press(self, key, modifiers=NONE, *, target=None, kind=QEvent.Type.KeyPress, text=''):
        """(taken, called actions)"""
        calls = []
        def record(name):
            return lambda *args: calls.append((name, *args))
        pane = self.pane
        with patch.object(pane, 'focus_document_search', record('find')), patch.object(pane, 'move_match', record('match')), \
                patch.object(pane, 'escape_document_search', record('escape')), patch.object(pane, 'change_zoom', record('zoom')), \
                patch.object(pane.pdf, 'setZoomMode', record('pdf_fit')), patch.object(pane.image_view, 'fit', record('image_fit')):
            taken = self.input.eventFilter(target or pane, QKeyEvent(kind, key, modifiers, text))
        return taken, calls

    def test_search_keys_work_with_every_document(self):
        self.assertEqual(self.press(Qt.Key.Key_F, CONTROL), (True, [('find',)]))
        self.assertEqual(self.press(Qt.Key.Key_F3), (True, [('match', 1)]))
        self.assertEqual(self.press(Qt.Key.Key_F3, SHIFT), (True, [('match', -1)]))
        self.assertEqual(self.press(Qt.Key.Key_Escape), (True, [('escape',)]))

    def test_enter_belongs_to_the_search_fields(self):
        self.assertEqual(self.press(Qt.Key.Key_Return), (False, []))
        self.assertEqual(self.press(Qt.Key.Key_Return, target=self.pane.local_search), (True, [('match', 1)]))
        self.assertEqual(self.press(Qt.Key.Key_Return, SHIFT, target=self.pane.local_search), (True, [('match', -1)]))

    def test_zoom_only_for_pdf_and_image(self):
        self.pane.stack.setCurrentWidget(self.pane.pdf)
        self.assertEqual(self.press(Qt.Key.Key_0, CONTROL), (True, [('pdf_fit', self.pane.pdf.ZoomMode.FitInView)]))
        self.assertEqual(self.press(Qt.Key.Key_Plus, CONTROL), (True, [('zoom', 1.1)]))
        self.assertEqual(self.press(Qt.Key.Key_Minus, CONTROL), (True, [('zoom', 1 / 1.1)]))
        self.pane.stack.setCurrentWidget(self.pane.image_view)
        self.assertEqual(self.press(Qt.Key.Key_0, CONTROL), (True, [('image_fit',)]))
        other = next(self.pane.stack.widget(index) for index in range(self.pane.stack.count())
                     if self.pane.stack.widget(index) not in (self.pane.pdf, self.pane.image_view))
        self.pane.stack.setCurrentWidget(other)
        self.assertEqual(self.press(Qt.Key.Key_0, CONTROL), (False, []))

    def test_shortcut_override_reserves_the_key(self):
        self.assertEqual(self.press(Qt.Key.Key_F, CONTROL, kind=QEvent.Type.ShortcutOverride), (True, []))
        self.assertEqual(self.press(Qt.Key.Key_A, kind=QEvent.Type.ShortcutOverride), (False, []))

    def test_other_widgets_keep_their_keys(self):
        stranger = QWidget()
        self.addCleanup(stranger.deleteLater)
        self.assertEqual(self.press(Qt.Key.Key_F, CONTROL, target=stranger), (False, []))


if __name__ == '__main__':
    unittest.main()
