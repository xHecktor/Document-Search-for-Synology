"""Images in the preview."""
from PySide6.QtCore import QObject,Signal
from PySide6.QtGui import QPixmap
from ..image_preview import ImagePreview


class ImageView(QObject):
    zoom_changed=Signal(float)
    def __init__(self,parent=None):
        super().__init__(parent);self.view=ImagePreview();self.pixmap=None
        self.view.zoomChanged.connect(self.zoom_changed.emit)
    def load(self,image):self.pixmap=QPixmap.fromImage(image);self.view.set_image(self.pixmap)
    def clear(self):self.view.clear_image();self.pixmap=None
    def resize(self):
        if self.pixmap is not None and self.view.mode=='fit':self.view.fit()
    def action(self,name):getattr(self.view,{'fit':'fit','actual':'actual','rotate':'rotate'}[name])()
