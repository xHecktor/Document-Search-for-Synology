"""Focus-scoped document keys take precedence over the main window's shortcuts."""

from PySide6.QtCore import QObject, QEvent, Qt
from PySide6.QtWidgets import QApplication, QWidget


class PreviewInput(QObject):
    def __init__(self, pane):
        super().__init__(pane)
        self.pane = pane
        self.active = False
        self.focused = None
        pane.installEventFilter(self)

    def start(self):
        if not self.active:
            QApplication.instance().focusChanged.connect(self.focus_changed)
            self.active = True
            self.focus_changed(None, QApplication.focusWidget())

    def stop(self):
        if self.active:
            QApplication.instance().focusChanged.disconnect(self.focus_changed)
            self.focus_changed(None, None)
            self.active = False

    def focus_changed(self, old, current):
        from shiboken6 import isValid
        if self.focused is not None and self.focused is not self.pane and isValid(self.focused): self.focused.removeEventFilter(self)
        self.focused = None
        popup = self.pane.search_popup
        if current is not None and (current is self.pane or self.pane.isAncestorOf(current)
                or popup is not None and (current is popup or popup.isAncestorOf(current))):
            self.focused = current
            if current is not self.pane: current.installEventFilter(self)

    def eventFilter(self, obj, event):
        if obj is self.pane:
            if event.type() == QEvent.Type.Show:self.start()
            elif event.type() == QEvent.Type.Hide:self.stop()
        if event.type() not in (
            QEvent.Type.ShortcutOverride,
            QEvent.Type.KeyPress,
        ) or not isinstance(obj, QWidget):
            return False
        popup = self.pane.search_popup
        in_popup = popup is not None and (obj is popup or popup.isAncestorOf(obj))
        if obj is not self.pane and not self.pane.isAncestorOf(obj) and not in_popup:
            return False
        from .shortcut_catalog import matches
        toolbar=self.pane.tools.toolbar
        if getattr(toolbar,"customizing",False) and matches("escape",event):
            event.accept()
            if event.type()==QEvent.Type.KeyPress:toolbar.set_customizing(False)
            return True
        control = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
        key = event.key()
        pdf = self.pane.stack.currentWidget() is self.pane.pdf
        image = self.pane.stack.currentWidget() is self.pane.image_view
        search_enter=key in (Qt.Key.Key_Return,Qt.Key.Key_Enter) and obj in (self.pane.local_search,getattr(self.pane,"popup_query",None))
        handled = (
            search_enter
            or
            matches('find',event)
            or any(matches(name,event) for name in ('next_match','previous_match','escape'))
            or (
                (pdf or image)
                and any(matches(name,event) for name in ("zoom_in","zoom_out","fit"))
            )
        )
        if not handled:
            return False
        event.accept()
        if event.type() == QEvent.Type.ShortcutOverride:
            return True
        if matches('find',event):
            self.pane.focus_document_search()
        elif matches('next_match',event) or matches('previous_match',event) or search_enter:
            self.pane.move_match(
                -1 if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1
            )
        elif matches('escape',event):
            self.pane.escape_document_search()
        elif matches('fit',event):
            if image:self.pane.image_view.fit()
            else:self.pane.pdf.setZoomMode(self.pane.pdf.ZoomMode.FitInView)
        else:
            self.pane.change_zoom(1/1.1 if key==Qt.Key.Key_Minus else 1.1)
        return True
