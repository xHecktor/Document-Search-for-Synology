"""Shortcut window rendered directly from the binding catalog."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog,QVBoxLayout,QTableWidgetItem
from .kit import TableWidget,ButtonRow,Button,Section
from .kit.table import GROUP_ROLE
from .shortcut_catalog import CATALOG

TEXT='\n'.join('/'.join(row.keys)+': '+row.effect for row in CATALOG.values())

def dialog(parent=None):
    box=QDialog(parent);box.setWindowTitle('Tastenkürzel');box.resize(760,660)
    layout=QVBoxLayout(box);layout.setContentsMargins(16,16,16,16);layout.setSpacing(12)
    section=Section('Tastenkürzel',fill=True);layout.addWidget(section,1)
    table=TableWidget(0,2,fill=1);table.setHorizontalHeaderLabels(['Tasten','Wirkung']);table.setEditTriggers(table.EditTrigger.NoEditTriggers)
    section.content.addWidget(table,1);box.table=table
    areas=dict.fromkeys(row.area for row in CATALOG.values())
    for area in areas:
        index=table.rowCount();table.insertRow(index);item=QTableWidgetItem(area);item.setData(GROUP_ROLE,True);table.setItem(index,0,item);table.setSpan(index,0,1,2)
        for row in CATALOG.values():
            if row.area!=area:continue
            index=table.rowCount();table.insertRow(index)
            table.setItem(index,0,QTableWidgetItem(' / '.join(row.keys).replace('Ctrl','Strg').replace('Shift','Umschalt').replace('PgUp','Bild auf').replace('PgDown','Bild ab')))
            table.setItem(index,1,QTableWidgetItem(row.effect))
    close=Button('Schließen');close.clicked.connect(box.accept);layout.addWidget(ButtonRow([close]))
    return box
