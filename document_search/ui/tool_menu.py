from .shortcut_catalog import key as shortcut_key
"""One action list for both the Tools menu and header button."""
from PySide6.QtCore import QObject


class ToolMenuTexts(QObject):
    pass


def populate(menu, *, pdf, terms, settings, shares=None, shortcuts=True):
    entries = [
        ("audit", ToolMenuTexts.tr("PDF audit and OCR …"), pdf, "audit"),
        ("terms", ToolMenuTexts.tr("Manage related terms …"), terms, None),
    ]
    if shares is not None:
        entries.append(("shares", ToolMenuTexts.tr("Network shares …"), shares, None))
    actions = []
    for key, title, callback, shortcut in [
        *entries, ("separator", "", None, None),
        ("settings", ToolMenuTexts.tr("Settings …"), settings, "settings"),
    ]:
        if callback is None:
            menu.addSeparator()
            continue
        action = menu.addAction(title)
        action.setData(key)
        action.triggered.connect(lambda checked=False, callback=callback: callback())
        if shortcut and shortcuts:
            action.setShortcut(shortcut_key(shortcut))
        actions.append(action)
    return actions
