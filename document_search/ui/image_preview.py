"""Zoomable image canvas; navigation only, never writes the source image."""
from .kit import ScrollPane
from PySide6.QtCore import QObject, Qt,QEvent,Signal
from PySide6.QtGui import QPixmap,QTransform,QPainter
from PySide6.QtWidgets import QWidget




class ImagePreviewTexts(QObject):
    pass


class ImageCanvas(QWidget):
    def __init__(self):super().__init__();self.image=QPixmap()
    def setPixmap(self,pixmap):self.image=pixmap;self.update()
    def pixmap(self):return self.image
    def clear(self):self.image=QPixmap();self.update()
    def paintEvent(self,event):
        if self.image.isNull():return
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            painter.drawPixmap(self.rect(),self.image)


class ImagePreview(ScrollPane):
    zoomChanged=Signal(float)
    def __init__(self,parent=None):
        super().__init__(parent=parent, surface='pdf_canvas', horizontal=True, resizable=False)
        self.canvas=ImageCanvas()
        self.setWidget(self.canvas);self.setWidgetResizable(False)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.source=QPixmap();self.rotated=QPixmap();self.rotation=0;self.factor=1.0;self.mode='fit';self.drag=None
        self.viewport().installEventFilter(self);self.canvas.installEventFilter(self)
        self.viewport().setCursor(Qt.CursorShape.OpenHandCursor)
        self.canvas.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setAccessibleName(ImagePreviewTexts.tr("Image preview: Ctrl and mouse wheel zooms, dragging pans"))
        from .scrolling import ScrollMetrics
        self.scroll_metrics=ScrollMetrics(self)

    def set_image(self,pixmap):
        self.source=QPixmap(pixmap);self.rotated=QPixmap(pixmap);self.rotation=0;self.mode='fit'
        self.fit()

    def clear_image(self):
        self.source=QPixmap();self.rotated=QPixmap();self.canvas.clear();self.canvas.resize(0,0)

    def fit(self):
        self.mode='fit'
        if self.rotated.isNull():return
        self.factor=min(self.viewport().width()/self.rotated.width(),self.viewport().height()/self.rotated.height())
        self.display()

    def actual(self):self.set_zoom(1.0)

    def rotate(self):
        if self.source.isNull():return
        self.rotation=(self.rotation+90)%360
        self.rotated=self.source.transformed(QTransform().rotate(self.rotation),Qt.TransformationMode.SmoothTransformation)
        if self.mode=='fit':self.fit()
        else:self.display()

    def set_zoom(self,factor,anchor=None):
        if self.rotated.isNull():return
        old=self.factor
        self.mode='custom';self.factor=max(.05,min(16.0,factor))
        x=self.horizontalScrollBar().value();y=self.verticalScrollBar().value()
        self.display()
        if anchor is not None and old:
            ratio=self.factor/old
            self.horizontalScrollBar().setValue(round((x+anchor.x())*ratio-anchor.x()))
            self.verticalScrollBar().setValue(round((y+anchor.y())*ratio-anchor.y()))

    def display(self):
        if self.rotated.isNull():return
        size=self.rotated.size()*self.factor
        self.canvas.setPixmap(self.rotated);self.canvas.resize(size)
        from .scrolling import update_scroll_steps
        update_scroll_steps(self)
        self.zoomChanged.emit(self.factor)

    def resizeEvent(self,event):
        super().resizeEvent(event)
        if self.mode=='fit':self.fit()

    def changeEvent(self,event):
        super().changeEvent(event)
        from .scrolling import update_scroll_steps
        update_scroll_steps(self)

    def keyPressEvent(self,event):
        from .shortcut_catalog import matches
        if matches('fit',event):self.fit();event.accept();return
        if matches('zoom_in',event):self.set_zoom(self.factor*1.1);event.accept();return
        if matches('zoom_out',event):self.set_zoom(self.factor/1.1);event.accept();return
        super().keyPressEvent(event)

    def wheelEvent(self,event):
        from .scrolling import scroll_wheel
        scroll_wheel(self,event)

    def eventFilter(self,watched,event):
        kind=event.type()
        if kind==QEvent.Type.Wheel and event.modifiers()&Qt.KeyboardModifier.ControlModifier:
            steps=(event.angleDelta().y() or event.pixelDelta().y())/120
            self.set_zoom(self.factor*1.1**steps,event.position());event.accept();return True
        if kind==QEvent.Type.MouseButtonPress and event.button()==Qt.MouseButton.LeftButton:
            self.drag=(event.globalPosition(),self.horizontalScrollBar().value(),self.verticalScrollBar().value())
            self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor);event.accept();return True
        if kind==QEvent.Type.MouseMove and self.drag:
            point,x,y=self.drag;delta=event.globalPosition()-point
            self.horizontalScrollBar().setValue(x-round(delta.x()));self.verticalScrollBar().setValue(y-round(delta.y()))
            event.accept();return True
        if kind==QEvent.Type.MouseButtonRelease and self.drag:
            self.drag=None;self.viewport().setCursor(Qt.CursorShape.OpenHandCursor);event.accept();return True
        return super().eventFilter(watched,event)
