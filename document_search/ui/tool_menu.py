from .shortcut_catalog import key as shortcut_key
"""One action list for both the Tools menu and header button."""
from PySide6.QtCore import QObject


class ToolMenuTexts(QObject):
    pass


def populate(menu,*,pdf,terms,settings,shares=None,shortcuts=True):
 actions=[]
 entries=[(ToolMenuTexts.tr("PDF audit and OCR …"),pdf,'audit'),(ToolMenuTexts.tr("Manage related terms …"),terms,None)]
 # Teil M5 (0451d, Marke 8): Netzwerkfreigaben als eigenes Werkzeug, vor dem Trenner.
 if shares is not None:entries.append((ToolMenuTexts.tr("Network shares …"),shares,None))
 for title,callback,shortcut in [*entries,('',None,None),(ToolMenuTexts.tr("Settings …"),settings,'settings')]:
  if callback is None:menu.addSeparator();continue
  action=menu.addAction(title);action.triggered.connect(lambda checked=False,callback=callback:callback())
  if shortcut and shortcuts:action.setShortcut(shortcut_key(shortcut))
  actions.append(action)
 return actions
