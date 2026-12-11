"""Actual PDF rendering, fixed grid reuse and fallback while rendering stalls."""
import time
import math
import unittest
from unittest.mock import patch

from PySide6.QtCore import QBuffer, QIODevice, QRectF, QSize
from PySide6.QtGui import QImage, QColor
from PySide6.QtPdf import QPdfDocument, QPdfDocumentRenderOptions
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from document_search.ui.pdf_viewer import PdfViewer
from scripts.messen_pdf_flackern import beispiel_pdf, messen


class PdfTileTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def wait(self, predicate):
        end = time.monotonic()+8
        while not predicate() and time.monotonic() < end:
            self.app.processEvents()
            QTest.qWait(5)
        self.assertTrue(predicate())

    def setUp(self):
        self.view = PdfViewer()
        self.data = beispiel_pdf(4)
        self.buffer = QBuffer(self.data)
        self.buffer.open(QIODevice.OpenModeFlag.ReadOnly)
        self.document = QPdfDocument(self.view)
        self.document.load(self.buffer)
        self.view.resize(900, 700)
        self.view.show()
        self.view.setDocument(self.document)
        self.view.document_changed()
        # Warm only small whole-page fallbacks. All off-screen high-resolution
        # areas are still cold, so movement really requires new tiles.
        for page in range(4):
            key = self.view.overview_key(page)
            from PySide6.QtCore import QRect
            self.view.request_image(key, QRect(0, 0, key[2], key[3]))
        self.wait(lambda: all(self.view.overview_key(page) in self.view.cache for page in range(4)))

    def tearDown(self):
        self.view.prepare_close()
        self.document.statusChanged.disconnect()
        self.document.close()
        self.buffer.close()
        self.view.close()
        self.app.processEvents()

    def test_measurement_scroll_back_and_zoom_have_no_frames_without_image(self):
        bar = self.view.verticalScrollBar()
        for step in (lambda: bar.setValue(bar.value()+40),
                     lambda: bar.setValue(bar.value()-40),
                     lambda: self.view.setZoomFactor(self.view.zoomFactor()*1.05)):
            white, frames = messen(self.view, step, anzahl=80)
            self.assertGreater(frames, 0)
            self.assertEqual(white, 0)
            self.assertLessEqual(sum(image.sizeInBytes() for key,image in self.view.cache.items() if key[4]!=-1),self.view.CACHE_BYTES)
            self.assertLessEqual(sum(image.sizeInBytes() for key,image in self.view.cache.items() if key[4]==-1),self.view.OVERVIEW_BYTES)

    def test_grid_keys_are_independent_of_pixel_scroll_offset(self):
        visible = QRectF(0, 0, 900, 700)
        before = {item[2] for item in self.view.tile_keys(0, QRectF(0, -100, 1000, 1400), visible, 1)}
        after = {item[2] for item in self.view.tile_keys(0, QRectF(0, -105, 1000, 1400), visible, 1)}
        self.assertTrue(before)
        self.assertEqual(before, after)

    def test_slow_rendering_draws_the_cached_fallback_and_debounces_zoom(self):
        view = self.view
        for key in list(view.cache):
            if key[4] >= 0:
                view.remove_cached(key)
        view.pending.clear()
        overview = view.overview_key(0)
        view.remove_cached(overview)
        image = QImage(overview[2], overview[3], QImage.Format.Format_ARGB32)
        image.fill(QColor("#c07129"))
        view.cache[overview] = image
        view.cache_bytes += image.sizeInBytes()
        requests = []

        def slow_request(*args):
            requests.append(args)
            return -len(requests)

        with patch.object(view.renderer, "requestPage", side_effect=slow_request):
            view.setZoomFactor(2)
            view.viewport().repaint()
            self.assertTrue(view.zoom_timer.isActive())
            self.assertEqual(requests, [])
            self.assertTrue(view.last_frame_pages[0])
            rendered = view.viewport().grab().toImage()
            center = view.viewport().rect().center()
            dpr = rendered.devicePixelRatio()
            self.assertEqual(rendered.pixelColor(round(center.x()*dpr), round(center.y()*dpr)), QColor("#c07129"))
            self.wait(lambda: not view.zoom_timer.isActive())
            view.viewport().repaint()
            self.assertTrue(requests)
            self.assertTrue(view.last_frame_pages[0])

    def test_cache_limit_prefers_other_scales_and_retains_whole_page_fallback(self):
        view = self.view
        view.CACHE_BYTES = 4*1024*1024
        image = QImage(512, 512, QImage.Format.Format_ARGB32)
        image.fill(QColor("#769bbb"))
        for index in range(12):
            key = (view.generation, 0, 999, 999, index, 0)
            view.pending[-index-1] = key
            view.page_rendered(0, QSize(512, 512), image, QPdfDocumentRenderOptions(), -index-1)
            self.assertLessEqual(sum(image.sizeInBytes() for key,image in view.cache.items() if key[4]!=-1),view.CACHE_BYTES)
            self.assertLessEqual(sum(image.sizeInBytes() for key,image in view.cache.items() if key[4]==-1),view.OVERVIEW_BYTES)
            self.assertEqual(view.cache_bytes, sum(i.sizeInBytes() for i in view.cache.values()))
            self.assertIn(view.overview_key(0), view.cache)
        old_tiles = {key for key in view.cache if key[4] >= 0}
        current = (view.generation, 0, math.ceil(view.pages[0].width()*view.devicePixelRatioF()),
                   math.ceil(view.pages[0].height()*view.devicePixelRatioF()), 0, 0)
        view.pending[-300] = current
        view.page_rendered(0, QSize(512, 512), image, QPdfDocumentRenderOptions(), -300)
        self.assertIn(current, view.cache)
        self.assertTrue(old_tiles - set(view.cache))
        self.assertIn(view.overview_key(0), view.cache)
        old = list(view.cache)
        view.pending[-99] = (view.generation-1, 0, 999, 999, 0, 0)
        view.page_rendered(0, QSize(512, 512), image, QPdfDocumentRenderOptions(), -99)
        self.assertEqual(list(view.cache), old)
