"""AuditResults: fixed inputs for one application task group."""
"""Independent PDF quality workspace with background jobs and a metadata-only cache."""


from .theme import set_enabled

import os
from PySide6.QtCore import Qt, QModelIndex, QItemSelectionModel
from PySide6.QtWidgets import QMenu, QApplication
from ..pdf_audit.cache import AuditCache
from .. import diagnostics
from ..errors import ConfigurationError
from .pdf_audit_marks import MARK_COLUMN, FILE_COLUMN


LABELS = {
    "text": "Durchsuchbar",
    "partial": "Teilweise durchsuchbar",
    "none": "Kein extrahierbarer Text",
    "uncheckable": "Nicht prüfbar",
}


from dataclasses import dataclass
from typing import Any

@dataclass
class AuditResultsControls:
    entry_copy_paths: Any
    entry_mark_selection: Any
    entry_open_selected: Any
    entry_result_context_menu: Any
    entry_selected: Any
    cache_path: Any
    dialog_parent: Any
    model: Any
    open_ocr: Any
    open_section: Any
    proxy: Any
    restore_original: Any
    show_details: Any
    status: Any
    table: Any


class AuditResults:
    def __init__(self, controls, audit_state):
        self.controls = controls
        self.audit_state = audit_state

    def save_marks(self):
        try:
            cache = AuditCache(self.controls.cache_path)
            try:
                cache.save_marks(self.controls.model.marks)
            finally:
                cache.close()
        except Exception as error:
            diagnostics.failure('pdf_marks', error)
            self.controls.status.setText('OCR-Markierung konnte nicht gespeichert werden. Datenträger und Protokoll prüfen.')
        if not getattr(self.audit_state, '_mark_drag', False):
            self.controls.proxy.beginFilterChange()
            self.controls.proxy.endFilterChange(self.controls.proxy.Direction.Rows)
        self.controls.table.horizontalHeader().viewport().update()
        self.controls.show_details()

    def mark_visible(self, marked):
        self.controls.model.change_marks([self.controls.proxy.index(row, 0).data(Qt.ItemDataRole.UserRole).path for row in range(self.controls.proxy.rowCount())], marked)

    def mark_selection(self, marked):
        self.controls.model.change_marks([index.data(Qt.ItemDataRole.UserRole).path for index in self.controls.table.selectionModel().selectedRows()], marked)

    def column_menu(self):
        from .theme import table_header_actions
        table_header_actions(self.controls.table, fill=FILE_COLUMN)
        menu = QMenu(self.controls.dialog_parent)
        for column, name in enumerate(self.controls.model.headers):
            action = menu.addAction(name or 'OCR-Markierung')
            action.setCheckable(True)
            action.setChecked(not self.controls.table.isColumnHidden(column))
            set_enabled(action, column not in {FILE_COLUMN, MARK_COLUMN}, 'Datei und OCR-Markierung bleiben immer sichtbar.')
            action.toggled.connect(lambda checked, c=column: self.controls.table.setColumnHidden(c, not checked))
        menu.addSeparator()
        menu.addAction('Spaltenbreiten zurücksetzen', self.controls.table.reset_column_widths)
        return menu

    def result_context_menu(self):
        menu = QMenu(self.controls.dialog_parent)
        menu.addAction('Gewählte markieren', lambda: self.controls.entry_mark_selection(True))
        menu.addAction('Markierung entfernen', lambda: self.controls.entry_mark_selection(False))
        menu.addAction('Gesichertes Original wiederherstellen …', self.controls.restore_original)
        selected = bool(self.controls.table.selectionModel().selectedRows())
        for label, callback in (('Datei öffnen', lambda: self.controls.entry_open_selected(False)), ('Enthaltenden Ordner öffnen', lambda: self.controls.entry_open_selected(True)), ('Dateipfade kopieren', self.controls.entry_copy_paths), ('Mit Auswahl zu OCR', lambda: self.controls.open_section(2)), ('OCR-Datei öffnen', self.controls.open_ocr)):
            action = menu.addAction(label, callback)
            set_enabled(action, selected and (not self.audit_state.worker), 'Zuerst PDFs für diese Aktion markieren.')
        return menu

    def context_menu(self, point):
        from PySide6.QtCore import QItemSelectionModel
        index = self.controls.table.indexAt(point)
        if index.isValid():
            if not self.controls.table.selectionModel().isRowSelected(index.row(), QModelIndex()):
                self.controls.table.setCurrentIndex(index)
            else:
                self.controls.table.selectionModel().setCurrentIndex(index, QItemSelectionModel.SelectionFlag.NoUpdate)
        self.controls.entry_result_context_menu().exec(self.controls.table.viewport().mapToGlobal(point))

    def copy_paths(self):
        rows = sorted(self.controls.table.selectionModel().selectedRows(), key=lambda index: index.row())
        QApplication.clipboard().setText('\n'.join((index.data(Qt.ItemDataRole.UserRole).path for index in rows)))

    def selected(self):
        index = self.controls.table.currentIndex()
        return index.data(Qt.ItemDataRole.UserRole) if index.isValid() else None

    def open_selected(self, folder):
        from .. import external

        try:
            if folder:
                rows = sorted(self.controls.table.selectionModel().selectedRows(), key=lambda index: index.row())
                paths = tuple(index.data(Qt.ItemDataRole.UserRole).path for index in rows)
                if paths:
                    external.reveal(paths)
            elif (result := self.controls.entry_selected()) and os.name == 'nt':
                external.open_file(result.path)
        except (ConfigurationError, OSError):
            self.controls.status.setText('Windows konnte die Datei oder den Ordner nicht öffnen.')
