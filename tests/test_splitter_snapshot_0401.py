"""Live widgets repaint at each drag step; only PDF raster requests may wait."""
import tempfile,unittest
from pathlib import Path
from PySide6.QtCore import Qt,QEvent,QPoint
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QWidget,QVBoxLayout,QLabel
from document_search.ui.kit import Splitter
from document_search.ui.splitter_metrics import MeasuredApplication
from document_search.ui.document_preview import DocumentPreview

class SnapshotTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=MeasuredApplication.instance() or MeasuredApplication([])
    def test_live_geometry_and_restore(self):
        window=QWidget();layout=QVBoxLayout(window);split=Splitter(Qt.Orientation.Horizontal);layout.addWidget(split)
        split.addWidget(QLabel('Synthetic result list'));window.preview=DocumentPreview();split.addWidget(window.preview)
        window.resize(1400,900);window.show();self.app.processEvents();handle=split.handle(1)
        QTest.mousePress(handle,Qt.MouseButton.LeftButton)
        try:
            with tempfile.TemporaryDirectory() as tmp:
                for index,width in enumerate((650,720,800,700)):
                    split.setSizes([width,1400-width]);self.app.processEvents()
                    preview=window.preview
                    for widget in (preview,preview.toolbar,preview.details,preview.pdf.viewport()):self.assertTrue(widget.updatesEnabled())
                    # Incremental and fresh widget drawing must agree outside the
                    # raster area. Files are synthetic and temporary.
                    before=preview.grab().toImage();preview.repaint();after=preview.grab().toImage()
                    self.assertEqual(before,after);self.assertTrue(before.save(str(Path(tmp)/f'drag-{index}.png')))
        finally:QTest.mouseRelease(handle,Qt.MouseButton.LeftButton);self.app.processEvents();window.close()
