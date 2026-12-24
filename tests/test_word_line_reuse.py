"""Reused words of the line “Searching for:” carry no menu of another word."""
import unittest
from types import SimpleNamespace

from PySide6.QtWidgets import QApplication, QMenu, QWidget

from document_search.testlauf_wait import wait_ms
from document_search.ui import kit
from document_search.ui.main.search_words import SearchWords


class ReusedWordMenuTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_word_without_menu_drops_the_old_one(self):
        root = QWidget()
        self.addCleanup(root.deleteLater)
        line = kit.WordLine(parent=root)
        flow = SearchWords.__new__(SearchWords)
        flow.controls = SimpleNamespace(search_bar=SimpleNamespace(word_line=line))
        flow._word_menu_line = line
        line.set_words([dict(text='rechung', key='w:0:7', kind='plain')])
        flow.bind_word_menus('rechung')
        link = line.links()[0]
        self.assertTrue(link.property('wordMenu'))
        menu = QMenu(root)
        link.set_menu(menu)
        destroyed = []
        menu.destroyed.connect(lambda *_: destroyed.append(True))
        # Same field, now a short word: no menu any more (``eligible`` from 4 letters on).
        line.set_words([dict(text='qy', key='w:0:2', kind='plain')])
        self.assertIs(line.links()[0], link)
        flow.bind_word_menus('qy')
        self.assertIsNone(getattr(link, '_word_menu', None))
        self.assertFalse(link.property('wordMenu'))
        self.assertIsNone(link.menu)
        wait_ms(30)  # ``deleteLater`` takes effect in an event loop
        self.assertTrue(destroyed, 'Das alte Menü wird freigegeben.')


if __name__ == '__main__':
    unittest.main()
