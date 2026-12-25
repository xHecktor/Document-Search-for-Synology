import unittest

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from document_search.ui import kit


def setUpModule():
    global app
    app = QApplication.instance() or QApplication([])


class CheckMenuChoiceTests(unittest.TestCase):
    def menu(self):
        menu = kit.CheckMenu()
        self.addCleanup(menu.deleteLater)
        menu.addSection('Gemeint')
        menu.add_choice('Rechnung', 'Rechnung', 'meant', checked=True, note='von selbst gewählt')
        menu.add_choice('Reichung', 'Reichung', 'meant')
        menu.add_choice('rechung', 'rechung', 'meant', note='wie getippt')
        anchor = menu.add_check('auch „rechung“ mitsuchen', 'typed', checked=True)
        menu.add_check('Beleg', 'term:Beleg')
        return menu, anchor

    def test_exactly_one_choice_per_group(self):
        menu, _ = self.menu()
        changes = []
        menu.choice_changed.connect(lambda group, key: changes.append((group, key)))
        self.assertEqual(menu.choice('meant'), 'Rechnung')
        menu._checks['Reichung'].setChecked(True)
        self.assertEqual(menu.choice('meant'), 'Reichung')
        self.assertFalse(menu._checks['Rechnung'].isChecked())
        self.assertEqual(changes, [('meant', 'Reichung')])
        self.assertTrue(menu._checks['typed'].isChecked())

    def test_selected_choice_does_not_switch_off(self):
        menu, _ = self.menu()
        menu._select(menu._checks['Rechnung'])
        self.assertEqual(menu.choice('meant'), 'Rechnung')
        menu._select(menu._checks['term:Beleg'])
        menu._select(menu._checks['term:Beleg'])
        self.assertFalse(menu._checks['term:Beleg'].isChecked())

    def test_confirming_selected_choice(self):
        """Click, space or Enter on the choice that is already selected emit ``choice_confirmed``; a new choice only
        ``choice_changed``."""
        menu, _ = self.menu()
        changes, confirmed = [], []
        menu.choice_changed.connect(lambda group, key: changes.append((group, key)))
        menu.choice_confirmed.connect(lambda group, key: confirmed.append((group, key)))
        menu._select(menu._checks['Rechnung'])
        self.assertEqual(confirmed, [('meant', 'Rechnung')])
        self.assertEqual(changes, [])
        menu._select(menu._checks['rechung'])
        self.assertEqual(changes, [('meant', 'rechung')])
        self.assertEqual(confirmed, [('meant', 'Rechnung')])
        menu._select(menu._checks['rechung'])
        self.assertEqual(confirmed, [('meant', 'Rechnung'), ('meant', 'rechung')])
        menu._select(menu._checks['term:Beleg'])
        self.assertEqual(len(confirmed), 2)
        self.assertEqual(menu.choice('meant'), 'rechung')

    def test_confirming_with_keys_while_open(self):
        menu, _ = self.menu()
        confirmed = []
        menu.choice_confirmed.connect(lambda group, key: confirmed.append((group, key)))
        menu.popup(QPoint(10, 10))
        self.addCleanup(menu.close)
        QTest.qWait(20)
        menu.setActiveAction(menu._checks['Rechnung'])
        QTest.keyClick(menu, Qt.Key.Key_Space)
        self.assertEqual(confirmed, [('meant', 'Rechnung')])
        self.assertTrue(menu.isVisible())
        QTest.keyClick(menu, Qt.Key.Key_Return)
        self.assertEqual(confirmed, [('meant', 'Rechnung'), ('meant', 'Rechnung')])
        QTest.qWait(20)
        self.assertFalse(menu.isVisible())

    def test_only_keeps_choices(self):
        menu, _ = self.menu()
        menu.only('term:Beleg')
        self.assertEqual(menu.choice('meant'), 'Rechnung')
        self.assertTrue(menu._checks['term:Beleg'].isChecked())
        self.assertFalse(menu._checks['typed'].isChecked())

    def test_choice_icon_differs_from_box(self):
        menu, _ = self.menu()
        radio = menu._checks['Reichung'].icon().pixmap(14, 14).toImage()
        box = menu._checks['term:Beleg'].icon().pixmap(14, 14).toImage()
        self.assertNotEqual(radio, box)
        self.assertFalse(super(type(menu._checks['Reichung']), menu._checks['Reichung']).isCheckable())

    def test_set_tail_replaces_following_entries_while_open(self):
        menu, anchor = self.menu()
        menu.popup(QPoint(10, 10))
        self.addCleanup(menu.close)
        QTest.qWait(20)
        menu.set_tail(anchor, lambda m: (m.addSection('Ähnliche Begriffe zu „Reichung“'), m.add_check('Reihe', 'term:Reihe')))
        self.assertNotIn('term:Beleg', menu.state())
        self.assertIn('term:Reihe', menu.state())
        self.assertEqual(menu.choice('meant'), 'Rechnung')
        QTest.qWait(20)

    def test_an_open_menu_shows_all_entries_that_arrive_later(self):
        menu, anchor = self.menu()
        screen = QApplication.primaryScreen().availableGeometry()
        menu.popup(QPoint(screen.right() - 60, screen.bottom() - 60))
        self.addCleanup(menu.close)
        QTest.qWait(20)
        rows = int(screen.height() * 0.8 / menu.actionGeometry(menu.actions()[-1]).height())

        def fill(target):
            target.add_caption('W' * 5)
            for number in range(rows):
                target.add_check(f'Reihe {number}', f'term:{number}')

        menu.set_tail(anchor, fill)
        QTest.qWait(20)
        self.assertGreater(menu.sizeHint().height(), screen.height() * 2 // 3)
        self.assertLessEqual(menu.sizeHint().height(), screen.height())
        self.assertEqual(menu.size(), menu.sizeHint())
        self.assertTrue(screen.contains(menu.geometry()))

    def test_committed_includes_choice(self):
        menu, _ = self.menu()
        results = []
        menu.committed.connect(results.append)
        menu.popup(QPoint(10, 10))
        QTest.qWait(20)
        menu._checks['Reichung'].setChecked(True)
        menu.close()
        QTest.qWait(20)
        self.assertEqual(results[-1]['Reichung'], True)
        self.assertEqual(results[-1]['Rechnung'], False)


class SearchFieldReplaceTests(unittest.TestCase):
    def field(self, text):
        field = kit.SearchField(text)
        field.resize(500, 30)
        field.show()
        field.setFocus()
        self.addCleanup(field.close)
        return field

    def test_replace_keeps_cursor_and_undo(self):
        field = self.field('qy rechung reif')
        field.setCursorPosition(len(field.text()))
        replaced = []
        field.word_replaced.connect(lambda *args: replaced.append(args))
        self.assertEqual(field.replace_word(3, 10, 'Rechnung'), (3, 11))
        self.assertEqual(field.text(), 'qy Rechnung reif')
        self.assertEqual(field.cursorPosition(), len('qy Rechnung reif'))
        self.assertEqual(replaced, [(3, 11, 'Rechnung', 'rechung')])
        QTest.keyClick(field, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(field.text(), 'qy rechung reif')

    def test_backspace_right_after_reverts(self):
        field = self.field('rechung ')
        field.setCursorPosition(8)
        reverted = []
        field.replacement_reverted.connect(lambda *args: reverted.append(args))
        field.replace_word(0, 7, 'Rechnung')
        QTest.keyClick(field, Qt.Key.Key_Backspace)
        self.assertEqual(field.text(), 'rechung ')
        self.assertEqual(field.cursorPosition(), 8)
        self.assertEqual(reverted, [(0, 7, 'rechung')])

    def test_backspace_after_typing_is_normal(self):
        field = self.field('rechung ')
        field.setCursorPosition(8)
        field.replace_word(0, 7, 'Rechnung')
        QTest.keyClicks(field, 'u')
        QTest.keyClick(field, Qt.Key.Key_Backspace)
        self.assertEqual(field.text(), 'Rechnung ')

    def test_replaced_word_is_not_finished_again(self):
        field = self.field('')
        finished = []
        field.word_finished.connect(lambda start, end, word: finished.append(word))
        QTest.keyClicks(field, 'rechung ')
        field.replace_word(0, 7, 'Rechnung')
        QTest.keyClicks(field, 'urlaub ')
        self.assertEqual(finished, ['rechung', 'urlaub'])

    def test_replace_word_before_cursor_while_typing(self):
        field = self.field('')
        QTest.keyClicks(field, 'qy rechung urla')
        field.replace_word(3, 10, 'Rechnung')
        QTest.keyClicks(field, 'ub')
        self.assertEqual(field.text(), 'qy Rechnung urlaub')

    def test_changes_only_from_gui_thread(self):
        import threading
        field = self.field('qy rechung ')
        errors = []

        def worker():
            for call in (lambda: field.replace_word(3, 10, 'Rechnung'), lambda: field.set_marks([(3, 10)]),
                         lambda: field.set_changed_marks([])):
                try:
                    call()
                except RuntimeError as error:
                    errors.append(str(error))
        thread = threading.Thread(target=worker)
        thread.start()
        thread.join()
        self.assertEqual(len(errors), 3)
        self.assertEqual(field.text(), 'qy rechung ')

    def test_locate_finds_shifted_word(self):
        field = self.field('qy rechung urlab ')
        field.replace_word(3, 10, 'Rechnung')
        self.assertEqual(field.locate(11, 'urlab'), (12, 17))
        self.assertIsNone(field.locate(11, 'urlaub'))

    def test_changed_marks_and_tooltip_target(self):
        field = self.field('qy Rechnung')
        field.set_changed_marks([(3, 11, 'rechung')])
        self.assertEqual(field.changed_marks(), [(3, 11, 'rechung')])
        point = QPoint(int(field.text_x(6)), field.height() // 2)
        self.assertEqual(field.changed_at(point), (3, 11, 'rechung'))
        field.setText('qy Rechnungen')
        self.assertEqual(field.changed_marks(), [])
        field.setText('qy Rechnung')  # same word typed again: the dotted line stays away (#249)
        self.assertEqual(field.changed_marks(), [])
        self.assertEqual(field.changed_tip('rechung'), 'typed: “rechung” · Ctrl+Z or click: undo')


if __name__ == '__main__':
    unittest.main()
