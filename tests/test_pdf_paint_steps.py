"""What the PDF view paints while the window is dragged and while no sharp image exists."""
import unittest

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QApplication

from document_search.ui.pdf_viewer import PdfViewer


def plain(width, height, color):
    image = QImage(width, height, QImage.Format.Format_RGB32)
    image.fill(color)
    return image


class PaintStepTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.view = PdfViewer()
        self.addCleanup(self.view.close)
        self.view.pages = [QRectF(0, 0, 32, 32)]
        self.view.page_sizes = [QSize(32, 32)]
        self.view._visible_pages = {0}
        self.requested = []
        self.view.request_image = lambda key, clip: self.requested.append(key)

    def paint(self):
        canvas = plain(32, 32, Qt.GlobalColor.white)
        painter = QPainter(canvas)
        try:
            target = QRectF(0, 0, 32, 32)
            drawn = self.view.paint_page_image(painter, 0, target, target, 1)
        finally:
            painter.end()
        return drawn, canvas.pixelColor(16, 16).name()

    def drag(self):
        self.app._splitter_frame = {'window': self.view.window()}
        self.addCleanup(delattr, self.app, '_splitter_frame')

    def test_dragging_paints_the_largest_image_without_requests(self):
        generation = self.view.generation
        self.view.cache[self.view.overview_key(0)] = plain(32, 32, Qt.GlobalColor.red)
        self.view.cache[(generation, 0, 64, 64, -3, -3)] = plain(64, 64, Qt.GlobalColor.blue)
        self.view.cache[(generation, 0, 32, 32, 0, 0)] = plain(32, 32, Qt.GlobalColor.green)
        self.drag()
        self.assertEqual(self.paint(), (True, '#0000ff'))
        self.assertEqual(self.requested, [])

    def test_dragging_without_an_image_requests_the_tile(self):
        self.drag()
        self.assertEqual(self.paint(), (False, '#ffffff'))
        self.assertEqual(self.requested, [(self.view.generation, 0, 32, 32, 0, 0)])

    def test_fallbacks_until_the_tile_is_ready(self):
        generation = self.view.generation
        self.view.cache[self.view.overview_key(0)] = plain(32, 32, Qt.GlobalColor.red)
        self.assertEqual(self.paint(), (True, '#ff0000'))
        self.view.cache[(generation, 0, 64, 64, 0, 0)] = plain(64, 64, Qt.GlobalColor.blue)
        self.assertEqual(self.paint(), (True, '#0000ff'))
        self.view.cache[(generation, 0, 32, 32, 0, 0)] = plain(32, 32, Qt.GlobalColor.green)
        self.requested.clear()
        self.assertEqual(self.paint(), (True, '#00ff00'))
        self.assertEqual(self.requested, [])

    def test_whole_page_target(self):
        self.view.whole_page_render = True
        self.assertEqual(self.paint(), (False, '#ffffff'))
        self.assertEqual(self.requested, [(self.view.generation, 0, 32, 32, 0, 0)])
        self.view.cache[(self.view.generation, 0, 32, 32, -2, -2)] = plain(32, 32, Qt.GlobalColor.green)
        self.assertEqual(self.paint(), (True, '#00ff00'))


if __name__ == '__main__':
    unittest.main()
