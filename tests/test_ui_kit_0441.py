"""Baukasten: StepList für Assistenten (Vorarbeit Auftrag 42 Nachtrag C)."""
import os
import unittest
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import QApplication

from document_search.ui import kit
from document_search.ui.kit import tokens


def render(widget):
    widget.resize(widget.sizeHint().width(), widget.rows_height(widget.count()))
    widget.show()
    QApplication.processEvents()
    image = QImage(widget.size(), QImage.Format.Format_ARGB32)
    image.fill(0)
    widget.render(image)
    return image


def contains(image, rect, target, tolerance=40):
    want = QColor(target)
    for x in range(rect[0], rect[2]):
        for y in range(rect[1], rect[3]):
            color = image.pixelColor(x, y)
            if all(abs(a - b) <= tolerance for a, b in zip(color.getRgb()[:3], want.getRgb()[:3])):
                return True
    return False


class StepListTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def make(self):
        steps = kit.StepList(('Konto', 'Anmeldung', 'Speicherorte'))
        self.addCleanup(steps.deleteLater)
        return steps

    def test_states_and_validation(self):
        steps = self.make()
        self.assertEqual(steps.count(), 3)
        self.assertEqual(steps.state(0), 'offen')
        steps.set_state(0, 'fertig')
        self.assertEqual(steps.state(0), 'fertig')
        with self.assertRaises(ValueError):
            steps.set_state(1, 'erledigt')
        self.assertEqual(steps.width(), tokens.STEP_LIST_WIDTH)

    def test_disabled_step_does_not_emit(self):
        steps = self.make()
        steps.set_step_enabled(2, False)
        spy = QSignalSpy(steps.step_chosen)
        render(steps)
        for row in (1, 2):
            rect = steps.visualItemRect(steps.item(row))
            QTest.mouseClick(steps.viewport(), Qt.MouseButton.LeftButton, pos=rect.center())
        self.assertEqual([spy.at(i)[0] for i in range(spy.count())], [1])

    def test_paints_done_and_warning_tones(self):
        steps = self.make()
        steps.set_state(0, 'fertig')
        steps.set_state(1, 'warnung')
        image = render(steps)
        p = tokens.palette(steps)
        for row, tone in ((0, 'ready'), (1, 'warning')):
            rect = steps.visualItemRect(steps.item(row))
            box = (rect.left() + 12, rect.center().y() - 9, rect.left() + 31, rect.center().y() + 9)
            self.assertTrue(contains(image, box, p.color(tone)), tone)

    def test_optional_label_does_not_change_row_height(self):
        steps = self.make()
        steps.set_optional(2, True)
        self.assertEqual(steps.visualItemRect(steps.item(2)).height(), tokens.HEIGHT_ROW)

    def test_gallery_builds(self):
        from document_search.ui.kit import gallery
        window = gallery.build()
        self.addCleanup(window.deleteLater)
        self.assertTrue(window.findChildren(kit.StepList))



class MapIconTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_map_icons_draw(self):
        from document_search.ui.kit import icons
        for name in ('map', 'detach', 'fit'):
            self.assertIn(name, icons.NAMES)
            image = icons.pixmap(name, QColor('#000000'), size=32).toImage()
            dark = sum(1 for x in range(32) for y in range(32) if image.pixelColor(x, y).alpha() > 100)
            self.assertGreater(dark, 20, name)


if __name__ == '__main__':
    unittest.main()
