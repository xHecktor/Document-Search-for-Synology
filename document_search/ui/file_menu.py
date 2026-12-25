"""Canonical file actions, shared by the menu bar and result context menu."""
from .shortcut_catalog import key as shortcut_key
from PySide6.QtCore import Qt, QObject
from dataclasses import dataclass
from typing import Callable

from .theme import set_enabled



class FileMenuTexts(QObject):
    pass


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
        (FileMenuTexts.tr("Open"), commands.open_selected, bool(rows) and all(hit.readable for hit, _ in rows),
         FileMenuTexts.tr("Select readable results first.")),
        (FileMenuTexts.tr("Show in folder"), lambda: commands.open_selected(True), bool(rows) and all(path is not None for _, path in rows),
         FileMenuTexts.tr("Each result requires a mapped Windows folder.")),
        (FileMenuTexts.tr("Download"), commands.download_selected, any(hit.readable and not hit.is_dir for hit, _ in rows),
         FileMenuTexts.tr("Select a readable file first.")),
        (FileMenuTexts.tr("Process with OCR …"), commands.ocr_selected, bool(candidates),
         FileMenuTexts.tr("Only for PDFs verified to be available locally.")),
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
    copy = menu.addMenu(FileMenuTexts.tr("Copy"))
    for key, text, kind in (
        ("copy_full_path", FileMenuTexts.tr("Copy full path"), "path"),
        ("copy_folder", FileMenuTexts.tr("Copy folder"), "folder"),
        ("copy_windows_path", FileMenuTexts.tr("Windows path"), "path"),
        ("copy_nas_path", FileMenuTexts.tr("NAS path"), "nas"),
        ("copy_filename", FileMenuTexts.tr("Filename"), "name"),
    ):
        action = copy.addAction(text, lambda checked=False, key=kind: commands.copy_selection(key))
        if key == 'copy_full_path':
            action.setShortcut(shortcut_key('copy'));action.setShortcutContext(Qt.ShortcutContext.WidgetShortcut)
            action.setShortcutVisibleInContextMenu(True)
        set_enabled(action, bool(rows) and (key != 'copy_windows_path' or all(path is not None for _, path in rows)),
                    FileMenuTexts.tr("Select results with a matching path mapping first."))
    menu.copy_menu = copy
    menu.copy_actions = copy.actions()
    set_enabled(copy.menuAction(), bool(rows), FileMenuTexts.tr("Select a result first."))
    info = menu.addAction(FileMenuTexts.tr("File information"), lambda: file_information(commands))
    set_enabled(info, bool(rows), FileMenuTexts.tr("Select a result first."))
    return actions + [copy.menuAction(), info]
