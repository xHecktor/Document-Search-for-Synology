"""Number fields in the filter editor show only the digits a value needs."""

import unittest
from PySide6.QtCore import QLocale
from PySide6.QtWidgets import QApplication
from document_search.ui.condition_value import CompactNumber


class CompactNumberTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def field(self, decimals=12):
        field = CompactNumber()
        field.setLocale(QLocale(QLocale.Language.German, QLocale.Country.Germany))
        field.setRange(0, 1e18)
        field.setDecimals(decimals)
        return field

    def test_trailing_zeros_are_hidden(self):
        field = self.field()
        for value, text in ((1.0, "1"), (20.0, "20"), (1.5, "1,5"), (0.0, "0"), (1000.0, "1000")):
            field.setValue(value)
            self.assertEqual(field.textFromValue(field.value()), text)
            self.assertEqual(field.lineEdit().text(), text)

    def test_full_precision_is_kept(self):
        field = self.field()
        field.setValue(0.000000953674)
        self.assertEqual(field.lineEdit().text(), "0,000000953674")
        self.assertAlmostEqual(field.value(), 0.000000953674, places=12)
        self.assertAlmostEqual(field.valueFromText("2,25"), 2.25)


if __name__ == "__main__":
    unittest.main()
