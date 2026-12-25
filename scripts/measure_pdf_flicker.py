"""Measure how often the PDF preview draws a page without an image (white) while scrolling and zooming.

Runs without a screen (QT_QPA_PLATFORM=offscreen). Result per movement:
frames with a missing page image / all frames.
"""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QBuffer, QByteArray, QEventLoop, QIODevice, QTimer
from PySide6.QtGui import QFont, QPageSize, QPainter, QPdfWriter
from PySide6.QtPdf import QPdfDocument
from PySide6.QtWidgets import QApplication


def sample_pdf(pages=12):
    data = QByteArray()
    buf = QBuffer(data)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    writer = QPdfWriter(buf)
    writer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
    painter = QPainter(writer)
    painter.setFont(QFont("DejaVu Sans", 11))
    for page in range(pages):
        for line in range(60):
            painter.drawText(200, 300 + line * 220, f"Page {page + 1} line {line} " + "Lorem ipsum dolor sit amet " * 4)
        if page < pages - 1:
            writer.newPage()
    painter.end()
    buf.close()
    return data


def wait(ms):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def measure(viewer, step, count=80):
    counter = {"frames": 0, "white": 0}
    original = viewer.paintEvent

    def counted(event):
        original(event)
        counter["frames"] += 1
        # A new tile request is no longer a white frame: a previous scale or
        # whole-page preview may already cover it. Count actual draw coverage.
        if any(not drawn for drawn in viewer.last_frame_pages.values()):
            counter["white"] += 1

    viewer.paintEvent = counted
    try:
        for _ in range(count):
            step()
            viewer.viewport().repaint()
            wait(16)
    finally:
        viewer.paintEvent = original
    return counter["white"], counter["frames"]


def main():
    _app = QApplication.instance() or QApplication([])
    from document_search.ui.pdf_viewer import PdfViewer

    data = sample_pdf()
    buf = QBuffer(data)
    buf.open(QIODevice.OpenModeFlag.ReadOnly)
    doc = QPdfDocument()
    doc.load(buf)
    viewer = PdfViewer()
    viewer.resize(900, 700)
    viewer.show()
    viewer.setDocument(doc)
    viewer.document_changed()
    wait(800)
    bar = viewer.verticalScrollBar()
    zoom = [viewer.zoomFactor()]

    def zoom_step():
        zoom[0] *= 1.05
        viewer.setZoomFactor(zoom[0])

    for name, step in (
        ("Scrolling 40 px per step", lambda: bar.setValue(bar.value() + 40)),
        ("Scrolling back over pages already seen", lambda: bar.setValue(bar.value() - 40)),
        ("Zoom in 5% steps", zoom_step),
    ):
        white, frames = measure(viewer, step)
        print(f"{name}: {white}/{frames} frames with a missing page image", flush=True)
    viewer.prepare_close()
    doc.statusChanged.disconnect()
    os._exit(0)  # do not tear down Qt objects in random order


if __name__ == "__main__":
    main()
