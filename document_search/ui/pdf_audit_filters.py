"""Local audit filters reuse the main window's accessible chip component."""
from .kit import Button, TextField
from pathlib import Path
from types import SimpleNamespace
from PySide6.QtCore import QObject
from PySide6.QtWidgets import QWidget, QVBoxLayout, QMenu

from .chip_bar import Chip
from .flow_layout import FlowLayout
from .theme import set_margins


class AuditFilterTexts(QObject):
    pass


class AuditFilters(QWidget):
    def __init__(self,dialog):
        super().__init__(dialog);self.dialog=dialog
        layout=QVBoxLayout(self);set_margins(layout,'flat')
        self.search=TextField();self.search.setPlaceholderText(AuditFilterTexts.tr("Search file name or folder"))
        self.search.textChanged.connect(self.search_changed)
        self.search.setFixedWidth(320)
        self.row=QWidget();self.flow=FlowLayout(self.row);layout.addWidget(self.row)
        self.add=Button(AuditFilterTexts.tr("+ Filter"));self.add.clicked.connect(lambda:self.menu());self.actions=[self.add];self.flow.addWidget(self.search)
        self.chips=[];self.rebuild()
    def search_changed(self,text):self.dialog.proxy.text=text;self.changed()
    def choices(self):
        from .pdf_audit_model import status_labels
        every = AuditFilterTexts.tr("All")
        return {
            'status':(AuditFilterTexts.tr("Result"),[(AuditFilterTexts.tr("Without text or partial"),'needs_text'),(AuditFilterTexts.tr("All results"),'all'),
                                                     *[(label,key) for key,label in status_labels().items()],(AuditFilterTexts.tr("OCR errors"),'error')]),
            'marked':(AuditFilterTexts.tr("Mark"),[(every,'all'),(AuditFilterTexts.tr("Marked"),'marked'),(AuditFilterTexts.tr("Not marked"),'unmarked')]),
            'folder':(AuditFilterTexts.tr("Folder"),[(AuditFilterTexts.tr("All folders"),''),*[(folder,folder) for folder in sorted({str(Path(row.path).parent) for row in self.dialog.model.rows})]]),
            'protection':(AuditFilterTexts.tr("Protection"),[(every,'all'),(AuditFilterTexts.tr("Protected"),'protected'),(AuditFilterTexts.tr("No protection"),'unprotected')]),
            'hints':(AuditFilterTexts.tr("Hints"),[(every,'all'),(AuditFilterTexts.tr("With hints"),'with'),(AuditFilterTexts.tr("Without hints"),'without')]),
        }
    def menu(self,key=None):
        menu=QMenu(self)
        for name,(title,choices) in self.choices().items():
            if key and key!=name:continue
            target=menu if key else menu.addMenu(title)
            for caption,value in choices:
                action=target.addAction(caption);action.setCheckable(True)
                action.setChecked(getattr(self.dialog.proxy,name)==value)
                action.triggered.connect(lambda checked=False,k=name,v=value:self.choose(k,v))
        menu.exec(self.add.mapToGlobal(self.add.rect().bottomLeft()))
    def choose(self,key,value):
        setattr(self.dialog.proxy,key,value)
        self.changed();self.rebuild()
    def changed(self):
        proxy=self.dialog.proxy;proxy.beginFilterChange();proxy.endFilterChange(proxy.Direction.Rows)
        self.dialog.refresh_result_count();self.dialog.show_details()
        self.dialog.table.horizontalHeader().viewport().update()
    def rebuild(self):
        for chip in self.chips:
            self.flow.removeWidget(chip);chip.hide();chip.setParent(None);chip.deleteLater()
        self.chips=[]
        for action in self.actions:self.flow.removeWidget(action)
        for key,(title,choices) in self.choices().items():
            value=getattr(self.dialog.proxy,key)
            if key not in {'status','marked'} and value==('' if key=='folder' else 'all'):continue
            label=dict((value,label) for label,value in choices).get(value,value)
            #: Filter chip: filter name and chosen value.
            text=AuditFilterTexts.tr("%1: %2").replace('%2',label).replace('%1',title)
            item=SimpleNamespace(key='audit_'+key,text=text,tooltip=text,editable=True)
            chip=Chip(item,parent=self.row)
            if key in {'status','marked'}:chip.remove.hide()
            chip.edit_requested.connect(lambda item,k=key:self.menu(k))
            chip.remove_requested.connect(lambda item,k=key:self.choose(k,'' if k=='folder' else 'all'))
            self.flow.addWidget(chip);self.chips.append(chip)
        for action in self.actions:self.flow.addWidget(action)
        self.row.setVisible(True)
