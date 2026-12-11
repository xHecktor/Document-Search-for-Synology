"""Left-to-right layout that wraps into further rows instead of widening the window.

Used for the filter row: with large fonts or many filters the row grows in
height, every chip stays visible and the window keeps its minimum width.
"""

from .theme import set_margins, set_spacing
from .layout_items import release_flow_items

from PySide6.QtCore import QPoint, QRect, QSize, Qt
from PySide6.QtWidgets import QLayout, QSizePolicy, QWidgetItem


class FlowLayout(QLayout):
    def __init__(self, parent=None, spacing=4, *, align_top=False):
        super().__init__(parent)
        self._items = []
        self.align_top = align_top
        set_margins(self, 'flat')
        set_spacing(self, compact=spacing==0,compound=True)

    def __del__(self):
        release_flow_items(self._items)

    # QLayout interface
    def addItem(self, item):
        self._items.append(item)

    def addWidget(self,widget):
        self.insertWidget(-1,widget)

    def insertWidget(self, index, widget):
        self.addChildWidget(widget)
        item = QWidgetItem(widget)
        if index < 0 or index > len(self._items):
            index = next((i for i,item in enumerate(self._items) if item.widget() is not None and item.widget().property('flowTail')),len(self._items)) if not widget.property('flowTail') else len(self._items)
        self._items.insert(index, item)
        self.invalidate()

    def count(self):
        return len(self._items)

    def itemAt(self, index):
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index):
        if 0 <= index < len(self._items):
            item = self._items.pop(index)
            self.invalidate()
            return item
        return None

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._arrange(QRect(0, 0, width, 0), apply=False)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._arrange(rect, apply=True)

    def sizeHint(self):
        width = sum(i.sizeHint().width() for i in self._visible()) + self.spacing() * max(
            0, len(self._visible()) - 1
        )
        height = max((i.sizeHint().height() for i in self._visible()), default=0)
        margins = self.contentsMargins()
        return QSize(width + margins.left() + margins.right(), height + margins.top() + margins.bottom())

    def minimumSize(self):
        # The widest single item, never the sum of a row.
        size = QSize()
        for item in self._visible():
            if self._shrinkable(item):
                continue
            size = size.expandedTo(item.minimumSize().expandedTo(item.sizeHint()))
        margins = self.contentsMargins()
        return size + QSize(margins.left() + margins.right(), margins.top() + margins.bottom())

    # helpers
    def _visible(self):
        return [i for i in self._items if i.widget() is None or not i.widget().isHidden()]

    @staticmethod
    def _shrinkable(item):
        widget = item.widget()
        return (
            widget is not None
            and (widget.sizePolicy().horizontalPolicy() == QSizePolicy.Policy.Ignored or widget.property('flowFlexible'))
        )

    def _arrange(self, rect, apply):
        margins = self.contentsMargins()
        area = rect.adjusted(margins.left(), margins.top(), -margins.right(), -margins.bottom())
        x, y, line_height = area.x(), area.y(), 0
        spacing = self.spacing()
        rows, row = [], []
        for item in self._visible():
            hint = item.sizeHint()
            fill = item.widget() is not None and item.widget().property('flowFill')
            width = min(hint.width(), max(1, area.width())) if self._shrinkable(item) else hint.width()
            if fill:
                width = min(item.widget().fontMetrics().horizontalAdvance('Text …'), max(1, area.width()))
            if row and x + width > area.right() + 1:
                rows.append((row, line_height))
                x, y = area.x(), y + line_height + spacing
                row, line_height = [], 0
            if fill:
                width = max(1, area.right() + 1 - x)
            row.append((item, x, width, hint.height()))
            x += width + spacing
            line_height = max(line_height, hint.height())
        if row:
            rows.append((row, line_height))
        if apply:
            top = area.y()
            for entries, height in rows:
                for item, left, width, item_height in entries:
                    if item.widget() is not None and item.widget().property('flowRight'):left=area.right()-width+1
                    offset = 0 if self.align_top else (height - item_height) // 2
                    item.setGeometry(QRect(QPoint(left, top + offset), QSize(width, item_height)))
                top += height + spacing
        total = sum(h for _, h in rows) + spacing * max(0, len(rows) - 1)
        return total + margins.top() + margins.bottom()
