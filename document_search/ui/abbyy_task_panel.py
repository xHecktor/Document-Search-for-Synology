"""Embedded task selector in the existing shared component details."""
from .kit import Button

from .theme import set_margins

from .theme import set_enabled
from PySide6.QtCore import QObject,QSignalBlocker,Qt
from PySide6.QtWidgets import QWidget, QVBoxLayout, QLabel


class AbbyyTaskPanelTexts(QObject):
    pass


class AbbyyTaskPanel(QWidget):
    def __init__(self,window,parent=None):
        super().__init__(parent);self.window=window
        layout=QVBoxLayout(self);set_margins(layout,'flat');self.summary=QLabel();layout.addWidget(self.summary)
        self.open=Button(AbbyyTaskPanelTexts.tr("Tasks in document processing"));layout.addWidget(self.open)
        self.open.clicked.connect(lambda:window.edit_settings('processing'))
        window.tool_updates.changed.connect(self.refresh);self.refresh()
    def refresh(self):
        tasks=self.window.tool_updates.abbyy_tasks
        errors=any(not task.valid for task in tasks)
        #: %n counts the Hot Folder tasks.
        self.summary.setText(AbbyyTaskPanelTexts.tr("Hot Folder tasks: %n task(s), task with error",'',len(tasks)) if errors
                             else AbbyyTaskPanelTexts.tr("Hot Folder tasks: %n task(s), without errors",'',len(tasks)))
