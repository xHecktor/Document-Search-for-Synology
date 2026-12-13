from .shortcut_catalog import key as shortcut_key
"""Canonical file actions, shared by the menu bar and result context menu."""
from PySide6.QtCore import Qt
from dataclasses import dataclass
from typing import Callable

from .theme import set_enabled


@dataclass(frozen=True)
class FileCommands:
    selected_rows: Callable
    open_selected: Callable
    download_selected: Callable
    ocr_selected: Callable
    copy_selection: Callable
    information: Callable


def file_information(commands):
    commands.information()


def populate(commands, menu, rows=None):
    if not isinstance(commands, FileCommands):
        commands = commands.file_commands
    rows = tuple(commands.selected_rows() if rows is None else rows)
    from ..ocr.entry import eligible
    candidates, _, _ = eligible(rows)
    definitions = (
        ('Öffnen', commands.open_selected, bool(rows) and all(hit.readable for hit, _ in rows),
         'Zuerst lesbare Treffer auswählen.'),
        ('Im Ordner zeigen', lambda: commands.open_selected(True), bool(rows) and all(path is not None for _, path in rows),
         'Für jeden Treffer wird ein zugeordneter Windows-Ordner benötigt.'),
        ('Herunterladen', commands.download_selected, any(hit.readable and not hit.is_dir for hit, _ in rows),
         'Zuerst eine lesbare Datei auswählen.'),
        ('Mit OCR verarbeiten …', commands.ocr_selected, bool(candidates),
         'Nur für verifiziert lokal verfügbare PDFs.'),
    )
    actions = []
    for index,(text, callback, enabled, reason) in enumerate(definitions):
        if index==3:menu.addSeparator()
        action = menu.addAction(text, callback)
        action.setObjectName(('open', 'folder', 'download', 'ocr')[index])
        key = action.objectName() if index < 2 else None
        if key:
            action.setShortcut(shortcut_key(key))
            action.setShortcutContext(Qt.ShortcutContext.WidgetShortcut)
            action.setShortcutVisibleInContextMenu(True)
        set_enabled(action, enabled, reason)
        action.setToolTip('' if enabled else reason)
        actions.append(action)
    menu.addSeparator()
    copy = menu.addMenu('Kopieren')
    for text, kind in (('Vollständigen Pfad kopieren', 'path'), ('Ordner kopieren','folder'), ('Windows-Pfad', 'path'), ('NAS-Pfad', 'nas'), ('Dateiname', 'name')):
        action = copy.addAction(text, lambda checked=False, key=kind: commands.copy_selection(key))
        if text=='Vollständigen Pfad kopieren':
            action.setShortcut(shortcut_key('copy'));action.setShortcutContext(Qt.ShortcutContext.WidgetShortcut)
            action.setShortcutVisibleInContextMenu(True)
        set_enabled(action, bool(rows) and (text != 'Windows-Pfad' or all(path is not None for _, path in rows)),
                    'Zuerst Treffer mit einer passenden Pfadzuordnung auswählen.')
    menu.copy_menu = copy
    menu.copy_actions = copy.actions()
    set_enabled(copy.menuAction(), bool(rows), 'Zuerst einen Treffer auswählen.')
    info = menu.addAction('Dateiinformationen', lambda: file_information(commands))
    set_enabled(info, bool(rows), 'Zuerst einen Treffer auswählen.')
    return actions + [copy.menuAction(), info]
