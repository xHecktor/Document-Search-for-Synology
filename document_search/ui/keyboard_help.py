"""Shortcut window rendered directly from the binding catalog."""
from PySide6.QtCore import QObject
from PySide6.QtWidgets import QDialog,QVBoxLayout,QTableWidgetItem
from .kit import TableWidget,ButtonRow,Button,Section
from .kit.table import GROUP_ROLE
from .shortcut_catalog import CATALOG,area_name,key_caption


class KeyboardHelpTexts(QObject):
    pass


def dialog(parent=None):
    box=QDialog(parent);box.setWindowTitle(KeyboardHelpTexts.tr("Keyboard shortcuts"));box.resize(760,660)
    layout=QVBoxLayout(box);layout.setContentsMargins(16,16,16,16);layout.setSpacing(12)
    section=Section(KeyboardHelpTexts.tr("Keyboard shortcuts"),fill=True);layout.addWidget(section,1)
    table=TableWidget(0,2,fill=1)
    #: Column headers of the shortcut window.
    table.setHorizontalHeaderLabels([KeyboardHelpTexts.tr("Keys"),KeyboardHelpTexts.tr("Effect")])
    table.setEditTriggers(table.EditTrigger.NoEditTriggers)
    section.content.addWidget(table,1);box.table=table
    areas=dict.fromkeys(row.area for row in CATALOG.values())
    for area in areas:
        index=table.rowCount();table.insertRow(index);item=QTableWidgetItem(area_name(area));item.setData(GROUP_ROLE,True);table.setItem(index,0,item);table.setSpan(index,0,1,2)
        for row in CATALOG.values():
            if row.area!=area:continue
            index=table.rowCount();table.insertRow(index)
            table.setItem(index,0,QTableWidgetItem(key_caption(row.keys)))
            table.setItem(index,1,QTableWidgetItem(row.effect))
    close=Button(KeyboardHelpTexts.tr("Close"));close.clicked.connect(box.accept);layout.addWidget(ButtonRow([close]))
    return box
