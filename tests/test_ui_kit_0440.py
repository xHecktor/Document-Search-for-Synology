"""Baukasten: Rating, Chip(tone), ChipDelegate mit Hinweis-Pillen (Vorarbeit Auftrag 42, Teil F)."""
import os
import unittest
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor, QStandardItem, QStandardItemModel
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from document_search.ui import kit
from document_search.ui.kit import tokens
from document_search.ui.kit.table import CHIPS_ROLE, ChipDelegate


def near(color, target, tolerance=40):
    return all(abs(a - b) <= tolerance for a, b in zip(color.getRgb()[:3], QColor(target).getRgb()[:3]))


class RatingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def star_center(self, rating, index):
        step = rating.STAR + rating.GAP
        return QPoint(2 + index * step + rating.STAR // 2, rating.height() // 2)

    def test_display_only(self):
        rating = kit.Rating(4)
        self.addCleanup(rating.deleteLater)
        rating.resize(rating.sizeHint())
        self.assertEqual(rating.value(), 4)
        self.assertEqual(rating.accessibleName(), 'Bewertung: 4 von 5')
        self.assertEqual(rating.focusPolicy(), Qt.FocusPolicy.NoFocus)
        QTest.mouseClick(rating, Qt.MouseButton.LeftButton, pos=self.star_center(rating, 0))
        self.assertEqual(rating.value(), 4)
        image = rating.grab().toImage()
        p = tokens.palette(rating)
        self.assertTrue(near(image.pixelColor(self.star_center(rating, 0)), p.warning))
        self.assertFalse(near(image.pixelColor(self.star_center(rating, 4)), p.warning))

    def test_editable_mouse_and_keys(self):
        rating = kit.Rating(0, editable=True)
        self.addCleanup(rating.deleteLater)
        seen = []
        rating.changed.connect(seen.append)
        rating.resize(rating.sizeHint())
        rating.show()
        QTest.mouseClick(rating, Qt.MouseButton.LeftButton, pos=self.star_center(rating, 2))
        self.assertEqual(rating.value(), 3)
        QTest.mouseClick(rating, Qt.MouseButton.LeftButton, pos=self.star_center(rating, 2))
        self.assertEqual(rating.value(), 0)
        QTest.keyClick(rating, Qt.Key.Key_5)
        QTest.keyClick(rating, Qt.Key.Key_Right)
        QTest.keyClick(rating, Qt.Key.Key_Left)
        self.assertEqual(seen, [3, 0, 5, 4])
        rating.set_value(9)
        self.assertEqual(rating.value(), 5)
        self.assertEqual(rating.height(), tokens.HEIGHT_CONTROL)


class ChipToneTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_chip_tone(self):
        chip = kit.Chip('vermutlich', removable=False, tone='warning')
        self.addCleanup(chip.deleteLater)
        chip.resize(chip.sizeHint())
        p = tokens.palette(chip)
        self.assertTrue(near(chip.grab().toImage().pixelColor(3, chip.height() // 2), p.banner_warning, 12))
        chip.set_tone('default')
        self.assertTrue(near(chip.grab().toImage().pixelColor(3, chip.height() // 2), p.chip, 12))
        with self.assertRaises(ValueError):
            kit.Chip('x', tone='rot')
        with self.assertRaises(ValueError):
            chip.set_tone('rot')

    def test_chip_delegate_warning_pill(self):
        view = kit.Table(fill=0)
        self.addCleanup(view.deleteLater)
        model = QStandardItemModel(1, 1)
        item = QStandardItem('')
        item.setData([('vermutlich', 'warning')], CHIPS_ROLE)
        model.setItem(0, 0, item)
        view.setModel(model)
        delegate = ChipDelegate(view)
        view.setItemDelegateForColumn(0, delegate)
        view.resize(300, 80)
        view.show()
        QApplication.processEvents()
        rect = view.visualRect(model.index(0, 0))
        image = view.viewport().grab().toImage()
        p = tokens.palette(view)
        point = QPoint(rect.left() + 12, rect.center().y())
        self.assertTrue(near(image.pixelColor(point), p.banner_warning, 16))
        item.setData(['Urlaub'], CHIPS_ROLE)
        QApplication.processEvents()
        image = view.viewport().grab().toImage()
        self.assertTrue(near(image.pixelColor(point), p.chip, 16))


if __name__ == '__main__':
    unittest.main()
