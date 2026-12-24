"""One wheel recipient; native Qt scrolling retains pixel deltas and OS settings."""

from PySide6.QtCore import QObject, QEvent,Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import (
    QApplication,
    QWidget,
    QAbstractScrollArea,
    QAbstractSpinBox,
    QComboBox,
    QAbstractButton,
    QScrollArea,
    QCalendarWidget,
)

from .latency import note_event


def scroll_parent(widget):
    parent = widget.parentWidget()
    while parent:
        if isinstance(parent, QAbstractScrollArea):
            return parent
        parent = parent.parentWidget()
    return None


class WheelRouting(QObject):
    def __init__(self, app):
        super().__init__(app)
        from weakref import WeakSet
        self.widgets=WeakSet()
        self.stopped=False
        self.forwarding = False
        from .window_input import WindowInput
        self.input = WindowInput(self, self.eventFilter)
        app.focusWindowChanged.connect(self.register_windows)
        self.register_windows()
        app.aboutToQuit.connect(self.stop)
        from .application_shutdown import install
        install(app)

    def stop(self):
        from shiboken6 import isValid
        if self.stopped:return
        self.stopped=True
        app=QApplication.instance()
        if app is not None and isValid(self):
            self.input.stop()
            app.focusWindowChanged.disconnect(self.register_windows)
            # Native Qt controls can outlive a temporary Python wrapper.
            # Enumerate at shutdown so none retain this filter after stop.
            for widget in QApplication.allWidgets():
                if isValid(widget):widget.removeEventFilter(self)
            self.widgets.clear()

    def register_windows(self, handle=None):
        for widget in QApplication.topLevelWidgets():
            if widget.isVisible() and (handle is None or widget.windowHandle() is handle):
                self.register_tree(widget)

    def register_tree(self, root):
        if self.stopped:return
        # Also accept directly delivered QWidget wheel events (accessibility,
        # Qt controls and tests); native input is handled once at QWindow.
        for widget in (root, *root.findChildren(QWidget)):
            if isinstance(widget, (QAbstractSpinBox, QComboBox, QAbstractButton)) or isinstance(widget.parentWidget(), QScrollArea):
                widget.installEventFilter(self)
                self.widgets.add(widget)

    def eventFilter(self, obj, event):
        note_event(obj, event)
        if (
            self.forwarding
            or event.type() != QEvent.Type.Wheel
            or not isinstance(obj, QWidget)
        ):
            return False
        if (
            isinstance(obj.parentWidget(), QScrollArea)
            and obj is obj.parentWidget().viewport()
        ):
            return self.pixel_scroll(obj.parentWidget(), event)
        # Native QWindow hit testing can land on a spin/combo's private editor.
        # The QWidget delivery path would propagate the wheel to its control.
        candidate=obj
        while candidate is not None and not isinstance(candidate,QAbstractScrollArea):
            if isinstance(candidate,(QAbstractSpinBox,QComboBox,QAbstractButton)):
                obj=candidate;break
            candidate=candidate.parentWidget()
        if not isinstance(obj, (QAbstractSpinBox, QComboBox, QAbstractButton)):
            return False
        ancestor = obj
        while ancestor:
            if isinstance(ancestor, QCalendarWidget):
                return False
            ancestor = ancestor.parentWidget()
        if isinstance(obj, QComboBox) and obj.view().isVisible():
            return False
        area = scroll_parent(obj)
        if area and self.pixel_scroll(area, event):
            return True
        if area:
            target = area.viewport()
            mapped = target.mapFromGlobal(event.globalPosition().toPoint())
            forwarded = QWheelEvent(
                mapped,
                event.globalPosition(),
                event.pixelDelta(),
                event.angleDelta(),
                event.buttons(),
                event.modifiers(),
                event.phase(),
                event.inverted(),
                event.source(),
            )
            self.forwarding = True
            try:
                QApplication.sendEvent(target, forwarded)
            finally:
                self.forwarding = False
        event.accept()
        return True

    def pixel_scroll(self, area, event):
        if not isinstance(area,QScrollArea) or event.modifiers()&Qt.KeyboardModifier.ControlModifier:return False
        return scroll_wheel(area,event)


def update_scroll_steps(area):
    step=max(1,area.fontMetrics().lineSpacing())
    for bar,length in ((area.horizontalScrollBar(),area.viewport().width()),(area.verticalScrollBar(),area.viewport().height())):
        if bar.property("unit") == "page":continue
        bar.setSingleStep(step);bar.setPageStep(length)


def scroll_wheel(area,event):
    update_scroll_steps(area)
    if not event.pixelDelta().isNull():
        for bar,delta in ((area.horizontalScrollBar(),event.pixelDelta().x()),(area.verticalScrollBar(),event.pixelDelta().y())):
            if delta:bar.setValue(bar.value()-delta)
    else:
        lines=QApplication.wheelScrollLines()
        for axis,bar,angle in (('x',area.horizontalScrollBar(),event.angleDelta().x()),('y',area.verticalScrollBar(),event.angleDelta().y())):
            if not angle:continue
            unit=bar.pageStep() if lines<0 or lines>=2147483647 else lines*bar.singleStep()
            remaining=getattr(area,'_wheel_remainder_'+axis,0)+angle*unit/120
            pixels=int(remaining);setattr(area,'_wheel_remainder_'+axis,remaining-pixels)
            bar.setValue(bar.value()-pixels)
    event.accept();return True


def install_wheel_routing():
    app = QApplication.instance()
    if not hasattr(app, "_sds_wheel_routing"):
        app._sds_wheel_routing = WheelRouting(app)


class ScrollMetrics(QObject):
    """Recompute custom scroll steps when a viewport changes screen or font."""
    def __init__(self,area):
        super().__init__(area);self.area=area;area.installEventFilter(self);area.viewport().installEventFilter(self);update_scroll_steps(area)
    def eventFilter(self,watched,event):
        if event.type()==QEvent.Type.Show:
            routing=getattr(QApplication.instance(),'_sds_wheel_routing',None)
            if routing:routing.register_tree(self.area)
        if event.type() in (QEvent.Type.FontChange,QEvent.Type.ApplicationFontChange,QEvent.Type.StyleChange,QEvent.Type.DevicePixelRatioChange):update_scroll_steps(self.area)
        return False
