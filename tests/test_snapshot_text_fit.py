"""The clipping check of the pseudo-language measurement (``text_fits``).

With fractional font metrics (Windows, DirectWrite, display scale 125 % or 150 %)
the integer ``boundingRect`` of a wrapped label rounds the line height up: a
count such as "4" needs 15 px there while ``QFontMetrics.height()`` and the
label are 14 px. Such a text is not clipped. A text that really does not fit,
by a whole line or by more than half a pixel, must still be found.
"""

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QRect, QRectF
from PySide6.QtGui import QFontMetrics, QFontMetricsF
from PySide6.QtWidgets import QApplication, QDialog, QLabel, QVBoxLayout

from document_search.testlauf_44_43_a import measure_dialog, text_fits


class _Integer:
    """Integer metrics as measured on Windows at 150 % (Hint "4" in the filter bar)."""

    def __init__(self, height):
        self.needed = height

    def boundingRect(self, *args):
        return QRect(0, 0, 7, self.needed)


class _Fractional:
    def __init__(self, height):
        self.needed = height

    def boundingRect(self, *args):
        return QRectF(0, 0, 6.6, self.needed)


class TextFitTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def wrapped(self, text, height, width=41):
        label = QLabel(text)
        label.setWordWrap(True)
        label.setFixedSize(width, height)
        self.addCleanup(label.deleteLater)
        return label

    def test_a_line_rounded_up_by_fractional_metrics_fits(self):
        label = self.wrapped("4", 14)
        fits, branch, needed = text_fits(label, "4", QRect(0, 0, 41, 14), _Integer(15), _Fractional(14.4))
        self.assertEqual((fits, branch, needed), (True, "word_wrap", (7, 15)))

    def test_more_than_half_a_pixel_too_low_is_clipped(self):
        label = self.wrapped("4", 14)
        fits, _, _ = text_fits(label, "4", QRect(0, 0, 41, 14), _Integer(15), _Fractional(14.6))
        self.assertFalse(fits)

    def test_a_whole_line_too_low_is_clipped(self):
        label = self.wrapped("4", 14)
        fits, _, _ = text_fits(label, "4", QRect(0, 0, 41, 14), _Integer(29), _Fractional(28.8))
        self.assertFalse(fits)

    def test_real_labels_wrapped_into_a_single_line_or_squeezed_are_found(self):
        metrics = QFontMetrics(self.app.font())
        line = metrics.height()
        long_text = "synthetic " * 6
        fitting = self.wrapped("4", line)
        two_lines = self.wrapped(long_text, line, width=metrics.horizontalAdvance(long_text) // 2)
        squeezed = self.wrapped("4", line - 4)
        exact = QFontMetricsF(self.app.font())
        for label, expected in ((fitting, True), (two_lines, False), (squeezed, False)):
            with self.subTest(text=label.text(), height=label.height()):
                fits, _, _ = text_fits(label, label.text(), label.contentsRect(), metrics, exact)
                self.assertEqual(fits, expected)

    def test_measure_dialog_lists_a_squeezed_hint(self):
        dialog = QDialog()
        self.addCleanup(dialog.deleteLater)
        layout = QVBoxLayout(dialog)
        squeezed = QLabel("[Synthetic]")
        squeezed.setWordWrap(True)
        squeezed.setObjectName("squeezed")
        squeezed.setFixedHeight(QFontMetrics(squeezed.font()).height() - 4)
        fitting = QLabel("[Synthetic]")
        fitting.setWordWrap(True)
        fitting.setObjectName("fitting")
        layout.addWidget(squeezed)
        layout.addWidget(fitting)
        dialog.resize(300, 200)
        dialog.show()
        self.app.processEvents()
        result = measure_dialog(dialog, include_geometry=True)
        self.assertEqual(result["abgeschnitten_ohne_tooltip"], ["squeezed"])
        self.assertEqual(result["text_geometrie"]["squeezed"]["branch"], "word_wrap")


if __name__ == "__main__":
    unittest.main()
