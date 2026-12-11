"""Embedded task selector in the existing shared component details."""
from .kit import Button

from .theme import set_margins

from .theme import set_enabled
from PySide6.QtCore import QSignalBlocker,Qt
from PySide6.QtWidgets import QWidget, QVBoxLayout, QLabel


class AbbyyTaskPanel(QWidget):
    def __init__(self,window,parent=None):
        super().__init__(parent);self.window=window
        layout=QVBoxLayout(self);set_margins(layout,'flat');self.summary=QLabel();layout.addWidget(self.summary)
        self.open=Button('Aufgaben in der Dokumentenverarbeitung');layout.addWidget(self.open)
        self.open.clicked.connect(lambda:window.edit_settings('processing'))
        window.tool_updates.changed.connect(self.refresh);self.refresh()
    def refresh(self):
        tasks=self.window.tool_updates.abbyy_tasks
        self.summary.setText(f'Hot-Folder-Aufgaben: {len(tasks)} '+('Aufgabe' if len(tasks)==1 else 'Aufgaben')+', '+('Aufgabe mit Fehler' if any(not task.valid for task in tasks) else 'ohne Fehler'))
