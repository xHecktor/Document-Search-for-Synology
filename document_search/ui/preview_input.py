"""Focus-scoped document keys take precedence over the main window's shortcuts."""

from PySide6.QtCore import QObject, QEvent, Qt
from PySide6.QtWidgets import QApplication, QWidget

from .shortcut_catalog import matches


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
        action = self.action(obj, event)
        if action is None:
            return False
        event.accept()
        if event.type() == QEvent.Type.KeyPress:
            action()
        return True

    def action(self, obj, event):
        """What the key does in the preview; None leaves it to the focused widget."""
        pane = self.pane
        toolbar = pane.tools.toolbar
        if getattr(toolbar, "customizing", False) and matches("escape", event):
            return lambda: toolbar.set_customizing(False)
        if matches('find', event):
            return pane.focus_document_search
        search_enter = (event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
                        and obj in (pane.local_search, getattr(pane, "popup_query", None)))
        if search_enter or matches('next_match', event) or matches('previous_match', event):
            return lambda: pane.move_match(-1 if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1)
        if matches('escape', event):
            return pane.escape_document_search
        shown = pane.stack.currentWidget()
        if shown is not pane.pdf and shown is not pane.image_view:
            return None
        if matches('fit', event):
            if shown is pane.image_view:
                return pane.image_view.fit
            return lambda: pane.pdf.setZoomMode(pane.pdf.ZoomMode.FitInView)
        if matches('zoom_in', event) or matches('zoom_out', event):
            return lambda: pane.change_zoom(1/1.1 if event.key() == Qt.Key.Key_Minus else 1.1)
        return None
