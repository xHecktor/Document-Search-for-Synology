"""Splitters whose handles can be resized with Tab and arrow keys."""

from PySide6.QtCore import QObject, Qt
from PySide6.QtWidgets import QSplitter, QSplitterHandle


class SplitterTexts(QObject):
    pass


class KeyboardHandle(QSplitterHandle):
    def __init__(self, orientation, parent):
        super().__init__(orientation, parent)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName(SplitterTexts.tr("Resize area; use the arrow keys"))

    def keyPressEvent(self, event):
        horizontal = self.orientation() == Qt.Orientation.Horizontal
        negative = Qt.Key.Key_Left if horizontal else Qt.Key.Key_Up
        positive = Qt.Key.Key_Right if horizontal else Qt.Key.Key_Down
        if event.key() in (negative, positive):
            splitter = self.splitter()
            index = next(
                (i for i in range(1, splitter.count()) if splitter.handle(i) is self),
                None,
            )
            if index is not None:
                position = self.x() if horizontal else self.y()
                splitter.moveSplitter(
                    position + (24 if event.key() == positive else -24), index
                )
            event.accept()
        else:
            super().keyPressEvent(event)


class KeyboardSplitter(QSplitter):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.setHandleWidth(7)
        self.setChildrenCollapsible(False)

    def setSizes(self,sizes):
        visible=[i for i in range(self.count()) if not self.widget(i).isHidden()]
        total=(self.width() if self.orientation()==Qt.Orientation.Horizontal else self.height())-self.handleWidth()*max(0,len(visible)-1)
        floor=min(40,max(1,total//max(1,len(visible))))
        bounded=[max(floor,int(value)) if i in visible else 0 for i,value in enumerate(sizes)]
        super().setSizes(bounded)

    def restoreState(self,state):
        restored=super().restoreState(state)
        if restored:self.setSizes(self.sizes())
        return restored

    def createHandle(self):
        return KeyboardHandle(self.orientation(), self)
