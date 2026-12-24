"""Keep result surfaces free of hover dumps, including late dynamic tooltips."""
from PySide6.QtCore import QObject,QEvent,Qt
from PySide6.QtWidgets import QApplication,QWidget,QAbstractButton,QToolTip,QLabel,QAbstractItemView


class ResultTooltipPolicy(QObject):
    def __init__(self,window):
        super().__init__(window)
        self.window=window
        self.widgets = []
        roots = (window.table, window.tiles.view, window.preview, window.results_heading,
                 window.total, window.result_status, window.search_bar.interpretation,
                 window.search_bar.notice)
        for root in roots:
            for widget in (root, *root.findChildren(QWidget)):
                # Item views generate tooltips even without a toolTip property.
                if widget.toolTip() or isinstance(widget,(QLabel,QAbstractItemView,QAbstractButton)) or widget in (root, window.table.viewport(), window.tiles.view.viewport(), window.table.horizontalHeader().viewport()):
                    widget.installEventFilter(self); self.widgets.append(widget)

    def stop(self):
        from shiboken6 import isValid
        for widget in self.widgets:
            if isValid(widget): widget.removeEventFilter(self)
        self.widgets.clear()

    def eventFilter(self,obj,event):
        if event.type()!=QEvent.Type.ToolTip:return False
        from shiboken6 import isValid
        w=self.window
        if not isValid(w) or not isValid(obj) or not isinstance(obj,QWidget):return False
        table=w.table;preview=w.preview
        scoped=((table.horizontalHeader(),'column_header'),(preview.metadata,'file_information'),
                (table,'result_list'),(w.tiles.view,'tiles'),(preview,'preview'),
                (w.results_heading,'result_header'),(w.total,'result_counter'),
                (w.result_status,'search_status'),(w.search_bar.interpretation,'search_sentence'),
                (w.search_bar.notice,'search_notice'))
        origin=next((name for root,name in scoped if isValid(root) and (obj is root or root.isAncestorOf(obj))),None)
        if origin is None:return False
        if obj is table.viewport():
            index=table.indexAt(event.pos())
            if index.isValid() and index.column()==3 and index.data(Qt.ItemDataRole.UserRole) is not None:return False
        # The full scope is the fixed tooltip of the line "Searching for" (``WordLine.set_tooltip``:
        # line, label, scope and "…").
        line=w.search_bar.interpretation
        from .preview.details import size_caption
        if obj in (preview.metadata.labels.get(size_caption()), line, line.label, line.scope, line.more):return False
        if isinstance(obj,QAbstractButton) and len(obj.toolTip())<=160 and '\n' not in obj.toolTip():return False
        QToolTip.hideText()
        w.activity.record('tooltip_blocked',widget=type(obj).__name__,origin=origin,count=len(obj.toolTip()))
        return True
