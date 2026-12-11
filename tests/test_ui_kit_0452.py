import unittest

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMenu

from document_search.ui import kit


def setUpModule():
    global app
    app = QApplication.instance() or QApplication([])


class SearchFieldTests(unittest.TestCase):
    def field(self, text=''):
        field = kit.SearchField(text)
        field.resize(500, 30)
        field.show()
        self.addCleanup(field.close)
        finished = []
        field.word_finished.connect(lambda start, end, word: finished.append(word))
        return field, finished

    def test_separator_finishes_previous_word_once(self):
        field, finished = self.field()
        field.setFocus()
        QTest.keyClicks(field, 'rechung ')
        self.assertEqual(finished, ['rechung'])
        QTest.keyClicks(field, 'reif')
        self.assertEqual(finished, ['rechung'])
        QTest.keyClicks(field, ' ')
        self.assertEqual(finished, ['rechung', 'reif'])

    def test_pause_finishes_word_at_cursor(self):
        field, finished = self.field()
        field._pause.setInterval(30)
        field.setFocus()
        QTest.keyClicks(field, 'qy zor reifn')
        self.assertEqual(finished, ['qy', 'zor'])
        QTest.qWait(80)
        self.assertEqual(finished, ['qy', 'zor', 'reifn'])

    def test_changed_word_is_reported_again(self):
        field, finished = self.field()
        field.setFocus()
        QTest.keyClicks(field, 'reifn ')
        field.setCursorPosition(5)
        QTest.keyClick(field, Qt.Key.Key_Backspace)
        QTest.keyClicks(field, 'en')
        field.finish_all()
        self.assertEqual(finished, ['reifn', 'reifen'])

    def test_same_word_is_reported_again_after_clear(self):
        field, finished = self.field()
        field.setFocus()
        QTest.keyClicks(field, 'rechung ')
        field.clear()
        QTest.keyClicks(field, 'rechung ')
        self.assertEqual(finished, ['rechung', 'rechung'])
        field.setText('rechung ')
        field.reset_words()
        field.finish_all()
        self.assertEqual(finished, ['rechung', 'rechung', 'rechung'])

    def test_quoted_phrase_is_one_word(self):
        field, _ = self.field('a "lange phrase" b')
        self.assertEqual(field.word_at(5), (2, 16))

    def test_marks_disappear_when_text_changes(self):
        field, _ = self.field('qy reifn')
        field.set_marks([(3, 8)])
        self.assertEqual(field.marks(), [(3, 8)])
        field.setText('qy reifen')
        self.assertEqual(field.marks(), [])

    def test_text_x_grows_with_position(self):
        field, _ = self.field('qy zor reifn')
        self.assertLess(field.text_x(0), field.text_x(3))
        self.assertLess(field.text_x(3), field.text_x(12))

    def test_context_menu_puts_word_menu_above_edit_actions(self):
        field, _ = self.field('qy reifn')
        calls = []
        word_menu = kit.CheckMenu(field)

        def provider(start, end):
            calls.append((start, end))
            word_menu.add_check('Reifen', 'Reifen')
            return word_menu

        field.word_menu_provider = provider
        point = QPoint(int(field.text_x(5)), field.height() // 2)
        from PySide6.QtGui import QContextMenuEvent
        field.contextMenuEvent(QContextMenuEvent(QContextMenuEvent.Reason.Mouse, point, field.mapToGlobal(point)))
        self.assertEqual(calls, [(3, 8)])
        texts = [action.text() for action in word_menu.actions()]
        self.assertEqual(texts[0], 'Reifen')
        self.assertTrue(any(action.isSeparator() for action in word_menu.actions()))
        self.assertGreater(len(texts), 3)
        word_menu.close()


class WordLineTests(unittest.TestCase):
    def line(self, width=900):
        line = kit.WordLine()
        line.resize(width, 40)
        line.show()
        self.addCleanup(line.close)
        return line

    def items(self):
        return [dict(text='qy'), dict(text='zor'), dict(text='reifn', kind='typo'),
                dict(text='Rechnung', key='rechung', kind='choice', extra='+1', tooltip='rechung oder Rechnung')]

    def test_words_kinds_and_keys(self):
        line = self.line()
        line.set_words(self.items())
        self.assertEqual([link.key for link in line.links()], ['qy', 'zor', 'reifn', 'rechung'])
        self.assertEqual(line.link('reifn').kind, 'typo')
        self.assertEqual(line.link('rechung').toolTip(), 'rechung oder Rechnung')
        self.assertIn('+1', line.link('rechung').text())

    def test_menu_requested_carries_key(self):
        line = self.line()
        line.set_words(self.items())
        keys = []
        line.menu_requested.connect(keys.append)
        line.link('rechung').menu_requested.emit()
        self.assertEqual(keys, ['rechung'])

    def test_scope_is_shortened_but_words_are_not(self):
        line = self.line(520)
        line.set_words(self.items())
        line.set_scope('in Name oder Inhalt · Deine Dateien (Universal Search), Für mich freigegeben (Synology Drive)')
        app.processEvents()
        for link in line.links():
            self.assertGreaterEqual(link.width(), link.sizeHint().width())
            self.assertLessEqual(link.geometry().right(), line.width())
        self.assertTrue(line.scope.isVisible())
        self.assertTrue(line.scope.is_elided())

    def test_words_wrap_instead_of_shortening(self):
        line = self.line(260)
        line.set_words([dict(text=word) for word in 'steuer bescheid 2024 nebenkosten abrechnung vermieter'.split()])
        app.processEvents()
        self.assertGreater(line.heightForWidth(260), line.heightForWidth(2000))
        self.assertTrue(all(link.geometry().right() <= 260 for link in line.links()))

    def test_empty_text_stays_on_one_line_beside_label(self):
        line = self.line(900)
        line.set_empty('noch nichts eingegeben')
        app.processEvents()
        self.assertFalse(line.empty.wordWrap())
        self.assertEqual(line.empty.geometry().top(), line.label.geometry().top())
        self.assertGreaterEqual(line.empty.width(), line.empty.sizeHint().width())

    def test_height_is_one_line_without_words(self):
        line = self.line()
        line.set_empty('noch nichts eingegeben')
        empty_height = line.heightForWidth(900)
        line.set_words(self.items())
        self.assertEqual(line.heightForWidth(900), empty_height)


def tearDownModule():
    for widget in QApplication.topLevelWidgets():
        widget.close()
