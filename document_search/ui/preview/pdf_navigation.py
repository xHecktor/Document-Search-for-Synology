"""Page navigation exposed by the PDF viewport."""

from PySide6.QtCore import QObject, QPointF, Signal


class PdfNavigator(QObject):
    currentPageChanged = Signal(int)

    def __init__(self, view):
        super().__init__(view)
        self.view = view
        self.page = 0

    def currentPage(self):
        return self.page

    def currentLocation(self):
        found = self.view.document_point(QPointF(0, 0))
        return found[1] if found and found[0] == self.page else QPointF(0, 0)

    def currentZoom(self):
        return self.view.zoomFactor()

    def jump(self, page, location=QPointF(0, 0), zoom=0):
        if zoom > 0 and abs(zoom - self.view.zoomFactor()) > 1e-8:
            self.view.setZoomFactor(zoom)
        self.view.go_to(page, location)
