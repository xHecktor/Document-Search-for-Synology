from .shortcut_catalog import key as shortcut_key
"""One action list for both the Tools menu and header button."""
def populate(menu,*,pdf,terms,settings,shares=None,shortcuts=True):
 actions=[]
 entries=[('PDF-Prüfung und OCR …',pdf,'audit'),('Ähnliche Begriffe verwalten …',terms,None)]
 # Teil M5 (0451d, Marke 8): Netzwerkfreigaben als eigenes Werkzeug, vor dem Trenner.
 if shares is not None:entries.append(('Netzwerkfreigaben …',shares,None))
 for title,callback,shortcut in [*entries,('',None,None),('Einstellungen …',settings,'settings')]:
  if callback is None:menu.addSeparator();continue
  action=menu.addAction(title);action.triggered.connect(lambda checked=False,callback=callback:callback())
  if shortcut and shortcuts:action.setShortcut(shortcut_key(shortcut))
  actions.append(action)
 return actions
