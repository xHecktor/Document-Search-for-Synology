"""In-dialog mouse drag from explicit grips, with no cross-application payload.

Mouse capture keeps the gesture testable through actual Qt mouse events on all
platforms. Positions are proposed during motion; only a valid release commits.
"""
from .kit import IconButton, InsertionLine

from PySide6.QtCore import QObject, QEvent, QPoint, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QApplication, QRubberBand
from shiboken6 import isValid

from ..search.criteria_structure import StructureError, move


class CriteriaDragTexts(QObject):
    pass


class DragGrip(IconButton):
    def __init__(self, owner, controller, key, group=False):
        name = CriteriaDragTexts.tr("Move OR group") if group else CriteriaDragTexts.tr("Move condition")
        super().__init__("grip", name, owner)
        self.controller, self.key, self.owner = controller, key, owner
        self.setAutoRaise(True)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)  # clicking keeps editor focus
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setToolTip(name)
        self.setAccessibleName(name)

    def sizeHint(self):
        side = self.fontMetrics().height() + 8
        return QSize(side, side)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.controller.press(self, event.globalPosition().toPoint())
            event.accept()
        else:
            super().mousePressEvent(event)

    def contextMenuEvent(self, event):
        self.owner.show_menu(self.owner.mapFromGlobal(event.globalPos()))

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Space, Qt.Key.Key_Menu):
            self.owner.show_menu(self.pos())
            event.accept()
        else:
            super().keyPressEvent(event)


class CriteriaDrag(QObject):
    started = Signal(int)
    finished = Signal(bool)

    def __init__(self, editor):
        super().__init__(editor.dialog)
        self.editor, self.dialog = editor, editor.dialog
        self.grip = None
        self.watched = ()
        self.active = False
        self.target = None
        self.position = QPoint()
        viewport = self.dialog.scroll.viewport()
        self.line = InsertionLine(viewport)
        self.line.setObjectName("criteriaInsertionLine")
        self.line.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.outline = QRubberBand(QRubberBand.Shape.Rectangle, viewport)
        self.outline.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.line.hide()
        self.outline.hide()
        self.timer = QTimer(self)
        self.timer.setInterval(30)
        self.timer.timeout.connect(self.auto_scroll)

    def press(self, grip, position):
        self.cancel()
        self.grip, self.origin, self.position = grip, QPoint(position), QPoint(position)
        self.old_hint = self.dialog.status_hint.text()
        targets = [grip, self.dialog.scroll.viewport(), self.dialog]
        focus = self.dialog.focusWidget()
        if focus is not None and focus not in targets:
            targets.append(focus)
        self.watched = tuple(targets)
        for widget in self.watched:
            widget.installEventFilter(self)

    def eventFilter(self, watched, event):
        if self.grip is None:
            return False
        kind = event.type()
        if kind in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress) and event.key() == Qt.Key.Key_Escape:
            event.accept()
            if kind == QEvent.Type.KeyPress:
                self.cancel()
            return True
        if kind == QEvent.Type.MouseMove:
            self.motion(event.globalPosition().toPoint())
            return True
        if kind == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton:
            self.release(event.globalPosition().toPoint())
            return True
        if kind == QEvent.Type.WindowDeactivate and watched is self.dialog:
            self.cancel()
        return False

    def motion(self, position):
        self.position = QPoint(position)
        if not self.active:
            if (position - self.origin).manhattanLength() < QApplication.startDragDistance():
                return
            self.active = True
            self.grip.grabMouse()
            QApplication.setOverrideCursor(Qt.CursorShape.ClosedHandCursor)
            self.timer.start()
            self.started.emit(self.grip.key)
        self.update_target()

    def global_rect(self, widget):
        return QRect(widget.mapToGlobal(QPoint()), widget.size())

    def candidate(self):
        viewport = self.dialog.scroll.viewport()
        if not self.global_rect(viewport).contains(self.position):
            return None
        entries = self.dialog.entries()
        band = max(4, self.dialog.fontMetrics().height() // 2)
        for index, entry in enumerate(entries):
            rect = self.global_rect(entry)
            if self.position.y() < rect.top() + band:
                return None, index
            if hasattr(entry, "rows") and rect.contains(self.position) and self.position.y() < rect.bottom() - band:
                rows = entry.rows()
                slot = next((i for i, row in enumerate(rows) if self.position.y() < self.global_rect(row).center().y()), len(rows))
                return entry.structure_key, slot
            if self.position.y() < rect.center().y():
                return None, index
            if self.position.y() <= rect.bottom():
                return None, index + 1
        return None, len(entries)

    def update_target(self):
        self.target = None
        self.failure = ""
        self.line.hide()
        self.outline.hide()
        candidate = self.candidate()
        if candidate is None:
            QApplication.changeOverrideCursor(Qt.CursorShape.ForbiddenCursor)
            return
        parent, index = candidate
        try:
            self.editor.check_move(self.grip.key, parent)
            move(self.editor.state(), self.grip.key, index, parent)
        except StructureError as error:
            self.failure = str(error)
            QApplication.changeOverrideCursor(Qt.CursorShape.ForbiddenCursor)
            self.dialog.show_hint(str(error))
            return
        self.target = candidate
        QApplication.changeOverrideCursor(Qt.CursorShape.ClosedHandCursor)
        self.dialog.show_hint(self.old_hint)
        viewport = self.dialog.scroll.viewport()
        if parent is None:
            rows = self.dialog.entries()
            width = viewport.width() - 4
            x = 2
        else:
            group = self.editor.widgets[parent]
            rows = group.rows()
            rect = self.global_rect(group)
            mapped = QRect(viewport.mapFromGlobal(rect.topLeft()), rect.size()).intersected(viewport.rect())
            self.outline.setGeometry(mapped)
            self.outline.show()
            x = max(2, viewport.mapFromGlobal(self.global_rect(rows[0]).topLeft()).x())
            width = viewport.width() - x - 4
        if rows:
            rect = self.global_rect(rows[index] if index < len(rows) else rows[-1])
            y = rect.top() - 2 if index < len(rows) else rect.bottom() + 2
            y = viewport.mapFromGlobal(QPoint(0, y)).y()
        else:
            y = 2
        if 0 <= y < viewport.height():
            self.line.show_at(x,y,max(1,width))

    def auto_scroll(self):
        if not self.active:
            return
        viewport = self.dialog.scroll.viewport()
        point = viewport.mapFromGlobal(self.position)
        if not viewport.rect().contains(point):
            return
        margin = max(24, self.dialog.fontMetrics().height() * 2)
        delta = 0
        if point.y() < margin:
            delta = -max(2, (margin - point.y()) // 3)
        elif point.y() > viewport.height() - margin:
            delta = max(2, (point.y() - viewport.height() + margin) // 3)
        if delta:
            bar = self.dialog.scroll.verticalScrollBar()
            bar.setValue(bar.value() + delta)
            self.update_target()

    def release(self, position):
        if self.grip is None:
            return
        if self.active:
            self.position = QPoint(position)
            self.update_target()
        key, target = self.grip.key, self.target if self.active else None
        failure = self.failure if self.active else ""
        self.cancel(emit=False)
        changed = self.editor.move(key, *target) if target is not None else False
        if failure and not changed:
            self.dialog.show_hint(failure)
        self.finished.emit(changed)

    def cancel(self, emit=True):
        if self.grip is None:
            return
        for widget in self.watched:
            if isValid(widget):
                widget.removeEventFilter(self)
        self.watched = ()
        self.timer.stop()
        self.line.hide()
        self.outline.hide()
        if self.active:
            self.grip.releaseMouse()
            QApplication.restoreOverrideCursor()
        self.dialog.show_hint(self.old_hint)
        self.grip, self.target, self.active = None, None, False
        if emit:
            self.finished.emit(False)
