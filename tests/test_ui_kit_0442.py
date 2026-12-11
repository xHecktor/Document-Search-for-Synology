"""Baukasten: CheckGroup für Kästchen nebeneinander (Vorarbeit Auftrag 42 Nachtrag 3)."""
import os
import unittest
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtWidgets import QApplication, QWidget

from document_search.ui import kit


class CheckGroupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_boxes_left_aligned_in_order_with_own_text(self):
        host = QWidget()
        form = kit.Form(host)
        group = kit.CheckGroup([kit.CheckBox('Persönlicher Bereich'), kit.CheckBox('Freigegebener Bereich')])
        form.add_row('Konto A', group)
        host.resize(900, 120)
        host.show()
        QApplication.processEvents()
        first, second = group.boxes
        self.assertEqual(first.text(), 'Persönlicher Bereich')
        self.assertLess(first.geometry().right(), second.geometry().left())
        self.assertLessEqual(first.geometry().left(), 0)

    def test_add_keeps_boxes_before_stretch(self):
        group = kit.CheckGroup([kit.CheckBox('Tags')])
        added = group.add(kit.CheckBox('Personen'))
        group.resize(600, 40)
        group.show()
        QApplication.processEvents()
        self.assertIs(group.boxes[-1], added)
        self.assertLess(group.boxes[0].geometry().right(), added.geometry().left())
        self.assertLess(added.geometry().right(), 300)


class StatusLineToneTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_detail_tone_colours_plain_text(self):
        from document_search.ui.kit import tokens
        line = kit.StatusLine('neutral', 'Erika', '· angemeldet')
        muted = tokens.palette(line).muted
        self.assertIn(muted, line.detail.styleSheet())
        line.set_detail_tone('ready')
        self.assertIn(tokens.color(line, 'ready').name(), line.detail.styleSheet())
        self.assertEqual(line.detail.text(), '· angemeldet')
        line.set_detail_tone(None)
        self.assertIn(muted, line.detail.styleSheet())


def tearDownModule():
    # Eigene Fenster schließen, damit nachfolgende Module im selben Prozess
    # (Testlauf-Prüfung „Fremde Fenster“) sie nicht sehen.
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    if app is not None:
        for widget in app.topLevelWidgets():
            widget.close()
            widget.deleteLater()
        app.processEvents()


if __name__ == '__main__':
    unittest.main()
